"""E4 and E5 foundations of one dynamic routing domain."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from ...models.plans import DevicePlan, LinkPlan
from ..models.configuration import ConfigurationIssueCode, SetEndpointStaticAddress
from ..models.control_plane import DynamicRoutingIntent
from .control_plane_planning import (
    L3_ACTIONS,
    L3Action,
    PlanningRecord,
    PlanningSources,
    interface_of,
    network_of,
)


@dataclass(frozen=True)
class RoutingMember:
    """One routing device with its ordered E5 interfaces."""

    device_id: str
    device: DevicePlan
    interfaces: list[L3Action]
    passive_interfaces: list[str]


@dataclass(frozen=True)
class RoutingTransit:
    """One E4 link whose two exact ports share an E5 network."""

    link: LinkPlan
    left: L3Action
    right: L3Action


@dataclass(frozen=True)
class RoutingDomain:
    """Everything a routing protocol may use to plan one policy."""

    policy: DynamicRoutingIntent
    members: list[RoutingMember]
    transits: list[RoutingTransit]
    l3_by_device: dict[str, list[L3Action]]
    static_endpoints_by_segment: dict[str, list[SetEndpointStaticAddress]]
    transit_action_ids: set[str]


def resolve_routing_domain(
    policy: DynamicRoutingIntent,
    sources: PlanningSources,
    record: PlanningRecord,
) -> RoutingDomain:
    """Bind a routing policy to exact devices, interfaces and transit links."""
    l3_by_device, static_endpoints = _index_site_addresses(policy, sources)
    selected = sorted(set(policy.device_ids or l3_by_device))
    for device_id in selected:
        if device_id not in sources.devices or device_id not in l3_by_device:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_ROUTING_FOUNDATION_MISSING,
                f"Routing device {device_id!r} lacks E4/E5 L3 identity.",
                device_id,
            )
    transits = _resolve_transits(policy, selected, l3_by_device, sources, record)
    transit_action_ids = {
        action.id for transit in transits for action in (transit.left, transit.right)
    }
    return RoutingDomain(
        policy=policy,
        members=_resolve_members(
            policy, selected, l3_by_device, transit_action_ids, sources
        ),
        transits=transits,
        l3_by_device=l3_by_device,
        static_endpoints_by_segment=static_endpoints,
        transit_action_ids=transit_action_ids,
    )


def representative_static_endpoint_for_routing_device(
    device_id: str,
    action_by_device: Collection[str],
    l3_by_device: Mapping[str, Sequence[L3Action]],
    static_endpoints_by_segment: Mapping[str, Sequence[SetEndpointStaticAddress]],
) -> SetEndpointStaticAddress | None:
    """Select the deterministic static LAN endpoint for one routing device."""
    if device_id not in action_by_device:
        return None
    segments = sorted(
        {
            getattr(item, "segment_id", "")
            for item in l3_by_device.get(device_id, [])
            if getattr(item, "segment_id", "")
        }
    )
    for segment_id in segments:
        endpoints = sorted(
            static_endpoints_by_segment.get(segment_id, []),
            key=lambda item: (item.device_id, item.id),
        )
        if endpoints:
            return endpoints[0]
    return None


def _index_site_addresses(
    policy: DynamicRoutingIntent, sources: PlanningSources
) -> tuple[dict[str, list[L3Action]], dict[str, list[SetEndpointStaticAddress]]]:
    l3_by_device: dict[str, list[L3Action]] = defaultdict(list)
    endpoints: dict[str, list[SetEndpointStaticAddress]] = defaultdict(list)
    for action in sources.configuration.actions:
        if isinstance(action, L3_ACTIONS):
            if sources.in_site(action.device_id, policy.site_id):
                l3_by_device[action.device_id].append(action)
        elif isinstance(action, SetEndpointStaticAddress):
            if sources.in_site(action.device_id, policy.site_id):
                endpoints[action.segment_id].append(action)
    return dict(l3_by_device), dict(endpoints)


def _resolve_transits(
    policy: DynamicRoutingIntent,
    selected: list[str],
    l3_by_device: dict[str, list[L3Action]],
    sources: PlanningSources,
    record: PlanningRecord,
) -> list[RoutingTransit]:
    """Accept only declared links with one shared network on both exact ports."""
    if len(selected) > 1 and not policy.transit_link_ids:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_TRANSIT_L3_MISSING,
            "Multi-device dynamic routing requires explicit E4 transit_link_ids.",
            policy.id,
        )
    transits: list[RoutingTransit] = []
    for link_id in sorted(set(policy.transit_link_ids)):
        link = sources.links.get(link_id)
        if link is None:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_LINK_MISSING,
                f"Routing transit link {link_id!r} is absent from E4.",
                link_id,
            )
            continue
        a_id, b_id = sources.link_devices(link)
        left = _l3_on_interface(l3_by_device.get(a_id, []), link.port_a)
        right = _l3_on_interface(l3_by_device.get(b_id, []), link.port_b)
        if left is None or right is None:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_TRANSIT_L3_MISSING,
                f"Transit {link_id} requires E5 L3 identities on both exact E4 ports.",
                link_id,
            )
            continue
        if network_of(left) != network_of(right):
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_TRANSIT_SUBNET_MISMATCH,
                f"Transit {link_id} E5 endpoints are in different IPv4 networks.",
                link_id,
            )
            continue
        transits.append(RoutingTransit(link, left, right))
        record.require("link", link.id)
    return transits


def _l3_on_interface(actions: list[L3Action], interface: str) -> L3Action | None:
    return min(
        (item for item in actions if interface_of(item) == interface),
        key=lambda item: item.id,
        default=None,
    )


def _resolve_members(
    policy: DynamicRoutingIntent,
    selected: list[str],
    l3_by_device: dict[str, list[L3Action]],
    transit_action_ids: set[str],
    sources: PlanningSources,
) -> list[RoutingMember]:
    """Order interfaces by address and keep every non-transit one passive."""
    passive_segments = set(policy.passive_segment_ids)
    members: list[RoutingMember] = []
    for device_id in selected:
        device = sources.devices.get(device_id)
        interfaces = sorted(
            l3_by_device.get(device_id, []),
            key=lambda item: (
                network_of(item).network_address,
                interface_of(item),
                item.id,
            ),
        )
        if device is None or not interfaces:
            continue
        passive = sorted(
            {
                interface_of(item)
                for item in interfaces
                if item.id not in transit_action_ids
                or item.segment_id in passive_segments
            }
        )
        members.append(RoutingMember(device_id, device, interfaces, passive))
    return members
