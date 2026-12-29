"""Access STP admission with ordinary, short and uncertain channel grants."""

from __future__ import annotations

import json
from typing import Any

import pytest
from service_entry_fixture import SimulatedClock

from packet_tracer_mcp.application.use_cases.service_access_readiness_gate import (
    READINESS_EPISODE_CALLS,
    READINESS_SAMPLE_CALLS,
)
from packet_tracer_mcp.domain.enterprise.models.forwarding import (
    AccessForwardingObservation,
)
from packet_tracer_mcp.domain.enterprise.services.access_forwarding import (
    access_forwarding_admission,
)
from packet_tracer_mcp.infrastructure.execution.simulation_trace_runtime import (
    SimulationStateObservation,
)
from tests.test_sample_episode_phase_boundaries import (
    PORTS,
    ControlledSwitchTerminal,
    _observe,
    _runtime,
)


class _Terminal(ControlledSwitchTerminal):
    """Advance a slow simulation clock and retain the exact grants reaching I/O."""

    def __init__(
        self,
        *,
        forwards_at: float | None = 0.0,
        cost: float = 0.0,
        delays: dict[int, float] | None = None,
        uncertain: int | None = None,
        paged: bool = False,
    ) -> None:
        super().__init__(SimulatedClock(), forwards_at, seconds_per_call=cost)
        self.cost = cost
        self.delays = delays or {}
        self.uncertain = uncertain
        self.paged = paged
        self.requests: list[tuple[float, float]] = []
        self.clocks: list[int] = []

    def _state_now(self) -> str:
        return "LRN" if super()._state_now() == "LIS" else "FWD"

    def _emit_first_page(self) -> None:
        super()._emit_first_page()
        if self.paged:
            self.pages.append("\n")
            self.output = self.output.removesuffix(self.prompt) + self._tail()

    def __call__(self, js: str, timeout: float) -> str:
        self.requests.append((self.clock.now, timeout))
        ordinal = len(self.requests)
        if ordinal == self.uncertain:
            raise TimeoutError("accepted locally, outcome unknown")
        self.seconds_per_call = self.delays.get(ordinal, self.cost)
        answer = super().__call__(js, timeout)
        if "ipc.simulation()" in js:
            self.clocks.append(ordinal)
            reading = json.loads(answer)
            reading["sim_time"] = self.clock.now * 530.0
            return json.dumps(reading)
        return answer

    def observe(self, **limits: Any) -> AccessForwardingObservation:
        """Run the actual observer, registered IOS query and simulation reader."""
        return _observe(
            _runtime(self, self.clock),
            sample_calls=READINESS_SAMPLE_CALLS,
            episode_calls=READINESS_EPISODE_CALLS,
            **limits,
        )


def test_slow_learning_preserves_the_earned_extension_without_a_short_dispatch() -> (
    None
):
    """Place the next sample at the measured 0.6638526 s of window time."""
    terminal = _Terminal(
        forwards_at=31.0,
        cost=(30.0 - 0.6638526 - 16.0) / 64.0,
        delays={65: 0.2561639, 66: 0.2048673, 67: 0.2013474},
    )

    observation = terminal.observe(remaining_seconds=120.0, extension_seconds=89.0)

    assert min(grant for _, grant in terminal.requests) >= 0.25
    window = [item for item in observation.sample_history if item.phase == "window"]
    assert len(window) == 16
    assert all(row.state == "LRN" for item in window for row in item.rows)
    assert all(item.channel_calls == 4 for item in window)
    assert terminal.clocks[0] == 65
    assert terminal.requests[64][0] >= 30.0
    assert observation.extension.converged
    assert observation.extension.target_ms == 20_000
    assert observation.extension.wall_cap_seconds == 45.0
    assert (
        observation.channel_calls == len(terminal.requests) <= READINESS_EPISODE_CALLS
    )
    assert terminal.clock.now < 75.0
    assert observation.sample_history[-1].phase == "extension"
    assert [row.state for row in observation.rows] == ["FWD"] * len(PORTS)
    assert access_forwarding_admission(observation).admitted


@pytest.mark.parametrize("after", range(5))
@pytest.mark.parametrize("available", [0.001474, 0.249999])
def test_too_little_time_before_each_window_call_stays_local(
    after: int, available: float
) -> None:
    """Cover preparation, show, output, attribution and the auxiliary clock."""
    window = 2.0 if after else available
    terminal = _Terminal(delays={after: window - available})

    observation = terminal.observe(deadline_seconds=window, max_samples=1)

    assert len(terminal.requests) == observation.channel_calls == after
    assert len(observation.sample_history) == int(after > 0)
    assert not observation.sample_budget_exhausted
    assert not observation.sample_after_deadline
    assert not observation.auxiliary_read_after_deadline
    assert not access_forwarding_admission(observation).admitted
    assert not terminal.clocks
    assert terminal.clock.now <= window
    if after == 4:
        assert all(row.state == "FWD" for row in observation.rows)
        assert observation.deadline_reached
    elif after:
        assert not observation.rows
        assert observation.episode_end_reason == "insufficient_dispatch_time"


@pytest.mark.parametrize("ordinal", range(6, 12))
def test_extension_grants_cover_both_clocks_and_every_ios_step(ordinal: int) -> None:
    """One initial four-call sample and one auxiliary precede the extension."""
    cap = 0.1 if ordinal == 6 else 2.0
    terminal = _Terminal(
        forwards_at=0.5, delays={ordinal - 1: 1.9} if ordinal > 6 else {}
    )

    observation = terminal.observe(max_samples=1, extension_seconds=cap)

    assert len(terminal.requests) == observation.channel_calls == ordinal - 1
    assert not observation.extension.converged
    assert not access_forwarding_admission(observation).admitted
    assert terminal.clock.now <= cap
    assert not observation.sample_after_deadline
    assert not observation.sample_budget_exhausted
    assert observation.extension.outcome == "observer_incomplete"
    assert observation.extension.clock_samples == len(terminal.clocks) - 1
    assert "insufficient_dispatch_time" in observation.extension.failure_reason


@pytest.mark.parametrize("ordinal", range(1, 12))
def test_an_uncertain_dispatch_stops_this_and_the_next_observation(
    ordinal: int,
) -> None:
    """A local queue acceptance never authorizes another attempt."""
    terminal = _Terminal(forwards_at=0.06, cost=0.01, uncertain=ordinal)
    runtime = _runtime(terminal, terminal.clock)

    observation = _observe(runtime, max_samples=1, extension_seconds=10.0)
    next_observation = _observe(runtime)

    assert len(terminal.requests) == observation.channel_calls == ordinal
    assert not access_forwarding_admission(observation).admitted
    assert not next_observation.samples
    assert next_observation.episode_end_reason == "channel_refused:TimeoutError"


@pytest.mark.parametrize("after", [3, 4, 5, 6])
def test_pager_steps_share_the_dispatch_floor(after: int) -> None:
    """Refuse a short continuation, reread or attribution without a replay."""
    terminal = _Terminal(delays={after: 1.99}, paged=True)
    observation = terminal.observe(deadline_seconds=2.0, max_samples=1)

    assert len(terminal.requests) == observation.channel_calls == after
    assert terminal.dispatches == 1
    assert all(wait >= 0.25 for _, wait in terminal.requests)
    assert not access_forwarding_admission(observation).admitted


def test_exact_grants_are_not_rounded_or_discarded() -> None:
    """One second opens a sample and 250 ms opens a nested call."""
    terminal = _Terminal(delays={1: 0.75})
    observation = terminal.observe(deadline_seconds=1.0, max_samples=1)

    assert [wait for _, wait in terminal.requests] == [1.0] + [0.25] * 4
    assert access_forwarding_admission(observation).admitted


def test_a_partial_later_read_cannot_earn_an_extension() -> None:
    """A former learning sample cannot stand in for a failed attribution."""
    terminal = _Terminal(forwards_at=1.0, delays={7: 1.99})
    observation = terminal.observe(deadline_seconds=3.0, extension_seconds=45.0)

    assert observation.channel_calls == 7
    assert len(observation.sample_history) == 2
    assert not observation.sample_history[-1].rows
    assert not observation.extension.candidate
    assert not access_forwarding_admission(observation).admitted


@pytest.mark.parametrize("granted", [8, 9, 10])
def test_an_extension_cut_by_the_episode_budget_measures_no_network_state(
    granted: int,
) -> None:
    """Five window calls and two clocks leave an incomplete four-call read."""
    terminal = _Terminal(forwards_at=None)
    observation = _observe(
        _runtime(terminal, terminal.clock),
        max_samples=1,
        extension_seconds=10.0,
        episode_calls=granted,
    )

    assert observation.channel_calls == len(terminal.requests) == granted
    assert observation.episode_budget_exhausted
    assert observation.extension.stop_reason == "episode_call_budget_exhausted"
    assert observation.extension.outcome == "observer_incomplete"
    assert observation.sample_history[-1].channel_calls == granted - 7
    assert not access_forwarding_admission(observation).admitted


@pytest.mark.parametrize("parent", [0.03, 0.3, 0.5, 0.999])
def test_a_short_invocation_without_an_offer_keeps_its_first_sample(
    parent: float,
) -> None:
    """Preserve the caller's own limit without opening a second short sample."""
    terminal = _Terminal(forwards_at=None)
    observation = terminal.observe(remaining_seconds=parent, interval_seconds=0.0)

    assert observation.samples == 1
    assert observation.channel_calls == len(terminal.requests) == 4
    assert max(timeout for _, timeout in terminal.requests) <= parent
    assert not observation.extension.candidate
    assert not access_forwarding_admission(observation).admitted


def test_a_short_parent_window_does_not_borrow_from_the_offered_extension() -> None:
    """The smaller invocation allowance controls admission of the first query."""
    terminal = _Terminal()
    observation = terminal.observe(remaining_seconds=0.999, extension_seconds=89.0)

    assert terminal.requests == []
    assert observation.deadline_scope == "invocation_remaining"
    assert not observation.extension.candidate
    assert not access_forwarding_admission(observation).admitted


@pytest.mark.parametrize("missing", range(1, 12))
def test_uncorrelated_transport_result_also_stops_the_channel(missing: int) -> None:
    """The ledger may report an unknown outcome as None instead of raising."""
    terminal = _Terminal(forwards_at=0.06, cost=0.01)

    def unanswered(js: str, timeout: float) -> str | None:
        answer = terminal(js, timeout)
        return None if len(terminal.requests) == missing else answer

    runtime = _runtime(unanswered, terminal.clock)
    observation = _observe(runtime, max_samples=1, extension_seconds=10.0)
    next_observation = _observe(runtime)

    assert len(terminal.requests) == observation.channel_calls == missing
    assert not access_forwarding_admission(observation).admitted
    assert not next_observation.samples
    assert next_observation.episode_end_reason == "channel_refused:no_response"


@pytest.mark.parametrize("phase", ["window", "baseline", "progress", "sample"])
def test_injected_clock_shares_call_and_time_bounds(phase: str) -> None:
    """An opaque reader cannot bypass the same admission and accounting."""
    terminal = _Terminal(forwards_at=None, delays={4: 1.9} if phase == "window" else {})
    clocks = []

    def clock() -> SimulationStateObservation:
        clocks.append(terminal.clock.now)
        return SimulationStateObservation(
            observed=True, simulation_mode=False, sim_time=0
        )

    runtime = _runtime(terminal, terminal.clock, simulation_time_observer=clock)
    observation = _observe(
        runtime,
        max_samples=1,
        deadline_seconds=2.0,
        extension_seconds={
            "window": 0.0,
            "baseline": 0.1,
            "progress": 4.0,
            "sample": 0.999,
        }[phase],
        episode_calls=6 if phase == "progress" else READINESS_EPISODE_CALLS,
    )

    expected = {"window": 0, "baseline": 1, "progress": 2, "sample": 3}[phase]
    assert len(clocks) == expected
    assert observation.channel_calls == 4 + expected
    assert observation.extension.clock_samples == max(0, expected - 1)
    assert not observation.extension.samples
    assert not access_forwarding_admission(observation).admitted


def test_measured_file_cycles_preserve_the_last_timely_learning_evidence(monkeypatch):
    """Use the FILE cycle durations with a synthetic eight-call opening."""
    from tests import test_sample_episode_phase_boundaries as fixture

    ports = (*PORTS, "FastEthernet1/4")
    monkeypatch.setattr(fixture, "PORTS", ports)

    class FileTerminal(_Terminal):
        def _state_now(self) -> str:
            if self.dispatches <= 6:
                return "LIS"
            return super()._state_now()

        def __call__(self, js: str, timeout: float) -> str:
            ordinal = len(self.requests) + 1
            if ordinal <= 4:
                # The initial dialog models the four extra channel calls.
                # Their native script bodies are absent from the timing log.
                self.requests.append((self.clock.now, timeout))
                self.clock.advance(0.25)
                if ordinal in {2, 4}:
                    return '{"ok":true}'
                output = (
                    "Would you like to enter the initial configuration dialog"
                    if ordinal == 1
                    else "Press RETURN to get started"
                )
                return json.dumps(
                    dict(found=True, terminal=True, prompt="", output=output)
                )
            return super().__call__(js, timeout)

    ends_ms = [2095, 4708, 7204, 9802, 12289, 14900, 17511, 20017, 22649, 25191, 27707]
    delays = {}
    for index, end in enumerate(ends_ms):
        previous = ends_ms[index - 1] if index else 0
        # Each later cycle has one second of sleep, and the first has one
        # second of synthetic dialog calls. Keep each measured total intact.
        cycle = (end - previous - 1000) / 1000
        prompt = 0.71 if index else 0.25
        first = 5 + 4 * index
        delays[first] = prompt
        for ordinal in range(first + 1, first + 4):
            delays[ordinal] = (cycle - prompt) / 3
    delays.update({49: 0.807, 50: 0.203, 51: 0.302})
    terminal = FileTerminal(forwards_at=31.0, cost=0.2, delays=delays)
    result = terminal.observe(remaining_seconds=120.0, extension_seconds=89.0)

    window = [row for row in result.sample_history if row.phase == "window"]
    assert [row.channel_calls for row in window] == [8] + [4] * 10
    assert [row.elapsed_ms for row in window] == pytest.approx(ends_ms, abs=1)
    assert [row.rows[0].state for row in window] == ["LIS"] * 6 + ["LRN"] * 5
    assert [row.matches for row in window[-1].rows] == [1] * 4
    assert terminal.clocks[0] == 49
    assert terminal.requests[48][0] == pytest.approx(30.0)
    assert result.extension.target_ms == 20_000
    assert result.extension.converged
    assert result.channel_calls == len(terminal.requests) == 54
    assert access_forwarding_admission(result).admitted


@pytest.mark.parametrize(
    "tail,opened", [(1.499999, False), (1.5, True), (1.500001, True)]
)
@pytest.mark.parametrize("extension", [False, True])
def test_the_last_measured_cycle_bounds_window_and_extension(tail, opened, extension):
    """Use exact binary durations for the last ordinary cycle and clock reads."""
    terminal = _Terminal(forwards_at=1.5, delays=dict.fromkeys(range(1, 5), 0.375))
    limits = (
        dict(max_samples=1, extension_seconds=tail)
        if extension
        else dict(deadline_seconds=2.5 + tail)
    )
    result = terminal.observe(**limits)
    assert terminal.dispatches == 1 + int(opened)
    assert result.samples == 1 + int(opened)
    assert access_forwarding_admission(result).admitted is opened
    if extension and not opened:
        assert result.extension.outcome == "observer_incomplete"
        assert result.extension.stop_reason == "insufficient_dispatch_time"


@pytest.mark.parametrize("extension", [False, True])
def test_a_slow_prompt_does_not_launch_a_show_without_room_to_finish(extension):
    """The previous command through attribution cost 1.125 s. Only 1 s remains."""
    terminal = _Terminal(
        forwards_at=1.5,
        delays={**dict.fromkeys(range(1, 5), 0.375), 8 if extension else 5: 0.625},
    )
    limits = (
        dict(max_samples=1, extension_seconds=1.625)
        if extension
        else dict(deadline_seconds=4.125)
    )
    result = terminal.observe(**limits)
    assert terminal.dispatches == 1
    assert result.sample_history[-1].channel_calls == 1
    assert not result.sample_history[-1].rows
    assert "insufficient_dispatch_time" in result.episode_end_reason
    assert not access_forwarding_admission(result).admitted


@pytest.mark.parametrize(
    "times,end",
    [
        ([0.0, 0.25, 0.5], 2.0),
        ([0.0, 0.5, 0.25, 1.0], 3.0),
        ([0.0, float("nan"), 0.5, 1.0], 3.0),
        ([0.0, 0.25, 0.5, 1.0], float("inf")),
        ([3.0] * 4, 3.0),
    ],
)
def test_unmeasured_or_invalid_time_does_not_replace_a_valid_reservation(times, end):
    """A stalled clock and a missing dispatch cannot shorten the last measurement."""
    from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
        _AccessSampleTiming,
    )

    timing = _AccessSampleTiming(seconds=1.5, after_prompt=0.8, starts=times)
    timing.completed(end)
    assert (timing.seconds, timing.after_prompt) == (1.5, 0.8)


def test_fast_second_cycle_does_not_discard_a_measured_file_peak() -> None:
    """A 1.530 s tail fits the latest 1.516 s but not another 1.632 s."""
    terminal = _Terminal(
        forwards_at=6.6,
        cost=0.2,
        delays={
            1: 0.710,
            2: 0.307,
            3: 0.307,
            4: 0.308,
            5: 0.710,
            6: 0.269,
            7: 0.269,
            8: 0.268,
            9: 0.710,
            10: 0.307,
            11: 0.307,
            12: 0.308,
        },
    )
    end = 1.632 + 1.516 + 2 + 1.53
    result = terminal.observe(
        deadline_seconds=end, remaining_seconds=100, extension_seconds=89
    )
    assert [s.channel_calls for s in result.sample_history if s.phase == "window"] == [
        4,
        4,
    ]
    assert terminal.clocks[0] == 9 and terminal.requests[8][0] == pytest.approx(end)
    assert result.extension.converged and access_forwarding_admission(result).admitted


@pytest.mark.parametrize("recover", [True, False])
def test_early_wakeup_at_short_tail_may_finish_only_the_original_window(recover):
    """One bounded wait can reach the deadline. No progress cannot qualify."""
    terminal = _Terminal(forwards_at=3, cost=0.375)
    runtime = _runtime(terminal, terminal.clock)
    advance = terminal.clock.advance
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            advance(seconds - 0.001)
        elif recover or len(waits) == 1:
            advance(seconds)

    runtime._sleeper = sleep
    result = _observe(
        runtime,
        deadline_seconds=3.5,
        remaining_seconds=100,
        extension_seconds=89,
        episode_calls=READINESS_EPISODE_CALLS,
    )
    assert waits[:3] == pytest.approx([1, 1, 0.001])
    assert access_forwarding_admission(result).admitted is recover
    if recover:
        assert terminal.requests[4][0] == pytest.approx(3.5)
    else:
        assert len(waits) == 3 and len(terminal.requests) == 4
        assert result.episode_end_reason == "insufficient_dispatch_time"


def test_ordinary_reservation_excludes_dialog_cost_and_keeps_command_cost():
    """A long opening applies once, a shorter prompt cannot erase a slow show."""
    from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
        _AccessSampleTiming,
    )

    timing = _AccessSampleTiming(starts=[0, 1, 2, 3, 4, 5])
    timing.completed(6)
    assert timing.seconds == 6
    timing.starts = [7, 7.25, 7.75, 8]
    timing.completed(8.5)
    timing.starts = [10, 10.5, 10.75, 11]
    timing.completed(11.25)
    assert (timing.seconds, timing.after_prompt) == (1.5, 1.25)
    assert _AccessSampleTiming().seconds == 1.0
