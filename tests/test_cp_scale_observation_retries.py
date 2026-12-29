"""Keep CP-SCALE retries bounded, attributed and specific to each observation."""

from dataclasses import fields, replace
from itertools import product
from unittest.mock import Mock, call

import pytest

from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    CPScaleSiteForwardingCheck,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus as Status,
)
from packet_tracer_mcp.domain.models.typed_ping import TypedPingResult
from packet_tracer_mcp.infrastructure.execution.forwarding_probe import (
    ForwardingProbeResult,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    IosCommandResult,
    OperationalQueryId,
)
from packet_tracer_mcp.infrastructure.observation import cp_scale_live as live
from tests.test_cp_scale_stp_retry_boundary import _PAGER, _TARGET
from tests.test_cp_scale_user_forwarding import _manifest
from tests.test_cp_scale_user_forwarding import projection as projection

_NEGATIVE = TypedPingResult(False, True)
_STALE = TypedPingResult(True, False, failure_reason="no window")
_MISS = ForwardingProbeResult(
    status=Status.FAILED,
    ping=_NEGATIVE,
    communication_observed=True,
    message="negative",
)
_SUCCESS = ForwardingProbeResult(
    status=Status.VERIFIED,
    message="positive reply",
    ping=TypedPingResult(True, True),
    communication_observed=True,
)
_UNCERTAIN = ForwardingProbeResult(
    status=Status.UNOBSERVABLE, ping=_STALE, message="identity unknown"
)
_NO_BINDING = ForwardingProbeResult(status=Status.FAILED, message="missing binding")


@pytest.fixture
def pauses(monkeypatch):
    """Observe only the adapter's pauses and never wait on a real clock."""
    clock = Mock(spec_set=["sleep"])
    monkeypatch.setattr(live, "time", clock)
    return clock.sleep


def _fixed_targets(projection):
    for index, selected in enumerate(projection.branch_forwarding_checks, 1):
        values = {
            f.name: getattr(selected, f.name)
            for f in fields(CPScaleSiteForwardingCheck)
        }
        values["destination_ipv4"] = f"192.0.2.{index}"
        yield CPScaleSiteForwardingCheck(**values)


@pytest.mark.parametrize("fault", ["destination", "source", "provenance", "none"])
def test_fixed_ping_window_and_site_verdict_remain_distinct(projection, pauses, fault):
    """A fresh positive stops retries even if the site must reject its identity."""
    checks = tuple(_fixed_targets(projection))
    assert len(checks) == 2
    for prefix in ((), (_STALE,), (_NEGATIVE, _STALE, _NEGATIVE)):
        ping = Mock(spec_set=["ping"])
        expected = []
        for check in checks:
            result = TypedPingResult(
                True,
                True,
                dispatched_destination=check.destination_ipv4
                if fault != "destination"
                else "192.0.2.99",
                observed_device_name=check.source_device_name
                if fault != "source"
                else "other",
                device_identity_provenance="confirmed_unique"
                if fault != "provenance"
                else "unknown",
            )
            expected.append((*prefix, result))
        stream = [item for history in expected for item in history]
        ping.ping.side_effect = stream
        core = live._observe_core_forwarding(
            ping, {c.source_device_name: c.destination_ipv4 for c in checks}
        )
        ping.ping.side_effect = stream
        sites = live._observe_site_forwarding(ping, checks)
        assert (
            [item.attempts for item in core]
            == [item.attempts for item in sites]
            == expected
        )
        assert all(item.verified for item in core)
        assert all(item.verified is (fault == "none") for item in sites)
        assert [item.check for item in sites] == list(checks)
        assert (
            ping.ping.call_args_list
            == [
                call(c.source_device_name, c.destination_ipv4)
                for c in checks
                for _ in range(len(prefix) + 1)
            ]
            * 2
        )
        assert pauses.call_args_list == [call(5.0)] * (4 * len(prefix))
        pauses.reset_mock()


@pytest.mark.parametrize("attempts,reads", [(0, 1), (1, 1), (2, 2), (4, 4)])
def test_fixed_ping_has_one_initial_read_and_a_finite_history(pauses, attempts, reads):
    """All combinations of stale and negative evidence exhaust the same budget."""
    for history in product((_NEGATIVE, _STALE), repeat=reads):
        ping = Mock(spec_set=["ping"])
        ping.ping.side_effect = history
        (result,) = live._observe_core_forwarding(
            ping, {"Router4": "192.0.2.1"}, attempts=attempts, interval_seconds=0.2
        )
        assert not result.verified and result.attempts == history
        assert pauses.call_args_list == [call(0.2)] * (reads - 1)
        pauses.reset_mock()


@pytest.mark.parametrize("users", [True, False])
@pytest.mark.parametrize("terminal", [_SUCCESS, _UNCERTAIN, _NO_BINDING, _MISS])
def test_selected_probes_preserve_each_direction_and_stop_on_uncertainty(
    projection, pauses, users, terminal
):
    """Only an observed mismatch can precede another selected probe."""
    manifest = _manifest(projection)
    checks = (
        projection.branch_user_forwarding_checks
        if users
        else projection.branch_forwarding_checks
    )
    assert len(checks) == 2
    for misses in (3,) if terminal is _MISS else (0, 1, 3):
        probe = Mock(spec_set=["probe_once"])
        history = (*(_MISS,) * misses, terminal)
        probe.probe_once.side_effect = history * 2
        if users:
            results = live._observe_user_forwarding(probe, checks, manifest)
        else:
            results = live._observe_site_forwarding(
                None, checks, forwarding_probe=probe, manifest=manifest
            )
        assert tuple(item.check for item in results) == checks
        for item in results:
            assert item.status is terminal.status and item.verified is terminal.verified
            assert item.error == ("" if terminal is _SUCCESS else terminal.message)
            assert item.probes == history
            assert item.probes[-1] is terminal
            if terminal.ping is not None:
                assert item.attempts[-1] is terminal.ping
            assert item.attempts == tuple(x.ping for x in history if x.ping is not None)
        calls = probe.probe_once.call_args_list
        assert [c.kwargs["source_device_name"] for c in calls] == [
            (c.source_endpoint.endpoint_device_name if users else c.source_device_name)
            for c in checks
            for _ in history
        ]
        assert [c.kwargs["destination_endpoint"].selection for c in calls] == [
            (c.destination_endpoint if users else c.destination_selection)
            for c in checks
            for _ in history
        ]
        assert all(("source_endpoint" in c.kwargs) is users for c in calls)
        assert pauses.call_args_list == [call(5.0)] * (2 * misses)
        pauses.reset_mock()


def test_unresolved_targets_never_dispatch(projection, pauses):
    """No manifest is unobservable, a conflicting identity is a failure."""
    probe = Mock(spec_set=["probe_once"])
    checks = projection.branch_forwarding_checks
    missing = live._observe_site_forwarding(None, checks, forwarding_probe=probe)
    assert all(
        item.status is Status.UNOBSERVABLE and not item.probes for item in missing
    )
    unrelated = _manifest(projection).model_copy(
        update={"physical_topology_hash": "foreign"}
    )
    sites = live._observe_site_forwarding(
        None, checks, forwarding_probe=probe, manifest=unrelated
    )
    users = live._observe_user_forwarding(
        probe, projection.branch_user_forwarding_checks, unrelated
    )
    assert len(missing) == len(sites) == len(users) == 2
    for item in (*sites, *users):
        assert item.status is Status.FAILED and "topology hash" in item.error
        assert not item.verified and not item.attempts and not item.probes
    probe.probe_once.assert_not_called()
    pauses.assert_not_called()


def test_uncertain_read_exception_is_never_replayed(projection, pauses):
    """A failed call is distinct from an observed negative reply."""
    probe = Mock(spec_set=["probe_once"])
    probe.probe_once.side_effect = [_MISS, TimeoutError("lost reply")]
    with pytest.raises(TimeoutError, match="lost reply"):
        live._observe_user_forwarding(
            probe, projection.branch_user_forwarding_checks, _manifest(projection)
        )
    assert probe.probe_once.call_count == 2
    pauses.assert_called_once_with(5.0)


_SERIAL = OperationalQueryId.SHOW_IP_INTERFACE_BRIEF
_UP = IosCommandResult(
    "A",
    _SERIAL,
    True,
    "Serial0/0 192.0.2.1 YES manual up up",
    fresh_output_observed=True,
)


@pytest.mark.parametrize(
    "fault",
    [
        replace(_UP, output=""),
        replace(_UP, output=_UP.output.replace(".1 ", ".2 ")),
        replace(_UP, output=_UP.output.replace("up up", "down up")),
        replace(_UP, output=_UP.output.replace("up up", "up down")),
        replace(_UP, fresh_output_observed=False),
    ],
)
def test_serial_rechecks_full_snapshots_in_order_and_keeps_only_the_last(pauses, fault):
    """A matching row without fresh evidence cannot satisfy this round."""
    addresses = {"B": {"Serial0/0": "192.0.2.1"}, "A": {"serial0/0": "192.0.2.1"}}
    ios = Mock(spec_set=["execute"])
    other = replace(_UP, device_name="B")
    ios.execute.side_effect = [fault, other, _UP, other]
    ready, evidence = live._wait_for_serial_interfaces(ios, addresses)
    assert (
        ready
        and ios.execute.call_args_list == [call("A", _SERIAL), call("B", _SERIAL)] * 2
    )
    assert [row["device_name"] for row in evidence] == ["A", "B"]
    assert all(
        row["output"] == _UP.output and row["fresh_output_observed"] for row in evidence
    )
    assert all(
        row["expected_serial_up_up"] and not row["output_complete"] for row in evidence
    )
    pauses.assert_called_once_with(2.0)


@pytest.mark.parametrize(
    "options,count", [({}, 10), ({"attempts": 1}, 1), ({"attempts": 0}, 0)]
)
def test_serial_exhaustion_never_adds_a_last_pause(pauses, options, count):
    """A zero serial budget means no initial read, unlike fixed forwarding."""
    ios = Mock(spec_set=["execute"])
    ios.execute.return_value = replace(
        _UP, fresh_output_observed=False, failure_reason="stale"
    )
    ready, evidence = live._wait_for_serial_interfaces(
        ios, {"A": {"Serial0/0": "192.0.2.1"}}, **options
    )
    assert not ready and ios.execute.call_count == count
    assert pauses.call_args_list == [call(2.0)] * max(0, count - 1)
    assert [row["failure_reason"] for row in evidence] == (["stale"] if count else [])


@pytest.mark.parametrize(
    "changes,expected",
    [
        (dict(dispatch_classification="foreign"), "DISPATCH_CORRUPTED"),
        (dict(dispatch_classification="dispatch_mismatch"), "DISPATCH_CORRUPTED"),
        (dict(device_identity_provenance="ambiguous"), "DEVICE_IDENTITY_NOT_CONFIRMED"),
        (dict(truncated_by_pager=False), "NOT_A_QUALIFIED_PAGER_FAILURE"),
        (dict(output_complete=True), "NOT_A_QUALIFIED_PAGER_FAILURE"),
    ],
)
def test_stp_refusal_retains_the_only_read(changes, expected):
    """Unknown dispatch or contradictory pager evidence never yields a second read."""
    ios = Mock(spec_set=["execute"])
    ios.execute.side_effect = [replace(_PAGER, **changes)]
    record, instances = live._stp_logical_observation(ios, _TARGET)
    ios.execute.assert_called_once_with(_TARGET, OperationalQueryId.SHOW_SPANNING_TREE)
    assert record["retry_reason"] == expected and not record["retry_eligible"]
    assert record["attempts"][0]["output"] == _PAGER.output and not instances
