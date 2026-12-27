"""Compare CP-SCALE retry decisions with individual registered STP reads."""

from dataclasses import replace
from itertools import combinations
from unittest.mock import Mock, call

import pytest

from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    IosCommandResult,
    OperationalQueryId,
)
from packet_tracer_mcp.infrastructure.observation import cp_scale_live
from packet_tracer_mcp.infrastructure.observation.cp_scale_live import (
    _stp_logical_observation,
    _stp_retry_refusal,
)

_TARGET = "Switch5"
_QUERY = OperationalQueryId.SHOW_SPANNING_TREE
_READ = call(_TARGET, _QUERY)
_TABLE = (
    "\n  Spanning tree enabled protocol ieee\n"
    "  Root ID    Priority    24586\n"
    "             Address     0060.5C2C.521E\n"
    "  Bridge ID  Priority    32788\n"
    "             Address     0001.9663.8714\n"
)
_PAGER = IosCommandResult(
    device_name=_TARGET,
    query_id=_QUERY,
    observed_device_name=_TARGET,
    device_identity_provenance="confirmed_unique",
    dispatch_classification="dispatched",
    executed=True,
    fresh_output_observed=True,
    truncated_by_pager=True,
    pager_continuation="failed",
    output="VLAN0001" + _TABLE,
)
_COMPLETE = replace(
    _PAGER,
    output_complete=True,
    truncated_by_pager=False,
    pager_continuation="completed",
    output="VLAN0020" + _TABLE,
)
# The first applicable reason must survive concurrent faults on later checks.
_REFUSALS = (
    ("TERMINAL_NOT_CONFIRMED_SAFE", dict(executed=False)),
    ("DISPATCH_CORRUPTED", dict(dispatch_classification="prefix_loss")),
    ("DEVICE_IDENTITY_NOT_CONFIRMED", dict(observed_device_name="Switch6")),
    ("IOS_REJECTED", dict(output="% Invalid input detected")),
    ("NOT_A_QUALIFIED_PAGER_FAILURE", dict(pager_continuation="not_qualified")),
)


@pytest.fixture
def retry_rule(monkeypatch):
    """Record actual policy evaluations independently of the executor calls."""
    decision = Mock(wraps=_stp_retry_refusal)
    monkeypatch.setattr(cp_scale_live, "_stp_retry_refusal", decision)
    return decision


def test_each_refusal_prevents_a_second_registered_read(retry_rule):
    """Single faults and every combination keep the first refusal reason."""
    for count in range(1, len(_REFUSALS) + 1):
        for faults in combinations(_REFUSALS, count):
            reason = faults[0][0]
            changes = {
                key: value for _, fields in faults for key, value in fields.items()
            }
            first = replace(_PAGER, **changes)
            assert _stp_retry_refusal(first, _TARGET) == reason
            retry_rule.reset_mock()
            ios = Mock(spec_set=["execute"])
            ios.execute.side_effect = [first]
            evidence, instances = _stp_logical_observation(ios, _TARGET)
            retry_rule.assert_called_once_with(first, _TARGET)
            assert ios.execute.call_args_list == [_READ]
            assert evidence["retry_reason"] == reason
            assert evidence["retry_eligible"] is False
            assert evidence["selected_attempt"] is None
            assert evidence["attempts"][0]["output"] == first.output
            assert instances == []


@pytest.mark.parametrize("second", [_COMPLETE, _PAGER, replace(_PAGER, executed=False)])
def test_attempt_cap_preserves_the_first_retry_decision(second, retry_rule):
    """The second read can supply the table but never authorize a third query."""
    assert _stp_retry_refusal(_PAGER, _TARGET) == ""
    ios = Mock(spec_set=["execute"])
    ios.execute.side_effect = [_PAGER, second]
    evidence, instances = _stp_logical_observation(ios, _TARGET)
    retry_rule.assert_called_once_with(_PAGER, _TARGET)
    assert ios.execute.call_args_list == [_READ, _READ]
    assert evidence["retry_eligible"] is True
    assert evidence["retry_reason"] == "QUALIFIED_PAGER_CONTINUATION_FAILED"
    assert [row["output"] for row in evidence["attempts"]] == [
        _PAGER.output,
        second.output,
    ]
    assert evidence["selected_attempt"] == (2 if second is _COMPLETE else None)
    assert [item.vlan_id for item in instances] == ([20] if second is _COMPLETE else [])


def test_a_complete_first_read_needs_no_retry_decision(retry_rule):
    """One complete observation stops acquisition immediately."""
    ios = Mock(spec_set=["execute"])
    ios.execute.side_effect = [_COMPLETE]
    evidence, _ = _stp_logical_observation(ios, _TARGET)
    retry_rule.assert_not_called()
    assert ios.execute.call_args_list == [_READ]
    assert evidence["selected_attempt"] == 1
    assert evidence["retry_reason"] == ""
