"""Match each durable SP-2 forwarding observation to the compiled path subjects."""

from collections.abc import Mapping, Sequence
from ipaddress import ip_network

from ...domain.enterprise.models.configuration import (
    ConfigurationPlan,
    ConfigureRoutedInterface,
)
from ...domain.enterprise.models.deployment import DeploymentBinding
from ...domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    ServicePlan,
)
from ...domain.enterprise.models.service_run_record import ServiceRunRecord
from ...domain.enterprise.services.routed_service_path import (
    EndpointAddress,
    GatewayAttachment,
    RoutedPlanIndex,
    dhcp_endpoint_networks,
    endpoint_addresses,
)
from ...domain.enterprise.services.service_access_readiness import (
    DHCP_ACQUISITION_KINDS,
    SERVICE_REQUEST_KINDS,
)

_PRELEASE = "dhcp_prelease"
_RECOVERY = "dhcp_recovery_forwarding"


def forwarding_subjects_match(
    record: ServiceRunRecord,
    configuration: ConfigurationPlan,
    services: ServicePlan,
    bindings: Mapping[str, DeploymentBinding],
    pools: Sequence[ConfigureServerDhcpPool],
) -> bool:
    """Bind the deciding routers and clients to each expected routed phase."""
    local = next(pool for pool in pools if pool.effective_pool_name == "serverPool")
    host = endpoint_addresses(configuration.actions).get(local.host_device_id)
    if host is None or host.segment_id != local.segment_id:
        return False
    routers = _router_subjects(configuration, pools, host)
    if routers is None:
        return False
    endpoints = dhcp_endpoint_networks(configuration.actions)
    by_phase = {
        phase: {segment: {} for segment in routers}
        for phase in ("", _PRELEASE, _RECOVERY)
    }
    lease_segments: dict[str, str] = {}
    for item in services.verification_expectations:
        client = endpoints.get(item.client_device_id or "")
        if client is None or item.host_device_id != host.device_id:
            continue
        if item.kind in DHCP_ACQUISITION_KINDS:
            lease_segments[item.id] = client.segment_id
            phases = (_PRELEASE, _RECOVERY)
        elif item.kind in SERVICE_REQUEST_KINDS:
            phases = ("",)
        else:
            continue
        if client.segment_id not in routers:
            continue
        for phase in phases:
            by_phase[phase][client.segment_id][item.id] = (
                item.service_id,
                item.kind.value,
                client.device_id,
                host.device_id,
            )
    required = {(phase, segment) for phase in ("", _PRELEASE) for segment in routers}
    seen: set[tuple[str, str]] = set()
    for row in record.operational_readiness:
        if row.get("phase") == "dhcp_recovery" and row.get("event") == "start_intent":
            identifier = row.get("expectation_id")
            if not isinstance(identifier, str) or identifier not in lease_segments:
                return False
            segment = lease_segments[identifier]
            if segment in routers:
                required.add((_RECOVERY, segment))
        kind = row.get("kind")
        if kind == "routed_revocations":
            return False
        if kind != "routed_forwarding":
            continue
        phase, segment = row.get("phase", ""), row.get("client_segment_id")
        if (
            not isinstance(phase, str)
            or not isinstance(segment, str)
            or phase not in by_phase
            or segment not in routers
            or row.get("host_segment_id") != host.segment_id
            or row.get("status") != "admitted"
            or row.get("causes") != []
            or (phase, segment) in seen
            or not _devices_match(row, routers[segment], bindings)
            or not _dependents_match(row, by_phase[phase][segment])
        ):
            return False
        seen.add((phase, segment))
    return all(
        (phase, segment) in seen for phase in ("", _PRELEASE) for segment in routers
    )


def _router_subjects(
    plan: ConfigurationPlan,
    pools: Sequence[ConfigureServerDhcpPool],
    host: EndpointAddress,
) -> dict[str, set[str]] | None:
    """Reuse the compiled forward and return route walk to name both chains."""
    segments = {pool.segment_id for pool in pools}
    gateways = [
        item
        for item in plan.actions
        if isinstance(item, ConfigureRoutedInterface) and item.segment_id in segments
    ]
    by_segment = {item.segment_id: _route_endpoint(item) for item in gateways}
    if len(gateways) != len(segments) or by_segment.keys() != segments:
        return None
    host_gateway = by_segment[host.segment_id]
    if host_gateway.ipv4 != host.gateway:
        return None
    index = RoutedPlanIndex(plan.actions, ())
    bound = index.router_count()
    expected: dict[str, set[str]] = {}
    try:
        for pool in pools:
            segment = pool.segment_id
            if segment == host.segment_id:
                continue
            gateway = by_segment[segment]
            network = ip_network(f"{pool.network}/{pool.prefix}")
            if gateway.ipv4 != pool.gateway or network != gateway.network:
                return None
            client = EndpointAddress(
                "", "", pool.netmask, pool.gateway, segment, str(network)
            )
            forward = index.chain(gateway, host, host_gateway, bound)
            reverse = index.chain(host_gateway, client, gateway, bound)
            if isinstance(forward, str) or isinstance(reverse, str):
                return None
            expected[segment] = {gateway.device_id, host_gateway.device_id} | {
                subject
                for hop in (*forward, *reverse)
                for subject in (hop.device_id, hop.peer_device_id)
            }
    except ValueError:
        return None
    return expected


def _route_endpoint(action: ConfigureRoutedInterface) -> GatewayAttachment:
    """Supply the compiled Layer 3 endpoint for the route-only chain walk."""
    return GatewayAttachment(
        segment_id=action.segment_id,
        gateway_action_id=action.id,
        device_id=action.device_id,
        device_name=action.device_name,
        interface=action.interface,
        ipv4=action.ipv4,
        prefix=action.prefix,
        kind=action.action_type.value,
        vlan_id=0,
        switch_device_id="",
        switch_device_name="",
        switch_interface="",
        switch_action_id="",
    )


def _devices_match(
    row: dict, routers: set[str], bindings: Mapping[str, DeploymentBinding]
) -> bool:
    subjects, sample = row.get("device_ids"), row.get("sample")
    if (
        not isinstance(subjects, list)
        or not all(isinstance(subject, str) for subject in subjects)
        or len(subjects) != len(routers)
        or set(subjects) != routers
        or not isinstance(sample, dict)
    ):
        return False
    devices = sample.get("devices")
    return (
        isinstance(devices, dict)
        and devices.keys() == routers
        and all(
            identifier in bindings
            and isinstance(reading, dict)
            and reading.get("device_name") == bindings[identifier].deployed_name
            and reading.get("authoritative") is True
            for identifier, reading in devices.items()
        )
    )


def _dependents_match(
    row: dict, expected: Mapping[str, tuple[str, str, str, str]]
) -> bool:
    dependents = row.get("dependents")
    if (
        not expected
        or not isinstance(dependents, list)
        or len(dependents) != len(expected)
    ):
        return False
    seen: set[str] = set()
    for observed in dependents:
        if not isinstance(observed, dict):
            return False
        identifier = observed.get("expectation_id")
        if (
            not isinstance(identifier, str)
            or identifier in seen
            or observed.get("admitted") is not True
            or expected.get(identifier)
            != (
                observed.get("service_id"),
                observed.get("kind"),
                observed.get("client_device_id"),
                observed.get("host_device_id"),
            )
        ):
            return False
        seen.add(identifier)
    return True
