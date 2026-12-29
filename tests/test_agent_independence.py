"""Exercise the read-only controller and kernel with all legacy paths denied."""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from scripts.build_agent import FILES, SOURCE, assemble

_TESTS = Path(__file__).parent
_HOST = _TESTS / "agent_isolated_host.py"


def test_isolated_host_guard(tmp_path):
    """A missing import guard would incorrectly let a legacy server pass."""
    negative = subprocess.run(
        [sys.executable, "-IB", _HOST, "--negative-control"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert negative.returncode == 1
    assert "Legacy import attempted:" in negative.stderr
    positive = subprocess.run(
        [sys.executable, "-IB", _HOST, "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert positive.returncode == 0, positive.stderr
    assert "--manifest" in positive.stdout


def test_existing_exports_keep_identity():
    """Eager legacy callers still resolve the same functions and classes."""
    from packet_tracer_mcp.adapters.mcp import register_resources, register_tools
    from packet_tracer_mcp.adapters.mcp.resource_registry import (
        register_resources as resources,
    )
    from packet_tracer_mcp.adapters.mcp.tool_registry import register_tools as tools
    from packet_tracer_mcp.application.agent_device import create_device
    from packet_tracer_mcp.application.use_cases.agent_device import (
        create_device as original,
    )
    from packet_tracer_mcp.infrastructure.execution import PTCommandBridge
    from packet_tracer_mcp.infrastructure.execution.live_bridge import (
        PTCommandBridge as bridge,
    )

    assert register_tools is tools and register_resources is resources
    assert create_device is original and PTCommandBridge is bridge


def test_clean_agent_public_read(tmp_path):
    """Build with only declared inputs and observe an empty VM over public stdio."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the simulated Script Engine")
    inputs, stage = tmp_path / "inputs", tmp_path / "run"
    inputs.mkdir()
    for name in FILES:
        shutil.copyfile(SOURCE / name, inputs / name)
    manifest = assemble(stage, inputs)
    assert [item["file"] for item in manifest["inputs"]] == list(FILES)
    assert {file.name for file in stage.iterdir()} == {"main.js", "manifest.json"}
    harness = shutil.copy(_TESTS / "agent_bundle.js", stage)
    host = shutil.copy(_HOST, stage)
    negative = tmp_path / "legacy-probe.js"
    negative.write_text("try { void runCode; } catch (ignored) {}", encoding="utf-8")
    probe = subprocess.run(
        [node, harness, negative, "isolated"],
        cwd=stage,
        timeout=10,
        capture_output=True,
    )
    assert probe.returncode == 86, probe.stderr

    params = StdioServerParameters(
        command=sys.executable,
        args=["-IB", host, "--manifest", "manifest.json"],
        cwd=stage,
        env={"LOCALAPPDATA": str(stage)},
    )

    async def query():
        async with stdio_client(params) as pipes, ClientSession(*pipes) as session:
            await session.initialize()
            status = await session.call_tool("pt_agent_status", {})
            assert not status.isError
            assert json.loads(status.content[0].text)["build"] == manifest["build"]
            result = await session.call_tool("pt_query_topology", {})
            assert not result.isError
            assert result.content[0].text == "DEVICES:0|LINKS:0\n"

    with subprocess.Popen(
        [node, harness, stage / "main.js", "isolated"],
        cwd=stage,
        stdout=subprocess.PIPE,
    ) as engine:
        try:
            assert engine.stdout.readline().strip() == b"ready"
            asyncio.run(asyncio.wait_for(query(), timeout=25))
            assert engine.poll() is None
        finally:
            if engine.poll() is None:
                engine.terminate()
    mailbox = stage / "packet-tracer-mcp" / "agent" / "v1"
    replies = [json.loads(p.read_bytes()) for p in mailbox.glob("*/out/*.json")]
    assert sorted((r["seq"], r["name"], r["outcome"]) for r in replies) == [
        (1, "hello", "COMPLETED"),
        (2, "topology.observe", "COMPLETED"),
    ]
