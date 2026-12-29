"""RIPv2 planning, including behavior attributed to declared traffic flows."""

from __future__ import annotations

import ipaddress
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import cast

from ..models.configuration import ConfigurationIssueCode
from ..models.control_plane import (
    ConfigureRipv2,
    ControlPlaneCapabilityDimension,
    ControlPlanePhase,
    ControlPlaneVerificationExpectation,
    ControlPlaneVerificationKind,
    DynamicRoutingProtocol,
    RipNetwork,
)
from ..models.forwarding import ForwardingEndpointSelection, ForwardingWorkloadPolicy
from ..models.link_performance import TrafficFlowIntent
from ..models.verification import PrerequisiteKind, VerificationPrerequisite
from .control_plane_planning import (
    L3Action,
    PlanningRecord,
    PlanningSources,
    ProtocolPlan,
    interface_of,
    network_of,
    stable_id,
)
from .control_plane_routing_domain import (
    RoutingDomain,
    RoutingMember,
    representative_static_endpoint_for_routing_device,
)
from .forwarding_target import select_forwarding_workload

RouteEntry = tuple[str, str, int]


@dataclass(frozen=True)
class _FlowDestination:
    """The compiled address or selected E5 workload that a flow must reach."""

    ipv4: str = ""
    workload: ForwardingEndpointSelection | None = None

    @property
    def identity(self) -> str:
        if self.workload is not None:
            return self.workload.configuration_action_id
        return self.ipv4

    @property
    def label(self) -> str:
        if self.workload is not None:
            return f"{self.workload.network}/{self.workload.prefix_length}"
        return self.ipv4

    def route_in(self, routes: Iterable[RouteEntry]) -> str | None:
        if self.workload is not None:
            return route_for_network(
                routes, self.workload.network, self.workload.prefix_length
            )
        return route_for_destination(routes, self.ipv4)


def plan_rip_domain(
    domain: RoutingDomain,
    sources: PlanningSources,
    record: PlanningRecord,
    traffic_flows: tuple[TrafficFlowIntent, ...],
    forwarding_target_policy: ForwardingWorkloadPolicy | None,
) -> ProtocolPlan:
    """Plan configuration, learned routes and only the requested behavior.

    Without declared flows the plan claims configuration and learned routes,
    never end-to-end reachability.
    """
    # RIP has no router ID, so none is derived or checked for collisions.
    action_by_device: dict[str, ConfigureRipv2] = {}
    for member in domain.members:
        action = _rip_action(domain, member, record)
        if action is not None:
            action_by_device[member.device_id] = action
    routes, routes_by_device = _learned_routes(domain, action_by_device)
    plan = ProtocolPlan(actions=[*action_by_device.values()])
    plan.expectations.extend(
        _process_expectation(action) for action in action_by_device.values()
    )
    plan.expectations.extend(routes)
    if traffic_flows:
        planner = _FlowPlanner(
            domain, sources, record, action_by_device, routes_by_device
        )
        plan.expectations.extend(planner.plan(traffic_flows, forwarding_target_policy))
    return plan


def classful_network(network: ipaddress.IPv4Network) -> str | None:
    """Return the classful network that an IOS RIP statement needs.

    RIP statements carry no mask: IOS derives it from the address class.
    Subnets of one class therefore collapse into a single statement, which is
    why 150.1.1.0/24 and 150.1.100.0/30 share ``network 150.1.0.0``. Return
    None for an address outside every class that RIP can state.
    """
    first = int(network.network_address) >> 24
    if 1 <= first <= 126:
        length = 8
    elif 128 <= first <= 191:
        length = 16
    elif 192 <= first <= 223:
        length = 24
    else:
        return None
    prefix = int(network.network_address) >> (32 - length) << (32 - length)
    return str(ipaddress.IPv4Network((prefix, length)).network_address)


def route_for_destination(
    routes: Iterable[RouteEntry], destination_ipv4: str
) -> str | None:
    """Return the route expectation whose prefix really contains an address.

    The most specific containing prefix wins, as it does when forwarding.
    """
    try:
        address = ipaddress.ip_address(destination_ipv4)
    except ValueError:
        return None
    return _most_specific(routes, lambda candidate: address in candidate)


def route_for_network(
    routes: Iterable[RouteEntry], network: str, prefix_length: int
) -> str | None:
    """Return the most-specific compiled route covering the selected E5 LAN."""
    try:
        target = _parse_network(network, prefix_length, strict=True)
    except ValueError:
        return None
    return _most_specific(routes, target.subnet_of)


def _most_specific(
    routes: Iterable[RouteEntry],
    covers: Callable[[ipaddress.IPv4Network], bool],
) -> str | None:
    best: tuple[int, str] | None = None
    for expectation_id, network, prefix_length in routes:
        try:
            candidate = _parse_network(network, prefix_length, strict=False)
        except ValueError:
            continue
        if covers(candidate) and (best is None or candidate.prefixlen > best[0]):
            best = (candidate.prefixlen, expectation_id)
    return None if best is None else best[1]


def _parse_network(
    network: str, prefix_length: int, *, strict: bool
) -> ipaddress.IPv4Network:
    # Compiled route prefixes come from E5 fields declared as IPv4.
    parsed = ipaddress.ip_network(f"{network}/{prefix_length}", strict=strict)
    return cast(ipaddress.IPv4Network, parsed)


def _rip_action(
    domain: RoutingDomain, member: RoutingMember, record: PlanningRecord
) -> ConfigureRipv2 | None:
    """Collapse a device's L3 identities into classful statements."""
    foundations_by_network: dict[str, list[L3Action]] = defaultdict(list)
    for foundation in member.interfaces:
        classful = classful_network(network_of(foundation))
        if classful is None:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_ROUTING_FOUNDATION_MISSING,
                f"{interface_of(foundation)} on {member.device_id} has no classful "
                "RIP network statement.",
                foundation.id,
            )
            continue
        foundations_by_network[classful].append(foundation)
    if not foundations_by_network:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_ROUTING_FOUNDATION_MISSING,
            f"RIPv2 device {member.device_id!r} compiled no network statement.",
            member.device_id,
        )
        return None
    for foundations in foundations_by_network.values():
        for foundation in foundations:
            record.require("l3_interface", foundation.id)
    return ConfigureRipv2(
        id=stable_id("ripv2", domain.policy.id, member.device_id),
        phase=ControlPlanePhase.DYNAMIC_ROUTING,
        device_id=member.device_id,
        device_name=member.device.name,
        model=member.device.model,
        site_id=member.device.site_id,
        required_capability=ControlPlaneCapabilityDimension.RIPV2_CONFIG,
        networks=[
            RipNetwork(
                network=classful,
                source_segment_ids=sorted(
                    {item.segment_id for item in foundations_by_network[classful]}
                ),
                source_configuration_action_ids=sorted(
                    {item.id for item in foundations_by_network[classful]}
                ),
            )
            for classful in sorted(
                foundations_by_network,
                key=lambda item: int(ipaddress.IPv4Address(item)),
            )
        ],
        passive_interfaces=member.passive_interfaces,
    )


def _process_expectation(
    action: ConfigureRipv2,
) -> ControlPlaneVerificationExpectation:
    """Expect the intended configuration state, not learned behavior."""
    return ControlPlaneVerificationExpectation(
        id=stable_id("verify-rip-process", action.id),
        kind=ControlPlaneVerificationKind.ROUTING_PROCESS,
        action_id=action.id,
        device_id=action.device_id,
        required_capability=ControlPlaneCapabilityDimension.ROUTING_PROCESS_STATE,
        expected={
            "protocol": DynamicRoutingProtocol.RIPV2.value,
            "version_send": action.version,
            "version_recv": action.version,
            "auto_summary": not action.no_auto_summary,
            "networks": [item.network for item in action.networks],
            "passive_interfaces": list(action.passive_interfaces),
        },
        depends_on=[action.id],
    )


def _learned_routes(
    domain: RoutingDomain, action_by_device: dict[str, ConfigureRipv2]
) -> tuple[list[ControlPlaneVerificationExpectation], dict[str, list[RouteEntry]]]:
    """Expect each remote E5 prefix once per device.

    Prefixes come from E5 because a RIP statement is classful and does not
    know the real mask. Connected prefixes are excluded: they can never prove
    learning. The peer that contributes a prefix is not part of the claim, so
    a prefix offered by several peers still yields one expectation.
    """
    connected = {
        device_id: {network_of(item) for item in domain.l3_by_device[device_id]}
        for device_id in action_by_device
    }
    expectations: list[ControlPlaneVerificationExpectation] = []
    routes_by_device: dict[str, list[RouteEntry]] = defaultdict(list)
    for local_id, local_action in action_by_device.items():
        contributors: dict[ipaddress.IPv4Network, str] = {}
        for remote_id in action_by_device:
            for network in connected[remote_id] - connected[local_id]:
                contributors.setdefault(network, remote_id)
        for network, remote_id in sorted(
            contributors.items(),
            key=lambda item: (item[0].network_address, item[0].prefixlen),
        ):
            address = str(network.network_address)
            route_id = stable_id(
                "verify-rip-route", local_id, address, network.prefixlen
            )
            routes_by_device[local_id].append((route_id, address, network.prefixlen))
            expectations.append(
                ControlPlaneVerificationExpectation(
                    id=route_id,
                    kind=ControlPlaneVerificationKind.ROUTE_PRESENT,
                    action_id=local_action.id,
                    device_id=local_id,
                    peer_device_id=remote_id,
                    required_capability=(
                        ControlPlaneCapabilityDimension.ROUTING_ROUTE_STATE
                    ),
                    expected={
                        "network": address,
                        "prefix_length": network.prefixlen,
                        "protocol": DynamicRoutingProtocol.RIPV2.value,
                    },
                    depends_on=sorted(
                        [local_action.id, action_by_device[remote_id].id]
                    ),
                )
            )
    return expectations, routes_by_device


@dataclass(frozen=True)
class _FlowPlanner:
    """Attribute reachability to declared flows by semantic identity.

    A flow resolves to one source router, one destination router, an E5
    destination and the compiled route to it on every device the flow declares.
    A route the flow does not use is not its prerequisite, and intermediate
    devices are never inferred from adjacency. A route prerequisite is not
    forwarding evidence: only the flow's own typed ping satisfies it.
    """

    domain: RoutingDomain
    sources: PlanningSources
    record: PlanningRecord
    action_by_device: dict[str, ConfigureRipv2]
    routes_by_device: dict[str, list[RouteEntry]]

    def plan(
        self,
        flows: Iterable[TrafficFlowIntent],
        target_policy: ForwardingWorkloadPolicy | None,
    ) -> list[ControlPlaneVerificationExpectation]:
        """Return one expectation per attributable flow, in flow ID order."""
        expectations: list[ControlPlaneVerificationExpectation] = []
        for flow in sorted(flows, key=lambda item: item.id):
            endpoints = self._resolve_routers(flow)
            if endpoints is None:
                continue
            source_id, target_id = endpoints
            destination = self._resolve_destination(flow, target_id, target_policy)
            if destination is None:
                continue
            prerequisites = self._route_prerequisites(flow, source_id, destination)
            if prerequisites is None:
                continue
            expectations.append(
                self._expectation(
                    flow, source_id, target_id, destination, prerequisites
                )
            )
        return expectations

    def _resolve_routers(self, flow: TrafficFlowIntent) -> tuple[str, str] | None:
        sources = self._routers_at(flow.source_site_id)
        targets = self._routers_at(flow.destination_site_id)
        if len(sources) != 1 or len(targets) != 1:
            self.record.error(
                ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
                f"Traffic flow {flow.id!r} resolves to {len(sources)} source and "
                f"{len(targets)} destination routing devices; exactly one of "
                "each is required to attribute behaviour.",
                flow.id,
            )
            return None
        return sources[0], targets[0]

    def _routers_at(self, site_id: str) -> list[str]:
        if not site_id:
            return []
        return [
            member.device_id
            for member in self.domain.members
            if member.device_id in self.action_by_device
            and member.device.site_id == site_id
        ]

    def _resolve_destination(
        self,
        flow: TrafficFlowIntent,
        target_id: str,
        target_policy: ForwardingWorkloadPolicy | None,
    ) -> _FlowDestination | None:
        """Use the explicit workload policy, or a stable address at the site."""
        if target_policy is None:
            return self._compiled_destination(flow, target_id)
        try:
            workload = select_forwarding_workload(
                self.sources.topology,
                self.sources.configuration,
                policy=target_policy,
                site_id=flow.destination_site_id,
                routing_device_id=target_id,
            )
        except ValueError as exc:
            self.record.error(
                ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
                f"Traffic flow {flow.id!r} forwarding target is invalid: {exc}",
                flow.id,
            )
            return None
        self.record.require(
            "endpoint_address",
            workload.configuration_action_id,
            self.sources.configuration.semantic_hash,
        )
        return _FlowDestination(workload=workload)

    def _compiled_destination(
        self, flow: TrafficFlowIntent, target_id: str
    ) -> _FlowDestination | None:
        """Prefer a static host, which proves the path beyond the site edge."""
        endpoint = representative_static_endpoint_for_routing_device(
            target_id,
            self.action_by_device,
            self.domain.l3_by_device,
            self.domain.static_endpoints_by_segment,
        )
        if endpoint is not None:
            return _FlowDestination(ipv4=endpoint.ipv4)
        identities = self.domain.l3_by_device.get(target_id, [])
        if not identities:
            self.record.error(
                ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
                f"Traffic flow {flow.id!r} has no compiled L3 identity at "
                f"{flow.destination_site_id!r} to address.",
                flow.id,
            )
            return None
        return _FlowDestination(ipv4=min(identities, key=lambda item: item.id).ipv4)

    def _route_prerequisites(
        self, flow: TrafficFlowIntent, source_id: str, destination: _FlowDestination
    ) -> list[VerificationPrerequisite] | None:
        """Require the same destination prefix on every declared hop."""
        required = [source_id]
        for link_id in flow.explicit_link_ids:
            link = self.sources.links.get(link_id)
            if link is None:
                continue
            for device_id in (link.device_a_id, link.device_b_id):
                if device_id in self.action_by_device and device_id not in required:
                    required.append(device_id)
        prerequisites: list[VerificationPrerequisite] = []
        missing: list[str] = []
        for device_id in required:
            route_id = destination.route_in(self.routes_by_device.get(device_id, ()))
            if route_id is None:
                missing.append(device_id)
                continue
            prerequisites.append(
                VerificationPrerequisite(
                    kind=PrerequisiteKind.VERIFICATION_VERIFIED,
                    reference_id=route_id,
                )
            )
        if missing:
            # Refuse the flow instead of attributing it to an unrelated route.
            self.record.error(
                ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
                f"Traffic flow {flow.id!r} has no compiled route to "
                f"{destination.label} on {', '.join(sorted(missing))}.",
                flow.id,
            )
            return None
        return prerequisites

    def _expectation(
        self,
        flow: TrafficFlowIntent,
        source_id: str,
        target_id: str,
        destination: _FlowDestination,
        prerequisites: list[VerificationPrerequisite],
    ) -> ControlPlaneVerificationExpectation:
        source_action_id = self.action_by_device[source_id].id
        address: dict[str, str] = (
            {}
            if destination.workload is not None
            else {"destination_ipv4": destination.ipv4}
        )
        return ControlPlaneVerificationExpectation(
            id=stable_id("verify-flow-reachability", flow.id, destination.identity),
            kind=ControlPlaneVerificationKind.END_TO_END_REACHABILITY,
            action_id=source_action_id,
            device_id=source_id,
            peer_device_id=target_id,
            # Provenance, not an observable claim. See
            # ControlPlaneVerificationExpectation.source_traffic_flow_id.
            source_traffic_flow_id=flow.id,
            forwarding_endpoint=destination.workload,
            required_capability=ControlPlaneCapabilityDimension.ROUTING_BEHAVIOR,
            expected={
                **address,
                "reachable": True,
                "protocol": DynamicRoutingProtocol.RIPV2.value,
            },
            depends_on=sorted({source_action_id, self.action_by_device[target_id].id}),
            verification_prerequisites=prerequisites,
        )
