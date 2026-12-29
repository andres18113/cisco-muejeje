"""Exercise a wheel installed in a clean runtime-only environment."""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from sysconfig import get_path
from tempfile import TemporaryDirectory

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import TextResourceContents
from pydantic import AnyUrl

import packet_tracer_mcp
from packet_tracer_mcp.adapters.cli.sp4_fixtures import sp4_fixture
from packet_tracer_mcp.application.dto.requests import PlanTopologyDTO
from packet_tracer_mcp.application.use_cases.plan_topology import plan_topology
from packet_tracer_mcp.domain.enterprise.services.service_capability_resolution import (
    operation_for,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)
from packet_tracer_mcp.settings import VERSION
from packet_tracer_mcp.shared.constants import CAPABILITIES

BUILD = "9.0.1.0858"


@asynccontextmanager
async def _server(name: str, *args: str) -> AsyncIterator[ClientSession]:
    """Launch the installed command without the user's mailbox or deployment store."""
    binary = Path(get_path("scripts")) / (name + (".exe" if os.name == "nt" else ""))
    with TemporaryDirectory(prefix="pt-stdio-") as work:
        profile = Path(work) / "profile"
        profile.mkdir()
        env = dict.fromkeys(
            ("HOME", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "XDG_STATE_HOME"),
            str(profile),
        )
        env["PT_MCP_BRIDGE_TOKEN"] = "wheel-stdio-only-0123456789-0123456789"
        env["PYTHONNOUSERSITE"] = "1"
        params = StdioServerParameters(
            command=str(binary),
            args=list(args),
            env=env,
            cwd=work,
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as sdk:
            await sdk.initialize()
            yield sdk
        if any(profile.iterdir()) or (Path(work) / "data").exists():
            raise RuntimeError(
                f"{name} wrote to the offline profile or deployment store"
            )


async def _call(sdk: ClientSession, tool: str, **arguments):
    reply = await sdk.call_tool(tool, arguments)
    if reply.isError or len(reply.content) != 1 or reply.content[0].type != "text":
        raise RuntimeError(f"installed tool failed: {tool}")
    return json.loads(reply.content[0].text)


async def _resource(sdk: ClientSession, uri: str) -> dict:
    """Require one JSON text object on the installed resource path."""
    [item] = (await sdk.read_resource(AnyUrl(uri))).contents
    if not isinstance(item, TextResourceContents):
        raise RuntimeError(f"expected installed text resource: {uri}")
    result = json.loads(item.text)
    if not isinstance(result, dict):
        raise RuntimeError(f"expected installed JSON object: {uri}")
    return result


def _service_intent() -> str:
    """Exercise the installed compiler and the build and transport limits."""
    keys = (
        "PC-PT:client_gateway",
        "Server-PT:dhcp_native_default_binding",
        "PC-PT:email_client_state",
        "PC-PT:nslookup",
        "PC-PT:sp4_https_client",
    )
    for build, expected in ((BUILD, "supported"), ("9.0.2.0000", "unknown")):
        records = packet_tracer_service_capabilities(
            build, named_services=True, mail_configuration_channel="http"
        )
        for key in keys:
            record = operation_for(records, key)
            if record is None or record.support.value != expected:
                raise RuntimeError(f"unexpected service capability: {build} {key}")
        delivery = operation_for(records, "PC-PT:email_end_to_end")
        if delivery is None or delivery.support.value != "unknown":
            raise RuntimeError("service setup cannot qualify mail delivery")
    defaults = packet_tracer_service_capabilities(BUILD)
    setup = operation_for(defaults, "PC-PT:email_client_state")
    if setup is None or setup.support.value != "unknown":
        raise RuntimeError("mail setup requires an explicit transport")
    fixture = sp4_fixture(1, BUILD, "wheel")
    services = fixture.contract.service_plan.services
    if (
        len(fixture.clients) != 2
        or sorted(s.service_type.value for s in services)
        != ["dns", "http", "http", "https", "https"]
        or any(len(set(s.client_device_ids)) != 2 for s in services)
    ):
        raise RuntimeError("installed named service compilation failed")
    return fixture.contract.intent_json


def _check_enterprise_names(names: list[str]) -> None:
    """Require the reviewed enterprise inventory independent of the live registry."""
    inventory = Path(__file__).with_name("enterprise_tools.txt")
    expected = inventory.read_text(encoding="utf-8").splitlines()
    if names != expected:
        missing = sorted(set(expected) - set(names))
        extra = sorted(set(names) - set(expected))
        raise RuntimeError(
            f"unexpected enterprise tools, missing={missing} extra={extra}"
        )


async def _enterprise() -> None:
    async with _server("pt-mcp", "--stdio") as sdk:
        tools = (await sdk.list_tools()).tools
        names = sorted(tool.name for tool in tools)
        _check_enterprise_names(names)
        caps = await _resource(sdk, "pt://capabilities")
        if (
            caps["version"] != VERSION
            or caps["public_surface"] != "enterprise"
            or caps["tools"] != names
            or caps["tools_count"] != len(set(names))
            or "pt_send_raw" in names
        ):
            raise RuntimeError("unexpected installed enterprise surface")
        catalog = await _resource(sdk, "pt://catalog/devices")
        if catalog["Server-PT"]["category"] != "server":
            raise RuntimeError("installed Server-PT catalog failed")
        plan = await _call(
            sdk, "pt_plan_topology", routers=2, pcs_per_lan=1, servers=1, dhcp=True
        )
        checked = await _call(sdk, "pt_validate_plan", plan_json=json.dumps(plan))
        if (
            checked["valid"] is not True
            or (len(plan["devices"]), len(plan["links"])) != (7, 6)
            or sum(d["model"] == "Server-PT" for d in plan["devices"]) != 1
        ):
            raise RuntimeError("installed server plan or validation failed")

        endpoint = "pt_apply_enterprise_services"
        [apply] = [tool for tool in tools if tool.name == endpoint]
        if set(apply.inputSchema["properties"]) != {
            "intent_json",
            "deployment_id",
            "packet_tracer_version",
            "run_label",
        }:
            raise RuntimeError("unexpected installed service inputs")
        for intent, expected in (
            ("{", "intent_invalid"),
            (_service_intent(), "deployment_manifest_missing"),
        ):
            result = await _call(
                sdk,
                endpoint,
                intent_json=intent,
                deployment_id="wheel",
                packet_tracer_version=BUILD,
            )
            if (
                result["status"] != "refused"
                or result["refusal_code"] != expected
                or result["transport"] != ""
                or result["record_path"] != ""
            ):
                raise RuntimeError(f"expected pre-transport refusal: {expected}")


async def _mail() -> None:
    """Exercise the installed stdio command without a native checkout or grant."""
    async with _server("pt-mcp-mail") as sdk:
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

        for pcs, count, profile in (
            (2, 2, "pair"),
            (3, 6, "dhcp3"),
            (6, 30, "vlan6"),
            (9, 18, "sites9"),
            (20, 20, "lan20"),
            (200, 39_800, ""),
            (1000, 999_000, ""),
        ):
            row = await _call(sdk, plan, pcs=pcs, representative=pcs in (9, 20))
            if (
                row.get("status") != "PLANNED"
                or row.get("messages") != count
                or row.get("profiles") != ([profile] if profile else [])
            ):
                raise RuntimeError("unexpected installed mail plan")
        if await _call(sdk, plan, pcs=1001) != {
            "status": "REFUSED",
            "reason": "unsupported_size",
        }:
            raise RuntimeError("unexpected installed mail capacity")
        job = "a" * 32
        denied = {"status": "REFUSED", "reason": "no_approval"}
        if (
            await _call(sdk, run, job=job, profile="pair") != denied
            or await _call(sdk, status, job=job) != denied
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
    asyncio.run(asyncio.wait_for(_enterprise(), timeout=60))
    asyncio.run(asyncio.wait_for(_mail(), timeout=60))
    print(f"Verified {VERSION} installed enterprise and mail workflows over stdio")


if __name__ == "__main__":
    main()
