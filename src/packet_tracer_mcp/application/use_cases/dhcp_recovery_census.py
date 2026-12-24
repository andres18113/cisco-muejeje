"""Bind protected DHCP recovery observations to a single planned server."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from ipaddress import IPv4Address
from typing import Protocol

from ...domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    ServicePlan,
    ServiceVerificationKind,
)
from ...domain.enterprise.models.service_qualification import (
    SP2_ACQUISITION_SAMPLES,
    SP2_ACQUISITION_WAIT_SECONDS,
    SP2_SETTLING_SAMPLES,
)
from ...domain.enterprise.services.dhcp_lease_evidence import (
    ClientReading,
    DhcpServerSubject,
    LeaseTableRequest,
    client_readings,
    requested_scans,
    unobserved_scans,
)
from ...domain.enterprise.services.service_qualification_evidence import ProbeReading
from ...domain.enterprise.services.sp2_acquisition_discriminator import (
    AcquisitionSample,
    acquisition_client_state,
)

#: The census index that precedes every server DHCP effect.
SETTLING_INDEX = 0


class StartPaceBudgetExhausted(Exception):
    """The census after a start could not be spaced from it, so none was read."""


class DhcpCensusProbes(Protocol):
    """Read-only observations required for one protected recovery census."""

    def read_dhcp_clients(self, clients: Sequence[tuple[str, str]]) -> ProbeReading:
        """Observe DHCP mode and identity on the selected client interfaces."""

    def read_client_bindings(self, clients: Sequence[str]) -> ProbeReading:
        """Observe client address, gateway and DNS bindings."""

    def read_dhcp_server_policy(self, server: str, interface: str) -> ProbeReading:
        """Observe process state and pool policy on the selected server port."""

    def read_dhcp_lease_calibration(
        self, server: str, interface: str, pool_windows: Sequence[tuple[str, int]]
    ) -> ProbeReading:
        """Observe physical leases within the selected pool windows."""


@dataclass(frozen=True)
class DhcpRecoveryCensusTarget:
    """Exact transport coordinates for one host's pool and client census."""

    server: str
    interface: str
    clients: tuple[tuple[str, str], ...]
    pool_windows: tuple[tuple[str, int], ...]
    client_pools: Mapping[str, ConfigureServerDhcpPool]

    @property
    def subject(self) -> DhcpServerSubject:
        """The server port that every policy and lease reply must describe."""
        return DhcpServerSubject(self.server, self.interface)

    @property
    def table_requests(self) -> tuple[LeaseTableRequest, ...]:
        """Each requested window with the capacity planned for its pool."""
        capacity = {
            item.effective_pool_name: item.max_users
            for item in self.client_pools.values()
        }
        return tuple(
            LeaseTableRequest(pool, window, capacity[pool])
            for pool, window in self.pool_windows
        )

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

    def reads(
        self, probes: DhcpCensusProbes
    ) -> Mapping[str, Callable[[], ProbeReading]]:
        """Provide the exact calls so the caller can record every observation."""
        return {
            "clients": lambda: probes.read_dhcp_clients(self.clients),
            "bindings": lambda: probes.read_client_bindings(
                tuple(name for name, _port in self.clients)
            ),
            "server": lambda: probes.read_dhcp_server_policy(
                self.server, self.interface
            ),
            "leases": lambda: probes.read_dhcp_lease_calibration(
                self.server, self.interface, self.pool_windows
            ),
        }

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
            scans=requested_scans(leases.payload, self.subject, self.table_requests)
            if leases.observed
            else unobserved_scans(pools, leases.cause),
            read_causes=tuple(
                f"{name}:{reading.cause}"
                for name, reading in readings.items()
                if not reading.observed
            ),
        ), server.payload if server.observed else None

    def assemble_clients(self, reading: ProbeReading) -> AcquisitionSample:
        """Evaluate only the clients, before any server effect exists."""
        return AcquisitionSample(
            index=SETTLING_INDEX,
            readings=client_readings(
                reading.payload,
                tuple(name for name, _port in self.clients),
                interfaces=dict(self.clients),
            )
            if reading.observed
            else {},
            bindings=None,
            scans={},
            read_causes=() if reading.observed else (f"clients:{reading.cause}",),
        )

    def still_asking(self, sample: AcquisitionSample) -> tuple[str, ...]:
        """Name each client that may still request an address, or is unknown.

        A client with a readable address, or outside DHCP mode, sends no request
        that a new pool could answer. An unread client, or text that is not an
        address, is not evidence of that.
        """
        return tuple(
            name
            for name, _port in self.clients
            if _may_be_asking(sample.readings.get(name))
        )


def _may_be_asking(reading: ClientReading | None) -> bool:
    state = acquisition_client_state(reading)
    if reading is None or state in {"no_address", "unobserved"}:
        return True
    if state != "not_link_local":
        return False
    try:
        return IPv4Address(reading.ipv4).is_unspecified
    except ValueError:
        return True


def settle_clients(
    target: DhcpRecoveryCensusTarget,
    observe: Callable[[], ProbeReading],
    wait: Callable[[float], bool],
) -> AcquisitionSample:
    """Read the clients until none is asking, within one finite window.

    `wait` pauses once and returns whether the whole pause was granted.
    """
    waited = 0.0
    sample = target.assemble_clients(observe())
    for _ in range(SP2_SETTLING_SAMPLES - 1):
        if not target.still_asking(sample):
            break
        if not wait(SP2_ACQUISITION_WAIT_SECONDS):
            return replace(
                sample,
                wait_seconds=waited,
                read_causes=(*sample.read_causes, "dhcp_settling_window_budget"),
            )
        waited += SP2_ACQUISITION_WAIT_SECONDS
        sample = target.assemble_clients(observe())
    return replace(sample, wait_seconds=waited)


def compose_dhcp_census_reader(
    probes: DhcpCensusProbes,
    sleep: Callable[[float], None],
    wait_allowance: Callable[[], float] | None = None,
) -> Callable[[DhcpRecoveryCensusTarget, int], tuple[AcquisitionSample, object]]:
    """Bind read-only census calls with their two bounded passive windows.

    Index `SETTLING_INDEX` reads only the clients, before any server effect.
    Index 1 is the first complete census, before the first possible start. Each
    later one follows a possible start, so it is read one interval after it.
    """

    def read(
        target: DhcpRecoveryCensusTarget, index: int
    ) -> tuple[AcquisitionSample, object]:
        def wait(seconds: float) -> bool:
            if wait_allowance is not None and wait_allowance() < seconds:
                return False
            sleep(seconds)
            return True

        if index == SETTLING_INDEX:
            clients = target.reads(probes)["clients"]
            return settle_clients(target, clients, wait), None

        def observe() -> tuple[AcquisitionSample, object]:
            return target.assemble(
                index, {name: call() for name, call in target.reads(probes).items()}
            )

        if index > 1 and not wait(SP2_ACQUISITION_WAIT_SECONDS):
            raise StartPaceBudgetExhausted
        sample, server = observe()
        if index == 1:
            interval = SP2_ACQUISITION_WAIT_SECONDS
            for _ in range(SP2_ACQUISITION_SAMPLES - 1):
                if sample.read_causes or not any(
                    acquisition_client_state(item) == "no_address"
                    for item in sample.readings.values()
                ):
                    break
                if not wait(interval):
                    return replace(
                        sample, read_causes=("dhcp_recovery_passive_window_budget",)
                    ), server
                sample, server = observe()
        return sample, server

    return read
