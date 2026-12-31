"""Read-only comparison of the physical and endpoint subset of a compiled plan."""

from collections import Counter
from dataclasses import asdict
from ipaddress import IPv4Address, IPv4Network

from ..domain.catalog.agent_devices import QUALIFIED_AGENT_TYPES
from ..domain.enterprise.models.configuration import (
    ConfigurationPlan,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ..domain.enterprise.services.configuration_compiler import (
    configuration_plan_semantic_hash,
)
from ..domain.enterprise.services.control_plane_planning import (
    L3_ACTIONS,
    interface_of,
)
from ..domain.enterprise.services.topology_identity import compute_topology_hashes
from ..domain.models.plans import TopologyPlan
from .agent_link import observed_topology, serial_pair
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
    for edge in plan.links:
        serial_pair(edge.port_a, edge.port_b, edge.cable)
    endpoints = [a for a in config.actions if isinstance(a, _Endpoint)]
    for a in endpoints:
        if isinstance(a, SetEndpointDhcp):
            network = IPv4Network((a.network, a.prefix))
            if str(network.netmask) != a.netmask:
                raise AgentError("INVALID_PLAN")
    return endpoints


def _physical_differences(
    plan: TopologyPlan, config: ConfigurationPlan, value: object
) -> tuple[list[dict], int]:
    devices, links, addressed = observed_topology(value)
    for device in devices.values():
        if device["type"] == 45 and (
            device["model"] != "Power Distribution Device" or device["ports"]
        ):
            raise AgentError("INVALID_DEVICE")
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
    for name, model in expected.items():
        native = QUALIFIED_AGENT_TYPES.get(model)
        if (
            native is not None
            and observed.get(name) == model
            and devices[name]["type"] != native
        ):
            changes.append(
                {
                    "device": name,
                    "expected_type": native,
                    "observed_type": devices[name]["type"],
                }
            )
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
    if changes:
        return changes, 0
    compared = 0
    # Report contradictions only. A missing suffix gives no L3 evidence.
    for action in config.actions:
        if not isinstance(action, L3_ACTIONS):
            continue
        interface = interface_of(action)
        suffix = addressed.get((action.device_name, interface))
        if suffix is None:
            continue
        compared += 1
        address, _, mask = suffix.partition("/")
        fields = []
        if address != action.ipv4:
            fields.append("address")
        if mask != action.netmask:
            fields.append("mask")
        if fields:
            changes.append(
                {
                    "id": action.id,
                    "name": action.device_name,
                    "port": interface,
                    "fields": fields,
                }
            )
    return changes, compared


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
    power distribution devices are outside the cable-end comparison. The
    observation exposes neither cable media nor DCE/DTE roles. Port order
    is not evidence of serial clock direction.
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

    eligible: int | None = None
    compared = 0

    def result(outcome: str, code: str) -> dict:
        if eligible is not None:
            total = len(configuration.actions)
            report["scope"] = {
                "observed_fields_only": True,
                "configuration_actions": total,
                "eligible_actions": eligible,
                "compared_actions": compared,
                "uncompared_actions": total - compared,
            }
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
    eligible = len(targets) + sum(
        isinstance(a, L3_ACTIONS) for a in configuration.actions
    )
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
        changes, compared = _physical_differences(topology, configuration, reply.value)
        differences.extend(changes)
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
        # 0.0.0.0 means no address, so it cannot conflict with another client.
        addresses = Counter(
            (a.segment_id, item["address"])
            for a, item in readings
            if item["address"] != "0.0.0.0"
        )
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
        compared += len(readings)
    return result("COMPLETED", "DRIFT" if differences else "MATCH")
