"""Exercise observation authority through the voice gates and their callers."""

from __future__ import annotations

import pytest

from packet_tracer_mcp.application.use_cases.positive_voice_causal_windows import (
    bootstrap_window,
)
from packet_tracer_mcp.application.use_cases.positive_voice_evidence import (
    ABSENT,
    ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY,
    BLOCKING,
    FORWARDING,
    GATE_TIMEOUT,
    UNOBSERVABLE,
    VERIFIED,
    LifecycleJournal,
)
from packet_tracer_mcp.application.use_cases.positive_voice_foundation import (
    bootstrap_foundation_status,
    shared_foundation_status,
)
from packet_tracer_mcp.application.use_cases.positive_voice_phones import (
    classify_stp_row,
)
from packet_tracer_mcp.application.use_cases.positive_voice_stp import (
    STP_FAILURE_PARSING,
    await_paired_stp_forwarding,
    await_stp_forwarding,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    parse_show_spanning_tree,
)
from tests import test_edge_before_voice_vlan as edge
from tests import test_positive_voice_acquisition as acquisition
from tests import test_positive_voice_collaborators as fixtures
from tests import test_positive_voice_slice as base

_VOICE = """VLAN0930
  Spanning tree enabled protocol ieee
  Root ID Priority 33798
          Address 0000.0000.0001
  Bridge ID Priority 33798
          Address 0000.0000.0002
Interface Role Sts Cost Prio.Nbr Type
Fa0/1 Desg FWD 19 128.1 P2p
Fa0/2 Desg FWD 19 128.2 P2p Edge
"""
_DUPLICATE = "FastEthernet0/1 Altn BLK 19 128.1 P2p\n"


@pytest.mark.parametrize(
    "extra",
    [_DUPLICATE, "Fa0/1 Altn BLK 19 128.1 P2p\n", "Fa0/1 Desg FWD 19 128.1 P2p\n"],
)
def test_duplicate_port_rows_withhold_only_the_ambiguous_port(extra: str) -> None:
    """Even identical rows cannot establish a unique observation for the control."""
    trees = parse_show_spanning_tree(_VOICE + extra)
    assert len(trees[0].interfaces) == 3
    assert classify_stp_row(trees, 930, edge.CONTROL_PORT) == UNOBSERVABLE
    assert classify_stp_row(trees, 930, edge.INTERVENTION_PORT) == FORWARDING

    result, _, _, _, call_control, _ = edge._run_edge(
        stp_sequence=[trees], gate_timeout_seconds=2.0, gate_interval_seconds=1.0
    )
    control = result.control_stp_port_gate
    assert control.status == GATE_TIMEOUT
    assert control.time_to_first_authoritative_ms is None
    assert control.time_to_forwarding_ms is None
    assert control.observed_states == (UNOBSERVABLE,)
    assert control.terminal_read_authority == UNOBSERVABLE
    assert control.terminal_failure_dimensions == (STP_FAILURE_PARSING,)
    assert "Multiple STP rows" in control.terminal_failure_reason
    assert control.transitions[-1].failure_dimensions == (STP_FAILURE_PARSING,)
    assert result.intervention_stp_port_gate.status == FORWARDING
    assert not result.acquisition_started
    assert call_control.expectations == []


@pytest.mark.parametrize("state", ["FWD?", "FORW", "FORWARDING-UNKNOWN", "BLK?"])
def test_truncated_or_extended_state_cannot_supply_gate_authority(state):
    """Reject malformed state tokens even when the IOS table layout is valid."""
    rows = parse_show_spanning_tree(_VOICE.replace(" FWD ", f" {state} ", 1))
    assert rows[0].interfaces[0].state == state
    result, _, _, _, calls, _ = edge._run_edge(
        stp_sequence=[rows], gate_timeout_seconds=2, gate_interval_seconds=1
    )
    assert not result.acquisition_started
    assert calls.expectations == []
    assert result.control_stp_port_gate.terminal_failure_dimensions == (
        STP_FAILURE_PARSING,
    )
    assert result.intervention_stp_port_gate.status == FORWARDING


@pytest.mark.parametrize("state", ["FWD", "forwarding", "FORWARDING"])
def test_complete_forwarding_states_authorize_the_window(state):
    """Accept either complete spelling and keep matching case insensitive."""
    rows = parse_show_spanning_tree(_VOICE.replace(" FWD ", f" {state} "))
    result, *_ = edge._run_edge(stp_sequence=[rows])
    assert result.acquisition_started


def test_vlan_scope_and_aliases_apply_before_counting_port_rows() -> None:
    """Separate legitimate instances from a repeated stanza for the same VLAN."""
    data = _VOICE.replace("0930", "0931").replace("FWD", "BLK")
    rows = parse_show_spanning_tree(data + _VOICE)
    assert classify_stp_row(rows, 930, edge.CONTROL_PORT) == FORWARDING
    assert classify_stp_row(rows, 931, edge.CONTROL_PORT) == BLOCKING
    assert classify_stp_row(rows, 930, "Fa0/3") == ABSENT
    assert classify_stp_row(rows, 932, edge.CONTROL_PORT) == ABSENT
    assert classify_stp_row(None, 930, edge.CONTROL_PORT) == UNOBSERVABLE
    repeated = parse_show_spanning_tree(_VOICE + _VOICE)
    assert len(repeated) == 2
    assert classify_stp_row(repeated, 930, edge.CONTROL_PORT) == UNOBSERVABLE


def test_joint_authority_is_announced_only_on_the_first_clean_reading() -> None:
    """Preserve each port's first observation without premature milestones."""
    clock = base._Clock()
    announcements: list[tuple[str, float]] = []
    source = edge._EdgeConfiguration(
        stp_sequence=[
            parse_show_spanning_tree(_VOICE + _DUPLICATE),
            parse_show_spanning_tree(_VOICE),
        ]
    )
    gates = await_paired_stp_forwarding(
        source,
        "SW",
        930,
        (("control", edge.CONTROL_PORT), ("intervention", edge.INTERVENTION_PORT)),
        timeout_seconds=1,
        interval_seconds=1,
        clock=clock,
        sleeper=clock.sleep,
        milestone_observer=lambda name: announcements.append((name, clock())),
    )
    assert announcements == [
        ("FIRST_AUTHORITATIVE_STP_SAMPLE", 1),
        ("AUTHORITATIVE_FWD", 1),
    ]
    assert gates["control"].time_to_first_authoritative_ms == 1000
    assert gates["control"].time_to_forwarding_ms == 1000
    assert gates["intervention"].time_to_forwarding_ms == 0
    assert gates["control"].observed_states == (UNOBSERVABLE, FORWARDING)
    assert gates["control"].transitions[0].failure_dimensions == (STP_FAILURE_PARSING,)
    assert all(
        gate.samples == 2 and gate.forwarding_observed for gate in gates.values()
    )


@pytest.mark.parametrize("paired", [False, True])
def test_a_fresh_unambiguous_sample_is_required_to_recover(paired: bool) -> None:
    """Hold both a single-port gate and a retrigger until a new clean sample."""
    clock = base._Clock()
    source = edge._EdgeConfiguration(
        stp_sequence=[
            parse_show_spanning_tree(_VOICE + _DUPLICATE),
            parse_show_spanning_tree(_VOICE),
        ]
    )
    gate = await_stp_forwarding(
        source,
        "SW",
        930,
        edge.INTERVENTION_PORT if paired else edge.CONTROL_PORT,
        control_interface=edge.CONTROL_PORT if paired else None,
        timeout_seconds=1,
        interval_seconds=1,
        clock=clock,
        sleeper=clock.sleep,
    )
    assert gate.status == FORWARDING
    assert gate.samples == 2
    assert gate.observed_states == (UNOBSERVABLE, FORWARDING)
    assert gate.transitions[0].failure_dimensions == (STP_FAILURE_PARSING,)
    assert gate.terminal_failure_dimensions == ()


@pytest.mark.parametrize(
    ("latency", "accepted"), [(2.0, True), (2.0001, False), (3.0, False)]
)
def test_only_a_timely_foundation_permits_the_edge_change(
    latency: float, accepted: bool
) -> None:
    """Use the unrounded clock at the signal boundary, including exact equality."""
    clock = base._Clock()

    class SlowTrunk(edge._EdgeConfiguration):
        def read_trunk(self, *args):
            if not self.trunk_reads:
                clock.now += latency
            return super().read_trunk(*args)

    source = SlowTrunk(stp_sequence=[parse_show_spanning_tree(_VOICE)])
    result, _, actions, _, control, _ = edge._run_edge(
        configuration=source,
        clock=clock,
        gate_timeout_seconds=2.0,
        gate_interval_seconds=1.0,
    )
    wait = result.shared_foundation_wait
    assert wait.samples == 1
    assert wait.duration_ms == int(latency * 1000)
    assert wait.first_verified_ms == (2000 if accepted else None)
    assert wait.status == (VERIFIED if accepted else GATE_TIMEOUT)
    assert result.acquisition_started is accepted
    assert len(edge._edge_actions(actions)) == int(accepted)
    assert len(control.expectations) == (2 if accepted else 0)


@pytest.mark.parametrize("bootstrap", [False, True])
@pytest.mark.parametrize("slow_read", ["trunk", "addresses", "pool", "table"])
def test_expiry_stops_remaining_surface_reads_and_is_retained(
    slow_read: str, bootstrap: bool
) -> None:
    """Even a complete final positive reading cannot authorize after expiry."""
    clock = base._Clock()
    runtime = fixtures._Foundation()
    order = ["trunk:SW", "addresses:R", "pool:R", "table:R"]

    class TimedReads(list[str]):
        def append(self, value: str) -> None:
            if value.startswith(slow_read + ":"):
                clock.now += 2.0001
            super().append(value)

    runtime.reads = TimedReads()
    observer = fixtures._observer(runtime, clock, timeout=2)
    wait_for = observer.await_bootstrap if bootstrap else observer.await_shared
    foundation, wait = wait_for(LifecycleJournal(), [])
    last = next(name for name in order if name.startswith(slow_read + ":"))
    assert runtime.reads == order[: order.index(last) + 1]
    assert clock.sleeps == []
    assert wait.samples == 1
    assert wait.duration_ms == 2000
    assert wait.status == GATE_TIMEOUT
    assert wait.first_verified_ms is None
    assert "sample_deadline" in wait.terminal_failure_dimensions
    assert wait.transitions[0].failure_dimensions == wait.terminal_failure_dimensions
    assert foundation.as_evidence()["deadline_exceeded"]
    assert foundation.trunk_forwarding_voice == VERIFIED
    assert bootstrap_foundation_status(foundation) == UNOBSERVABLE
    assert shared_foundation_status(foundation) == UNOBSERVABLE
    if slow_read == "table":
        assert foundation.call_control_table == VERIFIED
        assert wait.terminal_failure_dimensions == ("sample_deadline",)


@pytest.mark.parametrize(
    ("timeout", "oversleep", "starts", "sleeps", "expected"),
    [
        (0, 0, [0], [], GATE_TIMEOUT),
        (1, 0, [0, 1], [1], VERIFIED),
        (2, 0, [0, 2], [2], VERIFIED),
        (2, 0.0001, [0], [2], GATE_TIMEOUT),
    ],
)
def test_foundation_last_sample_may_start_at_the_deadline(
    timeout, oversleep, starts, sleeps, expected
) -> None:
    """Keep a shortened final interval and recheck its actual wake time."""

    class Clock(base._Clock):
        def sleep(self, seconds: float) -> None:
            super().sleep(seconds)
            self.now += oversleep

    clock = Clock()
    attempts = []

    class Runtime(fixtures._Foundation):
        def read_trunk(self, device_name, interface):
            attempts.append(clock())
            return super().read_trunk(device_name, interface)

    runtime = Runtime(trunks=[fixtures._trunk(forwarding_vlans=()), fixtures._trunk()])
    observer = fixtures._observer(runtime, clock, timeout=timeout)
    _, wait = observer.await_shared(LifecycleJournal(), [])
    assert attempts == starts
    assert clock.sleeps == sleeps
    assert wait.status == expected


def test_zero_wait_accepts_one_immediate_complete_foundation() -> None:
    """An instant, complete observation meets a zero bound."""
    clock = base._Clock()
    runtime = fixtures._Foundation()
    _, wait = fixtures._observer(runtime, clock, timeout=0).await_shared(
        LifecycleJournal(), []
    )
    assert wait.status == VERIFIED
    assert wait.samples == 1
    assert wait.first_verified_ms == 0
    assert clock.sleeps == []


def test_late_bootstrap_table_withholds_the_intervention_signal() -> None:
    """A complete table after bootstrap cannot reopen a timed-out window."""

    class Lab(acquisition._Lab):
        def observe_registrations(self, expectations) -> list:
            raise AssertionError("registration attempted after an expired bootstrap")

        def inspect_call_control(self, device_name):
            if self.bootstrapped:
                self.now += 4.0001
            return super().inspect_call_control(device_name)

    lab = Lab()
    lab.bootstrapped = False
    signal, observer = acquisition._window(lab)
    boundary = bootstrap_window(signal, observer, lab)
    assert boundary == ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY
    assert lab.effects[-1] == "voiceab/cme/cnf"
    assert "voiceab/access/voice/2" not in lab.effects
    assert signal.evidence.bootstrap_foundation_ready == UNOBSERVABLE
    wait = signal.evidence.bootstrap_foundation_wait
    assert wait is not None
    assert wait.status == GATE_TIMEOUT
    assert wait.terminal_failure_dimensions == ("sample_deadline",)
