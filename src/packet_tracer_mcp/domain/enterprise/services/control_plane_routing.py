"""Dynamic routing planning: domain ownership, OSPFv2 and EIGRP."""

from __future__ import annotations

import ipaddress
from collections import defaultdict

from ..models.configuration import ConfigurationIssueCode, SetEndpointStaticAddress
from ..models.control_plane import (
    ConfigureEigrpIpv4,
    ConfigureOspfv2,
    ControlPlaneCapabilityDimension,
    ControlPlaneIntent,
    ControlPlanePhase,
    ControlPlaneVerificationExpectation,
    ControlPlaneVerificationKind,
    DynamicRoutingIntent,
    DynamicRoutingProtocol,
    RoutingNetwork,
)
from ..models.forwarding import ForwardingWorkloadPolicy
from ..models.link_performance import TrafficFlowIntent
from .control_plane_planning import (
    ExpectedValues,
    PlanningRecord,
    PlanningSources,
    ProtocolPlan,
    interface_of,
    network_of,
    stable_id,
)
from .control_plane_rip import plan_rip_domain
from .control_plane_routing_domain import (
    RoutingDomain,
    RoutingMember,
    resolve_routing_domain,
)

_AdjacencyAction = ConfigureOspfv2 | ConfigureEigrpIpv4


def plan_dynamic_routing(
    intent: ControlPlaneIntent,
    sources: PlanningSources,
    record: PlanningRecord,
    traffic_flows: tuple[TrafficFlowIntent, ...] = (),
    forwarding_target_policy: ForwardingWorkloadPolicy | None = None,
) -> ProtocolPlan:
    """Plan each routing domain and refuse domains that share a device.

    Only RIPv2 attributes behavior to declared traffic flows. OSPFv2 and EIGRP
    keep their pairwise expectations, because no evidence supports the other
    form for them.
    """
    policies = [*intent.routing_domains]
    if intent.routing is not None and intent.routing.id not in {
        item.id for item in policies
    }:
        policies.append(intent.routing)
    plan = ProtocolPlan()
    used_devices: dict[str, str] = {}
    for policy in sorted(policies, key=lambda item: item.id):
        domain = resolve_routing_domain(policy, sources, record)
        domain_plan = (
            plan_rip_domain(
                domain, sources, record, traffic_flows, forwarding_target_policy
            )
            if policy.protocol is DynamicRoutingProtocol.RIPV2
            else _plan_adjacency_domain(domain, record)
        )
        for action in domain_plan.actions:
            if action.device_id in used_devices:
                record.error(
                    ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
                    f"Routing domains {used_devices[action.device_id]!r} and "
                    f"{policy.id!r} overlap on {action.device_id!r}; "
                    "redistribution is outside E9.",
                    policy.id,
                )
            used_devices[action.device_id] = policy.id
        plan.extend(domain_plan)
    return plan


def _plan_adjacency_domain(
    domain: RoutingDomain, record: PlanningRecord
) -> ProtocolPlan:
    """Plan a protocol that forms neighbors and identifies routers."""
    action_by_device: dict[str, _AdjacencyAction] = {}
    for member in domain.members:
        router_id = _router_id(domain.policy, member, record)
        if router_id is None:
            continue
        networks = _advertised_networks(domain.policy, member, record)
        action_by_device[member.device_id] = _process_action(
            domain.policy, member, router_id, networks
        )
    _report_router_id_collisions(action_by_device, record)

    plan = ProtocolPlan(actions=[*action_by_device.values()])
    plan.expectations.extend(
        _process_expectation(domain.policy, action)
        for action in action_by_device.values()
    )
    plan.expectations.extend(_neighbor_expectations(domain, action_by_device))
    for local in action_by_device.values():
        for remote in action_by_device.values():
            if local is remote:
                continue
            plan.expectations.extend(_route_expectations(domain.policy, local, remote))
            plan.expectations.append(_reachability_expectation(domain, local, remote))
    return plan


def _router_id(
    policy: DynamicRoutingIntent, member: RoutingMember, record: PlanningRecord
) -> str | None:
    """Return the declared router ID, or the lowest E5 address."""
    router_id = policy.router_ids.get(member.device_id, "") or str(
        min((ipaddress.ip_address(item.ipv4) for item in member.interfaces), key=int)
    )
    try:
        return str(ipaddress.IPv4Address(router_id))
    except ipaddress.AddressValueError:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
            f"Invalid router ID {router_id!r} for {member.device_id}.",
            member.device_id,
        )
        return None


def _advertised_networks(
    policy: DynamicRoutingIntent, member: RoutingMember, record: PlanningRecord
) -> list[RoutingNetwork]:
    networks: list[RoutingNetwork] = []
    seen: set[tuple[str, str, int | None]] = set()
    for foundation in member.interfaces:
        network = network_of(foundation)
        address = str(network.network_address)
        wildcard = str(ipaddress.IPv4Address(int(network.hostmask)))
        area = (
            policy.area_by_segment.get(foundation.segment_id, 0)
            if policy.protocol is DynamicRoutingProtocol.OSPFV2
            else None
        )
        if (address, wildcard, area) in seen:
            continue
        seen.add((address, wildcard, area))
        networks.append(
            RoutingNetwork(
                network=address,
                wildcard=wildcard,
                area=area,
                segment_id=foundation.segment_id,
                interface=interface_of(foundation),
                source_configuration_action_id=foundation.id,
            )
        )
        record.require("l3_interface", foundation.id)
    networks.sort(
        key=lambda item: (
            int(ipaddress.ip_address(item.network)),
            item.wildcard,
            item.area if item.area is not None else -1,
            item.interface,
        )
    )
    return networks


def _process_action(
    policy: DynamicRoutingIntent,
    member: RoutingMember,
    router_id: str,
    networks: list[RoutingNetwork],
) -> _AdjacencyAction:
    device = member.device
    if policy.protocol is DynamicRoutingProtocol.OSPFV2:
        return ConfigureOspfv2(
            id=stable_id("ospfv2", policy.id, member.device_id, policy.process_id),
            phase=ControlPlanePhase.DYNAMIC_ROUTING,
            device_id=member.device_id,
            device_name=device.name,
            model=device.model,
            site_id=device.site_id,
            required_capability=ControlPlaneCapabilityDimension.OSPFV2_CONFIG,
            process_id=policy.process_id,
            router_id=router_id,
            networks=networks,
            passive_interfaces=member.passive_interfaces,
        )
    return ConfigureEigrpIpv4(
        id=stable_id("eigrp-ipv4", policy.id, member.device_id, policy.eigrp_as_number),
        phase=ControlPlanePhase.DYNAMIC_ROUTING,
        device_id=member.device_id,
        device_name=device.name,
        model=device.model,
        site_id=device.site_id,
        required_capability=ControlPlaneCapabilityDimension.EIGRP_IPV4_CONFIG,
        as_number=policy.eigrp_as_number,
        router_id=router_id,
        networks=networks,
        passive_interfaces=member.passive_interfaces,
    )


def _report_router_id_collisions(
    action_by_device: dict[str, _AdjacencyAction], record: PlanningRecord
) -> None:
    devices_by_router_id: dict[str, list[str]] = defaultdict(list)
    for device_id, action in action_by_device.items():
        devices_by_router_id[action.router_id].append(device_id)
    for router_id, device_ids in sorted(devices_by_router_id.items()):
        if len(device_ids) > 1:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_ROUTER_ID_COLLISION,
                f"Router ID {router_id} is shared by {sorted(device_ids)}.",
                router_id,
            )


def _process_expectation(
    policy: DynamicRoutingIntent, action: _AdjacencyAction
) -> ControlPlaneVerificationExpectation:
    """Expect the process, naming what its registered query cannot show.

    ``show ip ospf neighbor`` is the only registered query that establishes a
    working OSPF process, and it does not print the local router ID. Declaring
    the field unclaimed narrows the claim without raising its evidence limit.
    """
    expected: ExpectedValues = {"protocol": policy.protocol.value}
    unclaimed: list[str] = []
    if policy.protocol is DynamicRoutingProtocol.OSPFV2:
        unclaimed.append("router_id")
    else:
        expected["router_id"] = action.router_id
    return ControlPlaneVerificationExpectation(
        id=stable_id("verify-routing-process", action.id),
        unclaimed_fields=unclaimed,
        kind=ControlPlaneVerificationKind.ROUTING_PROCESS,
        action_id=action.id,
        device_id=action.device_id,
        required_capability=ControlPlaneCapabilityDimension.ROUTING_PROCESS_STATE,
        expected=expected,
        depends_on=[action.id],
    )


def _neighbor_expectations(
    domain: RoutingDomain, action_by_device: dict[str, _AdjacencyAction]
) -> list[ControlPlaneVerificationExpectation]:
    """Expect an adjacency in both directions of every resolved transit."""
    protocol = domain.policy.protocol
    expectations: list[ControlPlaneVerificationExpectation] = []
    for transit in domain.transits:
        for local, peer in (
            (transit.left, transit.right),
            (transit.right, transit.left),
        ):
            action = action_by_device.get(local.device_id)
            if action is None:
                continue
            peer_action = action_by_device.get(peer.device_id)
            dependencies = [action.id]
            if protocol is DynamicRoutingProtocol.EIGRP and peer_action is not None:
                # The PT EIGRP neighbor table exposes the peer address but
                # not its router ID. The typed observer corroborates that
                # field from the peer's applied EIGRP process, so both
                # processes are real prerequisites for the claim.
                dependencies.append(peer_action.id)
            expectations.append(
                ControlPlaneVerificationExpectation(
                    id=stable_id("verify-neighbor", transit.link.id, local.device_id),
                    kind=ControlPlaneVerificationKind.ROUTING_NEIGHBOR,
                    action_id=action.id,
                    device_id=local.device_id,
                    peer_device_id=peer.device_id,
                    source_link_id=transit.link.id,
                    required_capability=(
                        ControlPlaneCapabilityDimension.ROUTING_NEIGHBOR_STATE
                    ),
                    expected={
                        "peer_ipv4": peer.ipv4,
                        "peer_router_id": peer_action.router_id if peer_action else "",
                        "protocol": protocol.value,
                        "adjacent": True,
                    },
                    depends_on=sorted(dependencies),
                )
            )
    return expectations


def _route_expectations(
    policy: DynamicRoutingIntent, local: _AdjacencyAction, remote: _AdjacencyAction
) -> list[ControlPlaneVerificationExpectation]:
    """Expect every network that only the remote process advertises.

    ``show ip route ospf`` reports prefix, length, next hop and interface. It
    shows neither the wildcard nor the segment identity, so OSPF leaves both
    unclaimed.
    """
    local_networks = {item.network for item in local.networks}
    expectations: list[ControlPlaneVerificationExpectation] = []
    for network in remote.networks:
        if network.network in local_networks:
            continue
        expected: ExpectedValues = {
            "network": network.network,
            "prefix_length": _prefix_length_from_wildcard(network.wildcard),
            "protocol": policy.protocol.value,
        }
        unclaimed: list[str] = []
        if policy.protocol is DynamicRoutingProtocol.OSPFV2:
            unclaimed.extend(("wildcard", "segment_id"))
        else:
            expected["wildcard"] = network.wildcard
            expected["segment_id"] = network.segment_id
        expectations.append(
            ControlPlaneVerificationExpectation(
                unclaimed_fields=unclaimed,
                id=stable_id(
                    "verify-route", local.device_id, network.network, network.wildcard
                ),
                kind=ControlPlaneVerificationKind.ROUTE_PRESENT,
                action_id=local.id,
                device_id=local.device_id,
                peer_device_id=remote.device_id,
                required_capability=ControlPlaneCapabilityDimension.ROUTING_ROUTE_STATE,
                expected=expected,
                depends_on=[local.id, remote.id],
            )
        )
    return expectations


def _prefix_length_from_wildcard(wildcard: str) -> int:
    return 32 - int(ipaddress.IPv4Address(wildcard)).bit_count()


def _reachability_expectation(
    domain: RoutingDomain, local: _AdjacencyAction, remote: _AdjacencyAction
) -> ControlPlaneVerificationExpectation:
    """Probe between real endpoints, or a remote LAN interface without them."""
    local_networks = {item.network for item in local.networks}
    local_endpoint = _first_endpoint(domain, local.networks)
    remote_endpoint = _first_endpoint(
        domain,
        [item for item in remote.networks if item.network not in local_networks],
    )
    if local_endpoint is not None and remote_endpoint is not None:
        source_id = local_endpoint.device_id
        destination_id = remote_endpoint.device_id
        destination = remote_endpoint.ipv4
    else:
        source_id = local.device_id
        destination_id = remote.device_id
        destination = _remote_interface_address(domain, remote.device_id)
    return ControlPlaneVerificationExpectation(
        id=stable_id("verify-reachability", source_id, destination_id, destination),
        kind=ControlPlaneVerificationKind.END_TO_END_REACHABILITY,
        action_id=local.id,
        device_id=source_id,
        peer_device_id=destination_id,
        required_capability=ControlPlaneCapabilityDimension.ROUTING_BEHAVIOR,
        expected={
            "destination_ipv4": destination,
            "reachable": True,
            "protocol": domain.policy.protocol.value,
        },
        depends_on=sorted([local.id, remote.id]),
    )


def _first_endpoint(
    domain: RoutingDomain, networks: list[RoutingNetwork]
) -> SetEndpointStaticAddress | None:
    return min(
        (
            endpoint
            for network in networks
            for endpoint in domain.static_endpoints_by_segment.get(
                network.segment_id, []
            )
        ),
        key=lambda item: (item.device_id, item.id),
        default=None,
    )


def _remote_interface_address(domain: RoutingDomain, device_id: str) -> str:
    """Prefer an interface that carries no adjacency, in action ID order."""
    interfaces = sorted(domain.l3_by_device[device_id], key=lambda item: item.id)
    return next(
        (item.ipv4 for item in interfaces if item.id not in domain.transit_action_ids),
        interfaces[0].ipv4,
    )
