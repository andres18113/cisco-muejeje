"""Check enterprise readback with the native source and synthetic IPC only."""

import asyncio
import json
import shutil
import subprocess
from collections import Counter
from dataclasses import replace
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

import pytest

from packet_tracer_mcp.agent_server import create_server
from packet_tracer_mcp.application.agent_link import link_matches
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentIdentity,
    AgentRequest,
    DispatchResult,
    RequestKey,
)
from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    CPScaleCanonicalStage,
    project_cp_scale_canonical_stage,
)
from packet_tracer_mcp.domain.catalog.agent_devices import agent_device_type
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureRoutedInterface,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
)
from packet_tracer_mcp.shared.constants import PT_DEVICE_TYPE
from scripts.build_agent import assemble
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)


@pytest.fixture(scope="module")
def canonical():
    """Compile once using the existing synthetic PoE capability catalog."""
    plan = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    assert plan.valid
    return plan


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    """Load the exact import bundle through Node without vendor code."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for synthetic IPC")
    stage = tmp_path_factory.mktemp("enterprise")
    build = assemble(stage)["build"]
    return build, [node, str(Path(__file__).with_suffix(".js")), str(stage / "main.js")]


def _fixture(plan, *, legacy_types=False):
    devices = {
        d.name: {
            "name": d.name,
            "model": d.model,
            "type": (
                PT_DEVICE_TYPE[resolve_model(d.model).category]
                if legacy_types
                else agent_device_type(resolve_model(d.model))
            ),
            "ports": [],
        }
        for d in plan.topology.devices
    }
    links = []
    for edge in plan.topology.links:
        devices[edge.device_a]["ports"].append(edge.port_a)
        devices[edge.device_b]["ports"].append(edge.port_b)
        # Native enumeration order is independent of the planner.
        links.append([edge.device_b, edge.port_b, edge.device_a, edge.port_a])
    leases = Counter()
    for a in plan.configuration.actions:
        if isinstance(a, SetEndpointDhcp):
            leases[a.network] += 1
            ip = str(IPv4Address(a.network) + 15 + leases[a.network])
        elif isinstance(a, SetEndpointStaticAddress):
            ip = a.ipv4
        else:
            continue
        devices[a.device_name]["endpoint"] = {
            "port": a.interface,
            "mask": a.netmask,
            "gateway": a.gateway,
            "dns": a.dns_server or "0.0.0.0",
            "address": ip,
            "dhcp": isinstance(a, SetEndpointDhcp),
        }
    return {"devices": devices, "links": links}


class _Engine:
    def __init__(self, bundle, fixture, fault=""):
        self.build, self.command = bundle
        self.fixture, self.fault = fixture, fault
        self.requests = []

    def identity(self):
        return AgentIdentity(
            self.build,
            MEASURED_BACKEND_VERSION,
            "a" * 32,
            frozenset({"topology.observe", "endpoint.batch", "service.observe"}),
            "agent",
            "1.1.0",
        )

    def dispatch(self, request):
        self.requests.append(request)
        seq = 1 + len(self.requests)
        response = subprocess.run(
            self.command,
            input=json.dumps({**self.fixture, "request": vars(request)}),
            capture_output=True,
            check=True,
            text=True,
            timeout=10,
        )
        value = json.loads(response.stdout)
        identity = self.identity()
        if seq == 2 and self.fault in {"port_missing", "port_duplicate", "port_reuse"}:
            device = value["devices"][0]
            label = device["ports"][0]
            device["ports"][0] = label + "=192.0.2.1/255.255.255.0"
            if self.fault == "port_duplicate":
                device["ports"].append(label)
            elif self.fault == "port_missing":
                device["ports"].pop(0)
            elif self.fault == "port_reuse":
                value["links"].append(value["links"][0])
        if seq == 3:
            if self.fault == "foreign":
                identity = replace(identity, session="b" * 32)
            if self.fault == "reordered":
                value["results"].reverse()
            if self.fault == "reused":
                seq -= 1
        key = RequestKey(identity.session, seq, f"{seq:032x}")
        return DispatchResult(key, "COMPLETED", True, "OK", value, identity)


def _call(server, name, args):
    response = asyncio.run(server.call_tool(name, args))
    return response[1] if isinstance(response, tuple) else json.loads(response[0].text)


def _audit(agent, plan):
    server = create_server(agent, operations=True)
    args = {
        "topology": plan.topology.model_dump(mode="json"),
        "configuration": plan.configuration.model_dump(mode="json"),
    }
    return _call(server, "pt_agent_reconcile_plan", args)


@pytest.mark.parametrize(
    ("stage", "device_count", "link_count", "target_count"),
    list(
        zip(
            CPScaleCanonicalStage,
            [3, 4, 74, 132, 232, 290, 314, 314],
            [3, 4, 55, 96, 160, 202, 219, 219],
            [0, 0, 28, 53, 106, 123, 132, 132],
            strict=True,
        )
    ),
)
def test_cp_live_stage_readback(
    canonical, bundle, stage, device_count, link_count, target_count
):
    """A stage must use its own projected plans, with at most two endpoint pages."""
    plan = project_cp_scale_canonical_stage(canonical, stage)
    agent = _Engine(bundle, _fixture(plan))
    report = _audit(agent, plan)
    assert report["outcome"] == "COMPLETED" and report["code"] == "MATCH"
    assert not report["verified"] and not report["differences"]
    assert report["devices"] == device_count and report["links"] == link_count
    assert report["endpoints"] == target_count
    total = len(plan.configuration.actions)
    assert report["scope"] == {
        "observed_fields_only": True,
        "configuration_actions": total,
        "eligible_actions": target_count + 15,
        "compared_actions": target_count,
        "uncompared_actions": total - target_count,
    }
    assert report["other_actions"] == len(plan.configuration.actions) - target_count
    assert [r.name for r in agent.requests] == ["topology.observe"] + [
        "endpoint.batch"
    ] * ((target_count + 127) // 128)
    assert len(report["evidence"]) == len(agent.requests)


@pytest.mark.parametrize(
    "fault",
    [
        "phone",
        "duplicated_ip",
        "stale_link",
        "printer",
        "gateway",
        "dhcp",
        "foreign",
        "reordered",
        "reused",
        "missing",
        "source",
    ],
)
def test_cp_scale_drift_and_unbound_reads(canonical, bundle, fault):
    """Check physical drift, incorrect endpoint state and evidence failures separately."""
    plan = project_cp_scale_canonical_stage(canonical, CPScaleCanonicalStage.REMAINING)
    data = _fixture(plan)
    devices = data["devices"]
    phones = [d for d in devices.values() if d["model"] == "7960"]
    printers = [d for d in devices.values() if d["model"] == "Printer-PT"]
    assert len(phones) == 69 and len(printers) == 8
    if fault == "stale_link":
        plan.topology.links[0].device_a = "unplanned"
    if fault == "duplicated_ip":
        pcs = [d["endpoint"] for d in devices.values() if d["model"] == "PC-PT"]
        peer = next(item for item in pcs[1:] if item["gateway"] == pcs[0]["gateway"])
        peer["address"] = pcs[0]["address"]
    if fault == "phone":
        cables = [e for e in data["links"] if e[0] in {d["name"] for d in phones}]
        cables[0][0], cables[1][0] = cables[1][0], cables[0][0]
    if fault == "printer":
        printers[0]["endpoint"]["address"] = "192.0.2.254"
    if fault == "gateway":
        printers[2]["endpoint"]["gateway"] = "0.0.0.0"
    if fault == "dhcp":
        next(d for d in devices.values() if d["model"] == "PC-PT")["endpoint"][
            "address"
        ] = "0.0.0.0"
    if fault == "missing":
        del printers[0]["endpoint"]
    if fault == "source":
        plan.configuration.semantic_hash = "0" * 64
    agent = _Engine(bundle, data, fault)
    report = _audit(agent, plan)
    assert not report["verified"]
    if fault in {"source", "stale_link"}:
        assert report["outcome"] == "NOT_SUBMITTED" and not agent.requests
        assert "scope" not in report
    elif fault in {"phone", "printer", "gateway", "dhcp", "duplicated_ip"}:
        assert report["code"] == "DRIFT" and report["differences"]
        assert len(agent.requests) == (1 if fault == "phone" else 3)
        assert report["scope"]["compared_actions"] == (0 if fault == "phone" else 132)
    else:
        assert report["outcome"] == "PARTIAL" and report["code"] != "MATCH"
        assert report["scope"]["compared_actions"] == 0
    assert all(r.name in {"topology.observe", "endpoint.batch"} for r in agent.requests)


def test_server_pt_separate_from_scale(bundle):
    """Exercise all listener flags through real JS handlers and FastMCP."""
    service_states = {
        "dns": True,
        "http": True,
        "https": False,
        "smtp": False,
        "pop3": True,
    }
    host = {
        "name": "Server1",
        "model": "Server-PT",
        "type": 9,
        "ports": [],
        "flags": service_states,
    }
    agent = _Engine(bundle, {"devices": {"Server1": host}, "links": []})
    server = create_server(agent, operations=True)
    for service, enabled in service_states.items():
        args = {"name": "Server1", "service": service}
        result = _call(server, "pt_agent_service", args)
        assert result["outcome"] == "COMPLETED" and not result["verified"]
        assert result["value"] == {**args, "enabled": enabled}


@pytest.mark.parametrize(
    "fault", ["port_ip", "port_missing", "port_duplicate", "port_reuse"]
)
def test_link_bindings_require_one_physical_port(canonical, bundle, fault):
    """Allow address decoration but never invent or reuse a physical cable end."""
    plan = project_cp_scale_canonical_stage(
        canonical, CPScaleCanonicalStage.ROUTING_CORE
    )
    data = _fixture(plan)
    if fault == "port_ip":
        data["devices"]["Router4"]["endpoint"] = dict(
            port="Serial1/0", address="10.0.0.1", mask="255.255.255.252"
        )
    agent = _Engine(bundle, data, fault)
    report = _audit(agent, plan)
    assert report["code"] == ("MATCH" if fault == "port_ip" else "INVALID_PORT_BINDING")
    assert not report["verified"] and len(agent.requests) == 1


def test_agent_links_match_native_descriptions(canonical, bundle):
    """Verify the reversed canonical links against JS labels, including HostPorts."""
    agent = _Engine(bundle, _fixture(canonical))
    inventory = agent.dispatch(AgentRequest("topology.observe", {})).value
    assert len(inventory["links"]) == len(canonical.topology.links) == 219
    for edge in canonical.topology.links:
        assert link_matches(inventory, edge.model_dump()), edge


def test_agent_links_accept_every_dotted_netmask_from_describe_port(canonical, bundle):
    """Vary HostPort data only, keeping actual interface names and peers."""
    fixture = _fixture(canonical)
    endpoints = [d for d in fixture["devices"].values() if "endpoint" in d]
    masks = [str(IPv4Network((0, prefix)).netmask) for prefix in range(33)]
    for device, mask in zip(endpoints[:33], masks, strict=True):
        device["endpoint"]["mask"] = mask
    endpoints[33]["endpoint"]["address"] = "0.0.0.0"
    agent = _Engine(bundle, fixture)
    inventory = agent.dispatch(AgentRequest("topology.observe", {})).value
    ports = {d["name"]: d["ports"] for d in inventory["devices"]}
    by_port = {
        (link[f"device_{side}"], link[f"port_{side}"]): link
        for link in inventory["links"]
        for side in ("a", "b")
    }
    for device in endpoints[:34]:
        endpoint = device["endpoint"]
        label = endpoint["port"]
        if endpoint["address"] != "0.0.0.0":
            label += "=" + endpoint["address"] + "/" + endpoint["mask"]
        assert label in ports[device["name"]]
        assert link_matches(inventory, by_port[device["name"], endpoint["port"]])


@pytest.mark.parametrize(
    ("address", "mask", "fields"),
    [
        ("192.0.2.45", "255.255.255.252", ["address"]),
        ("10.0.0.1", "255.255.255.0", ["mask"]),
        ("192.0.2.45", "255.255.255.0", ["address", "mask"]),
        ("0.0.0.0", "255.255.255.0", []),
    ],
)
def test_routed_contradictions_only_use_observed_fields(
    canonical, bundle, address, mask, fields
):
    """Use the assembled JS description, including omission of an unspecified IP."""
    data = _fixture(canonical)
    data["devices"]["Router4"]["endpoint"] = dict(
        port="Serial1/0", address=address, mask=mask
    )
    # An identical port name on a peer must not supply a missing observation.
    data["devices"]["Router0"]["endpoint"] = dict(
        port="Serial1/0", address="10.0.0.2", mask="255.255.255.252"
    )
    action = next(
        a
        for a in canonical.configuration.actions
        if isinstance(a, ConfigureRoutedInterface)
        and a.device_name == "Router4"
        and a.interface == "Serial1/0"
    )
    assert (action.ipv4, action.netmask) == ("10.0.0.1", "255.255.255.252")
    agent = _Engine(bundle, data)
    result = _audit(agent, canonical)
    assert result["verified"] is False
    assert result["scope"] == {
        "observed_fields_only": True,
        "configuration_actions": 445,
        "eligible_actions": 147,
        "compared_actions": 2 if fields else 133,
        "uncompared_actions": 443 if fields else 312,
    }
    if fields:
        assert (result["outcome"], result["code"]) == ("PARTIAL", "DRIFT")
        assert result["differences"] == [
            dict(
                id=action.id,
                name=action.device_name,
                port=action.interface,
                fields=fields,
            )
        ]
        assert [r.name for r in agent.requests] == ["topology.observe"]
    else:
        assert result["code"] == "MATCH" and not result["differences"]
        assert len(agent.requests) == 3


@pytest.mark.parametrize("lost_page", [False, True])
def test_scope_counts_only_compared_action_fields(canonical, bundle, lost_page):
    """Supply six observed router addresses and optionally break the last page."""
    hosts = {"Router4": (1, 5), "Router0": (2, 10), "Router3": (9, 6)}

    class Readback(_Engine):
        def dispatch(self, request):
            reply = super().dispatch(request)
            if request.name == "topology.observe":
                for row in reply.value["devices"]:
                    for i, host in enumerate(hosts.get(row["name"], ())):
                        port = f"Serial1/{i}"
                        index = row["ports"].index(port)
                        row["ports"][index] = f"{port}=10.0.0.{host}/255.255.255.252"
            elif lost_page and len(self.requests) == 3:
                return replace(reply, key=replace(reply.key, seq=42))
            return reply

    agent = Readback(bundle, _fixture(canonical))
    result = _audit(agent, canonical)
    assert len(agent.requests) == 3 and not result["verified"]
    assert result["outcome"] == ("PARTIAL" if lost_page else "COMPLETED")
    assert (result["code"] == "MATCH") is not lost_page
    assert result["other_actions"] == 313
    assert result["scope"]["compared_actions"] == (6 if lost_page else 138)
    assert result["scope"]["uncompared_actions"] == (439 if lost_page else 307)
