"""The four causal windows that decide when each phone learns its voice VLAN.

Each window changes one thing that precedes the voice-VLAN signal and measures
both ports from it.  A window returns the fail-closed boundary it stopped at,
or the empty string when the acquisition window may open.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .positive_voice_dhcp import PhoneDhcpClients
from .positive_voice_dispatch import apply_batch, apply_voice_bootstrap
from .positive_voice_evidence import (
    ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN,
    ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN,
    ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN,
    ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN,
    ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN,
    ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY,
    ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY,
    ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET,
    ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY,
    APPLIED,
    CONTRADICTED,
    NOT_APPLIED,
    OBSERVATION,
    PORTFAST_APPLIED,
    PORTFAST_NOT_APPLIED,
    UNOBSERVABLE,
    VERIFIED,
    LifecycleJournal,
)
from .positive_voice_foundation import (
    BootstrapFoundationWait,
    FoundationObserver,
    PositiveVoiceFoundation,
    SharedFoundationWait,
    bootstrap_foundation_status,
    network_foundation_status,
    pre_control_contrast_status,
    shared_foundation_status,
)
from .positive_voice_phones import (
    EdgeVoiceSviObservation,
    compare_vlan,
    edge_voice_svi_observation,
)
from .positive_voice_plan import DATA_VLAN_ID, VOICE_VLAN_ID, VoiceSlicePlan
from .positive_voice_ports import (
    VoiceCallControlRuntime,
    VoiceConfigurationRuntime,
    VoiceControlPlaneRuntime,
)
from .positive_voice_stp import (
    PairedStpPortGate,
    WaitBound,
    await_paired_stp_forwarding,
)


@dataclass
class CausalWindowEvidence:
    """What a causal window established, field by field, as it established it.

    Every default is the value of a window that never got that far.  The
    qualifier publishes this evidence even when the measurement later raises.
    """

    edge_policy_dispatch: str = PORTFAST_NOT_APPLIED
    shared_foundation_ready: str = UNOBSERVABLE
    shared_foundation_wait: SharedFoundationWait | None = None
    pre_control_foundation: PositiveVoiceFoundation | None = None
    pre_control_foundation_status: str = UNOBSERVABLE
    post_control_signal_foundation: PositiveVoiceFoundation | None = None
    post_control_signal_foundation_status: str = UNOBSERVABLE
    pre_intervention_foundation: PositiveVoiceFoundation | None = None
    voice_bootstrap_dispatch: str = NOT_APPLIED
    control_voice_bootstrap_dispatch: str = UNOBSERVABLE
    bootstrap_foundation_ready: str = UNOBSERVABLE
    bootstrap_foundation_wait: BootstrapFoundationWait | None = None
    control_access_preparation: str = UNOBSERVABLE
    intervention_access_preparation: str = UNOBSERVABLE
    control_access_preparation_readback: str = UNOBSERVABLE
    intervention_access_preparation_readback: str = UNOBSERVABLE
    port_gates: dict[str, PairedStpPortGate] = field(default_factory=dict)
    voice_svi: list[EdgeVoiceSviObservation] = field(default_factory=list)


@dataclass(frozen=True)
class PairedVoiceSignal:
    """Signal the voice VLAN to a control and an intervention port.

    It owns the clock boundary: the instant the last signal batch returned is
    the origin every later port time is measured from.
    """

    configuration: VoiceConfigurationRuntime
    plan: VoiceSlicePlan
    clients: PhoneDhcpClients
    bound: WaitBound
    evidence: CausalWindowEvidence
    control_port: str
    intervention_port: str

    @property
    def journal(self) -> LifecycleJournal:
        """Return the slice's lifecycle journal."""
        return self.clients.journal

    @property
    def errors(self) -> list[str]:
        """Return the slice's error list."""
        return self.clients.errors

    def signal_both(self, detail: str) -> str | None:
        """Signal both ports in ONE batch; return None when it was refused."""
        applied = self._signal(self.plan.phone_ports)
        started_at = self.bound.clock()
        self.journal.record("WHEN_VOICE_VLAN_APPLICATION_BOUNDARY", applied, detail)
        if not applied:
            return None
        self.retain_svi("IMMEDIATELY_AFTER_VOICE_VLAN")
        return self._await_both_ports(started_at)

    def signal_control(self) -> bool:
        """Signal the control port alone, ahead of what is under test."""
        applied = self._signal((self.control_port,))
        self.journal.record(
            "WHEN_CONTROL_VOICE_VLAN_APPLIED",
            applied,
            f"voice vlan {VOICE_VLAN_ID}: {self.control_port}",
        )
        return applied

    def signal_intervention(self) -> str:
        """Signal the second port and measure both ports from that instant."""
        applied = self._signal((self.intervention_port,))
        started_at = self.bound.clock()
        self.journal.record(
            "WHEN_INTERVENTION_VOICE_VLAN_APPLIED",
            applied,
            f"voice vlan {VOICE_VLAN_ID}: {self.intervention_port}",
        )
        if not applied:
            return ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN
        self.retain_svi("INTERVENTION_IMMEDIATELY_AFTER_VOICE_VLAN")
        return self._await_both_ports(started_at)

    def retain_svi(self, milestone: str) -> None:
        """Take one bounded existing SVI read per phone, at one milestone."""
        for phone in self.clients.phone_names:
            observation = self.clients.read_svi(
                phone, f"edge_voice_svi_unreadable:{milestone}"
            )
            self.evidence.voice_svi.append(
                edge_voice_svi_observation(milestone, phone, observation)
            )

    def _signal(self, ports: tuple[str, ...]) -> bool:
        return apply_batch(
            self.configuration.apply_actions,
            self.plan.voice_signal_actions(ports),
            self.errors,
        )

    def _await_both_ports(self, started_at: float) -> str:
        """Require both ports forwarding, timed from one shared origin."""
        gates = await_paired_stp_forwarding(
            self.configuration,
            self.plan.switch_name,
            VOICE_VLAN_ID,
            (
                ("control", self.control_port),
                ("intervention", self.intervention_port),
            ),
            timeout_seconds=self.bound.timeout_seconds,
            interval_seconds=self.bound.interval_seconds,
            clock=self.bound.clock,
            sleeper=self.bound.sleeper,
            started_at=started_at,
            errors=self.errors,
            milestone_observer=self.retain_svi,
        )
        self.evidence.port_gates.update(gates)
        for role in ("control", "intervention"):
            item = gates[role]
            self.journal.record(
                f"WHEN_{role.upper()}_STP_STATE_AFTER_VOICE_VLAN",
                item.forwarding_observed,
                f"{item.interface}:"
                f"first={item.first_authoritative_state},"
                f"states={' -> '.join(item.observed_states)},"
                f"fwd_ms={item.time_to_forwarding_ms}",
                OBSERVATION,
            )
        if not all(item.forwarding_observed for item in gates.values()):
            # Both halves must be comparable.  A control that never forwarded
            # cannot be told apart from one whose port was never read.
            return ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
        return ""


def access_preparation_window(
    signal: PairedVoiceSignal, foundations: FoundationObserver
) -> str:
    """Signal prepared and unprepared access ports in one late batch."""
    evidence = signal.evidence
    if not _await_shared_foundation(
        signal, foundations, "WHEN_SHARED_FOUNDATION_READY"
    ):
        return ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY

    control_port, intervention_port = signal.control_port, signal.intervention_port
    evidence.control_access_preparation = NOT_APPLIED
    evidence.intervention_access_preparation = APPLIED
    control_readback = _read_access_preparation(signal, control_port)
    intervention_readback = _read_access_preparation(signal, intervention_port)
    evidence.control_access_preparation_readback = control_readback
    evidence.intervention_access_preparation_readback = intervention_readback
    asymmetric = control_readback == CONTRADICTED and intervention_readback == VERIFIED
    signal.journal.record(
        "WHEN_ACCESS_PREPARATION_ASYMMETRY_OBSERVED",
        asymmetric,
        (
            f"control {control_port}:{control_readback}; "
            f"intervention {intervention_port}:{intervention_readback}"
        ),
        OBSERVATION,
    )
    if not asymmetric:
        return ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN

    boundary = signal.signal_both(
        f"one batch: unprepared control {control_port}; "
        f"data-prepared intervention {intervention_port}"
    )
    if boundary is None:
        return ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN
    return boundary


def bootstrap_window(
    signal: PairedVoiceSignal,
    foundations: FoundationObserver,
    call_control: VoiceCallControlRuntime,
) -> str:
    """Signal one phone on each side of the Voice bootstrap dispatch."""
    evidence, journal, errors = signal.evidence, signal.journal, signal.errors
    pre_control = foundations.read(journal, errors, "PRE_BOOTSTRAP_CONTROL_SIGNAL_")
    network_ready = network_foundation_status(pre_control)
    evidence.pre_control_foundation = pre_control
    evidence.pre_control_foundation_status = network_ready
    journal.record(
        "WHEN_NETWORK_FOUNDATION_READY_BEFORE_CONTROL",
        network_ready == VERIFIED,
        network_ready,
        OBSERVATION,
    )
    if network_ready != VERIFIED:
        return ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY

    evidence.control_voice_bootstrap_dispatch = NOT_APPLIED
    if not signal.signal_control():
        return ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN
    signal.retain_svi("CONTROL_IMMEDIATELY_AFTER_VOICE_VLAN")

    if not apply_voice_bootstrap(call_control, signal.plan, journal, errors):
        return ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY
    evidence.voice_bootstrap_dispatch = APPLIED

    pre_intervention, bootstrap_wait = foundations.await_bootstrap(journal, errors)
    bootstrap_ready = bootstrap_foundation_status(pre_intervention)
    evidence.pre_intervention_foundation = pre_intervention
    evidence.bootstrap_foundation_ready = bootstrap_ready
    evidence.bootstrap_foundation_wait = bootstrap_wait
    journal.record(
        "WHEN_VOICE_BOOTSTRAP_READY_BEFORE_INTERVENTION",
        bootstrap_ready == VERIFIED,
        bootstrap_ready,
        OBSERVATION,
    )
    if bootstrap_ready != VERIFIED:
        return ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY
    return signal.signal_intervention()


def trunk_window(signal: PairedVoiceSignal, foundations: FoundationObserver) -> str:
    """Signal one phone on each side of one observed trunk transition."""
    evidence, journal, errors = signal.evidence, signal.journal, signal.errors
    pre_control = foundations.read(journal, errors, "PRE_CONTROL_VOICE_SIGNAL_")
    pre_status = pre_control_contrast_status(pre_control)
    evidence.pre_control_foundation = pre_control
    evidence.pre_control_foundation_status = pre_status
    journal.record(
        "WHEN_PRECONTROL_FOUNDATION_READY",
        pre_status == VERIFIED,
        pre_status,
        OBSERVATION,
    )
    if pre_status != VERIFIED:
        return ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY

    if not signal.signal_control():
        return ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN

    post_signal = foundations.read(journal, errors, "POST_CONTROL_VOICE_SIGNAL_")
    post_signal_status = pre_control_contrast_status(post_signal)
    evidence.post_control_signal_foundation = post_signal
    evidence.post_control_signal_foundation_status = post_signal_status
    journal.record(
        "WHEN_POSTCONTROL_TRUNK_STILL_NOT_FORWARDING",
        post_signal_status == VERIFIED,
        post_signal_status,
        OBSERVATION,
    )
    if post_signal_status != VERIFIED:
        return ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN
    signal.retain_svi("CONTROL_IMMEDIATELY_AFTER_VOICE_VLAN")

    if not _await_shared_foundation(
        signal,
        foundations,
        "WHEN_SHARED_FOUNDATION_READY_AFTER_CONTROL",
        before_intervention=True,
    ):
        return ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY
    return signal.signal_intervention()


def edge_window(
    signal: PairedVoiceSignal,
    foundations: FoundationObserver,
    control_plane: VoiceControlPlaneRuntime | None,
) -> str:
    """Run 15, in the order the hypothesis requires.

    The foundation is verified while no phone has been told about a voice
    VLAN; the edge policy reaches ONE port; then the same voice VLAN reaches
    both ports in one batch, and that instant is the origin every later time
    is measured from.
    """
    if not _await_shared_foundation(
        signal, foundations, "WHEN_SHARED_FOUNDATION_READY"
    ):
        return ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY
    if control_plane is None:
        # The experiment is refused without one; nothing is dispatched here.
        return ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN

    # What the typed runtime ACCEPTED is dispatch and never runtime state.
    # Whether the switch is treating the port as an edge port is read
    # separately, off the STP Type column, or stays UNOBSERVABLE.
    ports = (signal.intervention_port,)
    dispatched = apply_batch(
        control_plane.apply_actions, signal.plan.edge_port_actions(ports), signal.errors
    )
    signal.journal.record(
        "WHEN_EDGE_POLICY_DISPATCHED",
        dispatched,
        "portfast on, bpduguard off: " + ", ".join(ports),
    )
    if not dispatched:
        return ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN
    signal.evidence.edge_policy_dispatch = PORTFAST_APPLIED

    # THE CAUSAL CLOCK BOUNDARY.
    boundary = signal.signal_both(
        f"voice vlan {VOICE_VLAN_ID}: {signal.control_port}, {signal.intervention_port}"
    )
    if boundary is None:
        return ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY
    return boundary


def _await_shared_foundation(
    signal: PairedVoiceSignal,
    foundations: FoundationObserver,
    milestone: str,
    *,
    before_intervention: bool = False,
) -> bool:
    """Read the upstream network repeatedly BEFORE a signal can need it.

    UNKNOWN and a real contradiction both keep the waiter closed; only one
    current VERIFIED sample can authorize the mutation behind it.
    """
    evidence = signal.evidence
    foundation, wait = foundations.await_shared(signal.journal, signal.errors)
    ready = shared_foundation_status(foundation)
    evidence.shared_foundation_ready = ready
    evidence.shared_foundation_wait = wait
    if before_intervention:
        evidence.pre_intervention_foundation = foundation
    signal.journal.record(milestone, ready == VERIFIED, ready, OBSERVATION)
    return ready == VERIFIED


def _read_access_preparation(signal: PairedVoiceSignal, interface: str) -> str:
    try:
        observed = signal.configuration.read_access_port(
            signal.plan.switch_name, interface, DATA_VLAN_ID
        )
    except Exception as exc:
        signal.errors.append(f"access_preparation_unreadable:{interface}: {exc}")
        return UNOBSERVABLE
    return compare_vlan(getattr(observed, "data_vlan_id", None), DATA_VLAN_ID)
