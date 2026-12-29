"""Launch the public MCP mail host. Only the trusted launcher opens a LIVE job."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp.mail_flow_tools import register_mail_flow_tools
from packet_tracer_mcp.adapters.service_session import observe_source_tree
from packet_tracer_mcp.application.use_cases.mail_flow import (
    PROFILES,
    Approval,
    require,
)
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
)

from .host import MailFlowHost, NativeCheckout


def main() -> int:
    """Expose only public planning by default. Execution needs a matching source and job."""
    parser = argparse.ArgumentParser(prog="pt-mcp-mail")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--inspect",
        action="store_true",
        help="Print the read-only native identity and exit.",
    )
    group.add_argument(
        "--approve", choices=PROFILES, help="Authorize one job of this profile."
    )
    group.add_argument(
        "--status-only", choices=PROFILES, help="Only query a prior job."
    )
    parser.add_argument(
        "--windows-root", type=Path, help="WSL path to a trusted Windows checkout"
    )
    parser.add_argument(
        "--windows-git",
        default="",
        help="Native directory containing git.exe, if not on PATH",
    )
    parser.add_argument("--job")
    parser.add_argument("--source")
    parser.add_argument("--inventory")
    args = parser.parse_args()
    host = None
    if args.inspect or args.approve or args.status_only:
        if sys.platform != "linux" or not args.windows_root:
            parser.error("The live host runs on WSL and requires --windows-root.")
        root = Path(__file__).resolve().parents[5]
        require(
            ImportIsolationPreflight(root).ensure_isolated().isolated, "host_identity"
        )
        native = NativeCheckout(
            args.windows_root.resolve(strict=True), args.windows_git
        )
        current = observe_source_tree(root)
        require(current.dirty is False and current.sha and current.tree, "dirty_source")
        if args.inspect or args.approve:
            stamp = native.inspect()
            require(
                (stamp["source"], stamp["tree"]) == (current.sha, current.tree),
                "different_source",
            )
            if args.inspect:
                print(json.dumps(stamp, sort_keys=True))
                return 0
            require(stamp["inventory"] == args.inventory, "inventory_mismatch")
        require(current.sha == args.source, "approval_source")
        profile = args.approve or args.status_only
        grant = Approval(
            args.job,
            profile,
            args.source,
            current.tree,
            args.inventory,
            int(time.time()) + PROFILES[profile].seconds + 120,
        )
        state = Path(
            os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")
        ).absolute()
        host = MailFlowHost(
            grant,
            native,
            state / "packet-tracer-mcp" / "mail-witness",
            enabled=bool(args.approve),
        )
    mcp = FastMCP("Cisco Muejeje Mail")
    register_mail_flow_tools(mcp, host)
    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
