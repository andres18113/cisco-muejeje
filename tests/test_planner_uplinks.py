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


def test_failed_router_link_does_not_consume_a_spoke_port(tools):
    """R1 is full, so all three R5 ports must still serve two switches and WAN."""
    generate, check = tools
    plan = json.loads(
        generate(
            template="hub_spoke",
            router_model="2911",
            routers=5,
            switches_per_router=2,
            has_wan=True,
        )
    )
    edges = {
        link["device_b"]: link["port_a"]
        for link in plan["links"]
        if link["device_a"] == "R5"
    }
    assert edges == {
        "SW9": "GigabitEthernet0/0",
        "SW10": "GigabitEthernet0/1",
        "WAN": "GigabitEthernet0/2",
    }
    result = json.loads(check(json.dumps(plan)))
    assert result["warning_count"] == 3
    assert all(item["device"] == "R1" for item in result["warnings"])


def test_switch_without_gigabit_ports(tools):
    """Don't reserve a router port when the switch has no suitable peer port."""
    generate, check = tools
    plan = json.loads(
        generate(
            template="single_lan",
            switch_model="2950-24",
            has_wan=True,
            router_model="2911",
        )
    )
    assert any(
        link["device_b"] == "WAN" and link["port_a"] == "GigabitEthernet0/0"
        for link in plan["links"]
    )
    assert len(plan["warnings"]) == 1
    (issue,) = json.loads(check(json.dumps(plan)))["warnings"]
    assert issue["device"] == "SW1"
    assert "R1" in issue["message"] and "GigabitEthernet" in issue["message"]
    next(d for d in plan["devices"] if d["name"] == "SW1")["model"] = "2960-24TT"
    assert not json.loads(check(json.dumps(plan)))["warnings"]


@pytest.mark.parametrize("radio", [True, False])
def test_exhausted_access_switch(tools, radio):
    """Warn for every requested wired peer beyond port 24, never for a radio client."""
    generate, check = tools
    plan = json.loads(
        generate(
            template="single_lan",
            pcs_per_lan=25,
            laptops_per_lan=1,
            access_points=1,
            servers=1,
            wireless_laptops=radio,
        )
    )
    expected = {"PC25", "AP1", "SRV1"}
    if not radio:
        expected.add("LT1")
    assert len(plan["warnings"]) == len(expected)
    result = json.loads(check(json.dumps(plan)))
    assert result["warning_count"] == len(expected)
    for issue in result["warnings"]:
        assert issue["error_code"] == "INSUFFICIENT_PORTS"
        assert issue["device"] == "SW1" and "FastEthernet" in issue["message"]
        expected.remove(next(peer for peer in expected if peer in issue["message"]))
    assert not expected
