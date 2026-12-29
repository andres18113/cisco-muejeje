"""Check forwarding and attributed PC-to-server reachability before mail setup."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from time import monotonic, sleep
from typing import Any, Protocol

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import (
    Sp3aFixture,
    mail_exchange_fixture,
)
from packet_tracer_mcp.application.use_cases.mail_flow import Refused, require
from packet_tracer_mcp.application.use_cases.service_access_readiness_gate import (
    READINESS_GROUP_DEADLINE_SECONDS,
    ServiceAccessReadinessGate,
    routed_window,
)
from packet_tracer_mcp.application.use_cases.service_path_admission import (
    path_admission,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureAccessPort,
    ConfigureTrunk,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceDeviceObservation,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.services.service_access_readiness import (
    derive_access_readiness_plan,
)
from packet_tracer_mcp.domain.models.typed_ping import TypedPingResult
from packet_tracer_mcp.infrastructure.execution.command_dispatch import terminal_is_idle
from packet_tracer_mcp.infrastructure.execution.endpoint_address_observer import (
    PacketTracerEndpointAddressObserver,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    _dispatch_snapshot,
    extract_terminal_command_window,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    PacketTracerHttpTransport,
)
from packet_tracer_mcp.infrastructure.execution.simulation_trace_runtime import (
    simulation_state_js,
)
from packet_tracer_mcp.infrastructure.execution.transport_outcome import (
    BridgeDispatchOutcome,
)
from packet_tracer_mcp.infrastructure.execution.typed_ping import (
    SAFE_PING_TIMEOUT_S,
    TypedPingExecutor,
    diagnostic_start_js,
)

_Managed = tuple[PhysicalWorkspaceDeviceObservation, ...]
_Record = Callable[[str, dict], None]
_Reserve = Callable[[str], bool]
_DELTA = "dispatch_transcript_delta"


class _Http(Protocol):
    def drained(self) -> bool: ...


class _Wire(Protocol):
    @property
    def http(self) -> _Http: ...

    channel: PacketTracerHttpTransport
    pending: bool
    restoring: bool
    calls: int

    def guard(self) -> bool: ...
    def left(self) -> float: ...
    def send_and_wait(self, js: str, timeout: float) -> str | None: ...
    def dispatch_and_wait(self, js: str, timeout: float) -> BridgeDispatchOutcome: ...


def _layout(f: Sp3aFixture):
    require(type(f) is Sp3aFixture, "routing_fixture")
    size = len(f.clients)
    job = f.manifest.deployment_id.removeprefix("qualification/exchange-")
    require(
        size in (2, 3, 6, 9, 20) and re.fullmatch("[0-9a-f]{32}", job),
        "routing_profile",
    )
    expected = mail_exchange_fixture(size, job)
    manifest = f.manifest.model_copy(
        update={"created_at": expected.manifest.created_at}
    )
    require(replace(f, manifest=manifest) == expected, "routing_fixture")

    service = f.service_plan
    issues, paths = path_admission(
        f.configuration_plan, service, service.services, links=f.topology.links
    )
    kind = ServiceVerificationKind.EMAIL_CLIENT_STATE
    clients = {
        item.client_device_name: item
        for item in service.verification_expectations
        if item.kind == kind
    }
    plan = derive_access_readiness_plan(
        configuration_actions=f.configuration_plan.actions,
        verification_expectations=service.verification_expectations,
        request_kinds=frozenset({kind}),
        routed_paths={
            (p.client_device_id, p.host_device_id): p for p in paths.values()
        },
    )
    access, routed, hops = {6: (2, 3, [1]), 9: (4, 9, [1, 2, 3])}.get(size, (1, 0, []))
    require(
        not issues
        and not plan.unplaced
        and not plan.continuity
        and len(paths) == routed
        and len(plan.requirements) == access
        and sorted(len(g.device_ids) for g in plan.routed) == hops
        and set(clients) == set(f.clients)
        and {x.id for x in clients.values()} == set(plan.gated_expectation_ids),
        "routing_scope",
    )
    # LAN20 has redundant distribution trunks outside its same-switch path.
    ports = set()
    for action in f.configuration_plan.actions:
        if isinstance(action, ConfigureAccessPort):
            ports.add((action.device_name, action.data_vlan_id, action.interface))
        elif paths and isinstance(action, ConfigureTrunk):
            ports.update(
                (action.device_name, vlan, action.interface)
                for vlan in action.allowed_vlans
            )
    require(
        ports
        == {
            (group.switch_device_name, group.vlan_id, port)
            for group in plan.requirements
            for port in group.interfaces
        },
        "routing_ports",
    )
    # Visit each segment before consuming the other shared-router dependents.
    order = sorted(range(size), key=lambda index: index % 3)
    return plan, [clients[f.clients[i]] for i in order]


def _inventory(f: Sp3aFixture, managed: _Managed) -> set[str]:
    require(type(managed) is tuple, "routing_inventory")
    names = {d.name for d in f.topology.devices}
    for device in managed:
        require(
            type(device) is PhysicalWorkspaceDeviceObservation
            and device.backend_managed is True
            and device.model == "Power Distribution Device"
            and device.ports == []
            and TypedPingExecutor._valid_device_name(device.name)
            and device.name.isprintable()
            and device.name.casefold() not in {n.casefold() for n in names},
            "routing_managed_device",
        )
        names.add(device.name)
    return names


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    result = dict(pairs)
    require(len(result) == len(pairs), "routing_duplicate_key")
    return result


def _decode_reply(
    raw: str | None, js: str, *, dispatch: bool, ping: bool
) -> tuple[str, dict[str, Any]]:
    """Validate one wire reply without advancing the probe or its pending action."""
    if type(raw) is not str:
        raise Refused("routing_missing_reply")
    data = json.loads(raw, object_pairs_hook=_unique)
    require(type(data) is dict and data, "routing_invalid_reply")
    if js == simulation_state_js():
        require(data.get("mode") is False, "routing_simulation_mode")
    if dispatch and not ping:
        require(
            data.get("ok") is True
            or (
                data.get("ok") is False
                and data.get("reason") in ("prompt_changed", "transcript_changed")
            ),
            "routing_ios_dispatch",
        )
    return raw, data


@dataclass
class _PingWindow:
    """Track the prompt and statistics for a single attributable measurement."""

    source: str
    target: str
    names: set[str]
    before: str | None = field(default=None, init=False)
    stats: bool = field(default=False, init=False)

    def check_command(self, js: str) -> None:
        """Permit one exact command followed only by terminal reads."""
        if self.before is None:
            require(
                js == diagnostic_start_js(self.source, "ping " + self.target),
                "routing_ping_command",
            )
        else:
            require("enterCommand(" not in js, "routing_ping_repeat")

    def observe(self, data: dict[str, Any]) -> None:
        """Bind the original prompt and retain statistics seen in any later read."""
        if self.before is None:
            snapshot = data.get("snapshot")
            self.before = data.get("before")
            require(
                data.get("started") is True
                and data.get("blocked") == ""
                and data.get("terminal_kind") == "command_prompt"
                and type(self.before) is str
                and terminal_is_idle(self.before)
                and type(snapshot) is dict
                and _dispatch_snapshot(snapshot) is not None
                and snapshot["device_count"] == len(self.names)
                and {d[0] for d in snapshot["devices"]} == self.names,
                "routing_ping_snapshot",
            )
        else:
            output = data.get("output")
            require(
                data.get("found") is True and type(output) is str,
                "routing_ping_read",
            )
            delta = extract_terminal_command_window(
                self.before, data["output"], "ping " + self.target
            )
            self.stats |= bool(
                re.search(r"packets:\s*sent|success rate is", delta.output, re.I)
            )

    def startup(self, result: TypedPingResult, data: dict[str, Any]) -> bool:
        """Reject ambiguous identity before distinguishing startup from a measurement."""
        identity = (
            result.device_identity_provenance == "confirmed_unique"
            and result.device_identity_evidence == _DELTA
            and result.device_identity_candidate_evidence == _DELTA
            and result.observed_device_name == self.source
            and data.get("owner_candidates") == 1
            and data.get("owner_candidate_names") == [self.source]
        )
        startup = (
            result.fresh_output_observed is False
            and result.failure_reason
            in ("no_fresh_ping_result", "current_ping_echo_not_observed")
            and not self.stats
            and (
                identity
                or (
                    result.device_identity_provenance == "not_observed"
                    and data.get("owner_candidates") == 0
                    and data.get("owner_candidate_names") == []
                    and data.get("owner_name") == ""
                    and data.get("owner_evidence") == "none"
                    and data.get("owner_candidate_evidence") == "none"
                )
            )
        )
        require(
            result.attempts == 1
            and data.get("configuration_channel") is True
            and type(data.get("device_count")) is int
            and data["device_count"] == len(self.names)
            and type(data.get("owner_candidates")) is int
            and data.get("owner_refusal") == "none"
            and (
                startup
                or (
                    identity
                    and result.fresh_output_observed is True
                    and result.dispatched_destination == self.target
                )
            ),
            "routing_ping_attribution",
        )
        return startup


class _Probe:
    """Keep a terminal reservation until independently reading its returned prompt."""

    def __init__(
        self, f: Sp3aFixture, wire: _Wire, managed: _Managed, reserve: _Reserve
    ):
        self.f, self.wire, self.managed, self.reserve = f, wire, managed, reserve
        self.names = _inventory(f, managed)
        self.channel, self.http = wire.channel, wire.http
        require(
            isinstance(self.channel, PacketTracerHttpTransport), "routing_transport"
        )
        self.bridge, self.port = self.channel._bridge, self.channel.port
        self.leased: dict[str, str] = {}
        self.effects = 0
        self.pending = self.stopped = False
        self.last: dict[str, Any] = {}
        self.ios: set[str] = set()
        self.touched: set[str] = set()
        self.check()

    def check(self, seconds: float = 0) -> None:
        c = self.channel
        require(
            not self.stopped
            and self.wire.guard() is True
            and self.wire.pending is self.pending
            and self.wire.http is self.http
            and self.wire.channel is c
            and self.wire.restoring is False
            and c.bridge_transport == "http"
            and c._owner is c._bridge is self.bridge
            and self.bridge is not None
            and c.is_connected is True
            and c.port == self.port
            and c.base_url == f"http://127.0.0.1:{self.port}"
            and self.names == _inventory(self.f, self.managed),
            "routing_custody",
        )
        left = self.wire.left()
        require(math.isfinite(left) and left > seconds, "routing_budget")

    def pause(self, seconds: float) -> None:
        self.check(seconds)
        sleep(seconds)
        self.check()

    def _dispatch(self, js: str, timeout: float, ping: bool) -> str | None:
        if not ping:
            sources = [n for n in self.ios if "getDevice(" + json.dumps(n) + ")" in js]
            require(len(sources) == 1, "routing_ios_device")
            self.touched.update(sources)
        self.effects += 1
        kind = "ping" if ping else "ios"
        require(
            self.reserve(f"routing.{kind}.{self.effects}") is True,
            "routing_reservation",
        )
        self.check()
        self.pending = self.wire.pending = True
        outcome = self.wire.dispatch_and_wait(js, timeout)
        require(
            type(outcome) is BridgeDispatchOutcome
            and outcome.dispatch is DispatchFact.ACCEPTED
            and outcome.result is ResultFact.CORRELATED
            and self.http.drained() is True,
            "routing_dispatch",
        )
        return outcome.body

    def read(self, js: str, timeout: float, *, ping: bool = False) -> str:
        try:
            self.check()
            dispatch = "enterCommand(" in js
            raw = (
                self._dispatch(js, timeout, ping)
                if dispatch
                else self.wire.send_and_wait(js, timeout)
            )
            self.check()
            raw, self.last = _decode_reply(raw, js, dispatch=dispatch, ping=ping)
            return raw
        except Exception as exc:
            # Some observers catch their reader's exceptions. Never dispatch again.
            self.stopped = True
            if isinstance(exc, Refused):
                raise
            raise Refused("routing_io") from exc

    def settle(self) -> None:
        self.check()
        self.pending = self.wire.pending = False

    def gate(self, plan, expectations) -> None:
        names = {d.id: d.name for d in self.f.topology.devices}
        self.ios = {r.switch_device_name for r in plan.requirements} | {
            names[d] for group in plan.routed for d in group.device_ids
        }
        runtime = PacketTracerEnterpriseConfigurationRuntime(
            lambda: [],
            lambda js: False,
            self.read,
            clock=monotonic,
            sleeper=self.pause,
            wait_allowance=self.wire.left,
        )
        # Only a qualified STP learning transition can consume the extra window.
        seconds = READINESS_GROUP_DEADLINE_SECONDS * len(plan.requirements) + sum(
            routed_window(g) for g in plan.routed
        )
        gate = ServiceAccessReadinessGate(
            plan,
            runtime,
            clock=monotonic,
            device_names=names,
            total_budget_seconds=seconds + 45,
            max_groups=plan.group_count,
            routed_observer=runtime,
        )
        gate.begin_invocation()
        admitted = True
        for item in expectations:
            verdict = gate.decide(item.id)
            self.check()
            if not (
                verdict
                and verdict.admitted is True
                and verdict.expectation_id == item.id
                and verdict.service_id == item.service_id
                and verdict.client_device_id == item.client_device_id
                and verdict.host_device_id == item.host_device_id
            ):
                admitted = False
                break
        # A settled negative permits cleanup, never the next mail stage.
        reader = TypedPingExecutor(self.read)
        for name in sorted(self.touched):
            require(reader._terminal_returned_to_prompt(name), "routing_ios_prompt")
        self.settle()
        require(admitted, "routing_forwarding")
        require(
            len(gate.observations) == plan.group_count
            and self.touched == self.ios
            and not any(row.get("kind") == "routed_revocations" for row in gate.rows()),
            "routing_incomplete",
        )

    def addresses(self, source: str) -> str:
        observer = PacketTracerEndpointAddressObserver(self.read)
        addresses = {
            a.device_name: a
            for a in self.f.configuration_plan.actions
            if isinstance(a, SetEndpointStaticAddress)
        }
        for name in (source, self.f.mail_host):
            expected = addresses[name]
            actual = observer.observe(name, expected.interface)
            require(
                actual.device_found is True
                and actual.port_found is True
                and actual.address_channel is True
                and actual.fresh_evidence is True
                and actual.runtime_device_name == name
                and actual.interface == expected.interface
                and actual.ipv4 == self.leased.get(name, expected.ipv4)
                and actual.netmask == expected.netmask,
                "routing_address",
            )
        return addresses[self.f.mail_host].ipv4

    def ping(self, source: str, target: str) -> bool:
        """Return False only for a settled, statistic-free terminal startup."""
        window = _PingWindow(source, target, self.names)

        def read(js: str, timeout: float) -> str:
            window.check_command(js)
            raw = self.read(js, timeout, ping=True)
            window.observe(self.last)
            return raw

        result = TypedPingExecutor(
            read,
            measurement_attempts=1,
            max_inspections=16,
            clock=monotonic,
            sleeper=self.pause,
        ).ping(source, target)
        data = self.last
        startup = window.startup(result, data)
        require(
            TypedPingExecutor(self.read)._terminal_returned_to_prompt(source)
            and self.last.get("output") == data["output"] != window.before,
            "routing_ping_prompt",
        )
        self.settle()
        if not startup:
            require(result.reachable is True, "routing_ping_unreachable")
        return not startup


def verify_routes(
    f: Sp3aFixture,
    wire: _Wire,
    managed: _Managed,
    reserve: _Reserve,
    record: _Record,
    *,
    leased: dict[str, str] | None = None,
) -> dict:
    """Require every planned access path and a fresh positive ping from each PC."""
    plan, expectations = _layout(f)
    probe = _Probe(f, wire, managed, reserve)
    if len(f.clients) == 3:
        require(
            leased is not None
            and set(leased) == set(f.clients)
            and len(set(leased.values())) == len(f.clients),
            "routing_lease_scope",
        )
        probe.leased = dict(leased or {})
    else:
        require(not leased, "unexpected_leases")
    report = {
        "clients": len(f.clients),
        "access_groups": len(plan.requirements),
        "routed_groups": len(plan.routed),
        "pings": 0,
    }
    started = wire.calls
    try:
        probe.check(SAFE_PING_TIMEOUT_S + 35)
        probe.gate(plan, expectations)
        record("routing_gate", {**report, "calls": wire.calls - started})
        for i, source in enumerate(f.clients):
            for attempt in range(1, 4):
                # Four address reads, dispatch, inspection window, attribution and prompt.
                probe.check(SAFE_PING_TIMEOUT_S + 35)
                target = probe.addresses(source)
                success = probe.ping(source, target)
                require(probe.addresses(source) == target, "routing_address_changed")
                record(
                    "routing_ping",
                    {
                        "pc": i,
                        "attempt": attempt,
                        "state": "reachable" if success else "startup",
                    },
                )
                if success:
                    report["pings"] += 1
                    break
                require(attempt < 3, "routing_ping_startup")
                probe.pause(0.25)
        probe.check()
    except Refused:
        record(
            "routing_stop",
            {**report, "calls": wire.calls - started, "pending": wire.pending},
        )
        raise
    return dict(
        report, vlan_forwarding=True, bidirectional_paths=True, ip_reachability=True
    )
