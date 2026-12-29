"""Exercise Cisco-MCP startup independently of a simulator or legacy bridges."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp import server
from scripts.build_agent import assemble

_PLANNING = {
    "pt_list_devices",
    "pt_get_device_details",
    "pt_list_templates",
    "pt_estimate_plan",
    "pt_plan_topology",
    "pt_validate_plan",
    "pt_fix_plan",
    "pt_explain_plan",
}
_OBSERVATION = {"pt_agent_status", "pt_agent_settle", "pt_query_topology"}


def test_installed_console_exposes_agent_help():
    """The installed script must route to the same controller as python -m."""
    binary = "pt-mcp.exe" if sys.platform == "win32" else "pt-mcp"
    result = subprocess.run(
        [Path(sys.executable).with_name(binary), "agent", "--help"],
        text=True,
        timeout=30,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert "--manifest" in result.stdout and "--operations" in result.stdout


def test_agent_stdio_planning_without_legacy(tmp_path):
    """Use the module entry point with a guard against importing a legacy path."""
    assemble(tmp_path)
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-IB",
            str(Path(__file__).with_name("agent_isolated_host.py")),
            "agent",
            "--manifest",
            str(tmp_path / "manifest.json"),
        ],
        env={
            "LOCALAPPDATA": str(tmp_path),
            "PT_MCP_PUBLIC_SURFACE": "developer-capability-investigation",
        },
    )

    async def exercise():
        async with stdio_client(params) as pipes, ClientSession(*pipes) as client:
            await client.initialize()
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert tools.keys() == _PLANNING | _OBSERVATION
            original = {t.name: t for t in await server.mcp.list_tools()}
            for key in _PLANNING:
                assert tools[key].inputSchema == original[key].inputSchema
                assert tools[key].outputSchema == original[key].outputSchema
            request = {"routers": 1, "pcs_per_lan": 2, "template": "single_lan"}
            plan = await client.call_tool("pt_plan_topology", request)
            assert not plan.isError
            payload = plan.content[0].text
            assert len(json.loads(payload)["devices"]) == 4
            for action in ("pt_validate_plan", "pt_fix_plan", "pt_explain_plan"):
                result = await client.call_tool(action, {"plan_json": payload})
                assert not result.isError
                reference = server.mcp._tool_manager.get_tool(action).fn(payload)
                assert result.content[0].text == reference
            rejected = await client.call_tool("pt_live_deploy", {"plan_json": payload})
            assert rejected.isError

    asyncio.run(asyncio.wait_for(exercise(), 30))
    assert not (tmp_path / "packet-tracer-mcp").exists()


def test_operations_require_complete_pins_and_explicit_opt_in(tmp_path, monkeypatch):
    """Exercise missing dependencies, bad protocol and a complete write selection."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    started = []
    monkeypatch.setattr(
        FastMCP, "run", lambda self, transport: started.append((self, transport))
    )
    manifest = assemble(tmp_path)
    source = tmp_path / "manifest.json"
    base = ["agent", "--manifest", str(source)]
    pins = [
        "--artifact",
        str(tmp_path / "candidate.pts"),
        "--artifact-sha256",
        "f" * 64,
        "--session",
        "a" * 32,
        "--registered-source",
        str(tmp_path / "stored.js"),
    ]
    for index in range(0, len(pins), 2):
        with pytest.raises(SystemExit) as refused:
            server.main([*base, "--operations", *pins[:index], *pins[index + 2 :]])
        assert refused.value.code == 2
    for options in (["--oper", *pins], ["--stdio"], ["--operations", *pins, "--raw"]):
        with pytest.raises(SystemExit) as refused:
            server.main([*base, *options])
        assert refused.value.code == 2
    source.write_text(json.dumps(dict(manifest, protocol=True)), encoding="utf-8")
    with pytest.raises(SystemExit) as refused:
        server.main([*base, "--operations", *pins])
    assert refused.value.code == 2
    assert not started
    source.write_text(json.dumps(manifest), encoding="utf-8")
    assert server.main([*base, "--operations", *pins]) == 0
    ((instance, transport),) = started
    assert transport == "stdio"
    names = {tool.name for tool in asyncio.run(instance.list_tools())}
    assert _PLANNING | _OBSERVATION | {"pt_lab_create", "pt_lab_reconcile"} <= names
    assert names.isdisjoint({"pt_send_raw", "pt_live_deploy", "pt_bridge_status"})


def test_resource_panel_only_allows_observation(tmp_path, monkeypatch):
    """An external resource cannot be established by the script-only controller."""
    from packet_tracer_mcp.agent_server import server_from_args

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assemble(tmp_path, panel_resource=True)
    base = ["--manifest", str(tmp_path / "manifest.json")]
    reader = server_from_args(base)
    assert {t.name for t in asyncio.run(reader.list_tools())} == _OBSERVATION
    with pytest.raises(SystemExit) as refused:
        server_from_args(
            [
                *base,
                "--operations",
                "--artifact",
                str(tmp_path / "candidate.pts"),
                "--artifact-sha256",
                "f" * 64,
                "--registered-source",
                str(tmp_path / "main.js"),
                "--session",
                "a" * 32,
            ]
        )
    assert refused.value.code == 2
