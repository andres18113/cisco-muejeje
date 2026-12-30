"""Classic planner diagnostics must survive independent MCP validation."""

import json

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp.planning_tools import (
    register_planning_tools,
    register_validation_tools,
)


@pytest.fixture
def tools():
    """Use the registered MCP functions without opening a transport."""
    server = FastMCP()
    register_planning_tools(server)
    register_validation_tools(server)
    get = server._tool_manager.get_tool
    return get("pt_plan_topology").fn, get("pt_validate_plan").fn


@pytest.mark.parametrize(
    "request_args,links,missing",
    [
        (dict(template="hub_spoke", routers=4, pcs_per_lan=2), 14, {"R1": ["SW1"]}),
        (dict(template="star", switches_per_router=4), 6, {"R1": ["SW4"]}),
        (dict(template="hub_spoke", routers=5), 22, {"R1": ["R5", "SW1"]}),
        (
            dict(template="three_router_triangle", router_model="1941", routing="ospf"),
            12,
            {"R1": ["SW1"], "R2": ["SW2"], "R3": ["SW3"]},
        ),
        (
            dict(
                template="branch_office", router_model="1941", routers=3, has_wan=True
            ),
            13,
            {"R2": ["SW2"], "R3": ["WAN"]},
        ),
    ],
)
def test_unassigned_uplink_round_trip(tools, request_args, links, missing):
    """Report each skipped peer once and preserve the original link count."""
    generate, check = tools
    plan = json.loads(generate(**request_args))
    count = sum(map(len, missing.values()))
    assert len(plan["links"]) == links
    assert len(plan["warnings"]) == count
    # Validation derives its own diagnostics even if stored warnings are stripped.
    plan["warnings"] = []
    result = json.loads(check(json.dumps(plan)))
    assert result["valid"] and result["error_count"] == 0
    assert result["warning_count"] == len(result["warnings"]) == count
    for issue in result["warnings"]:
        assert issue["error_code"] == "INSUFFICIENT_PORTS"
        peers = missing[issue["device"]]
        peers.remove(next(peer for peer in peers if peer in issue["message"]))
    assert not any(missing.values())


@pytest.mark.parametrize(
    "args",
    [
        dict(template="hub_spoke", routers=3, pcs_per_lan=2),
        dict(template="star", switches_per_router=3),
        dict(template="three_router_triangle", router_model="2911"),
        dict(
            template="custom", wireless_laptops=True, laptops_per_lan=2, access_points=2
        ),
    ],
)
def test_no_missing_uplink(tools, args):
    """Allow radio endpoints and fully allocated routers without omissions."""
    generate, check = tools
    plan = json.loads(generate(**args))
    assert not plan["warnings"]
    assert not json.loads(check(json.dumps(plan)))["warnings"]


def test_partial_plan_and_stale_diagnostics(tools):
    """Ignore user warning text, repaired edges and freed ports."""
    generate, check = tools
    plan = json.loads(generate(template="star", switches_per_router=4))
    partial = {**plan, "metadata": {}, "warnings": ["[INSUFFICIENT_PORTS]"]}
    assert not json.loads(check(json.dumps(partial)))["warnings"]
    # A corrected plan's direct link can be listed in either direction.
    link = plan["links"][0]
    link.update(
        device_a="SW4", device_b="R1", port_a=link["port_b"], port_b=link["port_a"]
    )
    assert not json.loads(check(json.dumps(plan)))["warnings"]
    plan["links"].pop(0)
    assert not json.loads(check(json.dumps(plan)))["warnings"]
