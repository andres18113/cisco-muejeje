"""Fixture and terminal observations shared by SP-2 qualification workflows."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ...domain.enterprise.models.configuration import SetEndpointDhcp
from ...domain.enterprise.models.configuration_runtime import ActionExecutionStatus
from ...domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    ServiceVerificationKind,
)
from ...domain.enterprise.models.service_qualification import (
    SP2_MIXED_CLIENT_KINDS,
    SP2_MIXED_SERVER,
    MeasurementConclusion,
)
from ...domain.enterprise.services.dhcp_lease_evidence import (
    client_readings,
    normalized_mac,
    scans_by_pool,
    unobserved_scans,
)
from ...domain.enterprise.services.qualification_terminal_evidence import (
    sp2_mixed_bindings_usable,
    sp2_mixed_scan_complete,
    sp2_mixed_server_complete,
    terminal_router_rows_complete,
)
from ...domain.enterprise.services.service_qualification_evidence import Assessment
from ..use_cases.dhcp_recovery_census import DhcpRecoveryCensusTarget
from .contracts import Q3ProductContract
from .execution import Execution
from .product_support import capture_terminal_routers

SP2_MIXED_ROUTERS = ("HQ-EDGE-RTR-01", "BR1-EDGE-RTR-01", "BR2-EDGE-RTR-01")
#: Each site's segment and the physical pool the strategy assigns to it: the
#: native pool where the server sits, the segment's named pool elsewhere.
SP2_MIXED_PHYSICAL_POOLS = {
    "hq-data": "serverPool",
    "br1-data": "BR1_DATA",
    "br2-data": "BR2_DATA",
}


def sp2_fixture_mismatch(execution: Execution, contract: Q3ProductContract) -> str:
    """Bind the contract's devices, links and inventory to the stage fixture."""
    definition = execution.definition
    if {(item.name, item.model) for item in contract.topology.devices} != {
        (item.name, item.model) for item in definition.fixtures
    }:
        return "sp2_mixed_device_fixture_changed"
    if {
        (item.device_a, item.port_a, item.device_b, item.port_b, item.cable)
        for item in contract.topology.links
    } != {
        (item.device_a, item.port_a, item.device_b, item.port_b, item.cable)
        for item in definition.links
    }:
        return "sp2_mixed_link_fixture_changed"
    ports: dict[str, set[str]] = {
        item.name: set() for item in contract.topology.devices
    }
    for link in contract.topology.links:
        ports[link.device_a].add(link.port_a)
        ports[link.device_b].add(link.port_b)
    if {
        (item.device_name, item.model, tuple(item.interfaces))
        for item in contract.inventory
    } != {
        (item.name, item.model, tuple(sorted(ports[item.name])))
        for item in definition.fixtures
    }:
        return "sp2_mixed_inventory_changed"

    return ""


def _sp2_mixed_segments(contract: Q3ProductContract) -> dict[str, str]:
    """Return each selected client's planned segment from its E5 mode action."""
    return {
        item.device_name: item.segment_id
        for item in contract.configuration_plan.actions
        if isinstance(item, SetEndpointDhcp)
    }


def sp2_client_facts(
    contract: Q3ProductContract, by_id: Mapping[str, Any]
) -> dict[str, dict[str, Any]]:
    """Return every selected client's check outcomes and lease attribution."""
    segments = _sp2_mixed_segments(contract)
    facts: dict[str, dict[str, Any]] = {}
    for item in contract.service_plan.verification_expectations:
        if item.kind not in SP2_MIXED_CLIENT_KINDS or not item.client_device_name:
            continue
        observed = by_id.get(item.id)
        entry = facts.setdefault(
            item.client_device_name,
            {
                "segment": segments.get(item.client_device_name, ""),
                "intended_pool": SP2_MIXED_PHYSICAL_POOLS.get(
                    segments.get(item.client_device_name, ""), ""
                ),
                "checks": {},
            },
        )
        status = observed.status.value if observed is not None else "absent"
        checks = entry["checks"]
        # A kind planned twice must verify twice; the worst outcome is kept.
        if checks.get(item.kind.value, "verified") == "verified":
            checks[item.kind.value] = status
        if item.kind is ServiceVerificationKind.DHCP_LEASE and observed is not None:
            values = observed.observed or {}
            entry["lease"] = {
                "claim_level": observed.claim_level,
                "effective_pool_name": values.get("effective_pool_name", ""),
                "client_ipv4": values.get("client_ipv4", ""),
                "client_netmask": values.get("client_netmask", ""),
                "client_mac": values.get("client_mac", ""),
                "cause": observed.cause,
            }
    return facts


def sp2_client_accepted(entry: Mapping[str, Any]) -> bool:
    """Require every client check and attribution to the intended pool."""
    lease = entry.get("lease") or {}
    return (
        all(
            entry["checks"].get(kind.value) == ActionExecutionStatus.VERIFIED.value
            for kind in SP2_MIXED_CLIENT_KINDS
        )
        and lease.get("claim_level") == "attributed_to_effective_server_pool"
        and bool(entry.get("intended_pool"))
        and lease.get("effective_pool_name") == entry["intended_pool"]
    )


@dataclass(frozen=True)
class Sp2ProductRun:
    """The measurement names and pool bindings of one mixed or capacity run."""

    label: str
    product_id: str
    final_id: str
    product_procedure: str
    final_procedure: str
    clients: tuple[str, ...]
    #: Every physical pool the strategy assigns, sorted.
    pools: tuple[str, ...]
    census_target: DhcpRecoveryCensusTarget


def sp2_product_run(
    execution: Execution, contract: Q3ProductContract, *, label: str
) -> Sp2ProductRun:
    """Name this run's measurements and bind each client to its planned pool."""
    names = {
        item.semantic_device_id: item.deployed_name
        for item in contract.manifest.bindings
    }
    server_id = next(
        item.host_device_id
        for item in contract.service_plan.actions
        if isinstance(item, ConfigureServerDhcpPool)
    )
    census_target = DhcpRecoveryCensusTarget.from_plan(
        contract.service_plan, server_id, names
    )
    procedure_label = label.replace("-", "_")
    return Sp2ProductRun(
        label=label,
        product_id=f"M-SP2-{label}-PRODUCT",
        final_id=f"M-SP2-{label}-FINAL",
        product_procedure=f"SP2_{procedure_label}_PRODUCT",
        final_procedure=f"SP2_{procedure_label}_FINAL",
        clients=execution.definition.selected_clients,
        pools=tuple(name for name, _window in census_target.pool_windows),
        census_target=census_target,
    )


def observe_sp2_terminal(
    execution: Execution,
    contract: Q3ProductContract,
    run: Sp2ProductRun,
    *,
    acceptance: bool = True,
) -> None:
    """Take the terminal router, binding, client, server and lease inventory.

    With `acceptance` the inventory supports the sample only when every
    client is usable in its pool. Without it (the acquisition discriminator,
    whose controls are meant to stay unserved) it supports only that every
    router, binding, client, server and pool was observed; the usability
    facts are kept either way.
    """
    ids = (run.final_id,)
    if not execution.begin_terminal(ids, run.final_procedure):
        return
    label = run.label.lower()
    clients = run.clients
    pools = run.pools
    client_pools = run.census_target.client_pools
    with execution.procedure(ids):
        routers, capture_available = capture_terminal_routers(
            execution, contract, SP2_MIXED_ROUTERS, f"sp2:{label}:final:routers"
        )
        with execution.ledger.purpose_of(f"sp2:{label}:final:clients"):
            binding_read = execution.probes.read_client_bindings(clients)
        bindings = (
            binding_read.payload.get("clients")
            if binding_read.observed and isinstance(binding_read.payload, dict)
            else None
        )
        with execution.ledger.purpose_of(f"sp2:{label}:final:client-macs"):
            client_read = execution.probes.read_dhcp_clients(
                tuple((name, "FastEthernet0") for name in clients)
            )
        readings = (
            client_readings(client_read.payload, clients)
            if client_read.observed and isinstance(client_read.payload, Mapping)
            else {}
        )
        with execution.ledger.purpose_of(f"sp2:{label}:final:server"):
            server_read = execution.probes.read_dhcp_server_baseline(
                SP2_MIXED_SERVER, "FastEthernet0"
            )
        with execution.ledger.purpose_of(f"sp2:{label}:final:leases"):
            lease_read = execution.probes.read_dhcp_lease_calibration(
                SP2_MIXED_SERVER,
                "FastEthernet0",
                run.census_target.pool_windows,
            )
        scans = (
            scans_by_pool(lease_read.payload, pools)
            if lease_read.observed and isinstance(lease_read.payload, Mapping)
            else unobserved_scans(pools, lease_read.cause)
        )
        server = server_read.payload if server_read.observed else None
        usable = (
            terminal_router_rows_complete(routers, SP2_MIXED_ROUTERS)
            and set(client_pools) == set(clients)
            and sp2_mixed_bindings_usable(bindings, client_pools)
            and set(readings) == set(clients)
            and all(
                readings[str(row.get("device"))].observed
                and readings[str(row.get("device"))].mode is True
                and readings[str(row.get("device"))].ipv4 == row.get("ipv4")
                for row in bindings
            )
            and sp2_mixed_server_complete(server, pools)
            and set(scans) == set(pools)
            and all(
                sp2_mixed_scan_complete(
                    scans[name],
                    [
                        (
                            readings[client].ipv4,
                            normalized_mac(readings[client].mac),
                        )
                        for client, pool in client_pools.items()
                        if pool.effective_pool_name == name
                    ],
                )
                for name in pools
            )
        )
        complete = (
            usable
            if acceptance
            else _sp2_terminal_observed(
                routers, bindings, readings, server, scans, clients, pools
            )
        )
        if acceptance and complete:
            complete = all(
                tuple(
                    row.port
                    for row in scans[
                        client_pools[name].effective_pool_name
                    ].rows_with_ip(readings[name].ipv4)
                )
                == (interface,)
                for name, interface in run.census_target.clients
            )
        router_arp: list[object] = []
        product_measurement = next(
            (
                item
                for item in execution.record.measurements
                if item.experiment_id == run.product_id
            ),
            None,
        )
        if (
            acceptance
            and product_measurement
            and product_measurement.conclusion
            is not MeasurementConclusion.SUPPORTED_IN_SAMPLE
        ):
            # Leases alone do not explain a client that gets no answer (E23).
            router_arp, _available = capture_terminal_routers(
                execution,
                contract,
                SP2_MIXED_ROUTERS,
                f"sp2:{label}:final:router-arp",
                reader_method="capture_arp_text",
            )
        if (
            acceptance
            and complete
            and product_measurement
            and product_measurement.conclusion
            is MeasurementConclusion.SUPPORTED_IN_SAMPLE
        ):
            product_clients = product_measurement.facts["clients"]
            complete = all(
                (reading.ipv4, reading.netmask, normalized_mac(reading.mac))
                == (
                    lease["client_ipv4"],
                    lease["client_netmask"],
                    normalized_mac(lease["client_mac"]),
                )
                for name, reading in readings.items()
                for lease in [product_clients[name]["lease"]]
            )
        execution.conclude(
            run.final_id,
            Assessment(
                MeasurementConclusion.SUPPORTED_IN_SAMPLE
                if complete
                else MeasurementConclusion.INCONCLUSIVE,
                facts={
                    "routers": routers,
                    "router_capture_available": capture_available,
                    **({"router_arp": router_arp} if router_arp else {}),
                    "client_bindings": bindings,
                    "client_binding_read": binding_read.cause
                    if not binding_read.observed
                    else "observed",
                    "client_readings": {
                        name: {
                            key: value
                            for key, value in item.__dict__.items()
                            if key != "raw_rows"
                        }
                        for name, item in readings.items()
                    },
                    "server": dict(server) if isinstance(server, Mapping) else {},
                    "server_read": server_read.cause
                    if not server_read.observed
                    else "observed",
                    "scans": {name: item.as_facts() for name, item in scans.items()},
                    "complete": complete,
                    **({} if acceptance else {"usable": usable}),
                },
                causes=[]
                if complete
                else [
                    "sp2_mixed_final_inventory_incomplete"
                    if acceptance
                    else "sp2_acquisition_final_inventory_unobserved"
                ],
                limitations=[
                    "terminal_inventory_is_not_product_acceptance",
                    "positive_row_does_not_establish_table_end",
                ],
            ),
        )
    execution.finish(run.final_procedure)


def _sp2_terminal_observed(
    routers, bindings, readings, server, scans, clients, pools
) -> bool:
    """Whether every terminal reading was observed, usable or not.

    Only the acquisition discriminator asks this; the mixed and capacity
    terminals keep their acceptance predicate. A binding row must name its
    client as text; any malformed row leaves the inventory unobserved.
    """
    devices = (
        [row.get("device") for row in bindings if isinstance(row, Mapping)]
        if isinstance(bindings, list)
        else None
    )
    return bool(
        terminal_router_rows_complete(routers, SP2_MIXED_ROUTERS)
        and devices is not None
        and len(devices) == len(bindings)
        and all(isinstance(device, str) for device in devices)
        and sorted(devices) == sorted(clients)
        and set(readings) == set(clients)
        and all(item.observed for item in readings.values())
        and isinstance(server, Mapping)
        and set(scans) == set(pools)
        and all(item.observed for item in scans.values())
    )
