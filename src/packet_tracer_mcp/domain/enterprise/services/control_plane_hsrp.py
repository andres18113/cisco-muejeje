"""First-hop redundancy planning for the Enterprise control plane."""

from __future__ import annotations

import ipaddress
from collections import defaultdict
from dataclasses import dataclass

from ...models.plans import DevicePlan
from ..models.configuration import (
    ConfigurationIssueCode,
    ConfigurationPlan,
    ConfigureDhcpPool,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ..models.control_plane import (
    ConfigureHsrp,
    ControlPlaneCapabilityDimension,
    ControlPlaneIntent,
    ControlPlanePhase,
    ControlPlaneVerificationExpectation,
    ControlPlaneVerificationKind,
    FirstHopRedundancyIntent,
)
from .control_plane_planning import (
    L3_ACTIONS,
    L3Action,
    PlanningRecord,
    PlanningSources,
    ProtocolPlan,
    allocate_numbers,
    interface_of,
    network_of,
    stable_id,
)


@dataclass(frozen=True)
class _SegmentAddresses:
    """E5 address facts that constrain a virtual gateway."""

    l3_by_segment: dict[str, list[L3Action]]
    gateways_by_segment: dict[str, set[str]]
    static_endpoints_by_segment: dict[str, list[SetEndpointStaticAddress]]
    action_by_ipv4: dict[str, str]


@dataclass(frozen=True)
class _Group:
    """One admitted redundancy group and its deterministic election."""

    policy: FirstHopRedundancyIntent
    number: int
    virtual_ipv4: str
    foundations: dict[str, L3Action]
    priorities: dict[str, int]
    role_order: list[str]
    preferred_active: str

    def expected_role(self, device_id: str) -> str:
        position = self.role_order.index(device_id)
        return {0: "active", 1: "standby"}.get(position, "listen")


def plan_first_hop_redundancy(
    intent: ControlPlaneIntent,
    sources: PlanningSources,
    record: PlanningRecord,
) -> ProtocolPlan:
    """Plan HSRP groups in ID order. A virtual address has one owner."""
    addresses = _index_addresses(sources.configuration)
    group_numbers = allocate_numbers(
        [(item.id, item.group_number) for item in intent.first_hop_redundancy],
        0,
        255,
        ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
        record,
    )
    virtual_ip_owners: dict[str, str] = {}
    plan = ProtocolPlan()
    for policy in sorted(intent.first_hop_redundancy, key=lambda item: item.id):
        if policy.id not in group_numbers:
            continue
        foundations = _member_foundations(policy, addresses, record)
        if foundations is None:
            continue
        virtual_ipv4 = _admit_virtual_address(
            policy, foundations, addresses, virtual_ip_owners, record
        )
        if virtual_ipv4 is None:
            continue
        virtual_ip_owners[virtual_ipv4] = policy.id
        group = _elect_group(
            policy, group_numbers[policy.id], virtual_ipv4, foundations
        )
        plan.extend(_plan_group(group, sources, addresses, record))
    return plan


def _index_addresses(configuration: ConfigurationPlan) -> _SegmentAddresses:
    l3_by_segment: dict[str, list[L3Action]] = defaultdict(list)
    gateways: dict[str, set[str]] = defaultdict(set)
    endpoints: dict[str, list[SetEndpointStaticAddress]] = defaultdict(list)
    action_by_ipv4: dict[str, str] = {}
    for action in configuration.actions:
        if isinstance(action, L3_ACTIONS):
            l3_by_segment[action.segment_id].append(action)
            action_by_ipv4[action.ipv4] = action.id
        elif isinstance(action, ConfigureDhcpPool):
            gateways[action.segment_id].add(action.gateway)
        elif isinstance(action, SetEndpointStaticAddress):
            endpoints[action.segment_id].append(action)
            action_by_ipv4[action.ipv4] = action.id
            if action.gateway:
                gateways[action.segment_id].add(action.gateway)
        elif isinstance(action, SetEndpointDhcp) and action.gateway:
            gateways[action.segment_id].add(action.gateway)
    return _SegmentAddresses(
        dict(l3_by_segment), dict(gateways), dict(endpoints), action_by_ipv4
    )


def _member_foundations(
    policy: FirstHopRedundancyIntent,
    addresses: _SegmentAddresses,
    record: PlanningRecord,
) -> dict[str, L3Action] | None:
    """Return the E5 identity of each member on the protected segment."""
    members = set(policy.device_ids)
    foundations = {
        item.device_id: item
        for item in sorted(
            addresses.l3_by_segment.get(policy.segment_id, []),
            key=lambda item: item.id,
        )
        if item.device_id in members
    }
    missing = sorted(members - set(foundations))
    if missing:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_HSRP_FOUNDATION_MISSING,
            f"HSRP devices lack E5 L3 identity for {policy.segment_id}: {missing}.",
            policy.id,
        )
        return None
    return foundations


def _admit_virtual_address(
    policy: FirstHopRedundancyIntent,
    foundations: dict[str, L3Action],
    addresses: _SegmentAddresses,
    virtual_ip_owners: dict[str, str],
    record: PlanningRecord,
) -> str | None:
    """Choose the virtual address and refuse one that is not exclusively free."""
    inferred = sorted(addresses.gateways_by_segment.get(policy.segment_id, set()))
    if policy.virtual_ipv4:
        requested = policy.virtual_ipv4
    elif len(inferred) == 1:
        requested = inferred[0]
    else:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_HSRP_FOUNDATION_MISSING,
            "HSRP requires an explicit VIP or one unambiguous E5 gateway.",
            policy.id,
        )
        return None
    try:
        vip = ipaddress.IPv4Address(requested)
    except ipaddress.AddressValueError:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_HSRP_VIP_INVALID,
            f"Invalid HSRP virtual IPv4 {requested!r}.",
            policy.id,
        )
        return None
    virtual_ipv4 = str(vip)
    if virtual_ipv4 in addresses.action_by_ipv4:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_HSRP_VIP_COLLISION,
            f"HSRP VIP {vip} collides with E5 address action "
            f"{addresses.action_by_ipv4[virtual_ipv4]!r}.",
            policy.id,
        )
        return None
    previous_owner = virtual_ip_owners.get(virtual_ipv4)
    if previous_owner is not None:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_HSRP_VIP_COLLISION,
            f"HSRP VIP {vip} is shared by {previous_owner!r} and {policy.id!r}.",
            policy.id,
        )
        return None
    if any(vip not in network_of(item) for item in foundations.values()):
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_HSRP_VIP_INVALID,
            f"HSRP VIP {vip} is outside an E5 participant subnet.",
            policy.id,
        )
        return None
    return virtual_ipv4


def _elect_group(
    policy: FirstHopRedundancyIntent,
    number: int,
    virtual_ipv4: str,
    foundations: dict[str, L3Action],
) -> _Group:
    """Rank members by priority, then address, as the protocol does."""
    device_ids = sorted(set(policy.device_ids))
    priorities = {
        device_id: policy.priority_by_device.get(device_id, 110 if index == 0 else 100)
        for index, device_id in enumerate(device_ids)
    }
    role_order = sorted(
        device_ids,
        key=lambda device_id: (
            priorities[device_id],
            int(ipaddress.IPv4Address(foundations[device_id].ipv4)),
            device_id,
        ),
        reverse=True,
    )
    return _Group(
        policy=policy,
        number=number,
        virtual_ipv4=virtual_ipv4,
        foundations=foundations,
        priorities=priorities,
        role_order=role_order,
        preferred_active=role_order[0],
    )


def _plan_group(
    group: _Group,
    sources: PlanningSources,
    addresses: _SegmentAddresses,
    record: PlanningRecord,
) -> ProtocolPlan:
    plan = ProtocolPlan()
    action_ids: dict[str, str] = {}
    for device_id in group.priorities:
        device = sources.devices.get(device_id)
        if device is None:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_HSRP_FOUNDATION_MISSING,
                f"HSRP device {device_id!r} is absent from E4.",
                group.policy.id,
            )
            continue
        action = _member_action(group, device_id, device)
        plan.actions.append(action)
        action_ids[device_id] = action.id
        record.require("l3_interface", action.source_configuration_action_id)
        plan.expectations.append(_state_expectation(group, action))
    endpoint = min(
        addresses.static_endpoints_by_segment.get(group.policy.segment_id, []),
        key=lambda item: (item.device_id, item.id),
        default=None,
    )
    if endpoint is not None and group.preferred_active in action_ids:
        plan.expectations.append(
            _gateway_expectation(group, endpoint.device_id, action_ids)
        )
    return plan


def _member_action(group: _Group, device_id: str, device: DevicePlan) -> ConfigureHsrp:
    foundation = group.foundations[device_id]
    return ConfigureHsrp(
        id=stable_id("hsrp", group.policy.id, device_id),
        phase=ControlPlanePhase.L3_RESILIENCY,
        device_id=device_id,
        device_name=device.name,
        model=device.model,
        site_id=device.site_id,
        required_capability=ControlPlaneCapabilityDimension.HSRP_CONFIG,
        redundancy_id=group.policy.id,
        interface=interface_of(foundation),
        segment_id=group.policy.segment_id,
        group_number=group.number,
        virtual_ipv4=group.virtual_ipv4,
        physical_ipv4=foundation.ipv4,
        priority=group.priorities[device_id],
        preempt=group.policy.preempt,
        source_configuration_action_id=foundation.id,
    )


def _state_expectation(
    group: _Group, action: ConfigureHsrp
) -> ControlPlaneVerificationExpectation:
    return ControlPlaneVerificationExpectation(
        id=stable_id("verify-hsrp", action.id),
        kind=ControlPlaneVerificationKind.HSRP_STATE,
        action_id=action.id,
        device_id=action.device_id,
        required_capability=ControlPlaneCapabilityDimension.HSRP_STATE,
        expected={
            "group": group.number,
            "virtual_ipv4": group.virtual_ipv4,
            "preempt": group.policy.preempt,
            "expected_role": group.expected_role(action.device_id),
            "preferred_active_device_id": group.preferred_active,
        },
        depends_on=[action.id],
    )


def _gateway_expectation(
    group: _Group, endpoint_device_id: str, action_ids: dict[str, str]
) -> ControlPlaneVerificationExpectation:
    """Expect a real endpoint of the segment to reach the virtual gateway."""
    return ControlPlaneVerificationExpectation(
        id=stable_id("verify-hsrp-behavior", group.policy.id, endpoint_device_id),
        kind=ControlPlaneVerificationKind.END_TO_END_REACHABILITY,
        action_id=action_ids[group.preferred_active],
        device_id=endpoint_device_id,
        peer_device_id=group.preferred_active,
        required_capability=ControlPlaneCapabilityDimension.HSRP_BEHAVIOR,
        expected={
            "destination_ipv4": group.virtual_ipv4,
            "virtual_gateway_ipv4": group.virtual_ipv4,
            "reachable": True,
        },
        depends_on=sorted(action_ids.values()),
    )
