"""Synthetic IOS timing at each readiness observer's dispatch boundary."""

from __future__ import annotations

import json

import pytest

from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from tests.test_sp1_routed_observer_runtime import _BRIEF, _ROUTES
from tests.test_trunk_continuity_window import _Network


class _Terminal(_Network):
    """One scripted terminal. Each channel call consumes its own wall time."""

    def __init__(self, costs=(), *, fault=None, raises=False):
        super().__init__({"D1": {"Fa0/1": True}}, seconds_per_call=0)
        self.costs = iter(costs)
        self.fault = fault
        self.raises = raises
        self.grants: list[float] = []
        self.runtime = PacketTracerEnterpriseConfigurationRuntime(
            query_inventory=lambda: [],
            send=lambda _: pytest.fail("unexpected write"),
            send_and_wait=self.answer,
            clock=self.clock,
            sleeper=self.clock.sleep,
        )

    def answer(self, js, timeout):
        self.grants.append(timeout)
        self.clock.now += next(self.costs, 0.0)
        if len(self.grants) == self.fault:
            if self.raises:
                raise TimeoutError
            return None
        for command, output in (
            ("show ip interface brief", _BRIEF),
            ("show ip route", _ROUTES),
        ):
            if f'enterCommand("{command}")' in js:
                before = self.output["D1"]
                self.printed["D1"] = f"{command}\r\n{output}\r\nSwitch>"
                return json.dumps(
                    {"ok": True, "before": before, "expected_prompt": "Switch>"}
                )
        return super().answer(js, timeout)

    def observe(
        self, kind, *, window=30.0, remaining=60.0, rounds=2, calls=None, interval=1.0
    ):
        limits = dict(
            remaining_seconds=remaining,
            max_rounds=rounds,
            deadline_seconds=window,
            interval_seconds=interval,
            sample_calls=16,
            episode_calls=calls,
            settled=lambda item: (
                item.index == rounds - 1 and item.readings[0].authoritative
            ),
        )
        if kind == "trunk":
            return self.runtime.observe_trunk_continuity(
                [("D1", ["Fa0/1"])], 10, **limits
            )
        return self.runtime.observe_routed_forwarding(["D1"], **limits)


@pytest.mark.parametrize(("kind", "calls"), [("trunk", 4), ("routed", 8)])
@pytest.mark.parametrize("tail", [0.125, 0.999, 1.375, 1.5])
def test_another_read_requires_a_complete_cycle(kind, calls, tail):
    """A new round needs the measured duration, with equality allowed."""
    terminal = _Terminal([0.375] * 4)
    result = terminal.observe(kind, window=1.5 + 1.0 + tail)
    assert result.rounds[0].readings[0].authoritative
    expected = calls * (2 if tail >= 1.5 else 1)
    assert result.channel_calls == len(terminal.grants) == expected
    if tail >= 1.5:
        assert result.episode_end_reason.startswith("required_")
    else:
        assert result.deadline_reached
        assert result.episode_end_reason == "deadline"
    assert terminal.clock.now <= result.deadline_seconds


@pytest.mark.parametrize("kind,offset", [("trunk", 0), ("routed", 0), ("routed", 4)])
@pytest.mark.parametrize("after", [1, 2, 3])
@pytest.mark.parametrize("tail", [0.001, 0.249, 0.25])
def test_each_nested_grant_has_a_floor(kind, offset, after, tail):
    """A slow prompt, command or output can close the rest of this read."""
    ordinal = offset + after
    terminal = _Terminal([0.0] * (ordinal - 1) + [2.0 - tail])
    result = terminal.observe(kind, window=2.0, rounds=1)
    expected = ordinal if tail < 0.25 else offset + 4
    assert result.channel_calls == len(terminal.grants) == expected
    assert all(grant >= 0.25 for grant in terminal.grants)
    reading = result.rounds[0].readings[0]
    assert reading.channel_calls == expected
    if tail < 0.25 or (kind == "routed" and not offset):
        assert not reading.authoritative
        assert not reading.call_budget_exhausted
        assert not result.episode_end_reason.startswith("required_")
    else:
        assert reading.authoritative


@pytest.mark.parametrize("kind,count", [("trunk", 4), ("routed", 8)])
@pytest.mark.parametrize("raises", [False, True])
def test_unknown_outcome_stops_the_channel_before_any_later_query(kind, count, raises):
    """An ambiguous exchange ends the episode and latches across invocations."""
    for fault in range(1, count + 1):
        terminal = _Terminal(fault=fault, raises=raises)
        first = terminal.observe(kind)
        second = terminal.observe(kind)
        assert first.channel_calls == len(terminal.grants) == fault
        assert second.channel_calls == 0
        assert not first.rounds[0].readings[0].authoritative
        assert (
            first.episode_end_reason
            == second.episode_end_reason
            == (
                "channel_refused:TimeoutError"
                if raises
                else "channel_refused:no_response"
            )
        )


@pytest.mark.parametrize("kind,count", [("trunk", 4), ("routed", 8)])
def test_short_explicit_parent_preserves_the_first_round_only(kind, count):
    """A caller can still request a short round on a fast channel."""
    terminal = _Terminal()
    result = terminal.observe(kind, remaining=0.125, rounds=1)
    assert result.episode_end_reason.startswith("required_")
    assert terminal.grants == [0.125] * count
    assert result.deadline_seconds == 0.125


@pytest.mark.parametrize("kind,count", [("trunk", 4), ("routed", 8)])
def test_a_slow_prompt_reserves_the_measured_show_cost(kind, count):
    """The previous command through attribution must still fit after the prompt."""
    terminal = _Terminal([0.375] * 4 + [0.0] * (count - 4) + [0.625])
    result = terminal.observe(kind, window=4.0)
    assert result.channel_calls == len(terminal.grants) == count + 1
    assert result.rounds[0].readings[0].authoritative
    assert not result.rounds[1].readings[0].authoritative


@pytest.mark.parametrize("tail", [1.375, 1.5])
def test_route_table_uses_its_own_measured_cost_after_the_brief(tail):
    """A slow route table cannot raise the brief's floor or borrow its budget."""
    terminal = _Terminal([0.0] * 4 + [0.375] * 4)
    result = terminal.observe("routed", window=1.5 + 1.0 + tail)
    last = result.rounds[-1].readings[0]
    assert result.channel_calls == len(terminal.grants) == (16 if tail == 1.5 else 12)
    assert last.interfaces
    assert last.authoritative == (tail == 1.5)
    if tail < 1.5:
        assert not result.rounds[-1].complete
        assert last.route_table is None
        assert last.failure_reason == "insufficient_dispatch_time"


@pytest.mark.parametrize("kind,count", [("trunk", 4), ("routed", 8)])
def test_local_refusal_and_call_exhaustion_do_not_poison_a_new_episode(kind, count):
    """A local budget stop charges only what actually went to the terminal."""
    terminal = _Terminal()
    refused = terminal.observe(kind, window=0.999, rounds=1)
    assert refused.channel_calls == 0
    assert refused.episode_end_reason == "insufficient_dispatch_time"
    assert not refused.deadline_reached
    limited = terminal.observe(kind, calls=3)
    assert limited.channel_calls == 3
    assert limited.episode_end_reason == "episode_call_budget_exhausted"
    valid = terminal.observe(kind, rounds=1)
    assert valid.channel_calls == count
    assert valid.episode_end_reason.startswith("required_")


@pytest.mark.parametrize("kind,count", [("trunk", 4), ("routed", 8)])
def test_an_unattributed_cycle_cannot_change_the_next_admission(kind, count):
    """An unknown owner of a slow answer cannot consume a later usable tail."""

    class _WrongOwner(_Terminal):
        def answer(self, js, timeout):
            raw = super().answer(js, timeout)
            if len(self.grants) == 4:
                row = json.loads(raw)
                row.update(owner_name="OTHER", owner_candidate_names=["OTHER"])
                return json.dumps(row)
            return raw

    terminal = _WrongOwner([0.375] * 4)
    result = terminal.observe(kind, window=3.875)
    assert not result.rounds[0].readings[0].authoritative
    assert result.channel_calls == len(terminal.grants) == count * 2
    assert result.rounds[1].readings[0].authoritative
    assert result.episode_end_reason.startswith("required_")


@pytest.mark.parametrize("kind,count", [("trunk", 4), ("routed", 8)])
def test_a_consumer_cap_does_not_authorize_a_second_short_round(kind, count):
    """The explicit exception expires after a complete round, even on a fast link."""
    terminal = _Terminal()
    result = terminal.observe(kind, remaining=0.125, rounds=2, interval=0)
    assert result.channel_calls == len(terminal.grants) == count
    assert len(result.rounds) == 1
    assert result.deadline_reached


@pytest.mark.parametrize("kind,count", [("trunk", 4), ("routed", 8)])
def test_an_early_wake_preserves_the_last_complete_round_without_claiming_expiry(
    kind, count
):
    """No fresh read or deadline is invented when the clock still has a short tail."""
    terminal = _Terminal([0.375] * 4)
    terminal.runtime._sleeper = lambda _: None
    result = terminal.observe(kind, window=2.875, interval=0)
    assert result.channel_calls == len(terminal.grants) == count
    assert result.episode_end_reason == "insufficient_dispatch_time"
    assert not result.deadline_reached
    assert len(result.rounds) == 1
    assert result.rounds[0].readings[0].authoritative
    next_episode = terminal.observe(kind, window=1.0, rounds=1)
    assert next_episode.channel_calls == count
    assert next_episode.episode_end_reason.startswith("required_")
