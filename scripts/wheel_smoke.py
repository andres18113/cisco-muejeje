"""Exercise a wheel installed in a clean runtime-only environment."""

import asyncio
import json
import os
from importlib.metadata import version
from pathlib import Path
from sysconfig import get_path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

import packet_tracer_mcp
from packet_tracer_mcp.application.dto.requests import PlanTopologyDTO
from packet_tracer_mcp.application.use_cases.plan_topology import plan_topology
from packet_tracer_mcp.settings import VERSION
from packet_tracer_mcp.shared.constants import CAPABILITIES


async def _mail() -> None:
    """Exercise the installed stdio command without a native checkout or grant."""
    executable = Path(get_path("scripts")) / (
        "pt-mcp-mail.exe" if os.name == "nt" else "pt-mcp-mail"
    )
    params = StdioServerParameters(
        command=str(executable), env={"PYTHONNOUSERSITE": "1"}
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as sdk:
        await sdk.initialize()
        plan, run, status = (
            "pt_plan_mail_exchange",
            "pt_run_mail_exchange",
            "pt_mail_exchange_status",
        )
        tools = (await sdk.list_tools()).tools
        fields = {t.name: set(t.inputSchema.get("properties", {})) for t in tools}
        if len(tools) != 3 or fields != {
            plan: {"pcs", "representative"},
            run: {"job", "profile"},
            status: {"job"},
        }:
            raise RuntimeError("unexpected installed mail tools")

        async def call(tool: str, **arguments):
            reply = await sdk.call_tool(tool, arguments)
            if (
                reply.isError
                or len(reply.content) != 1
                or reply.content[0].type != "text"
            ):
                raise RuntimeError("installed mail tool failed")
            return json.loads(reply.content[0].text)

        for pcs, count, profile in (
            (2, 2, "pair"),
            (3, 6, "dhcp3"),
            (6, 30, "vlan6"),
            (9, 18, "sites9"),
            (20, 20, "lan20"),
            (200, 39_800, ""),
            (1000, 999_000, ""),
        ):
            row = await call(plan, pcs=pcs, representative=pcs in (9, 20))
            if (
                row.get("status") != "PLANNED"
                or row.get("messages") != count
                or row.get("profiles") != ([profile] if profile else [])
            ):
                raise RuntimeError("unexpected installed mail plan")
        if await call(plan, pcs=1001) != {
            "status": "REFUSED",
            "reason": "unsupported_size",
        }:
            raise RuntimeError("unexpected installed mail capacity")
        job = "a" * 32
        denied = {"status": "REFUSED", "reason": "no_approval"}
        if (
            await call(run, job=job, profile="pair") != denied
            or await call(status, job=job) != denied
        ):
            raise RuntimeError("unexpected mail authority")


def main() -> None:
    """Refuse a source import, a version mismatch or a broken offline plan."""
    installed = (
        Path(get_path("purelib")).resolve() / "packet_tracer_mcp" / "__init__.py"
    )
    if Path(packet_tracer_mcp.__file__).resolve() != installed:
        raise RuntimeError("expected the installed wheel")
    if not version("packet-tracer-mcp") == VERSION == CAPABILITIES["version"]:
        raise RuntimeError("installed version mismatch")
    plan, validation = plan_topology(PlanTopologyDTO(routers=2, dhcp=True))
    if not validation.is_valid or (len(plan.devices), len(plan.links)) != (8, 7):
        raise RuntimeError("installed topology planning failed")
    asyncio.run(asyncio.wait_for(_mail(), timeout=60))


if __name__ == "__main__":
    main()
