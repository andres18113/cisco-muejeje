"""EtherChannel planning for the Enterprise control plane."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ..models.configuration import (
    ConfigurationIssueCode,
    ConfigurationPlan,
    ConfigureAccessPort,
    ConfigureTrunk,
)
from ..models.control_plane import (
    ConfigureEtherChannel,
    ControlPlaneCapabilityDimension,
    ControlPlaneIntent,
    ControlPlanePhase,
    ControlPlaneVerificationExpectation,
    ControlPlaneVerificationKind,
    EtherChannelIntent,
    EtherChannelProtocol,
)
from .control_plane_planning import (
    PlanningRecord,
    PlanningSources,
    ProtocolPlan,
    allocate_numbers,
    stable_id,
)

_CONFIG_CAPABILITY = {
    EtherChannelProtocol.LACP: ControlPlaneCapabilityDimension.ETHERCHANNEL_LACP_CONFIG,
    EtherChannelProtocol.PAGP: ControlPlaneCapabilityDimension.ETHERCHANNEL_PAGP_CONFIG,
    EtherChannelProtocol.STATIC: (
        ControlPlaneCapabilityDimension.ETHERCHANNEL_STATIC_CONFIG
    ),
}

_Port = tuple[str, str]


@dataclass
class _Claims:
    """Links and ports held by bundles that were already admitted."""

    links: dict[str, str] = field(default_factory=dict)
    ports: dict[_Port, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _PortRoles:
    """The E5 role of each physical switch port."""

    trunks: dict[_Port, ConfigureTrunk]
    access: set[_Port]


@dataclass(frozen=True)
class _Bundle:
    """One policy whose members satisfy every E4 and E5 constraint."""

    policy: EtherChannelIntent
    channel_group: int
    link_ids: list[str]
    device_ids: list[str]
    ports: list[_Port]
    trunks_by_device: dict[str, list[tuple[str, ConfigureTrunk]]]
    allowed_vlans: tuple[int, ...]
    native_vlan_id: int | None


def plan_etherchannels(
    intent: ControlPlaneIntent,
    sources: PlanningSources,
    stp_action_by_device: dict[str, str],
    record: PlanningRecord,
) -> ProtocolPlan:
    """Plan each bundle in ID order. An invalid bundle claims nothing."""
    roles = _index_port_roles(sources.configuration, record)
    channel_groups = allocate_numbers(
        [(item.id, item.channel_group) for item in intent.etherchannels],
        1,
        255,
        ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_CONFLICT,
        record,
    )
    claims = _Claims()
    plan = ProtocolPlan()
    for policy in sorted(intent.etherchannels, key=lambda item: item.id):
        if policy.id not in channel_groups:
            continue
        bundle = _admit_bundle(
            policy, channel_groups[policy.id], sources, roles, claims, record
        )
        if bundle is None:
            continue
        for device_id in bundle.device_ids:
            action = _bundle_action(bundle, device_id, sources, stp_action_by_device)
            plan.actions.append(action)
            plan.expectations.extend(_bundle_expectations(action))
            for trunk_id in action.source_trunk_action_ids:
                record.require("trunk", trunk_id)
        for link_id in bundle.link_ids:
            claims.links[link_id] = policy.id
            record.require("link", link_id)
        for port in bundle.ports:
            claims.ports[port] = policy.id
    return plan


def _index_port_roles(
    configuration: ConfigurationPlan, record: PlanningRecord
) -> _PortRoles:
    candidates: dict[_Port, list[ConfigureTrunk]] = defaultdict(list)
    for item in configuration.actions:
        if isinstance(item, ConfigureTrunk):
            candidates[(item.device_id, item.interface)].append(item)
    for (device_id, interface), trunks in sorted(candidates.items()):
        if len(trunks) > 1:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_CONFLICT,
                f"Physical port {device_id}:{interface} has multiple E5 trunk "
                f"identities: {sorted(item.id for item in trunks)}.",
                device_id,
            )
    return _PortRoles(
        trunks={
            port: min(trunks, key=lambda item: item.id)
            for port, trunks in candidates.items()
        },
        access={
            (item.device_id, item.interface)
            for item in configuration.actions
            if isinstance(item, ConfigureAccessPort)
        },
    )


def _admit_bundle(
    policy: EtherChannelIntent,
    channel_group: int,
    sources: PlanningSources,
    roles: _PortRoles,
    claims: _Claims,
    record: PlanningRecord,
) -> _Bundle | None:
    """Check membership, ports, trunks and VLANs, stopping at the first fault."""
    link_ids = sorted(set(policy.member_link_ids))
    if not _links_can_bundle(policy, link_ids, sources, claims, record):
        return None
    device_ids = _bundle_devices(policy, link_ids, sources, record)
    if device_ids is None:
        return None
    ports = _claimable_ports(policy, link_ids, sources, claims, record)
    if ports is None:
        return None
    trunks = _member_trunks(policy, link_ids, sources, roles, record)
    if trunks is None:
        return None
    signatures = {
        (tuple(item.allowed_vlans), item.native_vlan_id)
        for values in trunks.values()
        for _, item in values
    }
    if len(signatures) != 1:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_CONFLICT,
            "EtherChannel E5 member trunks must have identical VLAN semantics.",
            policy.id,
        )
        return None
    allowed_vlans, native_vlan_id = next(iter(signatures))
    return _Bundle(
        policy=policy,
        channel_group=channel_group,
        link_ids=link_ids,
        device_ids=device_ids,
        ports=ports,
        trunks_by_device=trunks,
        allowed_vlans=allowed_vlans,
        native_vlan_id=native_vlan_id,
    )


def _links_can_bundle(
    policy: EtherChannelIntent,
    link_ids: list[str],
    sources: PlanningSources,
    claims: _Claims,
    record: PlanningRecord,
) -> bool:
    """Require at least two known, equivalent and unclaimed E4 links."""
    if len(link_ids) < 2:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_MEMBER_INVALID,
            "EtherChannel requires at least two distinct E4 member links.",
            policy.id,
        )
        return False
    missing = sorted(set(link_ids) - set(sources.links))
    if missing:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_LINK_MISSING,
            f"Unknown E4 EtherChannel links: {missing}.",
            policy.id,
        )
        return False
    members = [sources.links[link_id] for link_id in link_ids]
    link_roles = {
        (link.link_role.casefold(), link.network_layer.casefold()) for link in members
    }
    if len(link_roles) != 1:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_MEMBER_INVALID,
            "EtherChannel members must have identical E4 link-role semantics.",
            policy.id,
        )
        return False
    collision = next((link_id for link_id in link_ids if link_id in claims.links), None)
    if collision is not None:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_CONFLICT,
            f"E4 link {collision} already belongs to {claims.links[collision]}.",
            policy.id,
        )
        return False
    return True


def _bundle_devices(
    policy: EtherChannelIntent,
    link_ids: list[str],
    sources: PlanningSources,
    record: PlanningRecord,
) -> list[str] | None:
    """Return the two devices that every member joins."""
    pairs = {
        frozenset(sources.link_devices(sources.links[link_id])) for link_id in link_ids
    }
    if len(pairs) != 1 or any("" in pair for pair in pairs):
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_MEMBER_INVALID,
            "All EtherChannel members must join the same two E4 devices.",
            policy.id,
        )
        return None
    pair = sorted(next(iter(pairs)))
    if len(pair) != 2 or any(device_id not in sources.devices for device_id in pair):
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_MEMBER_INVALID,
            "EtherChannel member endpoints are not two known E4 devices.",
            policy.id,
        )
        return None
    return pair


def _member_ports(
    link_ids: list[str], sources: PlanningSources
) -> list[tuple[str, _Port]]:
    """List each member link with both of its physical ports."""
    ports: list[tuple[str, _Port]] = []
    for link_id in link_ids:
        link = sources.links[link_id]
        a_id, b_id = sources.link_devices(link)
        ports.append((link_id, (a_id, link.port_a)))
        ports.append((link_id, (b_id, link.port_b)))
    return ports


def _claimable_ports(
    policy: EtherChannelIntent,
    link_ids: list[str],
    sources: PlanningSources,
    claims: _Claims,
    record: PlanningRecord,
) -> list[_Port] | None:
    """Refuse a port that two members or two bundles would share."""
    link_by_port: dict[_Port, str] = {}
    ports: list[_Port] = []
    valid = True
    for link_id, port in _member_ports(link_ids, sources):
        previous_link = link_by_port.get(port)
        if previous_link is not None:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_MEMBER_INVALID,
                f"Physical port {port[0]}:{port[1]} is reused by "
                f"{previous_link!r} and {link_id!r}.",
                policy.id,
            )
            valid = False
        previous_bundle = claims.ports.get(port)
        if previous_bundle is not None:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_CONFLICT,
                f"Physical port {port[0]}:{port[1]} already belongs "
                f"to {previous_bundle!r}.",
                policy.id,
            )
            valid = False
        link_by_port[port] = link_id
        ports.append(port)
    return ports if valid else None


def _member_trunks(
    policy: EtherChannelIntent,
    link_ids: list[str],
    sources: PlanningSources,
    roles: _PortRoles,
    record: PlanningRecord,
) -> dict[str, list[tuple[str, ConfigureTrunk]]] | None:
    """Bind every member port to the E5 trunk compiled for that same link."""
    trunks: dict[str, list[tuple[str, ConfigureTrunk]]] = defaultdict(list)
    valid = True
    for link_id, port in _member_ports(link_ids, sources):
        device_id, interface = port
        trunk = roles.trunks.get(port)
        if trunk is None or trunk.source_link_id != link_id:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_ETHERCHANNEL_TRUNK_MISSING,
                f"{device_id}:{interface} lacks an E5 trunk bound to {link_id}.",
                policy.id,
            )
            valid = False
            continue
        if port in roles.access:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_PORTFAST_TRUNK_CONFLICT,
                f"EtherChannel member {device_id}:{interface} is an E5 access port.",
                policy.id,
            )
            valid = False
        trunks[device_id].append((interface, trunk))
    return trunks if valid else None


def _bundle_action(
    bundle: _Bundle,
    device_id: str,
    sources: PlanningSources,
    stp_action_by_device: dict[str, str],
) -> ConfigureEtherChannel:
    device = sources.devices[device_id]
    first, second = bundle.device_ids
    members = sorted(bundle.trunks_by_device[device_id], key=lambda item: item[0])
    return ConfigureEtherChannel(
        id=stable_id("etherchannel", bundle.policy.id, device_id),
        phase=ControlPlanePhase.L2_RESILIENCY,
        device_id=device_id,
        device_name=device.name,
        model=device.model,
        site_id=device.site_id,
        depends_on=(
            [stp_action_by_device[device_id]]
            if device_id in stp_action_by_device
            else []
        ),
        required_capability=_CONFIG_CAPABILITY[bundle.policy.protocol],
        etherchannel_id=bundle.policy.id,
        peer_device_id=second if first == device_id else first,
        protocol=bundle.policy.protocol,
        channel_group=bundle.channel_group,
        port_channel_interface=f"Port-channel{bundle.channel_group}",
        member_interfaces=[interface for interface, _ in members],
        allowed_vlans=list(bundle.allowed_vlans),
        native_vlan_id=bundle.native_vlan_id,
        source_link_ids=bundle.link_ids,
        source_trunk_action_ids=[trunk.id for _, trunk in members],
    )


def _bundle_expectations(
    action: ConfigureEtherChannel,
) -> list[ControlPlaneVerificationExpectation]:
    """Expect the negotiated state and, separately, traffic over the bundle."""
    return [
        ControlPlaneVerificationExpectation(
            id=stable_id("verify-etherchannel", action.id),
            kind=ControlPlaneVerificationKind.ETHERCHANNEL_STATE,
            action_id=action.id,
            device_id=action.device_id,
            peer_device_id=action.peer_device_id,
            required_capability=ControlPlaneCapabilityDimension.ETHERCHANNEL_STATE,
            expected={
                "protocol": action.protocol.value,
                "member_interfaces": action.member_interfaces,
                "port_channel_interface": action.port_channel_interface,
            },
            depends_on=[action.id],
        ),
        ControlPlaneVerificationExpectation(
            id=stable_id("verify-etherchannel-behavior", action.id),
            kind=ControlPlaneVerificationKind.END_TO_END_REACHABILITY,
            action_id=action.id,
            device_id=action.device_id,
            peer_device_id=action.peer_device_id,
            required_capability=ControlPlaneCapabilityDimension.ETHERCHANNEL_BEHAVIOR,
            expected={"reachable": True, "bundled": True},
            depends_on=[action.id],
        ),
    ]
