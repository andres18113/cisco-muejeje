"""Spanning tree planning for the Enterprise control plane."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ...models.plans import DevicePlan, LinkPlan
from ..models.configuration import (
    ConfigurationIssueCode,
    ConfigureAccessPort,
    ConfigureTrunk,
    CreateVlan,
)
from ..models.control_plane import (
    ConfigureSpanningTree,
    ConfigureStpEdgePort,
    ControlPlaneCapabilityDimension,
    ControlPlaneIntent,
    ControlPlanePhase,
    ControlPlaneVerificationExpectation,
    ControlPlaneVerificationKind,
    StpIntent,
    StpMode,
)
from .control_plane_planning import (
    PlanningRecord,
    PlanningSources,
    ProtocolPlan,
    path_exists,
    stable_id,
)

_LAYER_RANK = {"core": 0, "distribution": 1, "access": 2, "edge": 3}
_PRIMARY_PRIORITY = 24576
_SECONDARY_PRIORITY = 28672
_CONFIG_CAPABILITY = {
    StpMode.PVST: ControlPlaneCapabilityDimension.STP_PVST_CONFIG,
    StpMode.RAPID_PVST: ControlPlaneCapabilityDimension.STP_RAPID_PVST_CONFIG,
    StpMode.MST: ControlPlaneCapabilityDimension.STP_MST_CONFIG,
}

_SwitchLink = tuple[LinkPlan, str, str]


@dataclass
class SpanningTreePlan(ProtocolPlan):
    """STP output with the global action other L2 actions must follow."""

    global_action_by_device: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _DomainVlans:
    """E5 VLAN definitions that a policy selects inside its site."""

    selected: list[int]
    by_vlan: dict[int, list[CreateVlan]]
    by_device: dict[str, list[CreateVlan]]


def plan_spanning_tree(
    intent: ControlPlaneIntent,
    sources: PlanningSources,
    record: PlanningRecord,
) -> SpanningTreePlan:
    """Plan each STP domain and refuse domains that share a switch."""
    policies = [*intent.stp_domains]
    if intent.stp is not None and intent.stp.id not in {item.id for item in policies}:
        policies.append(intent.stp)
    etherchannel_member_ids = {
        link_id
        for channel in intent.etherchannels
        for link_id in channel.member_link_ids
    }
    plan = SpanningTreePlan()
    for policy in sorted(policies, key=lambda item: item.id):
        domain = _plan_domain(policy, sources, etherchannel_member_ids, record)
        plan.extend(domain)
        for device_id, action_id in domain.global_action_by_device.items():
            if device_id in plan.global_action_by_device:
                record.error(
                    ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
                    f"STP domains overlap on device {device_id!r}.",
                    policy.id,
                )
            plan.global_action_by_device[device_id] = action_id
    return plan


def _plan_domain(
    policy: StpIntent,
    sources: PlanningSources,
    etherchannel_member_ids: set[str],
    record: PlanningRecord,
) -> SpanningTreePlan:
    switch_links, non_edge_ports = _survey_links(
        policy, sources, etherchannel_member_ids
    )
    vlans = _select_vlans(policy, sources, record)
    mst_instances = _map_mst_instances(policy, vlans.selected, record)
    primary, secondary = _select_roots(policy, vlans, sources, record)

    plan = SpanningTreePlan()
    for device_id in sorted(vlans.by_device):
        device = sources.devices.get(device_id)
        if device is None or device.category != "switch":
            continue
        local = sorted(
            (
                item
                for item in vlans.by_device[device_id]
                if item.vlan_id in vlans.selected
            ),
            key=lambda item: (item.vlan_id, item.id),
        )
        if not local:
            continue
        action = _global_action(
            policy, device_id, device, local, primary, secondary, mst_instances
        )
        plan.global_action_by_device[device_id] = action.id
        plan.actions.append(action)
        for item in local:
            record.require("vlan", item.id)
        plan.expectations.extend(_global_expectations(action))

    plan.expectations.extend(
        _failover_expectations(
            policy, switch_links, plan.global_action_by_device, record
        )
    )
    plan.actions.extend(
        _edge_port_actions(
            policy, sources, plan.global_action_by_device, non_edge_ports, record
        )
    )
    return plan


def _survey_links(
    policy: StpIntent,
    sources: PlanningSources,
    etherchannel_member_ids: set[str],
) -> tuple[list[_SwitchLink], set[tuple[str, str]]]:
    """Find the domain's switch links and the ports that cannot be edges."""
    switch_links: list[_SwitchLink] = []
    non_edge_ports: set[tuple[str, str]] = set()
    for link in sorted(
        sources.topology.links,
        key=lambda item: (
            item.id,
            item.device_a_id or item.device_a,
            item.port_a,
            item.device_b_id or item.device_b,
            item.port_b,
        ),
    ):
        a_id, b_id = sources.link_devices(link)
        device_a = sources.devices.get(a_id)
        device_b = sources.devices.get(b_id)
        if device_a is None or device_b is None:
            continue
        a_in_domain = sources.in_site(a_id, policy.site_id)
        b_in_domain = sources.in_site(b_id, policy.site_id)
        joins_switches = device_a.category == "switch" and device_b.category == "switch"
        if joins_switches and a_in_domain and b_in_domain:
            switch_links.append((link, a_id, b_id))
        if joins_switches or link.id in etherchannel_member_ids:
            if a_in_domain:
                non_edge_ports.add((a_id, link.port_a))
            if b_in_domain:
                non_edge_ports.add((b_id, link.port_b))
    return switch_links, non_edge_ports


def _select_vlans(
    policy: StpIntent, sources: PlanningSources, record: PlanningRecord
) -> _DomainVlans:
    by_vlan: dict[int, list[CreateVlan]] = defaultdict(list)
    by_device: dict[str, list[CreateVlan]] = defaultdict(list)
    for action in sources.configuration.actions:
        if isinstance(action, CreateVlan) and sources.in_site(
            action.device_id, policy.site_id
        ):
            by_vlan[action.vlan_id].append(action)
            by_device[action.device_id].append(action)
    selected = sorted(set(policy.vlan_ids or by_vlan))
    for vlan_id in selected:
        if vlan_id not in by_vlan:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_STP_VLAN_MISSING,
                f"VLAN {vlan_id} has no E5 definition.",
                str(vlan_id),
            )
    return _DomainVlans(selected, dict(by_vlan), dict(by_device))


def _map_mst_instances(
    policy: StpIntent, selected: list[int], record: PlanningRecord
) -> dict[int, list[int]]:
    """Map every selected VLAN to one MST instance, or nothing outside MST."""
    if policy.mode is not StpMode.MST:
        return {}
    instances = (
        {key: sorted(set(value)) for key, value in sorted(policy.mst_instances.items())}
        if policy.mst_instances
        else {1: selected}
    )
    membership = [vlan for values in instances.values() for vlan in values]
    if sorted(membership) != selected or len(membership) != len(set(membership)):
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_MST_MAPPING_INVALID,
            "Every selected E5 VLAN must occur in exactly one MST instance.",
            policy.id,
        )
    return instances


def _select_roots(
    policy: StpIntent,
    vlans: _DomainVlans,
    sources: PlanningSources,
    record: PlanningRecord,
) -> tuple[dict[int, str], dict[int, str]]:
    """Resolve the primary and secondary root of each selected VLAN."""
    primary_by_vlan: dict[int, str] = {}
    secondary_by_vlan: dict[int, str] = {}
    for vlan_id in vlans.selected:
        participants = sorted(
            {item.device_id for item in vlans.by_vlan.get(vlan_id, [])},
            key=lambda device_id: _root_preference(
                sources.devices.get(device_id), device_id
            ),
        )
        if not participants:
            continue
        primary = policy.root_primary_by_vlan.get(vlan_id, participants[0])
        secondary = policy.root_secondary_by_vlan.get(
            vlan_id, participants[1] if len(participants) > 1 else ""
        )
        if primary not in participants or (secondary and secondary not in participants):
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_STP_ROOT_INVALID,
                f"STP roots for VLAN {vlan_id} must participate in that E5 VLAN.",
                str(vlan_id),
            )
            continue
        if secondary and secondary == primary:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_STP_ROOT_INVALID,
                f"VLAN {vlan_id} primary and secondary roots must differ.",
                str(vlan_id),
            )
            continue
        primary_by_vlan[vlan_id] = primary
        if secondary:
            secondary_by_vlan[vlan_id] = secondary
    return primary_by_vlan, secondary_by_vlan


def _root_preference(device: DevicePlan | None, device_id: str) -> tuple[int, str]:
    if device is None:
        return (99, device_id)
    layer = device.network_layer.casefold()
    rank = next((value for name, value in _LAYER_RANK.items() if name in layer), 50)
    return (rank, device_id)


def _global_action(
    policy: StpIntent,
    device_id: str,
    device: DevicePlan,
    local: list[CreateVlan],
    primary_by_vlan: dict[int, str],
    secondary_by_vlan: dict[int, str],
    mst_instances: dict[int, list[int]],
) -> ConfigureSpanningTree:
    primary = [vlan for vlan, root in primary_by_vlan.items() if root == device_id]
    secondary = [vlan for vlan, root in secondary_by_vlan.items() if root == device_id]
    return ConfigureSpanningTree(
        id=stable_id("stp", policy.id, policy.mode.value, device_id),
        phase=ControlPlanePhase.L2_FOUNDATION,
        device_id=device_id,
        device_name=device.name,
        model=device.model,
        site_id=device.site_id,
        required_capability=_CONFIG_CAPABILITY[policy.mode],
        mode=policy.mode,
        vlan_ids=[item.vlan_id for item in local],
        root_primary_vlans=sorted(primary),
        root_secondary_vlans=sorted(secondary),
        priorities={
            **dict.fromkeys(primary, _PRIMARY_PRIORITY),
            **dict.fromkeys(secondary, _SECONDARY_PRIORITY),
        },
        mst_instances=mst_instances,
        source_vlan_action_ids=[item.id for item in local],
    )


def _global_expectations(
    action: ConfigureSpanningTree,
) -> list[ControlPlaneVerificationExpectation]:
    """Expect the declared state and, separately, loop-free forwarding."""
    return [
        ControlPlaneVerificationExpectation(
            id=stable_id("verify-stp", action.id),
            kind=ControlPlaneVerificationKind.STP_STATE,
            action_id=action.id,
            device_id=action.device_id,
            required_capability=ControlPlaneCapabilityDimension.STP_STATE,
            expected={
                "mode": action.mode.value,
                "vlan_ids": action.vlan_ids,
                "root_primary_vlans": action.root_primary_vlans,
                "root_secondary_vlans": action.root_secondary_vlans,
                "priorities": action.priorities,
            },
            depends_on=[action.id],
        ),
        ControlPlaneVerificationExpectation(
            id=stable_id("verify-stp-behavior", action.id),
            kind=ControlPlaneVerificationKind.END_TO_END_REACHABILITY,
            action_id=action.id,
            device_id=action.device_id,
            required_capability=ControlPlaneCapabilityDimension.STP_BEHAVIOR,
            expected={"loop_free": True, "forwarding_converged": True},
            depends_on=[action.id],
        ),
    ]


def _failover_expectations(
    policy: StpIntent,
    switch_links: list[_SwitchLink],
    global_action_by_device: dict[str, str],
    record: PlanningRecord,
) -> list[ControlPlaneVerificationExpectation]:
    """Expect failover only on links that have an alternate E4 L2 path."""
    participating = [
        (link, a_id, b_id)
        for link, a_id, b_id in switch_links
        if a_id in global_action_by_device and b_id in global_action_by_device
    ]
    expectations: list[ControlPlaneVerificationExpectation] = []
    for link, a_id, b_id in participating:
        if link.id:
            record.require("link", link.id)
        remaining = (
            (left, right) for other, left, right in participating if other is not link
        )
        if not path_exists(a_id, b_id, remaining):
            continue
        local_id, peer_id = sorted((a_id, b_id))
        expectations.append(
            ControlPlaneVerificationExpectation(
                id=stable_id("verify-stp-failover", policy.id, link.id),
                kind=ControlPlaneVerificationKind.LINK_FAILURE_CONVERGENCE,
                action_id=global_action_by_device[local_id],
                device_id=local_id,
                peer_device_id=peer_id,
                source_link_id=link.id,
                required_capability=ControlPlaneCapabilityDimension.STP_FAILOVER,
                expected={"link_down": True, "alternate_path": True},
                depends_on=sorted(
                    {global_action_by_device[a_id], global_action_by_device[b_id]}
                ),
            )
        )
    return expectations


def _edge_port_actions(
    policy: StpIntent,
    sources: PlanningSources,
    global_action_by_device: dict[str, str],
    non_edge_ports: set[tuple[str, str]],
    record: PlanningRecord,
) -> list[ConfigureStpEdgePort]:
    """Plan edge protection only on ports that E4 and E5 agree are access."""
    trunk_ports = {
        (item.device_id, item.interface)
        for item in sources.configuration.actions
        if isinstance(item, ConfigureTrunk)
    }
    access_actions = sorted(
        (
            item
            for item in sources.configuration.actions
            if isinstance(item, ConfigureAccessPort)
        ),
        key=lambda item: (item.device_id, item.interface, item.id),
    )
    actions: list[ConfigureStpEdgePort] = []
    for access in access_actions:
        if access.device_id not in global_action_by_device:
            continue
        port = (access.device_id, access.interface)
        if port in trunk_ports or port in non_edge_ports:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_PORTFAST_TRUNK_CONFLICT,
                f"{access.device_id}:{access.interface} is marked as E5 access "
                "but is a trunk, switch-to-switch, or EtherChannel member port.",
                access.id,
            )
            continue
        device = sources.devices[access.device_id]
        actions.append(
            ConfigureStpEdgePort(
                id=stable_id("stp-edge", access.device_id, access.interface),
                phase=ControlPlanePhase.L2_RESILIENCY,
                device_id=access.device_id,
                device_name=device.name,
                model=device.model,
                site_id=device.site_id,
                depends_on=[global_action_by_device[access.device_id]],
                required_capability=ControlPlaneCapabilityDimension.STP_EDGE_CONFIG,
                interface=access.interface,
                portfast=policy.portfast_access_ports,
                bpduguard=policy.bpduguard_access_ports,
                source_access_action_id=access.id,
            )
        )
        record.require("access_port", access.id)
    return actions
