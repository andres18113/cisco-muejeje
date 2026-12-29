"""Check the forwarding observers' decisions without a runtime or terminal."""

from __future__ import annotations

from dataclasses import replace

import pytest

from packet_tracer_mcp.domain.enterprise.models.forwarding import AccessForwardingRow
from packet_tracer_mcp.infrastructure.execution.access_forwarding_observer import (
    AccessForwardingBounds,
    ExtensionEvidence,
    requested_interfaces,
)
from packet_tracer_mcp.infrastructure.execution.bounded_terminal_channel import (
    AccessSampleTiming,
    BoundedTerminalChannel,
)
from packet_tracer_mcp.infrastructure.execution.forwarding_evidence import (
    AccessForwardingSample,
    read_access_forwarding_sample,
    trunk_port_reading,
)
from packet_tracer_mcp.infrastructure.execution.forwarding_rounds import (
    BoundedForwardingReader,
    RoundBounds,
    observe_routed_rounds,
    observe_trunk_rounds,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    IosCommandResult,
    OperationalQueryId,
    TrunkStatusRow,
)

PORT = "FastEthernet0/1"
STP = """SW#show spanning-tree
VLAN0010
  Spanning tree enabled protocol ieee
  Root ID    Priority    32769
             Address     0001.4392.0108
             Hello Time  2 sec  Max Age 20 sec  Forward Delay 15 sec

  Bridge ID  Priority    32769
             Address     0030.A3A1.89E8
             Hello Time  2 sec  Max Age 20 sec  Forward Delay 15 sec

Interface        Role Sts Cost      Prio.Nbr Type
---------------- ---- --- --------- -------- ----------------------
Fa0/1            Desg LRN 19        128.1    P2p
SW#"""


def _show(**overrides) -> IosCommandResult:
    values = {
        "device_name": "SW",
        "query_id": OperationalQueryId.SHOW_SPANNING_TREE,
        "executed": True,
        "output": STP,
        "fresh_output_observed": True,
        "output_complete": True,
        "observed_device_name": "SW",
        "device_identity_provenance": "confirmed_unique",
    }
    return IosCommandResult(**{**values, **overrides})


def _sample(*states: str, authoritative: bool = True) -> AccessForwardingSample:
    return AccessForwardingSample(
        authoritative=authoritative,
        vlan_present=authoritative,
        rows=tuple(
            AccessForwardingRow(interface=f"Fa0/{index}", matches=1, state=state)
            for index, state in enumerate(states)
        ),
        forward_delay_seconds=15,
    )


def _access_bounds(**overrides) -> AccessForwardingBounds:
    values = {
        "max_samples": 3,
        "deadline_seconds": 30.0,
        "interval_seconds": 1.0,
        "sample_calls": 6,
        "remaining_seconds": None,
        "episode_calls": None,
        "extension_seconds": 0.0,
    }
    return AccessForwardingBounds.resolve(**{**values, **overrides})


@pytest.mark.parametrize(
    "remaining,window,scope",
    [
        (None, 30.0, "group"),
        (40.0, 30.0, "group"),
        (30.0, 30.0, "group_equals_remaining"),
        (12.0, 12.0, "invocation_remaining"),
    ],
)
def test_the_shorter_window_applies_and_names_its_owner(remaining, window, scope):
    """Attribute the applied window to the group or to the caller."""
    bounds = _access_bounds(remaining_seconds=remaining)

    assert (bounds.window_seconds, bounds.window_scope) == (window, scope)


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_samples": True},
        {"max_samples": -1},
        {"deadline_seconds": float("inf")},
        {"interval_seconds": -0.1},
        {"extension_seconds": True},
        {"remaining_seconds": float("nan")},
        {"sample_calls": 0},
        {"sample_calls": 2.0},
        {"episode_calls": 0},
        {"episode_calls": True},
    ],
)
def test_malformed_access_bounds_are_refused(overrides):
    """Refuse a limit that does not bound anything."""
    with pytest.raises(ValueError, match="access forwarding"):
        _access_bounds(**overrides)


def test_only_an_explicitly_short_invocation_waives_the_call_floor():
    """Keep the floor for ordinary windows and for any extension offer."""
    assert _access_bounds(remaining_seconds=0.5).call_minimum == 0.0
    assert _access_bounds(remaining_seconds=5.0).call_minimum == 0.25
    assert (
        _access_bounds(remaining_seconds=0.5, extension_seconds=1.0).call_minimum
        == 0.25
    )


def test_a_sample_never_draws_more_than_the_episode_has_left():
    """Clip the per-sample grant to the shared allowance, down to nothing."""
    bounds = _access_bounds(episode_calls=10)

    assert [bounds.sample_grant(spent) for spent in (0, 7, 10, 12)] == [6, 3, 0, 0]
    assert [bounds.episode_calls_spent(spent) for spent in (9, 10)] == [False, True]
    assert _access_bounds().sample_grant(10_000) == 6


def test_an_overrun_window_shortens_the_extension():
    """Anchor the offer to the episode's start and the caller's allowance."""
    bounds = _access_bounds(remaining_seconds=60.0, extension_seconds=20.0)

    assert bounds.extension_cap(45.0, started=100.0, now=130.0) == 20.0
    assert bounds.extension_cap(45.0, started=100.0, now=135.0) == 15.0
    assert bounds.extension_cap(5.0, started=100.0, now=130.0) == 5.0
    assert bounds.extension_cap(45.0, started=100.0, now=161.0) < 0


def test_extension_evidence_needs_a_timely_transitional_seed():
    """Give nothing to an empty window, a late read or a settled state."""
    late_only = ExtensionEvidence()
    late_only.record(_sample("LRN"), late=True, complete=True)
    blocked = ExtensionEvidence()
    blocked.record(_sample("BLK"), late=False, complete=True)

    assert ExtensionEvidence().budget() is None
    assert late_only.budget() is None
    assert blocked.budget() is None


@pytest.mark.parametrize(
    "sample,late,complete,denied",
    [
        (AccessForwardingSample(), True, False, False),
        (AccessForwardingSample(), True, True, True),
        (AccessForwardingSample(), False, False, True),
        (_sample("LRN"), True, True, False),
        (_sample("BLK"), True, True, True),
    ],
)
def test_only_a_deadline_cut_read_leaves_the_seed_standing(
    sample, late, complete, denied
):
    """Deny the extension after any other failed or contradicting read."""
    evidence = ExtensionEvidence()
    evidence.record(_sample("LRN"), late=False, complete=True)
    evidence.record(sample, late=late, complete=complete)

    assert (evidence.budget() is None) is denied


def test_a_new_timely_sample_replaces_an_earlier_contradiction():
    """Decide from the most recent timely sample."""
    evidence = ExtensionEvidence()
    evidence.record(AccessForwardingSample(), late=False, complete=False)
    evidence.record(_sample("LRN", "FWD"), late=False, complete=True)

    assert evidence.budget() == (20000.0, 45.0)


@pytest.mark.parametrize(
    "overrides",
    [
        {"executed": False},
        {"fresh_output_observed": False},
        {"output_complete": False},
        {"observed_device_name": "OTHER"},
        {"device_identity_provenance": "not_observed"},
    ],
)
def test_an_answer_without_authority_exposes_no_row(overrides):
    """Withhold rows, VLAN and delay when any provenance dimension fails."""
    readable = read_access_forwarding_sample(_show(), "SW", 10, [PORT])
    withheld = read_access_forwarding_sample(_show(**overrides), "SW", 10, [PORT])

    assert readable.every_row_resolved and not readable.every_row_forwarding
    assert readable.extension_budget is not None
    assert withheld == AccessForwardingSample()


def test_missing_and_ambiguous_rows_are_never_forwarding():
    """Require exactly one forwarding row for every requested interface."""
    forwarding = _sample("FWD", "FWD")
    first, second = forwarding.rows

    assert forwarding.every_row_forwarding
    assert not AccessForwardingSample(authoritative=True).every_row_forwarding
    for matches in (0, 2):
        rows = (first, replace(second, matches=matches))
        assert not replace(forwarding, rows=rows).every_row_forwarding


def test_requested_interfaces_keep_order_without_repeats():
    """Drop blanks and repeats without reordering the request."""
    assert requested_interfaces(["b", "a", "", "b"]) == ("b", "a")


def test_two_matching_trunk_rows_are_an_ambiguity():
    """Keep the count and no state when a port appears twice."""
    row = TrunkStatusRow(
        interface="Gig0/1",
        mode="on",
        encapsulation="802.1q",
        status="trunking",
        native_vlan=1,
        allowed_vlans=(10,),
        active_vlans=(10,),
        forwarding_vlans=(10,),
    )

    assert trunk_port_reading([row], "GigabitEthernet0/1").carries(10)
    ambiguous = trunk_port_reading([row, row], "GigabitEthernet0/1")
    assert (ambiguous.matches, ambiguous.status) == (2, "")
    assert not ambiguous.carries(10)


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _Ios:
    """Spend a fixed number of channel calls and answer with one table."""

    def __init__(self, channel: BoundedTerminalChannel, calls: int) -> None:
        self.channel, self.calls = channel, calls
        self.queries: list[tuple[str, OperationalQueryId]] = []

    def execute(self, device_name, query_id):
        self.queries.append((device_name, query_id))
        for _ in range(self.calls):
            if self.channel("read", 1.0) is None:
                return IosCommandResult(device_name, query_id, executed=False)
        return _show(
            device_name=device_name,
            query_id=query_id,
            observed_device_name=device_name,
            output="",
        )


def _reader(calls: int = 4, answer: str | None = "{}"):
    clock = _Clock()

    def send(_script: str, _timeout: float) -> str | None:
        clock.now += 0.1
        return answer

    channel = BoundedTerminalChannel(send, clock, clock.sleep)
    ios = _Ios(channel, calls)
    return (
        BoundedForwardingReader(channel, ios, clock=clock, sleeper=clock.sleep),
        ios,
        clock,
    )


def _round_bounds(**overrides) -> RoundBounds:
    values = {
        "max_rounds": 3,
        "deadline_seconds": 30.0,
        "remaining_seconds": 30.0,
        "interval_seconds": 1.0,
        "sample_calls": 6,
        "episode_calls": None,
    }
    return RoundBounds.resolve("probe", **{**values, **overrides})


@pytest.mark.parametrize(
    "overrides",
    [{"max_rounds": True}, {"sample_calls": 0}, {"episode_calls": 0}],
)
def test_malformed_round_bounds_name_their_observer(overrides):
    """Refuse a malformed limit under the calling observer's name."""
    with pytest.raises(ValueError, match=r"^probe "):
        _round_bounds(**overrides)


def test_rounds_ask_the_caller_only_about_complete_rounds():
    """End on the first complete round the caller accepts."""
    reader, ios, _ = _reader()
    asked: list[int] = []

    observed = observe_trunk_rounds(
        reader,
        (("A", ("Gig0/1",)), ("B", ("Gig0/1",))),
        10,
        _round_bounds(),
        lambda round_: asked.append(round_.index) or round_.index == 1,
    )

    assert observed.episode_end_reason == "required_pairs_joined"
    assert asked == [0, 1]
    assert [name for name, _ in ios.queries] == ["A", "B", "A", "B"]
    assert observed.channel_calls == 16


def test_a_spent_allowance_leaves_an_incomplete_round_unasked():
    """Record the devices read, and never offer the partial round as settled."""
    reader, _, _ = _reader()
    asked: list[int] = []

    observed = observe_trunk_rounds(
        reader,
        (("A", ()), ("B", ())),
        10,
        _round_bounds(episode_calls=4),
        lambda round_: bool(asked.append(round_.index)),
    )

    assert observed.episode_end_reason == "episode_call_budget_exhausted"
    assert [len(item.readings) for item in observed.rounds] == [1]
    assert observed.rounds[0].complete is False
    assert asked == []


def test_a_refused_channel_ends_the_episode_without_another_query():
    """Keep the refusal and never ask the stopped channel again."""
    reader, ios, _ = _reader(answer=None)

    observed = observe_routed_rounds(
        reader, ("R1", "R2"), _round_bounds(), lambda _round: True
    )

    assert observed.episode_end_reason == "channel_refused:no_response"
    assert len(ios.queries) == 1
    assert [item.complete for item in observed.rounds] == [False]
    (reading,) = observed.rounds[0].readings
    assert reading.executed is False
    assert reading.route_table is None


def test_a_routed_device_with_one_of_two_reads_is_not_recorded():
    """Drop a half-read router when the shared allowance ends between reads."""
    reader, ios, _ = _reader()

    observed = observe_routed_rounds(
        reader, ("R1",), _round_bounds(episode_calls=4), lambda _round: True
    )

    assert len(ios.queries) == 1
    assert [item.readings for item in observed.rounds] == [()]
    assert observed.episode_end_reason == "episode_call_budget_exhausted"


def test_a_window_tail_too_short_for_a_read_runs_out_without_dispatch():
    """Wait out the last fraction instead of opening a session in it."""
    reader, ios, clock = _reader()

    denied, spent, reason = reader.read(
        "A",
        OperationalQueryId.SHOW_IP_ROUTE,
        calls=6,
        deadline=0.5,
        timing=AccessSampleTiming(),
        in_progress=True,
    )

    assert (denied.executed, spent, reason) == (False, 0, "deadline")
    assert clock.now == 0.5
    assert ios.queries == []
