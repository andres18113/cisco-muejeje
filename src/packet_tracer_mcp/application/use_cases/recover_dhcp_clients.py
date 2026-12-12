"""Execute protected DHCP recovery before dependent service verification."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from ...domain.enterprise.models.configuration import SetEndpointDhcp
from ...domain.enterprise.models.configuration_runtime import (
    RuntimeActionMutation,
    decide_mutation,
    sanitized_mutation_snapshot,
)
from ...domain.enterprise.models.service_plan import (
    AcquireDhcpLease,
    ConfigureServerDhcpPool,
    EnableServerDhcp,
    ServicePhase,
    ServicePlan,
    ServiceType,
    ServiceVerificationExpectation,
    ServiceVerificationKind,
)
from ...domain.enterprise.services.dhcp_lease_evidence import normalized_mac
from ...domain.enterprise.services.sp2_acquisition_discriminator import (
    AcquisitionSample,
)
from ...domain.enterprise.services.sp2_eligible_acquisition import (
    classify_recovery_clients,
)
from .dhcp_recovery_census import DhcpRecoveryCensusTarget

DhcpCensusReader = Callable[
    [DhcpRecoveryCensusTarget, int], tuple[AcquisitionSample, object]
]


@dataclass(frozen=True)
class DhcpRecoveryResult:
    """Refusals by lease expectation and any unresolved acquisition effect."""

    blocked: Mapping[str, str] = field(default_factory=dict)
    outcome_unknown: bool = False
    expected_macs: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DhcpRecoveryClient:
    """One client bound to its product lease expectation and E5 action."""

    lease: ServiceVerificationExpectation
    action: AcquireDhcpLease


@dataclass(frozen=True)
class ProductDhcpRecovery:
    """The authorized complete state-only cohort and its census port."""

    target: DhcpRecoveryCensusTarget
    clients: Mapping[str, DhcpRecoveryClient]
    server_actions: frozenset[str]
    read_census: DhcpCensusReader

    @classmethod
    def bind(
        cls,
        plan: ServicePlan,
        modes: Sequence[SetEndpointDhcp],
        names: Mapping[str, str],
        read_census: DhcpCensusReader,
    ) -> ProductDhcpRecovery:
        """Refuse partial or ambiguous policy before any E5 mutation."""
        server_actions = [
            item
            for item in plan.actions
            if isinstance(item, ConfigureServerDhcpPool | EnableServerDhcp)
        ]
        server_ids = {item.host_device_id for item in server_actions}
        if len(server_ids) != 1 or any(
            isinstance(item, AcquireDhcpLease) for item in plan.actions
        ):
            raise ValueError(
                "Recovery requires one complete state-only DHCP server cohort."
            )
        target = DhcpRecoveryCensusTarget.from_plan(plan, next(iter(server_ids)), names)
        modes_by_device = {item.device_id: item for item in modes}
        clients: dict[str, DhcpRecoveryClient] = {}
        for lease in plan.verification_expectations:
            if lease.kind is not ServiceVerificationKind.DHCP_LEASE:
                continue
            device_id = lease.client_device_id or ""
            name = names[device_id]
            mode = modes_by_device.get(device_id)
            if (
                mode is None
                or mode.interface != lease.expected.get("interface")
                or mode.segment_id != target.client_pools[name].segment_id
                or lease.client_model != "PC-PT"
                or lease.expected.get("state_only") is not True
            ):
                raise ValueError(
                    "Recovery requires exact state-only PC-PT mode and pool bindings."
                )
            clients[name] = DhcpRecoveryClient(
                lease, _recovery_action(target, name, lease, mode)
            )
        return cls(
            target, clients, frozenset(item.id for item in server_actions), read_census
        )


def _recovery_action(
    target: DhcpRecoveryCensusTarget,
    name: str,
    expectation: ServiceVerificationExpectation,
    mode: SetEndpointDhcp,
) -> AcquireDhcpLease:
    """Build the stable admission template before any effect."""
    pool = target.client_pools[name]
    claim = f"dhcp-recovery/{expectation.id}"
    return AcquireDhcpLease(
        id=claim,
        phase=ServicePhase.ACQUISITION,
        service_id=pool.service_id,
        service_type=ServiceType.DHCP,
        host_device_id=mode.device_id,
        host_device_name=name,
        host_model=expectation.client_model,
        site_id=mode.site_id,
        required_capability="client_dhcp_acquisition",
        interface=mode.interface,
        segment_id=pool.segment_id,
        server_device_id=pool.host_device_id,
        server_device_name=target.server,
        pool_name=pool.effective_pool_name,
        network=pool.network,
        prefix=pool.prefix,
        netmask=pool.netmask,
        claim_ref=claim,
        required_address_state="link_local",
    )


def recover_dhcp_clients(
    target: DhcpRecoveryCensusTarget,
    clients: Mapping[str, DhcpRecoveryClient],
    *,
    read_census: DhcpCensusReader,
    forwarding_ready: Callable[[str], bool],
    persist: Callable[[dict], bool],
    apply_actions: Callable[[Sequence[AcquireDhcpLease]], list[RuntimeActionMutation]],
    nonce: Callable[[], str],
) -> DhcpRecoveryResult:
    """Resolve or start each member once, with write-ahead and no blind retry."""
    blocked: dict[str, str] = {}
    pending = dict(clients)
    expected_macs: dict[str, str] = {}
    started: set[str] = set()
    lease_ids = tuple(client.lease.id for client in clients.values())
    index = 0
    while True:
        index += 1
        try:
            sample, server = read_census(target, index)
        except Exception as exc:
            persist({"event": "census_unobserved", "exception": type(exc).__name__})
            return DhcpRecoveryResult(
                dict.fromkeys(lease_ids, "dhcp_recovery_census_unobserved")
            )
        cohort = classify_recovery_clients(target.client_pools, sample, server)
        pending_lease_rows = set()
        contradictions = []
        for name, client in clients.items():
            pin = expected_macs.get(client.lease.id)
            reading = sample.readings.get(name)
            if pin is None:
                continue
            if (
                reading
                and reading.observed
                and normalized_mac(reading.mac) != normalized_mac(pin)
            ):
                contradictions.append(f"dhcp_recovery_identity_changed:{name}")
            pool = target.client_pools[name].effective_pool_name
            scan = sample.scans.get(pool)
            if name in started and scan is not None:
                rows = scan.rows_with_normalized_mac(pin)
                if len(rows) == 1 and rows[0].port == client.action.interface:
                    pending_lease_rows.add(f"client_row_present:{name}:{pool}")
                elif rows:
                    contradictions.append(
                        f"dhcp_recovery_intended_lease_identity_changed:{name}"
                    )
        causes = tuple(
            cause for cause in cohort.causes if cause not in pending_lease_rows
        ) + tuple(contradictions)
        if causes:
            persist(
                {
                    "event": "shared_refusal",
                    "sample": sample.index,
                    "causes": causes,
                }
            )
            return DhcpRecoveryResult(
                dict.fromkeys(
                    lease_ids,
                    "dhcp_recovery_shared_refusal",
                )
            )
        eligible = set(cohort.eligible)
        for name in tuple(pending):
            if name in eligible:
                continue
            client = pending.pop(name)
            state = cohort.observations[name]
            if state == "assigned_observer":
                expected_macs[client.lease.id] = sample.readings[name].mac
            else:
                blocked[client.lease.id] = "dhcp_recovery:" + state
        if not pending:
            break
        name = next(iter(pending))
        client = pending.pop(name)
        expectation = client.lease
        if not forwarding_ready(expectation.id):
            blocked[expectation.id] = "dhcp_recovery_forwarding_unverified"
            continue
        observed_mac = sample.readings[name].mac
        expected_macs[expectation.id] = observed_mac
        action = client.action.model_copy(
            update={"nonce": nonce(), "observed_client_mac": observed_mac}
        )
        if not action.nonce or not persist(
            {
                "event": "start_intent",
                "sample": sample.index,
                "expectation_id": expectation.id,
                "observed_mac": observed_mac,
                "action": action.model_dump(mode="json"),
            }
        ):
            return DhcpRecoveryResult(
                dict.fromkeys(
                    lease_ids,
                    "dhcp_recovery_intent_unpersisted",
                )
            )
        try:
            rows = apply_actions([action])
        except Exception as exc:
            rows = []
            failure = type(exc).__name__
        else:
            failure = ""
        row = (
            rows[0]
            if len(rows) == 1
            and rows[0].action_id == action.id
            and rows[0].operation is action.operation
            else None
        )
        decision = decide_mutation(row) if row is not None else None
        outcome = "unknown"
        if row is not None and decision is not None and not row.call_error:
            if decision.row == "22" and row.attempted is True:
                outcome = "dispatched"
            elif decision.row in {"1", "2", "21"}:
                outcome = "refused"
        persisted = persist(
            {
                "event": "start_outcome",
                "expectation_id": expectation.id,
                "outcome": outcome,
                "mutation": sanitized_mutation_snapshot(row).model_dump(mode="json")
                if row
                else None,
                "exception": failure,
            }
        )
        if not persisted or outcome == "unknown":
            return DhcpRecoveryResult(
                dict.fromkeys(
                    lease_ids,
                    "dhcp_recovery_outcome_unknown",
                ),
                outcome_unknown=True,
            )
        if outcome == "dispatched":
            started.add(name)
        if (
            outcome == "refused"
            and row is not None
            and row.cause.startswith("qualification_dispatch_refused:")
        ):
            return DhcpRecoveryResult(
                dict.fromkeys(lease_ids, "dhcp_recovery_dispatch_not_admitted")
            )
        if (
            outcome == "refused"
            and row is not None
            and row.cause != "dhcp_client_not_link_local"
        ):
            blocked[expectation.id] = "dhcp_recovery_start_refused"
    return DhcpRecoveryResult(blocked, expected_macs=expected_macs)
