"""The page protocol must preserve every target and every uncertainty."""

from collections import Counter
from dataclasses import replace
from ipaddress import IPv4Address
from unittest.mock import Mock, patch

import pytest

from packet_tracer_mcp.application.agent_scale import observe_endpoints
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    DispatchResult,
    RequestKey,
)
from packet_tracer_mcp.infrastructure.agent.scale import validate_scale

_ID = AgentIdentity(
    "b" * 64, "9.0.1.0858", "e" * 32, frozenset({"endpoint.batch"}), "agent", "1.0.0"
)


def _targets(n):
    return [{"name": f"Device{i}", "port": "Ethernet0"} for i in range(n)]


def _reply(seq, targets):
    return DispatchResult(
        RequestKey(_ID.session, seq, f"{seq:032x}"),
        "COMPLETED",
        True,
        "OK",
        {
            "results": [
                dict(
                    t,
                    address="192.0.2.1",
                    mask="255.255.255.0",
                    gateway="192.0.2.254",
                    dns="192.0.2.10",
                    dhcp=False,
                )
                for t in targets
            ]
        },
        _ID,
    )


def _agent(*replies):
    agent = Mock()
    agent.identity.return_value = _ID
    agent.dispatch.side_effect = replies
    return agent


def test_validate_complete_workload_before_publication():
    """A malformed later page must bar even the first read."""
    valid = _targets(128)
    assert validate_scale("endpoint.batch", {"targets": valid})
    assert not validate_scale("endpoint.batch", {"targets": _targets(129)})
    assert not validate_scale("endpoint.batch", {"targets": valid, "extra": 1})
    for targets in (
        [],
        None,
        _targets(1025),
        [*valid, valid[0]],
        [*valid, {}],
        [{"name": "x", "port": "port", "secret": "bad"}],
        [{"name": "x", "port": "🔥" * 65}],
        [{"name": " ", "port": "x"}],
    ):
        agent = _agent()
        assert observe_endpoints(agent, targets)["outcome"] == "NOT_SUBMITTED"
        agent.identity.assert_not_called()
        agent.dispatch.assert_not_called()


def test_ordered_pages_and_failed_item():
    """Keep valid siblings and describe the missing port explicitly."""
    targets = _targets(129)
    page = _reply(2, targets[:128])
    last = _reply(3, targets[128:])
    agent = _agent(page, last)
    result = observe_endpoints(agent, targets)
    assert result["outcome"] == "COMPLETED"
    assert not result["verified"]
    assert [p["seq"] for p in result["pages"]] == [2, 3]
    assert [r["name"] for r in result["results"]] == [t["name"] for t in targets]
    assert [len(c.args[0].args["targets"]) for c in agent.dispatch.call_args_list] == [
        128,
        1,
    ]
    page.value["results"][4] = dict(targets[4], error="UNOBSERVABLE")
    partial = observe_endpoints(_agent(page, last), targets)
    assert (
        partial["outcome"] == "PARTIAL"
        and partial["results"][4]["error"] == "UNOBSERVABLE"
    )
    assert len(partial["results"]) == 129


@pytest.mark.parametrize(
    "fault",
    ["reordered", "foreign", "truncate", "duplicate", "malformed", "late", "pending"],
)
def test_unbound_or_unobserved_page_never_claims_complete(fault):
    """Bind pages to one engine and stop on transport loss without fallback."""
    targets = _targets(257)
    first = _reply(2, targets[:128])
    bad = _reply(3, targets[128:256])
    if fault == "reordered":
        bad.value["results"].reverse()
    elif fault == "foreign":
        bad = replace(bad, identity=replace(_ID, build="d" * 64))
    elif fault == "truncate":
        bad.value["results"].pop()
    elif fault == "duplicate":
        bad = replace(bad, key=first.key)
    elif fault == "malformed":
        bad.value["results"][0]["password"] = "hidden"
    elif fault == "late":
        bad = replace(bad, outcome="UNKNOWN", started=None, code="RECEIPT_MISSING")
    else:
        bad = AgentError("SETTLEMENT_REQUIRED")
    agent = _agent(first, bad)
    out = observe_endpoints(agent, targets)
    assert out["outcome"] == "PARTIAL" and not out["verified"]
    assert len(out["results"]) == 128 and agent.dispatch.call_count == 2
    assert "hidden" not in str(out)


def test_cross_process_public_endpoint_sweeps():
    """Require equal output, never a timing threshold, in the offline suite."""
    import shutil

    from scripts.benchmark_agent_scale import benchmark

    if not shutil.which("node"):
        pytest.skip("Node required for simulated endpoint reads")
    report = benchmark(2, 3, 2)
    assert report["all_results_match"] and report["paired_sweeps"] == 2
    assert report["observations_per_sweep"] == 3 and report["offline"]
    for mode in ("single", "batch"):
        for metric in ("adapter_ms", "dispatch_ms"):
            timings = report[mode][metric]
            assert 0 <= timings["p50"] <= timings["p95"]


def test_ipv4_parsing_is_scoped_to_one_receipt():
    """Parse each distinct literal once per page and again on the next receipt."""
    targets = _targets(130)
    first = _reply(2, targets[:128])
    last = _reply(3, targets[128:])
    last.value["results"][1]["gateway"] = "0.0.0.0"
    literals = ["192.0.2.1", "255.255.255.0", "192.0.2.254", "192.0.2.10"]
    with patch(
        "packet_tracer_mcp.application.agent_scale.ipaddress.IPv4Address",
        wraps=IPv4Address,
    ) as parse:
        result = observe_endpoints(_agent(first, last), targets)
    assert result["outcome"] == "COMPLETED"
    assert result["results"] == first.value["results"] + last.value["results"]
    assert Counter(call.args[0] for call in parse.call_args_list) == Counter(
        [*literals, *literals, "0.0.0.0"]
    )


@pytest.mark.parametrize(
    "invalid", ["192.0.2.1", [], "255.255.0.255", "255.255.255.00"]
)
def test_repeated_literals_do_not_bypass_mask_validation(invalid):
    """A valid host address can still be an invalid mask in the same receipt."""
    targets = _targets(2)
    page = _reply(2, targets)
    page.value["results"][1]["mask"] = invalid
    report = observe_endpoints(_agent(page), targets)
    assert report["outcome"] == "UNKNOWN" and report["code"] == "INVALID_READBACK"
    assert report["results"] == [] and not report["verified"]
