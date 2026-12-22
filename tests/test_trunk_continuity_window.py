"""One continuity round must fit the window its component is given.

SP-2 episode E14 (attempt `3115fff3d79f39501a213d4191b679dc`) refused a
54-client DHCP cohort without a forwarding contradiction. Its VLAN 10
component has four switches, one round reads them in turn, and the fixed 30 s
window ended inside the fourth reading: 17 calls, 30,179 ms, three
authoritative readings. The real runtime observer and the real gate are run
here against a clock that charges each call what that round measured.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.application.use_cases import service_access_readiness_gate
from packet_tracer_mcp.application.use_cases.service_access_readiness_gate import (
    ServiceAccessReadinessGate,
    readiness_limits,
)
from packet_tracer_mcp.domain.enterprise.services.service_access_readiness import (
    AccessReadinessPlan,
    ContinuityDependent,
    ContinuityRequirement,
)
from packet_tracer_mcp.domain.enterprise.services.service_path_closure import (
    L2Component,
    TrunkLink,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)

#: 30,179 ms over 17 calls, as the E14 product record measured them.
E14_SECONDS_PER_CALL = 30.179 / 17

ACC1, ACC2, DIST1, DIST2 = (
    "HQ-DEFAULT-ACCESS-SW-01",
    "HQ-DEFAULT-ACCESS-SW-02",
    "HQ-DIST-SW-01",
    "HQ-DIST-SW-02",
)
NAMES = {"acc1": ACC1, "acc2": ACC2, "dist1": DIST1, "dist2": DIST2}
#: Trunk ports and whether VLAN 10 forwards there. The first three rows are
#: E14's readings; the fourth, never read there, is this test's own input.
FORWARDING = {
    ACC1: {"Gi0/1": False, "Gi0/2": True},
    ACC2: {"Gi0/1": True, "Gi0/2": True},
    DIST1: {"Fa0/2": False, "Gi0/1": True, "Gi0/2": True},
    DIST2: {"Fa0/1": True, "Gi0/1": True, "Gi0/2": True},
}


class _Clock:
    """A clock that advances only when a call or a sleep spends time."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, seconds)


def _trunk_table(ports: dict[str, bool]) -> str:
    """Print `show interfaces trunk` for ports that all carry VLAN 10."""
    lines = ["Port        Mode         Encapsulation  Status        Native vlan"]
    lines += [
        f"{port}       on           802.1q         trunking      1" for port in ports
    ]
    for heading, shown in (
        ("Vlans allowed on trunk", lambda _forwards: True),
        ("Vlans allowed and active in management domain", lambda _forwards: True),
        (
            "Vlans in spanning tree forwarding state and not pruned",
            lambda forwards: forwards,
        ),
    ):
        lines += ["", f"Port        {heading}"]
        lines += [
            f"{port}       {'10' if shown(forwards) else 'none'}"
            for port, forwards in ports.items()
        ]
    return "\r\n".join(lines)


class _Network:
    """Four switch terminals behind one channel that charges time per call."""

    def __init__(self, forwarding, *, seconds_per_call: float) -> None:
        self.forwarding = forwarding
        self.seconds_per_call = seconds_per_call
        self.clock = _Clock()
        self.output = {name: "Switch>" for name in forwarding}
        #: Polls that still show the old transcript after the command. E14's
        #: first switch took six calls and the others four.
        self.pending_polls = {ACC1: 2}
        self.printed: dict[str, str] = {}

    def answer(self, js: str, _timeout: float) -> str:
        self.clock.now += self.seconds_per_call
        name = next(item for item in self.forwarding if json.dumps(item) in js)
        if "terminal_kind:'ios_command_line'" in js:
            return json.dumps(
                {
                    "found": True,
                    "booting": False,
                    "terminal": True,
                    "terminal_available": True,
                    "terminal_kind": "ios_command_line",
                    "prompt": "Switch>",
                    "output": self.output[name],
                }
            )
        if 'enterCommand("show interfaces trunk")' in js:
            before = self.output[name]
            table = _trunk_table(self.forwarding[name])
            self.printed[name] = f"show interfaces trunk\r\n{table}\r\nSwitch>"
            return json.dumps(
                {"ok": True, "before": before, "expected_prompt": "Switch>"}
            )
        if name in self.printed:
            if self.pending_polls.get(name, 0) > 0:
                self.pending_polls[name] -= 1
            else:
                self.output[name] += self.printed.pop(name)
        if "owner_candidate_names" in js:
            return json.dumps(
                {
                    "found": True,
                    "configuration_channel": True,
                    "output": self.output[name],
                    "owner_name": name,
                    "owner_evidence": "session_transcript_continuity",
                    "owner_candidates": 1,
                    "owner_candidate_evidence": "session_transcript_continuity",
                    "owner_candidate_names": [name],
                    "device_count": len(self.forwarding),
                }
            )
        if "configuration_channel" in js:
            return json.dumps(
                {
                    "found": True,
                    "configuration_channel": True,
                    "output": self.output[name],
                }
            )
        return '{"ok":true}'


def _link(name: str, a: str, port_a: str, b: str, port_b: str) -> TrunkLink:
    return TrunkLink(name, a, NAMES[a], port_a, b, NAMES[b], port_b, (10,))


def _plan() -> AccessReadinessPlan:
    """E14's component: two access and two distribution switches, five links."""
    component = L2Component(
        vlan_id=10,
        switch_device_ids=("acc1", "acc2", "dist1", "dist2"),
        switch_device_names=(ACC1, ACC2, DIST1, DIST2),
        links=(
            _link("acc2-dist1", "acc2", "Gi0/1", "dist1", "Gi0/2"),
            _link("acc2-dist2", "acc2", "Gi0/2", "dist2", "Gi0/2"),
            _link("acc1-dist2", "acc1", "Gi0/2", "dist2", "Gi0/1"),
            _link("acc1-dist1", "acc1", "Gi0/1", "dist1", "Gi0/1"),
            _link("dist1-dist2", "dist1", "Fa0/2", "dist2", "Fa0/1"),
        ),
    )
    requirement = ContinuityRequirement(
        component=component,
        dependents=(
            ContinuityDependent(
                expectation_id="lease",
                service_id="dhcp",
                kind=SimpleNamespace(value="dhcp_lease"),
                client_device_id="pc",
                host_device_id="server",
                client_switch_id="acc1",
                host_switch_id="dist1",
            ),
        ),
    )
    return AccessReadinessPlan(
        groups_by_expectation={"lease": (requirement.key,)},
        continuity=(requirement,),
    )


def _decide(network: _Network, *, per_switch: bool = True):
    runtime = PacketTracerEnterpriseConfigurationRuntime(
        query_inventory=lambda: [],
        send=lambda _payload: True,
        send_and_wait=network.answer,
        clock=network.clock,
        sleeper=network.clock.sleep,
    )
    gate = ServiceAccessReadinessGate(
        _plan(),
        None,
        clock=network.clock,
        device_names=NAMES,
        continuity_observer=runtime,
        continuity_per_switch=per_switch,
    )
    verdict = gate.decide("lease")
    (row,) = [item for item in gate.rows() if item.get("sample")]
    return verdict, row


def test_a_four_switch_round_at_the_measured_e14_cost_is_read_and_admitted():
    """Every trunk on the path forwards, so the slow round has to admit it."""
    network = _Network(FORWARDING, seconds_per_call=E14_SECONDS_PER_CALL)

    verdict, row = _decide(network)

    sample = row["sample"]
    assert sample["rounds"][0]["authoritative_readings"] == 4
    # The premise: E14's per-switch calls, and a round its window could not hold.
    calls = [item["channel_calls"] for item in sample["rounds"][0]["readings"]]
    assert calls == [6, 4, 4, 4]
    assert sample["rounds"][0]["elapsed_ms"] > 30_000
    assert sample["episode_end_reason"] == "required_pairs_joined"
    assert verdict.admitted is True


def test_the_fixed_window_reproduces_the_e14_refusal():
    """The same round under the fixed window: three readings, then a cut."""
    network = _Network(FORWARDING, seconds_per_call=E14_SECONDS_PER_CALL)

    verdict, row = _decide(network, per_switch=False)

    readings = row["sample"]["rounds"][0]["readings"]
    assert verdict.admitted is False
    assert row["dimension"] == "DEADLINE"
    assert row["sample"]["rounds"][0]["authoritative_readings"] == 3
    assert readings[3]["after_deadline"] is True
    assert readings[3]["executed"] is False


def test_a_reading_cut_by_the_window_still_blocks_the_dependents():
    """An unread fourth switch is unknown, however long the window is."""
    network = _Network(FORWARDING, seconds_per_call=E14_SECONDS_PER_CALL * 5)

    verdict, row = _decide(network)

    assert verdict.admitted is False
    assert row["dimension"] == "DEADLINE"
    assert row["sample"]["deadline_reached"] is True


def test_an_observed_blocked_path_is_refused_inside_the_larger_window():
    """More time to read is not permission: a path that never forwards refuses."""
    blocked = {**FORWARDING, DIST2: {"Fa0/1": True, "Gi0/1": False, "Gi0/2": True}}
    network = _Network(blocked, seconds_per_call=E14_SECONDS_PER_CALL)

    verdict, row = _decide(network)

    assert verdict.admitted is False
    assert row["sample"]["rounds"][0]["authoritative_readings"] == 4
    assert len(row["sample"]["rounds"]) > 1


@pytest.mark.parametrize(("per_switch", "window"), [(False, 30.0), (True, 120.0)])
def test_the_total_wait_funds_every_continuity_window(per_switch: bool, window: float):
    """The gate's own total covers the first and the narrowed episode."""
    plan = _plan()

    assert (
        service_access_readiness_gate.continuity_window(
            plan.continuity[0], per_switch=per_switch
        )
        == window
    )
    _, seconds = readiness_limits(plan, continuity_per_switch=per_switch)
    assert seconds == max(120.0, 2 * window)
