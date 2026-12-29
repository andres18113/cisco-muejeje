"""Adapter Packet Tracer para aplicar y observar ConfigurationPlan E5."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from functools import partial
from math import isfinite
from time import monotonic, sleep
from typing import Any

from ...domain.enterprise.models.configuration import (
    ConfigurationAction,
    ConfigureAccessPort,
    ConfigureDhcpPool,
    ConfigureDhcpRelay,
    ConfigureEthernetLinkMode,
    ConfigureHostname,
    ConfigureInterfaceBandwidth,
    ConfigureRoutedInterface,
    ConfigureSerialClock,
    ConfigureStaticRoute,
    ConfigureSubinterface,
    ConfigureSvi,
    ConfigureTrunk,
    CreateVlan,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
    VerificationExpectation,
    VerificationKind,
)
from ...domain.enterprise.models.configuration_runtime import (
    ConfigurationFailureCode,
    DhcpRelayObservation,
    RuntimeActionMutation,
    RuntimeConfigurationTarget,
    RuntimeVerification,
)
from ...domain.enterprise.models.discovery import (
    DeviceInitializationResult,
    DeviceInitializationState,
)
from ...domain.enterprise.models.execution import (
    DispatchFact,
    FootprintFact,
    PostconditionFact,
    ResultFact,
    TransitionFact,
)
from ...domain.enterprise.models.forwarding import (
    AccessForwardingObservation,
)
from ...domain.enterprise.models.routed_forwarding import (
    RoutedForwardingObservation,
    RoutedForwardingRound,
)
from ...domain.enterprise.services.trunk_continuity import (
    TrunkContinuityObservation,
    TrunkContinuityRound,
)
from ..generator.configuration_renderer import PacketTracerIosRenderer
from . import (
    access_port_decision,
    forwarding_evidence,
    registered_text_capture,
    voice_access_forwarding,
)
from .access_forwarding_observer import (
    AccessForwardingBounds,
    AccessForwardingObserver,
    requested_interfaces,
)
from .bounded_terminal_channel import (
    INSUFFICIENT_DISPATCH_TIME,
    AccessSampleTiming,
    BoundedTerminalChannel,
)
from .configuration_runtime import PacketTracerConfigurationRuntime
from .device_lifecycle import StateConvergenceWaiter
from .device_object_verification import DeviceObjectVerification
from .dhcp_relay_readback import decide_dhcp_relay, read_dhcp_relay
from .endpoint_address_observer import PacketTracerEndpointAddressObserver
from .endpoint_dhcp_mode_observer import PacketTracerEndpointDhcpModeObserver
from .endpoint_verification import verify_endpoint_addressing, verify_endpoint_dhcp_mode
from .forwarding_rounds import (
    BoundedForwardingReader,
    RoundBounds,
    observe_routed_rounds,
    observe_trunk_rounds,
)
from .ios_table_verification import IosTableVerification, verify_serial_controller
from .ios_terminal import (
    ControlledIosExecutor,
    IosQualificationQueryId,
    OperationalQueryId,
)
from .registered_table_readback import (
    DhcpPoolReadbackObservation,
    TrunkReadbackObservation,
    dhcp_pool_readback,
    trunk_readback,
)
from .registered_text_capture import capture_registered_text
from .runtime_inventory import normalize_runtime_inventory
from .simulation_time_convergence import (
    BoundedPvstLearningExtension,
)
from .simulation_trace_runtime import (
    SimulationStateObservation,
    SimulationTraceRuntime,
)
from .trunk_convergence import TrunkConvergence
from .trunk_observation import trunk_observation_signature
from .verification_outcomes import unobservable_verification
from .voice_access_forwarding import VoiceAccessForwardingWait

# Acciones que se aplican por el canal IOS. Faltaban aqui las tres de
# rendimiento de enlace, de modo que el runtime las descartaba antes
# incluso de llegar al renderer: el mismo fallo mudo, una capa mas abajo.
_IOS_ACTIONS = (
    ConfigureHostname,
    CreateVlan,
    ConfigureAccessPort,
    ConfigureTrunk,
    ConfigureRoutedInterface,
    ConfigureSvi,
    ConfigureSubinterface,
    ConfigureDhcpPool,
    ConfigureDhcpRelay,
    ConfigureSerialClock,
    ConfigureInterfaceBandwidth,
    ConfigureEthernetLinkMode,
    ConfigureStaticRoute,
)
_ENDPOINT_ACTIONS = (SetEndpointStaticAddress, SetEndpointDhcp)
#: Endpoint addressing calls per fire-and-forget send. One call renders to
#: about two hundred bytes, so one script stays near thirteen kilobytes however
#: many endpoints a plan addresses; a plan within it sends exactly as before.
MAX_ENDPOINT_CALLS_PER_SEND = 64


# A trunk verification now claims operational STP forwarding, not merely that
# IOS accepted `switchport mode trunk`.  A fresh PT 9.0.1.0858 run still had all
# expected VLANs allowed and active, but none forwarding, when the former 8 s
# budget expired after 25 complete reads.  Keep the wait bounded while giving
# the independent forwarding read-back its own lifecycle-sized budget.
TRUNK_FORWARDING_CONVERGENCE_TIMEOUT_SECONDS = 45.0

#: Hard ceiling on the neutral access-forwarding observer. It is a sampling
#: bound, not a retry budget: the first admissible sample ends the loop, and a
#: sequence that never becomes forwarding is an observation, not a failure to
#: keep trying. No mode toggle, PortFast write, link bounce or reconfiguration
#: is ever dispatched to make it converge.
ACCESS_FORWARDING_MAX_SAMPLES = 3
ACCESS_FORWARDING_DEADLINE_SECONDS = 30.0
ACCESS_FORWARDING_INTERVAL_SECONDS = 1.0
#: Every channel call one registered sample may make. `execute` is not
#: one call: it prepares the session, dispatches, waits for the output to
#: converge, attributes the session, and may walk or cancel a pager, and
#: it retries a dispatch it proved corrupt. A deadline the caller reads
#: only after `execute` returns bounds none of that, so the bound lives on
#: the channel itself. Six covers the intended path -- session read,
#: dispatch, two convergence reads, attribution -- plus one pager
#: continuation or cancellation. A sample that needs more is returned as
#: incomplete rather than being allowed to spend an unbounded ledger.
ACCESS_FORWARDING_SAMPLE_CALLS = 6
#: Established import names for collaborators that now own these definitions.
_AccessSampleTiming = AccessSampleTiming
ADMIN_OP_MODE_ACCESS = access_port_decision.ADMIN_OP_MODE_ACCESS
MEASURED_ADMIN_OP_MODES = access_port_decision.MEASURED_ADMIN_OP_MODES
CAPTURE_TEXT_LIMIT = registered_text_capture.CAPTURE_TEXT_LIMIT
_routed_reading = forwarding_evidence.routed_reading
access_forwarding_extension_budget = (
    forwarding_evidence.access_forwarding_extension_budget
)
spanning_tree_interface_rows = forwarding_evidence.spanning_tree_interface_rows
spanning_tree_sample_is_authoritative = (
    forwarding_evidence.spanning_tree_sample_is_authoritative
)
spanning_tree_vlan_instance = forwarding_evidence.spanning_tree_vlan_instance
voice_access_learning_extension_is_authorized = (
    voice_access_forwarding.voice_access_learning_extension_is_authorized
)


class PacketTracerEnterpriseConfigurationRuntime:
    """Usa los canales oficiales existentes; no expone IOS/JS arbitrario."""

    def __init__(
        self,
        query_inventory: Callable[[], list[dict] | dict],
        send: Callable[[str], bool],
        send_and_wait: Callable[[str, float], str | None],
        *,
        hostname_timeout_seconds: float = 8.0,
        vlan_timeout_seconds: float = 5.0,
        endpoint_timeout_seconds: float = 30.0,
        trunk_timeout_seconds: float = TRUNK_FORWARDING_CONVERGENCE_TIMEOUT_SECONDS,
        ios_boot_timeout_seconds: float = 90.0,
        ios_query_max_calls: int | None = None,
        ios_query_max_seconds: float | None = None,
        l3_timeout_seconds: float = 8.0,
        convergence_interval_seconds: float = 0.25,
        ios_readiness: Callable[[str], bool] | None = None,
        trunk_transition_observer: (Callable[[str], dict[str, object]] | None) = None,
        simulation_time_observer: (
            Callable[[], SimulationStateObservation] | None
        ) = None,
        endpoint_address_observer=None,
        endpoint_dhcp_mode_observer=None,
        clock: Callable[[], float] = monotonic,
        sleeper: Callable[[float], None] = sleep,
        wait_allowance: Callable[[], float] | None = None,
    ) -> None:
        """Bind inventory, mutation and observation channels for one run.

        `wait_allowance` is the optional control of a caller that owns a
        shorter budget than this runtime's own waits. When it is supplied,
        every E5 waiter and the IOS boot wait use this runtime's clock and
        sleeper and stop as soon as the control reports nothing left, so a
        refused read cannot be polled until the waiter's own timeout. Without
        it, those waits keep the lifecycle defaults they always had.
        """
        self._query_inventory = query_inventory
        self._send = send
        self._send_and_wait = send_and_wait
        # Only the neutral access-forwarding observer reads these; every other
        # waiter keeps the lifecycle helper it already used, so injecting them
        # changes no existing path.
        self._clock = clock
        self._sleeper = sleeper
        simulation_state_reader = (
            simulation_time_observer
            or SimulationTraceRuntime(send_and_wait).read_simulation_state
        )
        self._simulation_time_observer = simulation_state_reader
        self._endpoint_addresses = (
            endpoint_address_observer
            or PacketTracerEndpointAddressObserver(send_and_wait)
        )
        self._endpoint_dhcp_modes = (
            endpoint_dhcp_mode_observer
            or PacketTracerEndpointDhcpModeObserver(send_and_wait)
        )
        self._configuration = PacketTracerConfigurationRuntime(send)
        self._wait_allowance = wait_allowance
        self._ios = (
            ControlledIosExecutor(
                send_and_wait,
                clock=clock,
                sleeper=sleeper,
                remaining_budget=wait_allowance,
                max_query_calls=ios_query_max_calls,
                max_query_seconds=ios_query_max_seconds,
            )
            if wait_allowance is not None
            else ControlledIosExecutor(
                send_and_wait,
                max_query_calls=ios_query_max_calls,
                max_query_seconds=ios_query_max_seconds,
            )
        )
        # The neutral forwarding observation accounts for nested calls and
        # auxiliary state reads through its own bounded channel. Other queries keep the
        # unbounded channel and the executor it always used, and this one
        # keeps its own pager quarantine across a run's observations.
        self._forwarding_channel = BoundedTerminalChannel(send_and_wait, clock, sleeper)
        self._forwarding_ios = ControlledIosExecutor(
            self._forwarding_channel,
            clock=clock,
            sleeper=self._forwarding_channel.sleep,
            remaining_budget=self._forwarding_channel.remaining_seconds,
        )
        self._forwarding_simulation_time_observer = (
            simulation_time_observer
            or SimulationTraceRuntime(self._forwarding_channel).read_simulation_state
        )
        self._forwarding_aux_is_injected = simulation_time_observer is not None
        self._renderer = PacketTracerIosRenderer()
        self._targets: dict[str, RuntimeConfigurationTarget] = {}
        self._hostname_timeout = hostname_timeout_seconds
        self._vlan_timeout = vlan_timeout_seconds
        self._endpoint_timeout = endpoint_timeout_seconds
        self._trunk_timeout = trunk_timeout_seconds
        if not isfinite(ios_boot_timeout_seconds) or ios_boot_timeout_seconds < 0:
            raise ValueError("IOS boot bound must be finite and nonnegative")
        self._ios_boot_timeout = ios_boot_timeout_seconds
        self._l3_timeout = l3_timeout_seconds
        self._convergence_interval = convergence_interval_seconds
        self._ios_readiness = ios_readiness or self._wait_for_ios
        self._trunk_transition_observer = trunk_transition_observer
        self._pvst_learning_extension = BoundedPvstLearningExtension(
            simulation_state_reader,
            interval_seconds=convergence_interval_seconds,
        )
        self._ready_ios_devices: set[str] = set()

    def inventory(self) -> list[RuntimeConfigurationTarget]:
        """Return and index the normalized runtime inventory."""
        targets = normalize_runtime_inventory(self._query_inventory())
        self._targets = {item.device_name: item for item in targets}
        return targets

    def read_trunk(
        self,
        device_name: str,
        interface: str,
    ) -> TrunkReadbackObservation:
        """Read one trunk through the existing registered paged SHOW only."""
        show = self._ios.execute(
            device_name,
            OperationalQueryId.SHOW_INTERFACES_TRUNK,
        )
        return trunk_readback(show, device_name, interface)

    def wait_for_voice_access_forwarding(
        self,
        expectations: Sequence[VerificationExpectation],
    ) -> list[RuntimeVerification]:
        """Wait once per switch/VLAN until every signalled phone port is FWD."""
        return VoiceAccessForwardingWait(
            self._ios,
            wait=partial(self._converge, timeout_seconds=self._trunk_timeout),
            learning_extension=self._pvst_learning_extension,
        ).verify(expectations)

    def _converge(
        self, inspect: Callable[[], dict], *, timeout_seconds: float
    ) -> DeviceInitializationResult:
        """Poll one inspection under this runtime's interval and controls."""
        return StateConvergenceWaiter(
            inspect,
            timeout_seconds=timeout_seconds,
            interval_seconds=self._convergence_interval,
            **self._wait_controls(),
        ).wait()

    def observe_access_forwarding(
        self,
        device_name: str,
        vlan_id: int,
        interfaces: Sequence[str],
        *,
        max_samples: int = ACCESS_FORWARDING_MAX_SAMPLES,
        deadline_seconds: float = ACCESS_FORWARDING_DEADLINE_SECONDS,
        interval_seconds: float = ACCESS_FORWARDING_INTERVAL_SECONDS,
        sample_calls: int = ACCESS_FORWARDING_SAMPLE_CALLS,
        remaining_seconds: float | None = None,
        episode_calls: int | None = None,
        extension_seconds: float = 0.0,
    ) -> AccessForwardingObservation:
        """Observe one switch/VLAN group's exact interfaces, neutrally.

        Same registered dispatch, same parser, same authority core as the
        Voice observer, and nothing of its semantics: no `voice_vlan_id`, no
        `voice_forwarding` field, no PVST learning extension and no inherited
        simulation-time window. The three bounds are separate and all of them
        are hard: a sample count, a wall-clock deadline read from the injected
        clock, and whatever the caller's operation ledger still allows, which
        stops the loop by refusing the next dispatch.

        Sampling stops at the first sample whose every requested interface is
        forwarding. A sequence that never gets there is returned as it was
        observed; nothing is reconfigured to make it converge.

        What is returned separates the observation from the decision. The
        top-level rows, identity and budget fields describe the LAST sample,
        because its rows are the ones a caller may act on; every sample keeps
        its own record in the history. `episode_budget_exhausted` and
        `episode_end_reason` describe the episode and never the last sample,
        so a read that failed recoverably early cannot refuse a complete read
        that followed it. `deadline_reached` with `deadline_cause` is the only
        decision here: the window is closed, and by which boundary.

        `episode_calls`, when given, is what all samples and the auxiliary
        read may spend together. Each sample may still spend up to
        `sample_calls`, but never more than the episode has left, and no
        sample starts once nothing is left. Without it the episode is bounded
        by its samples alone, as before.

        `extension_seconds` is the wall-clock allowance the caller grants for
        one simulation-time extension; zero, the default, grants none and
        keeps the behavior above exactly. When the window ended on its own
        boundary and its most recent authoritative sample earns a budget from
        `access_forwarding_extension_budget`, sampling continues on Packet
        Tracer's simulation clock under the lesser of that budget's wall cap
        and the allowance. A later window sample that the window's deadline
        truncated does not deny it; any other later failure does. Extension
        reads are the same registered query on the same bounded channel and
        draw on the same call budgets; a read that ends after the extension's
        boundary is late evidence. Only a timely, authoritative extension read
        that shows every port forwarding converges it, and only then is the
        wall window's closing not charged against the authorizing sample.
        """
        return AccessForwardingObserver(
            self._forwarding_channel,
            self._forwarding_ios,
            clock=self._clock,
            sleeper=self._sleeper,
            read_simulation_state=self._read_forwarding_clock,
            describe_simulation_time=self._simulation_time_text,
        ).observe(
            device_name,
            vlan_id,
            requested_interfaces(interfaces),
            AccessForwardingBounds.resolve(
                max_samples=max_samples,
                deadline_seconds=deadline_seconds,
                interval_seconds=interval_seconds,
                sample_calls=sample_calls,
                remaining_seconds=remaining_seconds,
                episode_calls=episode_calls,
                extension_seconds=extension_seconds,
            ),
        )

    def _forwarding_reader(self) -> BoundedForwardingReader:
        """Bind the bounded channel to this runtime's current clock."""
        return BoundedForwardingReader(
            self._forwarding_channel,
            self._forwarding_ios,
            clock=self._clock,
            sleeper=self._sleeper,
        )

    def observe_trunk_continuity(
        self,
        switches: Sequence[tuple[str, Sequence[str]]],
        vlan_id: int,
        *,
        settled: Callable[[TrunkContinuityRound], bool],
        remaining_seconds: float,
        max_rounds: int,
        deadline_seconds: float,
        interval_seconds: float,
        sample_calls: int,
        episode_calls: int | None = None,
    ) -> TrunkContinuityObservation:
        """Read the registered trunk table of every listed switch, per round.

        One round reads each switch once with the registered `show interfaces
        trunk` query, through the same bounded channel as the forwarding
        observer: each reading has its own call budget and every call is capped
        by the window. Rounds stop when `settled` accepts a complete round, when
        the window closes, when the round ceiling is reached, or when the
        channel stops granting calls; nothing is reconfigured to make a path
        appear. Each reading keeps only the requested trunk interfaces, and a
        reading that is late, incomplete, not fresh or not attributed to
        exactly its switch is kept as such and authorizes nothing.

        `episode_calls`, when given, bounds every reading of the episode
        together: a reading may spend up to `sample_calls` but never more than
        is left, and no reading starts once nothing is left.
        """
        bounds = RoundBounds.resolve(
            "trunk continuity",
            max_rounds=max_rounds,
            deadline_seconds=deadline_seconds,
            remaining_seconds=remaining_seconds,
            interval_seconds=interval_seconds,
            sample_calls=sample_calls,
            episode_calls=episode_calls,
        )
        return observe_trunk_rounds(
            self._forwarding_reader(),
            tuple((str(name), tuple(ports)) for name, ports in switches),
            vlan_id,
            bounds,
            settled,
        )

    def observe_routed_forwarding(
        self,
        devices: Sequence[str],
        *,
        settled: Callable[[RoutedForwardingRound], bool],
        remaining_seconds: float,
        max_rounds: int,
        deadline_seconds: float,
        interval_seconds: float,
        sample_calls: int,
        episode_calls: int | None = None,
    ) -> RoutedForwardingObservation:
        """Read every listed router's interfaces and routing table, per round.

        One reading is the registered `show ip interface brief` and the
        registered `show ip route` of one router, through the same bounded
        channel as the forwarding and continuity observers: each read has its
        own call budget, every call is capped by the window, and the episode's
        calls are bounded together. Rounds stop when `settled` accepts a
        complete round, the window closes, the round ceiling is reached, or the
        channel stops granting calls. Nothing is reconfigured. A reading keeps
        the attribution of both reads; if they disagree, or either is not
        fresh, complete and attributed, the reading is kept and is not
        authoritative.
        """
        bounds = RoundBounds.resolve(
            "routed forwarding",
            max_rounds=max_rounds,
            deadline_seconds=deadline_seconds,
            remaining_seconds=remaining_seconds,
            interval_seconds=interval_seconds,
            sample_calls=sample_calls,
            episode_calls=episode_calls,
        )
        return observe_routed_rounds(
            self._forwarding_reader(),
            tuple(str(name) for name in devices),
            bounds,
            settled,
        )

    def capture_routed_text(
        self,
        devices: Sequence[str],
        *,
        sample_calls: int,
        deadline_seconds: float,
    ) -> tuple[dict[str, Any], ...]:
        """Run each router's two routed reads once and keep their raw text.

        The reads are the registered `show ip interface brief` and `show ip
        route` the routed readiness rule parses, so a capture shows exactly
        the text that rule saw or would have seen. Evidence for a terminal
        observation, never an admission input: the
        text is kept as returned, bounded to `CAPTURE_TEXT_LIMIT` characters,
        with the provenance the executor reported. Every read has its own
        call budget through the bounded forwarding channel and the whole
        capture shares one window. A read that could not start is kept, with
        why, rather than dropped.
        """
        return capture_registered_text(
            self._forwarding_channel,
            self._forwarding_ios,
            self._clock,
            devices,
            (
                OperationalQueryId.SHOW_IP_INTERFACE_BRIEF,
                OperationalQueryId.SHOW_IP_ROUTE,
            ),
            sample_calls=sample_calls,
            deadline_seconds=deadline_seconds,
        )

    def capture_arp_text(
        self,
        devices: Sequence[str],
        *,
        sample_calls: int,
        deadline_seconds: float,
    ) -> tuple[dict[str, Any], ...]:
        """Keep each router's raw ARP table under the same capture bounds.

        Diagnostic text for a failed run only: the query is an unqualified
        candidate, so no verdict may depend on it.
        """
        return capture_registered_text(
            self._forwarding_channel,
            self._forwarding_ios,
            self._clock,
            devices,
            (IosQualificationQueryId.SHOW_ARP,),
            sample_calls=sample_calls,
            deadline_seconds=deadline_seconds,
        )

    def _read_forwarding_clock(self) -> SimulationStateObservation:
        """Charge an injected reader once, or let the native channel charge it."""
        channel = self._forwarding_channel
        if not self._forwarding_aux_is_injected or channel.admit_call(float("inf")):
            reading = self._forwarding_simulation_time_observer()
            if not channel.short_grant and not channel.stopped:
                return reading
        return SimulationStateObservation(
            observed=False,
            message=channel.stop_reason or INSUFFICIENT_DISPATCH_TIME,
        )

    def _simulation_time_text(self) -> str:
        """Report the simulation-time reader, when the composition has one.

        Wall-clock time, simulation time and the operation budget are three
        separate bounds. This runtime only ever bounds the first and the
        third; the second is read when a reader exists and is named `absent`
        when none was composed, which is a fact about this run rather than a
        claim that simulation time stood still.
        """
        reader = self._forwarding_simulation_time_observer
        if reader is None:
            return "absent"
        try:
            observed = self._read_forwarding_clock()
        except Exception as exc:
            return f"unreadable:{type(exc).__name__}"
        if not getattr(observed, "observed", False):
            return "unobserved"
        return f"sim_time:{observed.sim_time};frames:{observed.frames}"

    def read_dhcp_pool(
        self,
        device_name: str,
        pool_name: str,
        lease_start: str,
        lease_end: str,
    ) -> DhcpPoolReadbackObservation:
        """Read pool existence, range coverage and available space only."""
        show = self._ios.execute(
            device_name,
            OperationalQueryId.SHOW_IP_DHCP_POOL,
        )
        return dhcp_pool_readback(show, device_name, pool_name, lease_start, lease_end)

    @staticmethod
    def _refuse_batch(
        actions: Sequence[ConfigurationAction],
        message: str,
    ) -> list[RuntimeActionMutation]:
        """Rechaza el lote entero sin haber tocado ningun dispositivo."""
        return [
            RuntimeActionMutation(
                action_id=action.id,
                applied=False,
                failure_code=ConfigurationFailureCode.APPLICATION_FAILED,
                message=message,
            )
            for action in actions
        ]

    def apply_actions(
        self,
        actions: Sequence[ConfigurationAction],
    ) -> list[RuntimeActionMutation]:
        """Apply one preflighted configuration batch through its owning channel."""
        results: dict[str, RuntimeActionMutation] = {}
        ios_by_device: dict[str, list[ConfigurationAction]] = defaultdict(list)
        endpoints: list[SetEndpointStaticAddress | SetEndpointDhcp] = []
        unroutable: list[ConfigurationAction] = []
        for action in actions:
            if isinstance(action, _IOS_ACTIONS):
                ios_by_device[action.device_name].append(action)
            elif isinstance(action, _ENDPOINT_ACTIONS):
                endpoints.append(action)
            else:
                unroutable.append(action)

        # Enrutabilidad y renderizabilidad se comprueban sobre TODO el lote
        # antes de la primera mutacion. Fallar a mitad dejaria la red en un
        # estado que nadie pidio, y ese estado es peor que no haber empezado.
        if unroutable:
            return self._refuse_batch(
                actions,
                "No runtime channel handles "
                + ", ".join(sorted({type(item).__name__ for item in unroutable}))
                + "; the batch was refused before any device was touched.",
            )

        if ios_by_device and not self._targets:
            self.inventory()

        prerendered: dict[str, list] = {}
        for device_name, device_actions in sorted(ios_by_device.items()):
            target = self._targets.get(device_name)
            try:
                prerendered[device_name] = self._renderer.render_device_batches(
                    device_name,
                    target.model if target else "",
                    device_actions,
                )
            except ValueError as exc:
                return self._refuse_batch(
                    actions,
                    f"{device_name}: {exc}; the batch was refused before any "
                    "device was touched.",
                )

        for device_name, device_actions in sorted(ios_by_device.items()):
            if device_name not in self._ready_ios_devices:
                if not self._ios_readiness(device_name):
                    for action in device_actions:
                        results[action.id] = RuntimeActionMutation(
                            action_id=action.id,
                            applied=False,
                            failure_code=ConfigurationFailureCode.SESSION_FAILED,
                            message="IOS did not reach OPERATIONAL_READY before configuration.",
                        )
                    continue
                self._ready_ios_devices.add(device_name)
            # Ya renderizado en el preflight: aqui solo queda aplicar.
            for batch in prerendered[device_name]:
                applied = self._configuration.configure_ios(
                    device_name, batch.ios_payload
                )
                batch_id = f"{device_name}:{int(batch.phase)}"
                for action_id in batch.action_ids:
                    results[action_id] = RuntimeActionMutation(
                        action_id=action_id,
                        applied=applied,
                        failure_code=(
                            ConfigurationFailureCode.NONE
                            if applied
                            else ConfigurationFailureCode.APPLICATION_FAILED
                        ),
                        message=(
                            "Configuration batch accepted by Packet Tracer."
                            if applied
                            else "Packet Tracer rejected the configuration batch."
                        ),
                        batch_id=batch_id,
                    )

        ordered = sorted(endpoints, key=lambda item: item.id)
        chunks: list[list[SetEndpointStaticAddress | SetEndpointDhcp]] = []
        ordinary: list[SetEndpointStaticAddress | SetEndpointDhcp] = []
        for action in ordered:
            guarded = isinstance(action, SetEndpointDhcp) and bool(
                action.native_effective_pool_name
            )
            if guarded:
                if ordinary:
                    chunks.append(ordinary)
                    ordinary = []
                chunks.append([action])
            else:
                ordinary.append(action)
                if len(ordinary) == MAX_ENDPOINT_CALLS_PER_SEND:
                    chunks.append(ordinary)
                    ordinary = []
        if ordinary:
            chunks.append(ordinary)
        for index, chunk in enumerate(chunks):
            # Script size is bounded by the call count of one send. A chunk
            # the engine refuses marks only its own actions; the others keep
            # their own outcome, and a lone chunk keeps the historical id.
            batch_id = "endpoints:" + str(int(chunk[0].phase))
            if len(chunks) > 1:
                batch_id += f":{index}"
            if (
                len(chunk) == 1
                and isinstance(chunk[0], SetEndpointDhcp)
                and (chunk[0].native_effective_pool_name)
            ):
                results[chunk[0].id] = self._guarded_native_mode(chunk[0], batch_id)
                continue
            payload = "".join(self._endpoint_call(action) for action in chunk)
            applied = bool(payload) and self._send(payload)
            for action in chunk:
                results[action.id] = RuntimeActionMutation(
                    action_id=action.id,
                    applied=applied,
                    failure_code=(
                        ConfigurationFailureCode.NONE
                        if applied
                        else ConfigurationFailureCode.APPLICATION_FAILED
                    ),
                    message=(
                        "Endpoint batch accepted by Packet Tracer."
                        if applied
                        else "Packet Tracer rejected the endpoint batch."
                    ),
                    batch_id=batch_id,
                )
        return [
            results.get(
                action.id,
                RuntimeActionMutation(
                    action_id=action.id,
                    applied=False,
                    failure_code=ConfigurationFailureCode.APPLICATION_FAILED,
                    message="No Packet Tracer adapter exists for this typed action.",
                ),
            )
            for action in actions
        ]

    def _wait_for_ios(self, device_name: str) -> bool:
        readiness = self._ios.wait_until_ready(
            device_name,
            timeout_seconds=self._ios_boot_timeout,
            **self._wait_controls(),
        )
        return readiness.state is DeviceInitializationState.OPERATIONAL_READY

    def _wait_controls(self) -> dict[str, Any]:
        """Return the waiter controls a composed allowance requires, or none.

        An empty mapping keeps a waiter's own clock and sleeper, which is the
        ordinary composition. With a control, the waiter shares this runtime's
        clock and sleeper and ends when the caller's allowance ends.
        """
        if self._wait_allowance is None:
            return {}
        return {
            "clock": self._clock,
            "sleeper": self._sleeper,
            "remaining_seconds": self._wait_allowance,
        }

    @staticmethod
    def _endpoint_call(action: SetEndpointStaticAddress | SetEndpointDhcp) -> str:
        name = json.dumps(action.device_name)
        interface = json.dumps(action.interface)
        if isinstance(action, SetEndpointDhcp):
            call = (
                "configurePcIp("
                + ",".join((name, "true", "null", "null", "null", "null", interface))
                + ");"
            )
            if action.native_effective_pool_name:
                if (
                    action.native_effective_pool_name != "serverPool"
                    or not action.native_server_device_name
                    or not action.native_server_interface
                    or len(action.native_inactive_clients) > 16
                ):
                    return "try{}catch(__e){}"
                server = json.dumps(action.native_server_device_name)
                server_interface = json.dumps(action.native_server_interface)
                inactive = json.dumps(
                    [list(item) for item in action.native_inactive_clients]
                )
                return (
                    "var __nativeAttempted=false,__nativeError='';"
                    "var __others=" + inactive + ",__inactiveClear=true;"
                    "try{var __sd=ipc.network().getDevice("
                    + server
                    + ");var __sm=__sd&&__sd.getProcess('DhcpServerMain');"
                    "var __sp=__sm&&__sm.getDhcpServerProcessByPortName("
                    + server_interface
                    + ");var __q=__sp&&__sp.getPool('serverPool');"
                    "var __cd=ipc.network().getDevice("
                    + name
                    + ");var __cp=null;if(__cd){var __n=__cd.getPortCount();"
                    "if(typeof __n==='number'&&__n>=0&&__n<=32){"
                    "for(var __i=0;__i<__n;__i++){var __v=__cd.getPortAt(__i);"
                    "if(__v&&String(__v.getName())==="
                    + interface
                    + "){__cp=__v;break;}}}}"
                    "for(var __j=0;__j<__others.length;__j++){"
                    "var __od=ipc.network().getDevice(__others[__j][0]),__op=null;"
                    "if(!__od){__inactiveClear=false;break;}"
                    "var __count=__od.getPortCount();"
                    "if(typeof __count!=='number'||__count<0||__count>32){"
                    "__inactiveClear=false;break;}"
                    "for(var __k=0;__k<__count;__k++){var __p=__od.getPortAt(__k);"
                    "if(__p&&String(__p.getName())===__others[__j][1]){"
                    "__op=__p;break;}}"
                    "if(!__op||__op.isDhcpClientOn()!==false){"
                    "__inactiveClear=false;break;}"
                    "var __otherIp=String(__op.getIpAddress());"
                    "var __otherMask=String(__op.getSubnetMask());"
                    "if((__otherIp!==''&&__otherIp!=='0.0.0.0')||"
                    "(__otherMask!==''&&__otherMask!=='0.0.0.0')){"
                    "__inactiveClear=false;break;}}"
                    "if(__inactiveClear&&__sp&&__q&&__cp&&__sp.isEnable()===false&&"
                    "__sp.getPoolCount()===1&&"
                    "String(__q.getDhcpPoolName())==='serverPool'&&"
                    "__sp.getExcludedAddressCount()===0&&"
                    "__cp.isDhcpClientOn()===false){"
                    "var __ip=String(__cp.getIpAddress());"
                    "var __mask=String(__cp.getSubnetMask());"
                    "if((__ip===''||__ip==='0.0.0.0')&&"
                    "(__mask===''||__mask==='0.0.0.0')){"
                    "__nativeAttempted=true;"
                    + call
                    + "}}}catch(__e){__nativeError=String(__e&&__e.message?"
                    "__e.message:__e).substring(0,200);}"
                )
        else:
            arguments = ",".join(
                (
                    name,
                    "false",
                    json.dumps(action.ipv4),
                    json.dumps(action.netmask),
                    json.dumps(action.gateway),
                    json.dumps(action.dns_server or ""),
                    interface,
                )
            )
            call = "configurePcIp(" + arguments + ");"
        return "try{" + call + "}catch(__e){}"

    def _guarded_native_mode(
        self, action: SetEndpointDhcp, batch_id: str
    ) -> RuntimeActionMutation:
        """Correlate one native DHCP-mode effect with its same-evaluation guard."""
        if (
            action.native_effective_pool_name != "serverPool"
            or not action.native_server_device_name
            or not action.native_server_interface
        ):
            return RuntimeActionMutation(
                action_id=action.id,
                applied=False,
                batch_id=batch_id,
                dispatch=DispatchFact.NOT_SUBMITTED,
                result=ResultFact.NOT_APPLICABLE,
                attempted=None,
                cause="native_mode_binding_unsupported",
            )
        name = json.dumps(action.device_name)
        interface = json.dumps(action.interface)
        script = (
            f"var __cn={name},__ci={interface},__pre=null,__post=null,"
            "__readError='';"
            "function __client(){var d=ipc.network().getDevice(__cn);"
            "if(!d){throw new Error('client_absent');}"
            "var n=d.getPortCount();if(typeof n!=='number'||n<0||n>32){"
            "throw new Error('client_port_count');}"
            "var p=null;for(var i=0;i<n;i++){var q=d.getPortAt(i);"
            "if(q&&String(q.getName())===__ci){p=q;break;}}"
            "if(!p){throw new Error('client_port_absent');}"
            "var mode=p.isDhcpClientOn();if(typeof mode!=='boolean'){"
            "throw new Error('client_mode_invalid');}"
            "return {mode:mode,ip:String(p.getIpAddress()),"
            "mask:String(p.getSubnetMask())};}"
            "try{__pre=__client();}catch(__e){__readError='pre_read';}"
            + self._endpoint_call(action)
            + "try{__post=__client();}catch(__e){__readError='post_read';}"
            "reportResult(JSON.stringify({device:__cn,interface:__ci,"
            "pre:__pre,post:__post,attempted:__nativeAttempted,"
            "call_error:__nativeError,read_error:__readError}));"
        )
        try:
            body = self._send_and_wait(script, self._endpoint_timeout)
        except Exception:
            body = None
        if body is None:
            return RuntimeActionMutation(
                action_id=action.id,
                applied=False,
                batch_id=batch_id,
                dispatch=DispatchFact.ACCEPTANCE_UNKNOWN,
                result=ResultFact.NOT_OBSERVED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.UNOBSERVED,
                footprint=FootprintFact.NOT_APPLICABLE,
                attempted=None,
                cause="native_mode_result_unobserved",
            )
        try:
            payload = json.loads(body)
        except (TypeError, ValueError):
            payload = None
        if not isinstance(payload, dict) or (
            payload.get("device") != action.device_name
            or payload.get("interface") != action.interface
            or not isinstance(payload.get("attempted"), bool)
            or not isinstance(payload.get("call_error"), str)
            or not isinstance(payload.get("read_error"), str)
        ):
            return RuntimeActionMutation(
                action_id=action.id,
                applied=True,
                batch_id=batch_id,
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.UNOBSERVED,
                footprint=FootprintFact.NOT_APPLICABLE,
                attempted=None,
                cause="native_mode_response_malformed",
            )
        if payload["attempted"] is False:
            return RuntimeActionMutation(
                action_id=action.id,
                applied=True,
                batch_id=batch_id,
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.NOT_APPLICABLE,
                footprint=FootprintFact.COVERED,
                attempted=False,
                cause="native_mode_guard_refused",
            )
        pre = payload.get("pre")
        post = payload.get("post")
        complete = (
            isinstance(pre, dict)
            and isinstance(post, dict)
            and isinstance(pre.get("mode"), bool)
            and isinstance(post.get("mode"), bool)
            and all(
                isinstance(value.get(field), str)
                for value in (pre, post)
                for field in ("ip", "mask")
            )
            and not payload["read_error"]
            and not payload["call_error"]
            and pre["mode"] is False
            and pre["ip"] in {"", "0.0.0.0"}
            and pre["mask"] in {"", "0.0.0.0"}
        )
        if not complete:
            return RuntimeActionMutation(
                action_id=action.id,
                applied=True,
                batch_id=batch_id,
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.UNOBSERVED,
                footprint=FootprintFact.COVERED,
                attempted=True,
                cause="native_mode_read_or_call_unobserved",
                call_error=payload["call_error"],
            )
        satisfied = (
            post["mode"] is True
            and post["ip"] in {"", "0.0.0.0"}
            and post["mask"] in {"", "0.0.0.0"}
        )
        return RuntimeActionMutation(
            action_id=action.id,
            applied=True,
            batch_id=batch_id,
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.CORRELATED,
            postcondition=(
                PostconditionFact.SATISFIED
                if satisfied
                else PostconditionFact.UNSATISFIED
            ),
            transition=(
                TransitionFact.CHANGED if pre != post else TransitionFact.UNCHANGED
            ),
            footprint=FootprintFact.COVERED,
            attempted=True,
        )

    def verify(
        self,
        expectations: Sequence[VerificationExpectation],
    ) -> list[RuntimeVerification]:
        """Verify each E5 expectation through its typed reader."""
        tables = IosTableVerification(
            self._ios, wait=self._converge, timeout_seconds=self._l3_timeout
        )
        objects = self._device_objects()
        trunk_results = {
            item.expectation_id: item
            for item in TrunkConvergence(
                [
                    expectation
                    for expectation in expectations
                    if expectation.kind
                    in (
                        VerificationKind.TRUNK,
                        VerificationKind.TRUNK_CONFIGURATION,
                    )
                ],
                self._ios,
                wait=partial(self._converge, timeout_seconds=self._trunk_timeout),
                learning_extension=self._pvst_learning_extension,
                observe_boundary=self._trunk_transition_observer,
                clock=monotonic,
            ).verify()
        }
        results: list[RuntimeVerification] = []
        for expectation in expectations:
            if expectation.kind is VerificationKind.HOSTNAME:
                results.append(self._verify_hostname(expectation))
            elif expectation.kind is VerificationKind.VLAN:
                results.append(objects.verify_vlan(expectation))
            elif expectation.kind in (
                VerificationKind.TRUNK,
                VerificationKind.TRUNK_CONFIGURATION,
            ):
                results.append(trunk_results[expectation.id])
            elif expectation.kind is VerificationKind.L3_INTERFACE:
                results.append(tables.verify_interface(expectation))
            elif expectation.kind is VerificationKind.STATIC_ROUTE:
                results.append(tables.verify_static_route(expectation))
            elif expectation.kind is VerificationKind.DHCP_RELAY:
                results.append(self._verify_dhcp_relay(expectation))
            elif expectation.kind is VerificationKind.SERIAL_CONTROLLER:
                results.append(verify_serial_controller(self._ios, expectation))
            elif expectation.kind is VerificationKind.ENDPOINT_ADDRESSING:
                results.append(self._verify_endpoint(expectation))
            elif expectation.kind is VerificationKind.ENDPOINT_DHCP_MODE:
                results.append(self._verify_endpoint_dhcp_mode(expectation))
            elif expectation.kind is VerificationKind.ACCESS_PORT:
                results.append(objects.verify_access_port(expectation))
            elif expectation.kind is VerificationKind.DHCP_POOL:
                results.append(unobservable_verification(expectation))
        return results

    def _device_objects(self) -> DeviceObjectVerification:
        """Bind the device-object reads to this runtime's channel and budgets."""
        return DeviceObjectVerification(
            self._send_and_wait,
            wait=self._converge,
            hostname_timeout_seconds=self._hostname_timeout,
            vlan_timeout_seconds=self._vlan_timeout,
        )

    def _verify_hostname(
        self, expectation: VerificationExpectation
    ) -> RuntimeVerification:
        """Verify one hostname inside this runtime's own wait allowance."""
        return self._device_objects().verify_hostname(expectation)

    #: Established name of the signature that decides a new trunk transition.
    _trunk_observation_signature = staticmethod(trunk_observation_signature)

    def observe_dhcp_relay(
        self, device_name: str, interface: str
    ) -> DhcpRelayObservation:
        """Read the helper set once; the executor owns every bounded repeat."""
        return read_dhcp_relay(self._ios, device_name, interface)

    def _verify_dhcp_relay(
        self, expectation: VerificationExpectation
    ) -> RuntimeVerification:
        """Judge the public relay observation of the planned interface."""
        return decide_dhcp_relay(
            expectation,
            self.observe_dhcp_relay(
                expectation.device_name, str(expectation.expected["interface"])
            ),
        )

    def _verify_endpoint(
        self, expectation: VerificationExpectation
    ) -> RuntimeVerification:
        """Bind this runtime's address observer to the endpoint budget."""
        return verify_endpoint_addressing(
            self._endpoint_addresses,
            expectation,
            wait=self._converge,
            timeout_seconds=self._endpoint_timeout,
        )

    def _verify_endpoint_dhcp_mode(
        self, expectation: VerificationExpectation
    ) -> RuntimeVerification:
        """Bind this runtime's mode observer; a mode is read once, never awaited."""
        return verify_endpoint_dhcp_mode(self._endpoint_dhcp_modes, expectation)
