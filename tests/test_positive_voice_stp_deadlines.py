"""Check bounded STP observations and the decisions they permit."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from packet_tracer_mcp.application.use_cases.positive_voice_evidence import (
    FORWARDING,
    GATE_TIMEOUT,
    UNOBSERVABLE,
)
from packet_tracer_mcp.application.use_cases.positive_voice_stp import (
    PairedStpPortGate,
    StpForwardingGate,
    StpReadObservation,
    await_paired_stp_forwarding,
    await_stp_forwarding,
)
from tests import test_edge_before_voice_vlan as edge
from tests import test_positive_voice_partial_evidence as fixtures
from tests import test_positive_voice_slice as base

_PORTS = (("control", "FastEthernet0/1"), ("intervention", "FastEthernet0/2"))


class _TimedRead:
    def __init__(
        self, clock: base._Clock, forwards_at: float = 0, latency: float = 0
    ) -> None:
        self.clock = clock
        self.forwards_at = forwards_at
        self.latency = latency
        self.starts: list[float] = []

    def read_spanning_tree_observation(self, device_name: str) -> StpReadObservation:
        self.starts.append(self.clock())
        self.clock.now += self.latency
        state = "FWD" if self.clock() >= self.forwards_at else "LIS"
        return base._stp_read(base._stp_both(state, state))


def _paired(
    configuration,
    clock: base._Clock,
    *,
    timeout: float = 2,
    interval: float = 1,
    started_at: float | None = None,
    milestone: Callable[[str], None] | None = None,
) -> dict[str, PairedStpPortGate]:
    return await_paired_stp_forwarding(
        configuration,
        "SW",
        base.VOICE_VLAN_ID,
        _PORTS,
        timeout_seconds=timeout,
        interval_seconds=interval,
        clock=clock,
        sleeper=clock.sleep,
        started_at=started_at,
        milestone_observer=milestone,
    )


def _wait(
    paired: bool, source: _TimedRead, *, timeout: float, interval: float = 2
) -> StpForwardingGate | PairedStpPortGate:
    if paired:
        return _paired(source, source.clock, timeout=timeout, interval=interval)[
            "intervention"
        ]
    return await_stp_forwarding(
        source,
        "SW",
        base.VOICE_VLAN_ID,
        _PORTS[1][1],
        timeout_seconds=timeout,
        interval_seconds=interval,
        clock=source.clock,
        sleeper=source.clock.sleep,
    )


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize("forwards_at", [2.5, 4.0])
def test_partial_interval_cannot_add_a_sample(paired, forwards_at) -> None:
    """Keep the configured cadence even if a final full wait would exceed the bound."""
    source = _TimedRead(base._Clock(), forwards_at)
    gate = _wait(paired, source, timeout=3)
    assert source.starts == [0, 2]
    assert source.clock.sleeps == [2, 1]
    assert gate.duration_ms == 3000
    assert gate.observed_states == ("LIS",)
    assert gate.status == GATE_TIMEOUT


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize(("timeout", "starts"), [(0, [0]), (4, [0, 2, 4])])
def test_exact_deadline_includes_a_scheduled_read(paired, timeout, starts) -> None:
    """Permit an immediate sample at zero and an on-time terminal sample."""
    source = _TimedRead(base._Clock(), timeout)
    gate = _wait(paired, source, timeout=timeout)
    assert gate.forwarding_observed
    assert source.starts == starts


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize(("latency", "admitted"), [(2, True), (2.0001, False)])
def test_completion_deadline_uses_unrounded_clock(paired, latency, admitted) -> None:
    """Retain a late empirical result without admitting it at millisecond precision."""
    source = _TimedRead(base._Clock(), latency=latency)
    gate = _wait(paired, source, timeout=2)
    assert gate.forwarding_observed is admitted
    assert gate.observed_states == (FORWARDING,)
    assert gate.terminal_read_authority == "AUTHORITATIVE"
    assert gate.duration_ms == 2000
    if isinstance(gate, PairedStpPortGate):
        assert gate.time_to_forwarding_ms == 2000
    assert source.starts == [0]


@pytest.mark.parametrize("paired", [False, True])
def test_an_oversleep_cannot_start_a_new_query(paired) -> None:
    """Recheck the deadline when a requested two-second wait takes longer."""

    class _SlowClock(base._Clock):
        def sleep(self, seconds: float) -> None:
            super().sleep(seconds + 0.25)

    source = _TimedRead(_SlowClock(), forwards_at=2)
    gate = _wait(paired, source, timeout=2)
    assert source.starts == [0]
    assert gate.duration_ms == 2250
    assert gate.status == GATE_TIMEOUT


def test_a_prior_signal_can_exhaust_the_window_before_polling() -> None:
    """Count elapsed time from the voice batch, including immediate SVI reads."""
    clock = base._Clock()
    clock.now = 3
    source = _TimedRead(clock)
    gates = _paired(source, clock, started_at=0)
    assert source.starts == []
    for gate in gates.values():
        assert gate.status == GATE_TIMEOUT
        assert gate.samples == 0
        assert gate.time_to_forwarding_ms is None
        assert gate.duration_ms == 3000


@pytest.mark.parametrize("recovers", [False, True])
def test_first_forwarding_times_never_replace_the_terminal_pair(recovers) -> None:
    """Use one fresh capture to grant forwarding after staggered observations."""
    terminal = base._stp_both("FWD", "FWD") if recovers else None
    configuration = base._Configuration(
        stp_sequence=[
            base._stp_both("FWD", "LIS"),
            base._stp_both("LIS", "FWD"),
            terminal,
        ]
    )
    milestones: list[str] = []
    gates = _paired(configuration, base._Clock(), milestone=milestones.append)
    assert gates["control"].time_to_forwarding_ms == 0
    assert gates["intervention"].time_to_forwarding_ms == 1000
    assert all(gate.samples == 3 for gate in gates.values())
    assert all(gate.forwarding_observed is recovers for gate in gates.values())
    assert milestones == [
        "FIRST_AUTHORITATIVE_STP_SAMPLE",
        *(["AUTHORITATIVE_FWD"] if recovers else []),
    ]
    if not recovers:
        for gate in gates.values():
            assert gate.terminal_read_authority == UNOBSERVABLE
            assert gate.terminal_failure_dimensions == ("QUERY_SESSION",)
            assert gate.observed_states[-1] == UNOBSERVABLE


def test_milestone_time_reduces_the_remaining_wait() -> None:
    """Account for bounded endpoint reads between STP captures."""
    source = _TimedRead(base._Clock(), forwards_at=2)
    milestones: list[str] = []

    def observe(name: str) -> None:
        milestones.append(name)
        source.clock.now += 1.5

    gates = _paired(source, source.clock, milestone=observe)
    assert source.starts == [0]
    assert source.clock.sleeps == [0.5]
    assert milestones == ["FIRST_AUTHORITATIVE_STP_SAMPLE"]
    assert all(gate.status == GATE_TIMEOUT for gate in gates.values())


def test_late_gate_never_arms_either_phone() -> None:
    """Do not prompt an early fourth read or arm a phone after the deadline."""
    clock = base._Clock()
    runtimes = fixtures._paired_runtimes(("LIS", "LIS", "LIS", "FWD", "FWD"))
    result, *_ = base._run(
        **runtimes,
        **base._PAIRED_GATED,
        gate_clock=clock,
        gate_sleeper=clock.sleep,
        gate_timeout_seconds=3.0,
        gate_interval_seconds=2.0,
    )
    assert runtimes["endpoints"].armed == []
    assert not result.acquisition_started
    assert result.stp_gate.duration_ms == 3000
    assert result.stp_gate.samples == 2
    assert result.stp_gate.status == GATE_TIMEOUT


def test_staggered_forwarding_cannot_open_the_edge_window() -> None:
    """Do not open an acquisition window unless both ports forward together."""
    result, *_ = edge._run_edge(
        stp_sequence=[
            edge._paired_stp("BLK", "BLK", edge=True),  # Before the signal.
            edge._paired_stp("FWD", "LIS", edge=True),
            edge._paired_stp("LIS", "FWD", edge=True),
        ],
        gate_timeout_seconds=2.0,
        gate_interval_seconds=1.0,
    )
    assert not result.acquisition_started
    assert (
        result.acquisition_boundary
        == edge.ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
    )
    assert result.control_stp_port_gate.time_to_forwarding_ms == 0
    assert result.intervention_stp_port_gate.time_to_forwarding_ms == 1000
    assert result.control_stp_port_gate.status == GATE_TIMEOUT
    assert result.intervention_stp_port_gate.status == FORWARDING


def test_retrigger_requires_the_control_still_forwarding() -> None:
    """Keep both role gates, but never cycle DHCP after the control reverts."""
    endpoints = base._SviTransitionEndpoints()
    (result, *_), _ = base._svi_retrigger_run(
        stp_sequence=[
            base._stp_both("LIS", "LIS"),
            base._stp_both("FWD", "LIS"),
            base._stp_both("LIS", "FWD"),
        ],
        endpoints=endpoints,
        gate_timeout_seconds=2.0,
        gate_interval_seconds=1.0,
    )
    assert endpoints.state_calls == []
    assert not result.acquisition_started
    assert result.control_stp_gate.forwarding_observed
    assert result.intervention_stp_gate.observed_states == (FORWARDING,)
    assert result.intervention_stp_gate.status == GATE_TIMEOUT
    assert result.both_phone_ports_authoritative_fwd == "NO"


def test_retrigger_waits_for_a_fresh_joint_sample_before_the_one_cycle() -> None:
    """A later joint observation can release the second gate without replay."""
    endpoints = base._SviTransitionEndpoints()
    (result, *_), clock = base._svi_retrigger_run(
        stp_sequence=[
            base._stp_both("LIS", "LIS"),
            base._stp_both("FWD", "LIS"),
            base._stp_both("LIS", "FWD"),
            base._stp_both("FWD", "FWD"),
        ],
        endpoints=endpoints,
        gate_timeout_seconds=1.0,
        gate_interval_seconds=1.0,
    )
    assert clock.sleeps == [1.0]
    assert result.acquisition_started
    assert result.control_stp_gate.samples == 1
    assert result.intervention_stp_gate.samples == 2
    assert result.both_phone_ports_authoritative_fwd == "YES"
    assert [enabled for _, _, enabled in endpoints.state_calls] == [False, True]


@pytest.mark.parametrize(
    ("paired", "label"),
    [(False, "stp_gate_read_raised"), (True, "paired_stp_gate_read_raised")],
)
def test_zero_wait_preserves_a_failed_immediate_read(paired, label) -> None:
    """Keep the original exception label, provenance and single diagnostic sample."""

    class _Unavailable:
        def read_spanning_tree_observation(
            self, device_name: str
        ) -> StpReadObservation:
            raise OSError("unavailable")

    clock = base._Clock()
    errors: list[str] = []
    if paired:
        entries = await_paired_stp_forwarding(
            _Unavailable(),
            "SW",
            base.VOICE_VLAN_ID,
            _PORTS,
            timeout_seconds=0,
            interval_seconds=2,
            clock=clock,
            sleeper=clock.sleep,
            errors=errors,
        )
        result: PairedStpPortGate | StpForwardingGate = entries["intervention"]
    else:
        result = await_stp_forwarding(
            _Unavailable(),
            "SW",
            base.VOICE_VLAN_ID,
            _PORTS[1][1],
            timeout_seconds=0,
            clock=clock,
            sleeper=clock.sleep,
            errors=errors,
        )
    assert errors == [f"{label}: unavailable"]
    assert result.samples == 1
    assert result.status == GATE_TIMEOUT
    assert result.terminal_failure_reason == "OSError: unavailable"
    assert result.terminal_failure_dimensions == ("QUERY_SESSION",)
    assert result.observed_states == (UNOBSERVABLE,)
    assert clock.sleeps == []


def test_late_first_response_cannot_authorize_a_fresh_arm() -> None:
    """Keep a late diagnostic at the caller without starting a DHCP transaction."""
    clock = base._Clock()

    class _SlowResponse(base._FoundationConfiguration):
        def read_spanning_tree_observation(
            self, device_name: str
        ) -> StpReadObservation:
            clock.now += 2.0001
            return base._stp_read(base._stp("FWD"))

    runtimes = fixtures._paired_runtimes()
    runtimes["configuration"] = _SlowResponse()
    result, *_ = base._run(
        **runtimes,
        **base._PAIRED_GATED,
        gate_clock=clock,
        gate_sleeper=clock.sleep,
        gate_timeout_seconds=2.0,
    )
    assert runtimes["endpoints"].armed == []
    assert result.stp_gate.observed_states == (FORWARDING,)
    assert result.stp_gate.terminal_read_duration_ms == 17
    assert result.stp_gate.status == GATE_TIMEOUT
    assert not result.acquisition_started
