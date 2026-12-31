"""Explicit stdio composition for the first-party module. No legacy fallback."""

import argparse
import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .adapters.mcp.agent_lab_tools import register_lab_tools
from .adapters.mcp.agent_plan_tools import register_plan_tools
from .adapters.mcp.agent_service_tools import register_service_tools
from .adapters.mcp.agent_tools import register_agent_tools
from .application.agent_link import observed_topology
from .application.ports.packet_tracer_agent import (
    AgentError,
    AgentRequest,
    DispatchResult,
)
from .infrastructure.agent import MailboxAgent
from .infrastructure.agent.installation import ControlledInstall
from .infrastructure.agent.protocol import BUILD, ID, read_object


def render_topology(value: object, *, require_metadata: bool = False) -> str:
    """Render typed inventory in the existing pt_query_topology text format."""
    if not isinstance(value, dict):
        raise AgentError("INVALID_INVENTORY")
    devices, links = value.get("devices"), value.get("links")
    if not isinstance(devices, list) or not isinstance(links, list):
        raise AgentError("INVALID_INVENTORY")
    if require_metadata:
        observed_topology(value)
    lines = [f"DEVICES:{len(devices)}|LINKS:{len(links)}", ""]
    for device in devices:
        if not isinstance(device, dict):
            raise AgentError("INVALID_DEVICE")
        name, model, ports = (
            device.get("name"),
            device.get("model"),
            device.get("ports"),
        )
        if not isinstance(ports, list) or not all(
            isinstance(item, str) and item and item.isprintable()
            for item in (name, model, *ports)
        ):
            raise AgentError("INVALID_DEVICE")
        info = "  (" + ",".join(ports) + ")" if ports else ""
        lines.append(f"  {name:20} [{model}]{info}")
    return "\n".join(lines)


def _receipt(result: DispatchResult) -> str:
    return json.dumps(
        {
            "outcome": result.outcome,
            "code": result.code,
            "session": result.key.session,
            "op": result.key.op,
            "seq": result.key.seq,
            "build": result.identity.build,
            "started": result.started,
            "verified": False,
            "value": result.value,
        },
        ensure_ascii=False,
        allow_nan=False,
    )


class _SerialServer(FastMCP):
    """Keep a change and its independent readback in the same request window."""

    def __init__(self) -> None:
        self._call_lock = asyncio.Lock()
        super().__init__("Cisco-Muejeje Agent")

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        async with self._call_lock:
            return await super().call_tool(name, arguments)


def create_server(agent: MailboxAgent, *, operations: bool = False) -> FastMCP:
    """Expose observation by default and opt in to the finite typed registry."""
    server = _SerialServer()

    @server.tool()
    def pt_query_topology() -> str:
        """Preview devices, ports and total links, including one-ended signals.

        Counts can include simulator-managed devices. This summary omits cable
        endpoints. Equal counts do not establish that the same ports are connected.
        """
        try:
            result = agent.dispatch(AgentRequest("topology.observe", {}))
            if result.outcome != "COMPLETED":
                return _receipt(result)
            return render_topology(
                result.value, require_metadata=result.identity.version == "1.1.0"
            )
        except AgentError as exc:
            return f"[ERROR] {exc.code}"

    @server.tool()
    def pt_agent_status() -> str:
        """Report pending work or obtain the identity with a first-use handshake."""
        key = agent.pending
        if key:
            return json.dumps(
                {
                    "session": key.session,
                    "op": key.op,
                    "seq": key.seq,
                    "next": "Use pt_agent_settle. Do not resend.",
                }
            )
        try:
            current = agent.identity()
            return json.dumps(
                {
                    "module": current.module,
                    "build": current.build,
                    "pt": current.pt,
                    "session": current.session,
                    "version": current.version,
                    "capabilities": sorted(current.capabilities),
                    "operations_enabled": operations,
                }
            )
        except AgentError as exc:
            return f"[ERROR] {exc.code}"

    @server.tool()
    def pt_agent_settle() -> str:
        """Inspect a late receipt for this controller's pending request, without retry."""
        key = agent.pending
        if not key:
            return "NO_PENDING_REQUEST"
        try:
            return _receipt(agent.settle(key))
        except AgentError as exc:
            return f"[ERROR] {exc.code}"

    if operations:
        register_agent_tools(server, agent)
        register_lab_tools(server, agent)
        register_service_tools(server, agent)
        register_plan_tools(server, agent)
    return server


def server_from_args(
    argv: Sequence[str] | None = None, *, prog: str | None = None
) -> FastMCP:
    """Bind a controller to explicit pins. Reject incomplete arguments before serving."""
    parser = argparse.ArgumentParser(prog=prog, description=__doc__, allow_abbrev=False)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--operations", action="store_true")
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--artifact-sha256")
    parser.add_argument("--registered-source", type=Path)
    parser.add_argument("--session")
    args = parser.parse_args(argv)
    try:
        manifest = read_object(args.manifest)
    except AgentError as exc:
        parser.error(exc.code)
    except OSError:
        parser.error("Cannot read the agent manifest")
    if (
        manifest.get("module") != "org.ciscomuejeje.agent"
        or manifest.get("pt") != "9.0.1.0858"
        or type(manifest.get("protocol")) is not int
        or manifest["protocol"] != 1
        or manifest.get("version") not in ("1.0.0", "1.1.0")
        or any(
            not isinstance(manifest.get(key), str) or not BUILD.fullmatch(manifest[key])
            for key in ("build", "source_sha256")
        )
    ):
        parser.error("Unsupported or incomplete agent manifest")
    installation = None
    if args.operations:
        if "interface" in manifest:
            parser.error("A separate custom interface supports observation only")
        if (
            manifest["version"] != "1.1.0"
            or not args.artifact
            or not args.artifact.is_absolute()
            or not args.registered_source
            or not args.registered_source.is_absolute()
            or not BUILD.fullmatch(args.artifact_sha256 or "")
            or not ID.fullmatch(args.session or "")
        ):
            parser.error(
                "Writes require 1.1.0, --artifact, --artifact-sha256, --registered-source and --session"
            )
        installation = ControlledInstall(
            args.artifact,
            args.artifact_sha256,
            args.registered_source,
            args.session,
            manifest["build"],
        )
    agent = MailboxAgent(
        installation=installation,
        expected_build=manifest["build"],
        source_sha256=manifest["source_sha256"] if args.operations else None,
        timeout=60 if args.operations else 10,
    )
    return create_server(agent, operations=args.operations)


def main() -> None:
    """Serve the standalone controller without additional planning tools."""
    server_from_args().run(transport="stdio")


if __name__ == "__main__":
    main()
