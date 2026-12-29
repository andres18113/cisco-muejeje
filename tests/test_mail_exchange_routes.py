"""Exercise the real access gate and typed pings using offline mail fixtures."""

import json
from dataclasses import replace
from typing import cast
from unittest.mock import Mock

import pytest

from packet_tracer_mcp.adapters.cli.mail_lab import routing
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import mail_exchange_fixture
from packet_tracer_mcp.application.use_cases.mail_flow import Refused, Reservations
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceDeviceObservation,
)
from packet_tracer_mcp.infrastructure.execution.endpoint_address_observer import (
    endpoint_address_read_js,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    PacketTracerHttpTransport,
)
from packet_tracer_mcp.infrastructure.execution.transport_outcome import (
    BridgeDispatchOutcome,
)
from packet_tracer_mcp.infrastructure.execution.typed_ping import diagnostic_start_js
from tests.test_sp1_routed_scale import _PlanRouters, _ScaleConfigurationRuntime

_POWER = PhysicalWorkspaceDeviceObservation(
    name="Power-01", model="Power Distribution Device", backend_managed=True
)
_PROMPT = "C:\\>"


class _Lab:
    """Supply correlated, synthetic console observations at the guarded wire."""

    def __init__(self, f, monkeypatch, fault=""):
        self.f, self.fault = f, fault
        channel = Mock(spec=PacketTracerHttpTransport)
        channel._owner = channel._bridge = object()
        channel.port = 49175
        channel.base_url = "http://127.0.0.1:49175"
        channel.is_connected = True
        channel.bridge_transport = "http"
        self.channel = cast(PacketTracerHttpTransport, channel)
        self.http = self
        self.pending = False
        self.restoring = fault == "restoring"
        self.calls = 0
        self.logs = []
        self.dispatches = 0
        self.pings = []
        self.getters = {
            endpoint_address_read_js(a.device_name, a.interface): a
            for a in f.configuration_plan.actions
            if isinstance(a, SetEndpointStaticAddress)
        }
        host = next(a for a in self.getters.values() if a.device_name == f.mail_host)
        self.target = host.ipv4
        self.names = [d.name for d in f.topology.devices] + [_POWER.name]
        self.commands = {
            diagnostic_start_js(client, "ping " + self.target): client
            for client in f.clients
        }
        self.runtime = _ScaleConfigurationRuntime(targets=f.inventory)
        self.runtime.routers = _PlanRouters(f.configuration_plan)
        if fault == "listening":
            self.runtime.forwarding.forwards_at = None
        if fault == "missing_routes":
            self.runtime.routers.routes.clear()
        monkeypatch.setattr(
            routing, "PacketTracerEnterpriseConfigurationRuntime", self._runtime
        )

    def _runtime(self, _inventory, _send, read, **_kwargs):
        # Model IOS at its observation port, including each guarded dispatch.
        def observe(original, devices, *args, **kwargs):
            for name in devices:
                marker = "test:getDevice(" + json.dumps(name) + "):enterCommand("
                read(marker, 3)
            return original(*args, **kwargs)

        access = self.runtime.observe_access_forwarding
        routers = self.runtime.observe_routed_forwarding
        runtime = Mock(wraps=self.runtime)
        runtime.observe_access_forwarding.side_effect = lambda name, *args, **kwargs: (
            observe(access, (name,), name, *args, **kwargs)
        )
        runtime.observe_routed_forwarding.side_effect = lambda devices, **kwargs: (
            observe(routers, devices, devices, **kwargs)
        )
        return runtime

    def drained(self):
        return self.fault != "undrained" or not self.pings

    def guard(self):
        return self.fault != "guard"

    def left(self):
        return 1 if self.fault == "budget" else 1000

    def record(self, label, data):
        self.logs.append((label, data))

    def run(self, managed=(_POWER,)):
        reserve = Reservations(self.record, self.guard)
        if self.fault == "reservation":
            return routing.verify_routes(
                self.f, self, managed, lambda name: False, self.record
            )
        return routing.verify_routes(self.f, self, managed, reserve, self.record)

    def dispatch_and_wait(self, js, timeout):
        assert self.pending and timeout > 0
        self.calls += 1
        self.dispatches += 1
        assert self.logs[-1][0] == "reserve"
        accepted = DispatchFact.ACCEPTED
        if js.startswith("test:"):
            if self.fault == "ios_lost":
                return BridgeDispatchOutcome(accepted, ResultFact.LOST)
            return BridgeDispatchOutcome(accepted, ResultFact.CORRELATED, '{"ok":true}')
        source = self.commands[js]
        self.pings.append(source)
        if self.fault == "duplicate_key":
            return BridgeDispatchOutcome(
                accepted, ResultFact.CORRELATED, '{"started":false,"started":true}'
            )
        if self.fault == "ping_lost":
            return BridgeDispatchOutcome(accepted, ResultFact.LOST)
        names = self.names if self.fault != "snapshot" else self.names[:-1]
        body = json.dumps(
            {
                "started": True,
                "blocked": "",
                "terminal_kind": "command_prompt",
                "before": _PROMPT,
                "snapshot": {
                    "device_count": len(names),
                    "devices": [[n, 0] for n in names],
                },
            }
        )
        return BridgeDispatchOutcome(accepted, ResultFact.CORRELATED, body)

    def send_and_wait(self, js, timeout):
        assert "enterCommand(" not in js and timeout > 0
        self.calls += 1
        if js in self.getters:
            address = self.getters[js]
            changed = self.fault == "address" and bool(self.pings)
            return json.dumps(
                dict(
                    found=True,
                    port_found=True,
                    address_channel=True,
                    interface=address.interface,
                    ipv4="192.0.2.99" if changed else address.ipv4,
                    netmask=address.netmask,
                )
            )
        if not self.pings:
            return json.dumps({"output": "Switch#"})
        source = self.pings[-1]
        received = 0 if self.fault == "negative" else 4
        output = (
            _PROMPT
            + "ping "
            + self.target
            + "\n"
            + f"Packets: Sent = 4, Received = {received}, Lost = {4 - received}\n"
            + _PROMPT
        )
        if self.fault == "startup" and len(self.pings) == 1:
            output = "Starting terminal\n" + _PROMPT
        if self.fault == "stale":
            output = _PROMPT
        if "owner_candidate_names" in js:
            owner = "foreign" if self.fault == "owner" else source
            return json.dumps(
                dict(
                    found=True,
                    output=output,
                    configuration_channel=True,
                    device_count=len(self.names),
                    owner_candidates=1,
                    owner_name=owner,
                    owner_candidate_names=[owner],
                    owner_evidence="dispatch_transcript_delta",
                    owner_candidate_evidence="dispatch_transcript_delta",
                    owner_refusal="none",
                )
            )
        if self.fault == "prompt" and "found:" not in js:
            output += "running"
        return json.dumps(dict(found=True, output=output))


@pytest.mark.parametrize(
    ("size", "access", "routers"), [(2, 1, 0), (6, 2, 1), (9, 4, 3), (20, 1, 0)]
)
def test_all_clients_and_all_forwarding_groups_are_observed(
    monkeypatch, size, access, routers
):
    """Measure each selected PC to the server and reserve each terminal command."""
    f = mail_exchange_fixture(size, "a" * 32)
    lab = _Lab(f, monkeypatch)
    assert lab.run() == {
        "clients": size,
        "pings": size,
        "access_groups": access,
        "routed_groups": routers,
        "vlan_forwarding": True,
        "bidirectional_paths": True,
        "ip_reachability": True,
    }
    assert tuple(lab.pings) == f.clients
    assert not lab.pending
    effects = [data["effect"] for label, data in lab.logs if label == "reserve"]
    assert len(set(effects)) == len(effects) == lab.dispatches
    assert lab.runtime.routed_episodes == routers
    assert lab.target not in str(lab.logs) and _PROMPT not in str(lab.logs)


@pytest.fixture(scope="module")
def sites():
    """Build one isolated three-site plan for all fault injections."""
    return mail_exchange_fixture(9, "b" * 32)


@pytest.mark.parametrize(
    ("fault", "pings", "pending"),
    [
        ("guard", 0, False),
        ("restoring", 0, False),
        ("reservation", 0, False),
        ("listening", 0, False),
        ("duplicate_key", 1, True),
        ("ios_lost", 0, True),
        ("missing_routes", 0, False),
        ("budget", 0, False),
        ("ping_lost", 1, True),
        ("undrained", 1, True),
        ("snapshot", 1, True),
        ("owner", 1, True),
        ("prompt", 1, True),
        ("negative", 1, False),
        ("address", 1, False),
    ],
)
def test_a_failed_observation_cannot_advance_or_repeat(
    sites, monkeypatch, fault, pings, pending
):
    """Preserve custody through loss of command settlement and stop on a negative."""
    lab = _Lab(sites, monkeypatch, fault)
    with pytest.raises(Refused, match="routing_"):
        lab.run()
    assert len(lab.pings) == pings
    assert lab.pending is pending
    if fault == "ios_lost":
        assert lab.dispatches == 1
    if fault in ("guard", "restoring", "reservation", "budget"):
        assert lab.dispatches == 0


def test_a_substituted_fixture_or_untrusted_power_device_never_reaches_wire(
    sites, monkeypatch
):
    """Compare the supplied deployment, accounts and generated device census."""
    for f, managed in (
        (replace(sites, clients=sites.clients[::-1]), (_POWER,)),
        (sites, (_POWER, _POWER)),
        (sites, (_POWER.model_copy(update={"backend_managed": False}),)),
        (sites, (_POWER.model_copy(update={"name": sites.clients[0].lower()}),)),
    ):
        lab = _Lab(f, monkeypatch)
        with pytest.raises(Refused, match="routing_"):
            lab.run(managed)
        assert lab.calls == 0


@pytest.mark.parametrize("fault", ["startup", "stale"])
def test_a_second_measurement_requires_a_changed_and_settled_prompt(
    sites, monkeypatch, fault
):
    """A new bounded measurement is possible only after a proven startup."""
    lab = _Lab(sites, monkeypatch, fault)
    elapsed = [0.0]
    monkeypatch.setattr(routing, "monotonic", lambda: elapsed[0])
    monkeypatch.setattr(
        routing, "sleep", lambda s: elapsed.__setitem__(0, elapsed[0] + s)
    )
    if fault == "startup":
        assert lab.run()["pings"] == 9
        assert tuple(lab.pings) == (sites.clients[0], *sites.clients)
        assert not lab.pending
    else:
        with pytest.raises(Refused, match="routing_ping_prompt"):
            lab.run()
        assert lab.pings == [sites.clients[0]]
        assert lab.pending


def test_dhcp_routes_require_the_fresh_lease_instead_of_old_static_addresses(
    monkeypatch,
):
    """Accept reordered allocation only when every freshly measured PC matches."""
    f = mail_exchange_fixture(3, "c" * 32)
    lab = _Lab(f, monkeypatch)
    with pytest.raises(Refused, match="routing_lease_scope"):
        lab.run()
    names = f.clients
    ips = {a.device_name: a.ipv4 for a in lab.getters.values()}
    leased = dict(zip(names, [ips[n] for n in reversed(names)], strict=True))
    for key, pc in list(lab.getters.items()):
        if pc.device_name in leased:
            lab.getters[key] = pc.model_copy(update={"ipv4": leased[pc.device_name]})
    reserve = Reservations(lab.record, lab.guard)
    report = routing.verify_routes(
        f, lab, (_POWER,), reserve, lab.record, leased=leased
    )
    assert report["pings"] == 3 and tuple(lab.pings) == names
    changed = _Lab(f, monkeypatch)
    with pytest.raises(Refused, match="routing_address"):
        routing.verify_routes(
            f,
            changed,
            (_POWER,),
            Reservations(changed.record, changed.guard),
            changed.record,
            leased=leased,
        )
    assert not changed.pings and not changed.pending


@pytest.mark.parametrize(
    "change",
    [
        {"attempts": 2},
        {"dispatched_destination": "192.0.2.99"},
        {"observed_device_name": "other"},
        {"device_identity_candidate_evidence": "none"},
        {"fresh_output_observed": False, "failure_reason": "no_fresh_ping_result"},
    ],
)
def test_ping_evidence_must_match_the_reserved_command(sites, monkeypatch, change):
    """Observed statistics prevent a later startup label from permitting a retry."""
    lab = _Lab(sites, monkeypatch)
    measure = routing.TypedPingExecutor.ping

    def inconsistent(executor, source, target):
        reading = measure(executor, source, target)
        assert reading.reachable is True and reading.fresh_output_observed is True
        return replace(reading, **change)

    monkeypatch.setattr(routing.TypedPingExecutor, "ping", inconsistent)
    with pytest.raises(Refused, match="routing_ping_attribution"):
        lab.run()
    assert lab.pings == [sites.clients[0]] and lab.pending


def test_a_second_terminal_dispatch_cannot_enter_the_same_window(sites, monkeypatch):
    """A repeated start is refused even when the first dispatch was correlated."""
    lab = _Lab(sites, monkeypatch)

    def repeat(executor, source, target):
        js = diagnostic_start_js(source, "ping " + target)
        executor._send_and_wait(js, 10)
        executor._send_and_wait(js, 10)
        pytest.fail("The repeated start reached the wire")

    monkeypatch.setattr(routing.TypedPingExecutor, "ping", repeat)
    with pytest.raises(Refused, match="routing_ping_repeat"):
        lab.run()
    assert lab.pings == [sites.clients[0]] and lab.pending
