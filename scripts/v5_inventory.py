"""Print a deterministic, offline inventory of tracked V5 and public MCP contracts."""

import asyncio
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp.tool_registry import register_tools
from packet_tracer_mcp.adapters.mcp.topology_tools import _format_topology
from packet_tracer_mcp.agent_server import create_server, render_topology
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from packet_tracer_mcp.shared.constants import PT_DEVICE_TYPE

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "EXTENSION/script-engine/main.js"
WEB = ROOT / "EXTENSION/webview"
BUILD = "pt_generate_script pt_full_build pt_live_deploy pt_export pt_deploy"
DEPLOY = "pt_full_build pt_live_deploy"
# Result, effect, independent check, related enterprise paths, agent candidates.
HELPERS = {
    "lwAddDevice": (
        "requested name even on failure",
        "place and rename, possible second creation",
        "unique owned identity, model and coordinates",
        BUILD,
        "pt_add_device pt_lab_create",
    ),
    "lwAddLink": (
        "native createLink result",
        "connect ports, unknown cable defaults to auto",
        "both endpoint identities and cable",
        BUILD,
        "pt_add_link pt_lab_connect",
    ),
    "addModule": (
        "boolean",
        "power cycle and insert by slot and model",
        "vacancy, module identity, restored power and port delta",
        BUILD + " pt_add_module",
        "pt_agent_modules pt_agent_install_module",
    ),
    "configurePcIp": (
        "boolean, optional setters may be absent",
        "DHCP or IPv4, gateway and DNS with port fallback",
        "exact interface, address, mask, gateway, resolver and lease",
        DEPLOY,
        "pt_agent_dhcp pt_agent_static pt_agent_endpoint",
    ),
    "configurePcIpv6": (
        "boolean even if setters absent",
        "enable IPv6 and SLAAC",
        "interface, RA and resulting address",
        DEPLOY,
        "",
    ),
    "swapLaptopToWireless": (
        "insertion boolean",
        "power off, remove slot 0, insert PT-LAPTOP-NM-1W, power on",
        "original NIC, power, Wireless0 and association",
        BUILD,
        "",
    ),
}

# Explicit grouping keeps new declarations from inheriting a permissive default.
ENGINE_GROUPS = [
    (
        "legacy_only",
        "module lifecycle, extension menu and window",
        "builder builder.prototype.init builder.prototype.cleanUp builder.prototype.menuClicked startBridge main cleanUp installMcpHelpers",
    ),
    (
        "prohibited",
        "credential discovery or exposure",
        "mcpTokenCandidates getMcpToken getMcpTokenInfo",
    ),
    ("legacy_only", "mailbox location and status", "fileBridgeStatus mcpBridgeDir"),
    (
        "prohibited",
        "heartbeat, request consumption, arbitrary evaluation, report and expiry",
        "startFileBridge fileBridgeTick schedule runFileBridgeCommand report",
    ),
]
WEB_GROUPS = [
    ("legacy_only", "initialization and tab navigation", "init switchTab"),
    (
        "prohibited",
        "token access, bootstrap or clipboard transfer",
        "bridgeUrl bootstrapSnippet refreshBootstrapSnippet loadToken reportMissingToken handleUnauthorized copyBootstrap",
    ),
    (
        "legacy_only",
        "log collection, display, filtering, clear and export",
        "log appendLogLine renderLog logVisible updateLogCount setFilter clearLog exportLogs",
    ),
    (
        "legacy_only",
        "status polling and display",
        "pollBridgeStatus setBridgeDown updateFileBridgeBadge updateConnectionUI updateCommandCount renderSparkline updateUptime",
    ),
    (
        "prohibited",
        "command polling, watchdog, queue or arbitrary script execution",
        "schedulePoll startPolling pollWatchdog pollCommands runBatch executeCode queueCommands",
    ),
    (
        "unsupported",
        "editor, persistent code and history, clipboard and shortcuts",
        "onEditorInput saveCode loadCode clearEditor copyToClipboard pasteFromClipboard persistHistory refreshHistoryDropdown loadFromHistory editorKeyDown",
    ),
    (
        "unsupported",
        "preview, placement, cabling, IOS, IPv4 and route generation",
        "getQBValues updateQBPreview buildQBScript rPort getLanIdx findNextHop",
    ),
    ("prohibited", "submit generated source, count queued lines only", "quickBuild"),
    (
        "legacy_only",
        "notifications and DOM utilities",
        "showNotif closeNotif setElText setElClass setCardClass val intVal checked pad2 escapeHtml escapeRe",
    ),
]

DECL = re.compile(
    r"^\s*(?:function (\w+)|(?:var )?((?!x\.)[\w.]+)\s*=\s*function)\s*\(([^)]*)\)",
    re.M,
)


def _functions(source: str, groups: list[tuple[str, str, str]]) -> dict:
    contracts = {
        name: (status, effect)
        for status, effect, names in groups
        for name in names.split()
    }
    rows = {}
    for match in DECL.finditer(source):
        name = match[1] or match[2]
        if name not in contracts or name in rows:
            raise ValueError(f"unmapped or duplicate function {name}")
        status, effect = contracts[name]
        rows[name] = dict(
            args=match[3].replace(" ", "").split(",") if match[3] else [],
            line=source.count("\n", 0, match.start(1 if match[1] else 2)) + 1,
            status=status,
            effect=effect,
        )
    if missing := contracts.keys() - rows.keys():
        raise ValueError(f"missing declarations {sorted(missing)}")
    return rows


def _model_checks(controls: dict) -> dict:
    checks = {}
    for name in [
        *controls["router-model"],
        *controls["switch-model"],
        "PC-PT",
        "Server-PT",
        "Cloud-PT",
    ]:
        device = resolve_model(name)
        checks[name] = dict(
            catalog_type=device.pt_type if device else None,
            create_type_known=bool(device and device.category in PT_DEVICE_TYPE),
            observation="none",
        )
    return checks


def legacy(*, engine: str | None = None) -> dict:
    """Read only fixed tracked source paths and reject unclassified operations."""
    source = ENGINE.read_text(encoding="utf-8") if engine is None else engine
    js = (WEB / "interface.js").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    rows = _functions(
        source,
        [*ENGINE_GROUPS, ("partial", "", " ".join("GLOBAL." + k for k in HELPERS))],
    )
    helpers = {}
    for name, (result, effect, check, callers, candidates) in HELPERS.items():
        row = rows.pop("GLOBAL." + name)
        row.update(
            result=result,
            effect=effect,
            check=check,
            callers=callers.split(),
            candidates=candidates.split(),
            status="partial" if candidates else "unsupported",
        )
        helpers[name] = row
    web = _functions(js, WEB_GROUPS)
    handlers = {}
    for event, expression in re.findall(r'\b(on\w+)="([^"]*)"', html):
        match = re.search(r"(\w+)\(([^()]*)\)$", expression)
        if not match or match[1] not in web:
            raise ValueError(f"unmapped HTML handler {event}")
        handlers.setdefault(match[1], []).append([event, match[2]])
    controls = {
        key: re.findall(r'<option value="([^"]+)"', body)
        for key, body in re.findall(
            r'<select [^>]*id="qb-([^"]+)"[^>]*>(.*?)</select>', html, re.S
        )
    }
    for tag in re.findall(r'<input [^>]*id="qb-[^>]*>', html):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', tag))
        controls[attrs["id"][3:]] = {
            k: v for k, v in attrs.items() if k in {"type", "min", "max", "value"}
        }
        if attrs["type"] == "checkbox":
            controls[attrs["id"][3:]]["checked"] = " checked" in tag
    return dict(
        helpers=helpers,
        engine=rows,
        web=web,
        handlers=handlers,
        quick_build=controls,
        quick_build_models=_model_checks(controls),
        quick_build_gaps={
            "floating": "input read but unused",
            "templates": "no agent Quick Build or template dispatcher",
            "routing": "static route acceptance only, no OSPF, EIGRP or RIP generation",
            "dhcp": "endpoint request and pool observation do not configure router pools",
            "ios": "no arbitrary IOS block or write-memory equivalent",
        },
        external_calls={
            "addDevice": ["pt_add_device", "quickBuild", "lwAddDevice"],
            "addLink": ["pt_add_link", "quickBuild"],
            "configureIosDevice": ["quickBuild", *DEPLOY.split()],
            "runCode": ["runBatch", "bootstrapSnippet"],
            "allModuleTypes": [
                "addModule",
                "swapLaptopToWireless",
                "pt_install_modules_batch",
            ],
            "htmlWindow": ["main"],
        },
        prohibited=[
            "arbitrary script or CLI evaluation",
            "credential access or forwarding",
            "legacy fallback",
            "automatic replay",
            "unowned changes",
            "implicit power cycle or occupied-slot replacement",
        ],
        generated_calls=sorted(set(re.findall(r"""lines\.push\(['"](\w+)\(""", js))),
        dependencies="userfunctions.js devices.js links.js modules.js runcode.js windows.js".split(),
        http={
            "GET /status": "status",
            "GET /next": "commands",
            "POST /queue": "queue count",
        },
        shortcuts={
            "Ctrl/Meta+Enter": "executeCode",
            "Ctrl/Meta+K": "clearEditor",
            "Ctrl/Meta+L": "clearLog",
            "ArrowUp": "previous history",
            "ArrowDown": "next history",
        },
    )


# These are narrower capabilities to investigate, never replacement routes.
RELATED = {
    "pt_delete_device": "pt_lab_delete",
    "pt_delete_link": "pt_lab_disconnect",
    "pt_add_module": "pt_agent_install_module pt_agent_modules",
    "pt_install_modules_batch": "pt_agent_install_module",
    "pt_inspect_ports": "pt_query_topology pt_agent_endpoint",
    "pt_apply_vlan": "pt_agent_ios_vlan pt_agent_ios_access pt_agent_ios_trunk",
    "pt_read_vlans": "pt_agent_ios_query",
    "pt_bridge_status": "pt_agent_status",
    "pt_apply_enterprise_services": "pt_agent_service pt_agent_enable_service pt_agent_dns_record pt_agent_add_dns_record pt_agent_dhcp_pool",
    "pt_live_deploy": "pt_lab_create pt_lab_connect pt_agent_reconcile_plan",
    "pt_set_port": "pt_agent_static pt_agent_dhcp pt_agent_ios_address",
}


def _examples() -> dict[str, bool]:
    comparisons = {}
    for label, name in (("empty", ""), ("populated", "R1"), ("delimiter", "R|1")):
        ports = ["Gi0=192.0.2.1/255.255.255.0", "Gi1"]
        devices = [dict(name=name, model="2911", ports=ports)] if name else []
        wire = f"DEVICES:{len(devices)}|LINKS:0\n"
        if name:
            wire += f"{name}|2911|{','.join(ports)}"
        comparisons[label] = _format_topology(wire) == render_topology(
            dict(devices=devices, links=[])
        )
    return comparisons


async def _catalog(server: FastMCP) -> dict:
    return {
        t.name: dict(
            input=t.inputSchema, output=t.outputSchema, description=t.description
        )
        for t in await server.list_tools()
    }


async def inventory() -> dict:
    """Compare advertised contracts without connecting a transport or calling tools."""
    enterprise = FastMCP("enterprise")
    register_tools(enterprise)
    old = await _catalog(enterprise)
    # Registration only. Any attempt to consult the backend fails immediately.
    offline: Any = object()
    read = await _catalog(create_server(offline))
    agent = await _catalog(create_server(offline, operations=True))
    tools = {}
    for name in sorted(old.keys() | agent.keys()):
        left, right = old.get(name), agent.get(name)
        inputs = outputs = None
        if left and right:
            inputs = left["input"] == right["input"]
            outputs = left["output"] == right["output"]
            comparison = "schemas_equal" if inputs and outputs else "schemas_differ"
        else:
            comparison = "enterprise_only" if left else "agent_only"
        tools[name] = dict(
            enterprise=left,
            agent=right,
            input_equal=inputs,
            output_equal=outputs,
            comparison=comparison,
            related_agent_tools=[
                tool for tool in RELATED.get(name, "").split() if tool in agent
            ],
        )
    counts = Counter(t["comparison"] for t in tools.values())
    counts.update(enterprise=len(old), agent=len(agent), read_only=len(read))
    return dict(
        evidence="offline",
        counts=dict(counts),
        tools=tools,
        read_only=read,
        legacy=legacy(),
        topology_examples=_examples(),
    )


if __name__ == "__main__":
    print(json.dumps(asyncio.run(inventory()), sort_keys=True, indent=2))
