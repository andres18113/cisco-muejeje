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


def test_a_short_parent_window_does_not_borrow_from_the_offered_extension() -> None:
    """The smaller invocation allowance controls admission of the first query."""
    terminal = _Terminal()
    observation = terminal.observe(remaining_seconds=0.999, extension_seconds=89.0)

    assert terminal.requests == []
    assert observation.deadline_scope == "invocation_remaining"
    assert not observation.extension.candidate
    assert not access_forwarding_admission(observation).admitted
