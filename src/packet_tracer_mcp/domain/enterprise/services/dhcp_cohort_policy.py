"""Name-independent identity of a complete Server-PT DHCP policy."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass

from ..models.configuration import (
    ConfigurationPlan,
    ConfigureDhcpPool,
    ConfigureDhcpRelay,
    ConfigureRoutedInterface,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ..models.service_plan import (
    AcquireDhcpLease,
    ConfigureServerDhcpPool,
    EnableServerDhcp,
    ServicePlan,
    ServiceType,
    ServiceVerificationKind,
)


@dataclass(frozen=True)
class DhcpRelayScope:
    """The routed client gateway interface and its configured helper."""

    model: str
    interface: str
    server_address: str


@dataclass(frozen=True)
class DhcpPoolScope:
    """One pool's physical binding, addressing policy and selected demand."""

    name: str
    network: str
    netmask: str
    gateway: str
    dns_server: str
    lease_start: str
    lease_end: str
    max_users: int
    excluded_ranges: tuple[tuple[str, str], ...]
    client_ports: tuple[tuple[str, str, int], ...]
    relay: DhcpRelayScope | None


@dataclass(frozen=True)
class DhcpCohortScope:
    """Policy of the complete mixed cohort served by one Server-PT process."""

    server_model: str
    server_interface: str
    server_address: str
    server_netmask: str
    pools: tuple[DhcpPoolScope, ...]


def derive_dhcp_cohort_scope(
    configuration: ConfigurationPlan, services: ServicePlan, server_id: str
) -> DhcpCohortScope:
    """Derive the measured profile's shape or refuse a missing or changed binding.

    Semantic IDs are used to join the input plans, with no identifiers carried
    into the comparable scope. The caller must bind the matching plans to the
    deployment manifest and independently prove the selected network paths.
    """
    models = {device.device_id: device.model for device in configuration.devices}
    if services.source_configuration_hash != configuration.semantic_hash:
        raise ValueError(
            "DHCP cohort requires a service plan bound to this configuration."
        )
    if models.get(server_id) != "Server-PT":
        raise ValueError("DHCP cohort requires one Server-PT host.")
    server_addresses = [
        item
        for item in configuration.actions
        if isinstance(item, SetEndpointStaticAddress) and item.device_id == server_id
    ]
    if len(server_addresses) != 1:
        raise ValueError(
            "DHCP cohort requires one statically addressed server interface."
        )
    [server] = server_addresses
    pool_actions = [
        item
        for item in services.actions
        if isinstance(item, ConfigureServerDhcpPool)
        and item.host_device_id == server_id
    ]
    definitions = [
        item
        for item in services.services
        if item.service_type is ServiceType.DHCP and item.host_device_id == server_id
    ]
    segments = {pool.segment_id for pool in pool_actions}
    relays = [
        item
        for item in configuration.actions
        if isinstance(item, ConfigureDhcpRelay)
        and (item.segment_id in segments or item.server_address == server.ipv4)
    ]
    by_segment = {item.segment_id: item for item in relays}
    if (
        len(pool_actions) != 3
        or len(segments) != 3
        or len({pool.effective_pool_name for pool in pool_actions}) != 3
        or len({pool.service_id for pool in pool_actions}) != 3
        or len(definitions) != 3
        or {item.id for item in definitions}
        != {pool.service_id for pool in pool_actions}
        or len(relays) != 2
        or set(by_segment) != segments - {server.segment_id}
        or any(item.server_address != server.ipv4 for item in relays)
    ):
        raise ValueError(
            "DHCP cohort requires one local and two distinct relayed pools."
        )
    enables = [
        item
        for item in services.actions
        if isinstance(item, EnableServerDhcp) and item.host_device_id == server_id
    ]
    if len(enables) != 3 or {
        (item.service_id, item.interface, item.effective_pool_name) for item in enables
    } != {
        (pool.service_id, server.interface, pool.effective_pool_name)
        for pool in pool_actions
    }:
        raise ValueError(
            "DHCP cohort pool and enable actions must bind the same process."
        )

    competing_routers = any(
        isinstance(item, ConfigureDhcpPool) and item.segment_id in segments
        for item in configuration.actions
    )
    additional_effects = any(
        (
            isinstance(item, ConfigureServerDhcpPool)
            and item.host_device_id != server_id
            and item.segment_id in segments
        )
        or (isinstance(item, AcquireDhcpLease) and item.segment_id in segments)
        for item in services.actions
    )
    if competing_routers or additional_effects:
        raise ValueError(
            "DHCP cohort has competing authority or ungoverned acquisition actions."
        )

    config_actions = {item.id: item for item in configuration.actions}
    scopes = []
    for pool in pool_actions:
        relay = by_segment.get(pool.segment_id)
        if (
            pool.interface != server.interface
            or not pool.effective_pool_name
            or ((relay is None) != (pool.effective_pool_name == "serverPool"))
        ):
            raise ValueError("DHCP pool does not match its local or relayed placement.")
        relay_scope = None
        if relay is not None:
            gateway = config_actions.get(relay.gateway_action_id)
            if (
                not isinstance(gateway, ConfigureRoutedInterface)
                or gateway.id not in relay.depends_on
                or (gateway.device_id, gateway.interface, gateway.segment_id)
                != (relay.device_id, relay.interface, relay.segment_id)
                or gateway.ipv4 != pool.gateway
                or gateway.netmask != pool.netmask
                or not gateway.administrative_up
                or relay.device_id not in models
            ):
                raise ValueError(
                    "DHCP relay must bind its exact routed client gateway."
                )
            relay_scope = DhcpRelayScope(
                models[relay.device_id], relay.interface, relay.server_address
            )
        definition = next(item for item in definitions if item.id == pool.service_id)
        client_ids = set(definition.client_device_ids)
        modes = [
            item
            for item in configuration.actions
            if isinstance(item, SetEndpointDhcp) and item.segment_id == pool.segment_id
        ]
        leases = [
            item
            for item in services.verification_expectations
            if item.kind is ServiceVerificationKind.DHCP_LEASE
            and item.service_id == pool.service_id
        ]
        ports_by_client = {item.device_id: item.interface for item in modes}
        enable = next(item for item in enables if item.service_id == pool.service_id)
        expected_policy = {
            "server_interface": pool.interface,
            "server_device_id": server_id,
            "network": pool.network,
            "prefix": pool.prefix,
            "netmask": pool.netmask,
            "gateway": pool.gateway,
            "dns_server": pool.dns_server,
            "lease_start": pool.lease_start,
            "lease_end": pool.lease_end,
            "max_users": pool.max_users,
            "effective_pool_name": pool.effective_pool_name,
            "excluded_ranges_json": json.dumps(
                [item.model_dump(mode="json") for item in pool.excluded_ranges],
                sort_keys=True,
                separators=(",", ":"),
            ),
        }
        if (
            not client_ids
            or len(definition.client_device_ids) != len(client_ids)
            or len(modes) != len(client_ids)
            or set(ports_by_client) != client_ids
            or len(leases) != len(client_ids)
            or {item.client_device_id for item in leases} != client_ids
            or any(
                item.host_device_id != server_id
                or not item.required
                or item.expected.get("state_only") is not True
                or item.action_id != enable.id
                or any(
                    item.expected.get(key) != value
                    for key, value in expected_policy.items()
                )
                or item.expected.get("interface")
                != ports_by_client[item.client_device_id]
                or models.get(item.client_device_id) != "PC-PT"
                for item in leases
            )
        ):
            raise ValueError(
                "DHCP pool needs all selected PC-PT mode and lease bindings."
            )
        port_counts = Counter(
            (models[item.device_id], item.interface) for item in modes
        )
        scopes.append(
            DhcpPoolScope(
                name=pool.effective_pool_name,
                network=pool.network,
                netmask=pool.netmask,
                gateway=pool.gateway,
                dns_server=pool.dns_server,
                lease_start=pool.lease_start,
                lease_end=pool.lease_end,
                max_users=pool.max_users,
                excluded_ranges=tuple(
                    sorted((item.start, item.end) for item in pool.excluded_ranges)
                ),
                client_ports=tuple(
                    sorted(
                        (model, port, count)
                        for (model, port), count in port_counts.items()
                    )
                ),
                relay=relay_scope,
            )
        )
    return DhcpCohortScope(
        models[server_id],
        server.interface,
        server.ipv4,
        server.netmask,
        tuple(sorted(scopes, key=lambda scope: scope.name)),
    )
