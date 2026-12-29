"""Choose the Cisco MCP composition before loading any backend-specific tools."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from functools import cache

from mcp.server.fastmcp import FastMCP

from .adapters.mcp.public_surface import PublicMcpSurface, public_mcp_surface_from_env
from .settings import (
    DEVELOPER_CAPABILITY_INVESTIGATION_INSTRUCTIONS,
    SERVER_INSTRUCTIONS,
    SERVER_NAME,
)

TRANSPORT_PORT = 39000
PUBLIC_MCP_SURFACE = public_mcp_surface_from_env()

public_instructions = SERVER_INSTRUCTIONS
if PUBLIC_MCP_SURFACE is PublicMcpSurface.DEVELOPER_CAPABILITY_INVESTIGATION:
    public_instructions += "\n\n" + DEVELOPER_CAPABILITY_INVESTIGATION_INSTRUCTIONS


@cache
def _default_server() -> FastMCP:
    """Compose the existing enterprise server only for callers that select it."""
    from .adapters.mcp.resource_registry import register_resources
    from .adapters.mcp.tool_registry import register_tools

    mcp = FastMCP(
        SERVER_NAME,
        instructions=public_instructions,
        host="127.0.0.1",
        port=TRANSPORT_PORT,
        stateless_http=True,
    )
    register_tools(mcp, public_surface=PUBLIC_MCP_SURFACE)
    register_resources(mcp)
    return mcp


def __getattr__(name: str) -> FastMCP:
    """Preserve the public server.mcp instance without eager bridge imports."""
    if name == "mcp":
        return _default_server()
    raise AttributeError(name)


def main(argv: Sequence[str] | None = None) -> int:
    """Serve the selected backend. The agent subcommand always uses stdio."""
    arguments = sys.argv[1:] if argv is None else argv
    try:
        if arguments and arguments[0] == "agent":
            from .adapters.mcp.planning_tools import (
                register_catalog_tools,
                register_planning_tools,
                register_validation_tools,
            )
            from .agent_server import server_from_args

            agent = server_from_args(arguments[1:], prog="pt-mcp agent")
            register_catalog_tools(agent)
            register_planning_tools(agent)
            register_validation_tools(agent)
            agent.run(transport="stdio")
        else:
            parser = argparse.ArgumentParser(
                prog="pt-mcp",
                description="Local MCP server for Cisco Packet Tracer.",
                epilog="Use pt-mcp agent --help for the first-party stdio controller.",
            )
            parser.add_argument(
                "--stdio",
                action="store_true",
                help="use stdio instead of streamable HTTP (port 39000)",
            )
            args = parser.parse_args(arguments)
            _default_server().run(
                transport="stdio" if args.stdio else "streamable-http"
            )
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
