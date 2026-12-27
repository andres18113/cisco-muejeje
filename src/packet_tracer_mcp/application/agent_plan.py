"""Read-only comparison of the physical and endpoint subset of a compiled plan."""

from collections import Counter
from dataclasses import asdict
from ipaddress import IPv4Address, IPv4Network

from ..domain.enterprise.models.configuration import (
    ConfigurationPlan,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ..domain.enterprise.services.configuration_compiler import (
    configuration_plan_semantic_hash,
)
from ..domain.enterprise.services.topology_identity import compute_topology_hashes
from ..domain.models.plans import TopologyPlan
from .agent_device import _inventory
from .agent_scale import _bound, observe_endpoints
from .ports.endpoint_page import valid_targets
from .ports.packet_tracer_agent import AgentError, AgentRequest, PacketTracerAgent

_Endpoint = SetEndpointDhcp | SetEndpointStaticAddress


def _edge(a: str, pa: str, b: str, pb: str) -> tuple:
    return tuple(sorted(((a, pa), (b, pb))))


def _plan_endpoints(plan: TopologyPlan, config: ConfigurationPlan) -> list[_Endpoint]:
    indexed = {d.id: d.name for d in plan.devices}
    if (
        not plan.is_valid
        or not plan.id
        or not indexed
        or "" in indexed
        or len(indexed) != len(plan.devices)
        or len(set(indexed.values())) != len(indexed)
        or plan.hash_schema_version != "2"
        or config.source_topology_hash_schema != "physical-topology-v2"
        or plan.id != config.source_topology_id
        or plan.physical_topology_hash != config.source_topology_hash
        or plan.physical_topology_hash
        != compute_topology_hashes(plan).physical_topology_hash
        or config.semantic_hash != configuration_plan_semantic_hash(config)
        or any(
            indexed.get(e.device_a_id) != e.device_a
            or indexed.get(e.device_b_id) != e.device_b
            for e in plan.links
        )
        or any(
            not a.id or indexed.get(a.device_id) != a.device_name
            for a in config.actions
        )
        or len({a.id for a in config.actions}) != len(config.actions)
    ):
        raise AgentError("UNBOUND_PLAN")
    endpoints = [a for a in config.actions if isinstance(a, _Endpoint)]
    for a in endpoints:
        if isinstance(a, SetEndpointDhcp):
            network = IPv4Network((a.network, a.prefix))
            if str(network.netmask) != a.netmask:
                raise AgentError("INVALID_PLAN")
    return endpoints


def _physical_differences(plan: TopologyPlan, value: object) -> list[dict]:
    devices, links = _inventory(value)
    # describePort may append "=IPv4/subnet mask" to an interface label.
    available = set()
    for name, device in devices.items():
        for raw in device["ports"]:
            label = raw.partition("=")[0]
            if not label.strip() or (name, label) in available:
                raise AgentError("INVALID_PORT_BINDING")
            available.add((name, label))
    for link in links:
        if link["device_b"] is None:
            continue
        for end in ("a", "b"):
            key = link[f"device_{end}"], link[f"port_{end}"]
            if key not in available:
                raise AgentError("INVALID_PORT_BINDING")
            available.remove(key)
    observed = {name: d["model"] for name, d in devices.items() if d["type"] != 45}
    expected = {d.name: d.model for d in plan.devices}
    changes = [
        {
            "device": name,
            "expected_model": expected.get(name),
            "observed_model": observed.get(name),
        }
        for name in sorted(observed.keys() | expected.keys())
        if observed.get(name) != expected.get(name)
    ]
    planned = Counter(
        _edge(e.device_a, e.port_a, e.device_b, e.port_b) for e in plan.links
    )
    actual = Counter(
        _edge(e["device_a"], e["port_a"], e["device_b"], e["port_b"])
        for e in links
        if e["device_b"] is not None
    )
    for kind, edges in (
        ("missing", planned - actual),
        ("unexpected", actual - planned),
    ):
        changes.extend({"cable": kind, "ends": edge} for edge in edges.elements())
    return changes


def _differences(action: _Endpoint, row: dict) -> list[str]:
    expected = {
        "mask": action.netmask,
        "gateway": action.gateway,
        "dhcp": isinstance(action, SetEndpointDhcp),
    }
    if action.dns_server:
        expected["dns"] = action.dns_server
    if isinstance(action, SetEndpointStaticAddress):
        expected["address"] = action.ipv4
    fields = [key for key, value in expected.items() if row[key] != value]
    if isinstance(action, SetEndpointDhcp):
        network = IPv4Network((action.network, action.prefix))
        ip = IPv4Address(row["address"])
        if (
            ip not in network
            or ip in (network.network_address, network.broadcast_address)
            or str(ip) == action.gateway
        ):
            fields.append("address")
    return fields


def reconcile_plan(
    agent: PacketTracerAgent, topology: TopologyPlan, configuration: ConfigurationPlan
) -> dict:
    """Compare one compiled stage against ordered, same-session reads.

    Results describe separate snapshots. MATCH does not authorize a mutation
    or certify the deployment. Single-ended antenna signals and simulator
    power distribution devices are outside the cable-end comparison. Cable types are unobserved.
    """
    evidence: list[dict] = []
    differences: list[dict] = []
    report = {
        "verified": False,
        "evidence": evidence,
        "differences": differences,
        "devices": len(topology.devices),
        "links": len(topology.links),
    }

    def result(outcome: str, code: str) -> dict:
        return {**report, "outcome": outcome, "code": code}

    try:
        endpoints = _plan_endpoints(topology, configuration)
    except AgentError as error:
        return result("NOT_SUBMITTED", error.code)
    except ValueError:
        return result("NOT_SUBMITTED", "INVALID_PLAN")
    targets = [{"name": a.device_name, "port": a.interface} for a in endpoints]
    if targets and not valid_targets(targets, 1024):
        return result("NOT_SUBMITTED", "INVALID_TARGETS")
    report.update(
        physical_hash=topology.physical_topology_hash,
        configuration_hash=configuration.semantic_hash,
        endpoints=len(targets),
        other_actions=len(configuration.actions) - len(targets),
    )

    try:
        identity = agent.identity()
        if "topology.observe" not in identity.capabilities or (
            targets and "endpoint.batch" not in identity.capabilities
        ):
            return result("NOT_SUBMITTED", "UNSUPPORTED_OPERATION")
        reply = agent.dispatch(AgentRequest("topology.observe", {}))
        if not _bound(reply, identity, []):
            return result("UNKNOWN", "UNBOUND_RECEIPT")
        evidence.append(
            {
                **asdict(reply.key),
                "build": identity.build,
                "module": identity.module,
                "version": identity.version,
                "pt": identity.pt,
                "outcome": reply.outcome,
                "started": reply.started,
                "code": reply.code,
            }
        )
        if reply.outcome != "COMPLETED":
            return result(reply.outcome, reply.code)
        if reply.started is not True or reply.code != "OK":
            return result("UNKNOWN", "INVALID_READBACK")
        differences.extend(_physical_differences(topology, reply.value))
    except AgentError as error:
        return result("UNKNOWN" if evidence else "NOT_SUBMITTED", error.code)
    if differences:
        return result("PARTIAL" if targets else "COMPLETED", "DRIFT")
    if targets:
        sweep = observe_endpoints(agent, targets)
        for page in sweep["pages"]:
            if (
                any(
                    page[k] != evidence[0][k]
                    for k in ("session", "build", "module", "version", "pt")
                )
                or page["seq"] != evidence[-1]["seq"] + 1
                or page["op"] == reply.key.op
            ):
                return result("PARTIAL", "UNBOUND_RECEIPT")
            evidence.append(page)
        if sweep["outcome"] != "COMPLETED":
            return result("PARTIAL", sweep["code"])
        readings = list(zip(endpoints, sweep["results"], strict=True))
        addresses = Counter((a.segment_id, item["address"]) for a, item in readings)
        for action, row in readings:
            fields = _differences(action, row)
            if addresses[(action.segment_id, row["address"])] > 1:
                fields.append("duplicate_address")
            if fields:
                differences.append(
                    {
                        "id": action.id,
                        "name": action.device_name,
                        "port": action.interface,
                        "fields": fields,
                    }
                )
    return result("COMPLETED", "DRIFT" if differences else "MATCH")
