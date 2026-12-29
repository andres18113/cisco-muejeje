"""Observe the actual staged script over the real host adapter and a stub IPC."""

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from packet_tracer_mcp.agent_server import create_server, render_topology
from packet_tracer_mcp.infrastructure.agent import (
    AgentError,
    AgentRequest,
    MailboxAgent,
)
from scripts.build_agent import assemble


def test_legacy_output_preserved_and_invalid_data_refused():
    """Keep port/IP details without parsing display delimiters as wire data."""
    assert render_topology({"devices": [], "links": []}) == "DEVICES:0|LINKS:0\n"
    device = {"name": "R|ñ", "model": "2911", "ports": ["Gig0=1.2.3.4/255.255.255.0"]}
    assert render_topology({"devices": [device], "links": []}).endswith(
        "  R|ñ                  [2911]  (Gig0=1.2.3.4/255.255.255.0)"
    )
    for invalid in (None, {}, {"devices": [{}], "links": []}):
        with pytest.raises(AgentError):
            render_topology(invalid)


def test_no_legacy_or_raw_tools():
    """The default server has no operation that accepts source or alters state."""
    agent = Mock(pending=None)
    agent.dispatch.side_effect = AgentError("NO_LIVE_SESSION")
    server = create_server(agent)
    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == {
        "pt_query_topology",
        "pt_agent_status",
        "pt_agent_settle",
    }
    assert "NO_LIVE_SESSION" in server._tool_manager.get_tool("pt_query_topology").fn()
    assert agent.dispatch.call_count == 1


def test_agent_independence(tmp_path):
    """Drive a real handshake and consecutive reads across processes with no webview."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the cross-process test")
    manifest = assemble(tmp_path)
    child = subprocess.Popen(
        [
            node,
            str(Path("tests") / "agent_bundle.js"),
            str(tmp_path / "main.js"),
            "serve",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "ready"
        root = tmp_path / "packet-tracer-mcp" / "agent" / "v1"
        agent = MailboxAgent(manifest["build"], root)
        server = create_server(agent)
        for _ in range(2):
            assert (
                server._tool_manager.get_tool("pt_query_topology").fn()
                == "DEVICES:0|LINKS:0\n"
            )
        status = server._tool_manager.get_tool("pt_agent_status").fn()
        assert manifest["build"] in status
        assert agent.pending is None
        missing = agent.dispatch(AgentRequest("module.observe", {"name": "NOPE"}))
        assert missing.outcome in ("REFUSED", "UNKNOWN")
        assert agent.pending is None
        assert (
            server._tool_manager.get_tool("pt_query_topology").fn()
            == "DEVICES:0|LINKS:0\n"
        )
        assert child.poll() is None
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=5)


def test_operation_surface_only_exports_typed_tools():
    """Opt-in tooling must not expose a generic dispatch or source parameter."""
    server = create_server(Mock(), operations=True)
    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == {
        "pt_query_topology",
        "pt_agent_status",
        "pt_agent_settle",
        "pt_add_device",
        "pt_add_link",
        "pt_list_modules",
        "pt_agent_install_module",
        "pt_agent_modules",
        "pt_agent_static",
        "pt_agent_dhcp",
        "pt_agent_ios_query",
        "pt_agent_ios_state",
        "pt_agent_reconcile_plan",
        "pt_agent_hostname",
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
    }
    for tool in tools:
        assert (
            not {"source", "js_code", "arguments"}
            & tool.inputSchema["properties"].keys()
        )


def test_stdio_query_uses_staged_build(tmp_path):
    """Start the actual stdio process and query a clean synthetic workspace."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the IPC simulator")
    manifest = assemble(tmp_path)
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-B",
            "-m",
            "packet_tracer_mcp.agent_server",
            "--manifest",
            str(tmp_path / "manifest.json"),
        ],
        env={"LOCALAPPDATA": str(tmp_path)},
    )

    async def query():
        async with stdio_client(params) as pipes, ClientSession(*pipes) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert len(tools.tools) == 3
            inventory = await session.call_tool("pt_query_topology", {})
            assert not inventory.isError
            assert inventory.content[0].text == "DEVICES:0|LINKS:0\n"
            status = await session.call_tool("pt_agent_status", {})
            assert manifest["build"] in status.content[0].text

    with subprocess.Popen(
        [node, "tests/agent_bundle.js", str(tmp_path / "main.js"), "serve"],
        stdout=subprocess.PIPE,
        text=True,
    ) as engine:
        try:
            assert engine.stdout.readline().strip() == "ready"
            asyncio.run(asyncio.wait_for(query(), timeout=25))
        finally:
            if engine.poll() is None:
                engine.terminate()
