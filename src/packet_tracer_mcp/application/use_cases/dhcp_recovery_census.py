"""Bind protected DHCP recovery observations to a single planned server."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ...domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    ServicePlan,
    ServiceVerificationKind,
)
from ...domain.enterprise.services.dhcp_lease_evidence import (
    client_readings,
    scans_by_pool,
    unobserved_scans,
)
from ...domain.enterprise.services.service_qualification_evidence import ProbeReading
from ...domain.enterprise.services.sp2_acquisition_discriminator import (
    AcquisitionSample,
)


@dataclass(frozen=True)
class DhcpRecoveryCensusTarget:
    """Exact transport coordinates for one host's pool and client census."""

    server: str
    interface: str
    clients: tuple[tuple[str, str], ...]
    pool_windows: tuple[tuple[str, int], ...]
    client_pools: Mapping[str, ConfigureServerDhcpPool]

    @classmethod
    def from_plan(
        cls,
        plan: ServicePlan,
        server_id: str,
        deployed_names: Mapping[str, str],
    ) -> DhcpRecoveryCensusTarget:
        """Derive the entire server cohort or refuse an incomplete binding."""
        pools = [
            item
            for item in plan.actions
            if isinstance(item, ConfigureServerDhcpPool)
            and item.host_device_id == server_id
        ]
        by_service = {item.service_id: item for item in pools}
        physical = {item.effective_pool_name for item in pools}
        interfaces = {item.interface for item in pools}
        server = deployed_names.get(server_id)
        if (
            not server
            or len(interfaces) != 1
            or "" in interfaces
            or "" in physical
            or len(by_service) != len(pools)
            or len(physical) != len(pools)
        ):
            raise ValueError("Incomplete or ambiguous DHCP server census binding.")
        interface = next(iter(interfaces))
        clients: dict[str, str] = {}
        client_pools: dict[str, ConfigureServerDhcpPool] = {}
        for item in plan.verification_expectations:
            if (
                item.kind is not ServiceVerificationKind.DHCP_LEASE
                or item.host_device_id != server_id
            ):
                continue
            name = deployed_names.get(item.client_device_id or "")
            port = item.expected.get("interface")
            pool = by_service.get(item.service_id)
            if (
                not name
                or name == server
                or name in clients
                or not isinstance(port, str)
                or not port
                or pool is None
                or pool.effective_pool_name != item.expected.get("effective_pool_name")
                or interface != item.expected.get("server_interface")
            ):
                raise ValueError("Incomplete or ambiguous DHCP client census binding.")
            clients[name] = port
            client_pools[name] = pool
        if {item.service_id for item in client_pools.values()} != by_service.keys():
            raise ValueError(
                "DHCP census must include clients from every physical pool."
            )
        return cls(
            server=server,
            interface=interface,
            clients=tuple(clients.items()),
            pool_windows=tuple(
                sorted((item.effective_pool_name, item.max_users + 2) for item in pools)
            ),
            client_pools=client_pools,
        )

    def assemble(
        self, index: int, readings: Mapping[str, ProbeReading]
    ) -> tuple[AcquisitionSample, object]:
        """Evaluate only correlated reads and retain a cause for each missing read."""
        clients, bindings, server, leases = (
            readings[name] for name in ("clients", "bindings", "server", "leases")
        )
        names = tuple(name for name, _port in self.clients)
        pools = tuple(name for name, _window in self.pool_windows)
        return AcquisitionSample(
            index=index,
            readings=client_readings(
                clients.payload, names, interfaces=dict(self.clients)
            )
            if clients.observed
            else {},
            bindings=bindings.payload.get("clients") if bindings.observed else None,
            scans=scans_by_pool(leases.payload, pools)
            if leases.observed
            else unobserved_scans(pools, leases.cause),
            read_causes=tuple(
                f"{name}:{reading.cause}"
                for name, reading in readings.items()
                if not reading.observed
            ),
        ), server.payload if server.observed else None
