"""Bind protected DHCP recovery observations to a single planned server."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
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
    LeaseScan,
    LeaseTableRequest,
    client_readings,
    requested_scans,
    unobserved_scans,
)
from ...domain.enterprise.services.dhcp_table_tail import (
    LeaseTail,
    extended_scans,
    lease_tails,
)
from ...domain.enterprise.services.service_qualification_evidence import ProbeReading
from ...domain.enterprise.services.sp2_acquisition_discriminator import (
    AcquisitionSample,
    acquisition_client_state,
)

#: The census index that precedes every server DHCP effect.
SETTLING_INDEX = 0


CensusReading = tuple[AcquisitionSample, object]


class CensusInterrupted(Exception):
    """A census that failed after it had read something.

    `samples` keeps each earlier sample of the same window and the parts of the
    interrupted one that were read, so the record can still show them.
    """

    def __init__(
        self, cause: Exception, samples: tuple[AcquisitionSample, ...]
    ) -> None:
        """Keep the original error and what was read before it."""
        super().__init__(type(cause).__name__)
        self.cause = cause
        self.samples = samples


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

    def read_dhcp_lease_tail(
        self, server: str, interface: str, tails: Sequence[tuple[str, int, int]]
    ) -> ProbeReading:
        """Observe the end of each selected lease table."""


@dataclass(frozen=True)
class DhcpStep:
    """What one short read between two starts must confirm."""

    #: Every table as the last confirmed reading left it.
    known: Mapping[str, LeaseScan]
    #: The client whose exchange may still be open, or "", and its pinned MAC.
    started: str
    started_mac: str
    #: The client that would start next.
    upcoming: str

    @property
    def clients(self) -> tuple[str, ...]:
        """The only clients this step reads."""
        return tuple(name for name in (self.started, self.upcoming) if name)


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

    def scans(self, leases: ProbeReading) -> dict[str, LeaseScan]:
        """Classify a complete lease reading of exactly this target's tables."""
        if not leases.observed:
            pools = tuple(name for name, _window in self.pool_windows)
            return unobserved_scans(pools, leases.cause)
        return requested_scans(leases.payload, self.subject, self.table_requests)

    def assemble(
        self, index: int, readings: Mapping[str, ProbeReading]
    ) -> tuple[AcquisitionSample, object]:
        """Evaluate only correlated reads and retain a cause for each missing read."""
        clients, bindings, server, leases = (
            readings[name] for name in ("clients", "bindings", "server", "leases")
        )
        names = tuple(name for name, _port in self.clients)
        return AcquisitionSample(
            index=index,
            readings=client_readings(
                clients.payload, names, interfaces=dict(self.clients)
            )
            if clients.observed
            else {},
            bindings=bindings.payload.get("clients") if bindings.observed else None,
            scans=self.scans(leases),
            read_causes=_unread(readings),
        ), server.payload if server.observed else None

    def _step_tails(self, step: DhcpStep) -> dict[str, LeaseTail]:
        pool = self.client_pools.get(step.started)
        return lease_tails(step.known, pool.effective_pool_name if pool else "")

    def step_reads(
        self, probes: DhcpCensusProbes, step: DhcpStep
    ) -> Mapping[str, Callable[[], ProbeReading]]:
        """Provide the calls of one short read, whose size ignores the cohort."""
        ports = dict(self.clients)
        tails = tuple(
            (name, tail.first, tail.count)
            for name, tail in self._step_tails(step).items()
        )
        return {
            "clients": lambda: probes.read_dhcp_clients(
                tuple((name, ports[name]) for name in step.clients)
            ),
            "bindings": lambda: probes.read_client_bindings(step.clients),
            "server": lambda: probes.read_dhcp_server_policy(
                self.server, self.interface
            ),
            "leases": lambda: probes.read_dhcp_lease_tail(
                self.server, self.interface, tails
            ),
        }

    def assemble_step(
        self, index: int, step: DhcpStep, readings: Mapping[str, ProbeReading]
    ) -> tuple[AcquisitionSample, object]:
        """Join the short read to the known tables, refusing any other change."""
        clients, bindings, server, leases = (
            readings[name] for name in ("clients", "bindings", "server", "leases")
        )
        ports = dict(self.clients)
        return AcquisitionSample(
            index=index,
            readings=client_readings(
                clients.payload,
                step.clients,
                interfaces={name: ports[name] for name in step.clients},
            )
            if clients.observed
            else {},
            bindings=bindings.payload.get("clients") if bindings.observed else None,
            scans=extended_scans(
                leases.payload,
                self.subject,
                self._step_tails(step),
                step.started_mac,
            )
            if leases.observed
            else unobserved_scans(tuple(step.known), leases.cause),
            read_causes=_unread(readings),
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


def _take(
    index: int,
    calls: Mapping[str, Callable[[], ProbeReading]],
    assemble: Callable[[Mapping[str, ProbeReading]], CensusReading],
) -> CensusReading:
    """Make each call once and join the answers, keeping them if that fails."""
    readings: dict[str, ProbeReading] = {}
    try:
        for name, call in calls.items():
            readings[name] = call()
        sample, server = assemble(readings)
    except Exception as exc:
        if not readings:
            raise
        kept = AcquisitionSample(
            index=index,
            readings={},
            bindings=None,
            scans={},
            read_causes=(f"interrupted:{type(exc).__name__}",),
            raw=_received(readings),
        )
        raise CensusInterrupted(exc, (kept,)) from exc
    return replace(sample, raw=_received(readings)), server


def _received(readings: Mapping[str, ProbeReading]) -> dict[str, dict[str, object]]:
    """Copy each answer as it came, before anything is decoded or joined."""
    return {
        name: {
            "observed": reading.observed,
            "cause": reading.cause,
            "payload": deepcopy(reading.payload),
        }
        for name, reading in readings.items()
    }


def _after(earlier: tuple[AcquisitionSample, ...], exc: Exception) -> CensusInterrupted:
    """Put the earlier samples of a window before what a failed one had read."""
    if isinstance(exc, CensusInterrupted):
        return CensusInterrupted(exc.cause, (*earlier, *exc.samples))
    return CensusInterrupted(exc, earlier)


def _unread(readings: Mapping[str, ProbeReading]) -> tuple[str, ...]:
    """Name the cause of each read that did not observe its subject."""
    return tuple(
        f"{name}:{reading.cause}"
        for name, reading in readings.items()
        if not reading.observed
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

    `wait` pauses once and returns whether the whole pause was granted. The
    result holds the last reading, and the earlier ones as `superseded`.
    """

    def read() -> AcquisitionSample:
        return _take(
            SETTLING_INDEX,
            {"clients": observe},
            lambda readings: (target.assemble_clients(readings["clients"]), None),
        )[0]

    waited = 0.0
    samples = [read()]
    causes: tuple[str, ...] = ()
    while len(samples) < SP2_SETTLING_SAMPLES and target.still_asking(samples[-1]):
        try:
            if not wait(SP2_ACQUISITION_WAIT_SECONDS):
                causes = ("dhcp_settling_window_budget",)
                break
            waited += SP2_ACQUISITION_WAIT_SECONDS
            samples.append(read())
        except Exception as exc:
            raise _after(tuple(samples), exc) from exc
    *earlier, last = samples
    return replace(
        last,
        wait_seconds=waited,
        read_causes=(*last.read_causes, *causes),
        superseded=tuple(earlier),
    )


@dataclass(frozen=True)
class DhcpShortReads:
    """The reads that keep the work between two starts independent of the cohort."""

    #: Read one step, one interval after a possible start.
    step: Callable[[DhcpRecoveryCensusTarget, DhcpStep, int], CensusReading]
    #: Read the complete cohort at once, after a step that was not confirmed.
    recheck: Callable[[DhcpRecoveryCensusTarget, int], CensusReading]


@dataclass(frozen=True)
class DhcpCohortReads:
    """Every read that a granted cohort's recovery may use."""

    census: Callable[[DhcpRecoveryCensusTarget, int], CensusReading]
    short: DhcpShortReads


def compose_dhcp_cohort_reads(
    probes: DhcpCensusProbes,
    sleep: Callable[[float], None],
    wait_allowance: Callable[[], float] | None = None,
) -> DhcpCohortReads:
    """Bind the complete and the short reads to one channel and one clock."""

    def step(
        target: DhcpRecoveryCensusTarget, planned: DhcpStep, index: int
    ) -> CensusReading:
        if (
            wait_allowance is not None
            and wait_allowance() < SP2_ACQUISITION_WAIT_SECONDS
        ):
            raise StartPaceBudgetExhausted
        sleep(SP2_ACQUISITION_WAIT_SECONDS)
        return _take(
            index,
            target.step_reads(probes, planned),
            lambda readings: target.assemble_step(index, planned, readings),
        )

    def recheck(target: DhcpRecoveryCensusTarget, index: int) -> CensusReading:
        return _take(
            index,
            target.reads(probes),
            lambda readings: target.assemble(index, readings),
        )

    return DhcpCohortReads(
        compose_dhcp_census_reader(probes, sleep, wait_allowance),
        DhcpShortReads(step, recheck),
    )


def compose_dhcp_census_reader(
    probes: DhcpCensusProbes,
    sleep: Callable[[float], None],
    wait_allowance: Callable[[], float] | None = None,
) -> Callable[[DhcpRecoveryCensusTarget, int], CensusReading]:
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
            return _take(
                index,
                target.reads(probes),
                lambda readings: target.assemble(index, readings),
            )

        if index > 1 and not wait(SP2_ACQUISITION_WAIT_SECONDS):
            raise StartPaceBudgetExhausted
        sample, server = observe()
        if index == 1:
            interval = SP2_ACQUISITION_WAIT_SECONDS
            superseded: tuple[AcquisitionSample, ...] = ()
            for _ in range(SP2_ACQUISITION_SAMPLES - 1):
                if sample.read_causes or not any(
                    acquisition_client_state(item) == "no_address"
                    for item in sample.readings.values()
                ):
                    break
                superseded = (*superseded, sample)
                try:
                    if granted := wait(interval):
                        sample, server = observe()
                except Exception as exc:
                    raise _after(superseded, exc) from exc
                if not granted:
                    return replace(
                        sample,
                        read_causes=("dhcp_recovery_passive_window_budget",),
                        superseded=superseded[:-1],
                    ), server
            sample = replace(sample, superseded=superseded)
        return sample, server

    return read
