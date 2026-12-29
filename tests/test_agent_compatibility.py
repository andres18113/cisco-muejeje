"""Audit public compatibility and the synthetic CP-SCALE inventory without LIVE."""

import asyncio
import json
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from packet_tracer_mcp.adapters.mcp.tool_registry import register_tools
from packet_tracer_mcp.agent_server import create_server
from packet_tracer_mcp.application.ports.packet_tracer_agent import AgentRequest
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
)
from packet_tracer_mcp.shared.constants import PT_DEVICE_TYPE
from scripts.build_agent import assemble
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)


def _schemas(server):
    return {
        tool.name: (tool.inputSchema, tool.outputSchema)
        for tool in asyncio.run(server.list_tools())
    }


def test_public_contracts_and_remaining_migration_gaps():
    """A new primitive cannot qualify a different public contract by its name."""
    original = FastMCP("enterprise")
    register_tools(original)
    old = _schemas(original)
    agent = Mock()
    server = create_server(agent, operations=True)
    current = _schemas(server)
    shared = old.keys() & current.keys()
    identical = {"pt_query_topology", "pt_list_modules"}
    assert {k for k in shared if old[k] == current[k]} == identical
    assert shared - identical <= {"pt_add_device", "pt_add_link"}
    for filters in (
        {},
        {"router_model": "2911", "category": " router_hwic "},
        {"router_model": "ISR4321"},
        {"category": "missing"},
    ):
        reference = asyncio.run(original.call_tool("pt_list_modules", filters))
        result = asyncio.run(server.call_tool("pt_list_modules", filters))
        assert result == reference
    assert {"pt_add_module", "pt_install_modules_batch"} <= old.keys() - current.keys()
    assert {
        "pt_lab_create",
        "pt_lab_delete",
        "pt_lab_connect",
        "pt_lab_disconnect",
        "pt_lab_reconcile",
        "pt_agent_ios_interface",
        "pt_agent_ios_vlan",
        "pt_agent_ios_trunk",
        "pt_agent_ios_access",
        "pt_agent_ios_route",
        "pt_agent_ios_address",
        "pt_agent_endpoint",
        "pt_agent_endpoints",
        "pt_agent_service",
        "pt_agent_enable_service",
        "pt_agent_dns_record",
        "pt_agent_add_dns_record",
        "pt_agent_dhcp_pool",
    } <= current.keys()
    outstanding = {
        "pt_live_deploy",
        "pt_plan_topology",
        "pt_apply_enterprise_services",
        "pt_apply_vlan",
        "pt_verify_connectivity",
        "pt_read_vlans",
    }
    assert outstanding <= old.keys() - current.keys()
    for name in outstanding | {"pt_send_raw", "pt_request_mail", "pt_mail_status"}:
        with pytest.raises(ToolError, match="Unknown tool"):
            asyncio.run(server.call_tool(name, {}))
    agent.dispatch.assert_not_called()


def test_cp_scale_observe_preserves_every_canonical_binding(tmp_path):
    """Compare the real handler with an offline plan. No network effect is tested."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the synthetic CP-SCALE network")
    compiled = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    assert compiled.valid
    plan = compiled.topology
    ports = defaultdict(list)
    links = []
    for link in plan.links:
        ports[link.device_a].append(link.port_a)
        ports[link.device_b].append(link.port_b)
        links.append(
            {
                "device_a": link.device_a,
                "port_a": link.port_a,
                "device_b": link.device_b,
                "port_b": link.port_b,
            }
        )
    devices = []
    for device in plan.devices:
        model = resolve_model(device.model)
        assert model and model.pt_type == device.model
        if device.wireless:
            assert not ports[device.name]
        devices.append(
            {
                "name": device.name,
                "model": device.model,
                "type": PT_DEVICE_TYPE[model.category],
                "ports": ports[device.name],
                "x": device.x,
                "y": device.y,
            }
        )
    fixture = {"devices": devices, "links": links}
    assert len(devices) == 314 and len(links) == 219
    assemble(tmp_path)
    result = subprocess.run(
        [
            node,
            str(Path(__file__).with_name("agent_compatibility.js")),
            str(tmp_path / "main.js"),
        ],
        input=json.dumps(fixture),
        text=True,
        check=True,
        capture_output=True,
        timeout=15,
    )
    observed = json.loads(result.stdout)
    assert observed == fixture
    agent = Mock()
    agent.dispatch.return_value = Mock(outcome="COMPLETED", value=observed)
    server = create_server(agent)
    text = server._tool_manager.get_tool("pt_query_topology").fn()
    agent.dispatch.assert_called_once_with(AgentRequest("topology.observe", {}))
    lines = text.splitlines()
    assert lines[0] == "DEVICES:314|LINKS:219" and len(lines) == 316
    for row, device in zip(lines[2:], devices, strict=True):
        assert row.split("[", 1)[0].strip() == device["name"]
        assert f"[{device['model']}]" in row
        if device["ports"]:
            assert row.endswith("(" + ",".join(device["ports"]) + ")")
