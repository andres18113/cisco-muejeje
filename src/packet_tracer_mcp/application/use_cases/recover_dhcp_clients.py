"""Execute protected DHCP recovery before dependent service verification."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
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
from ...domain.enterprise.models.service_qualification import SP2_START_SAMPLES
from ...domain.enterprise.services.dhcp_lease_evidence import LeaseScan, normalized_mac
from ...domain.enterprise.services.sp2_acquisition_discriminator import (
    AcquisitionSample,
    acquisition_client_state,
    binding_observed,
)
from ...domain.enterprise.services.sp2_eligible_acquisition import (
    EligibleCohort,
    classify_recovery_clients,
)
from .dhcp_recovery_census import (
    SETTLING_INDEX,
    DhcpRecoveryCensusTarget,
    DhcpShortReads,
    DhcpStep,
)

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
    short: DhcpShortReads | None = None

    @classmethod
    def bind(
        cls,
        plan: ServicePlan,
        modes: Sequence[SetEndpointDhcp],
        names: Mapping[str, str],
        read_census: DhcpCensusReader,
        short: DhcpShortReads | None = None,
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
            target,
            clients,
            frozenset(item.id for item in server_actions),
            read_census,
            short,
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


def settle_dhcp_clients(
    target: DhcpRecoveryCensusTarget,
    *,
    read_census: DhcpCensusReader,
    persist: Callable[[dict], bool],
) -> str:
    """Return why no server DHCP effect may be sent yet, or "" when one may.

    Clients that are still asking when the pools appear all request at once, and
    Packet Tracer then leased one address to two clients (E22). Clients that gave
    up do not ask again by themselves (E18), so each one can be started alone.
    """
    try:
        sample, _server = read_census(target, SETTLING_INDEX)
    except Exception as exc:
        persist({"event": "clients_unobserved", "exception": type(exc).__name__})
        return f"dhcp_clients_unobserved:{type(exc).__name__}"
    asking = target.still_asking(sample)
    states = Counter(
        acquisition_client_state(sample.readings.get(name))
        for name, _port in target.clients
    )
    persisted = persist(
        {
            "event": "clients_not_settled" if asking else "clients_settled",
            "waited_seconds": sample.wait_seconds,
            "states": dict(sorted(states.items())),
            "asking": list(asking),
            "causes": list(sample.read_causes),
        }
    )
    if asking:
        return f"dhcp_clients_not_settled:{len(asking)}:{asking[0]}"
    return "" if persisted else "dhcp_settling_unpersisted"


def _recovery_causes(
    target: DhcpRecoveryCensusTarget,
    clients: Mapping[str, DhcpRecoveryClient],
    subjects: Collection[str],
    sample: AcquisitionSample,
    cohort: EligibleCohort,
    expected_macs: Mapping[str, str],
    started: Collection[str],
    confirmed: Collection[str],
) -> tuple[str, ...]:
    """Name each contradiction, excusing only a started client's own new row.

    A client is `confirmed` once a reading showed it holding its lease. That row
    may not disappear later.
    """
    pending_lease_rows = set()
    contradictions = []
    for name in subjects:
        client = clients[name]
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
        if (
            name in confirmed
            and pool in sample.complete_pools
            and scan is not None
            and not scan.rows_with_normalized_mac(pin)
        ):
            contradictions.append(f"dhcp_recovery_lease_lost:{name}")
    return tuple(
        cause for cause in cohort.causes if cause not in pending_lease_rows
    ) + tuple(contradictions)


def _step_doubts(
    step: DhcpStep,
    sample: AcquisitionSample,
    cohort: EligibleCohort,
    macs: Mapping[str, str],
    last_sample: bool,
) -> tuple[str, ...]:
    """Name what a short reading left open that only a complete census can settle."""
    doubts = []
    if step.started:
        state = cohort.observations[step.started]
        if state == "unobserved" or (
            last_sample and state not in {"assigned_observer", "eligible"}
        ):
            doubts.append(f"started_client_unsettled:{step.started}:{state}")
    doubts.extend(
        f"binding_unobserved:{name}"
        for name in step.clients
        if not binding_observed(sample.bindings_by_client.get(name))
    )
    state = cohort.observations[step.upcoming]
    reading = sample.readings.get(step.upcoming)
    if state != "eligible":
        doubts.append(f"next_client_not_eligible:{step.upcoming}:{state}")
    elif reading is None or normalized_mac(reading.mac) != macs.get(step.upcoming):
        doubts.append(f"next_client_identity_changed:{step.upcoming}")
    return tuple(doubts)


def _refused_scans(sample: AcquisitionSample) -> dict[str, dict]:
    """Name why each unread pool was refused and which rows share an identity."""
    refused = {}
    for pool, scan in sample.scans.items():
        if pool in sample.complete_pools:
            continue
        addresses = Counter(row.ip for row in scan.rows)
        macs = Counter(normalized_mac(row.mac) for row in scan.rows)
        refused[pool] = {
            "cause": scan.cause or f"scan_ended_by:{scan.termination}",
            "scan_error": str(scan.end_observation.get("scan_error") or ""),
            "rows": len(scan.rows),
            "repeated_rows": [
                {"index": row.index, "ip": row.ip, "mac": row.mac}
                for row in scan.rows
                if addresses[row.ip] > 1 or macs[normalized_mac(row.mac)] > 1
            ],
        }
    return refused


def recover_dhcp_clients(
    target: DhcpRecoveryCensusTarget,
    clients: Mapping[str, DhcpRecoveryClient],
    *,
    read_census: DhcpCensusReader,
    forwarding_ready: Callable[[str], bool],
    persist: Callable[[dict], bool],
    apply_actions: Callable[[Sequence[AcquireDhcpLease]], list[RuntimeActionMutation]],
    nonce: Callable[[], str],
    short: DhcpShortReads | None = None,
) -> DhcpRecoveryResult:
    """Resolve or start each member once, with write-ahead and no blind retry.

    One start is outstanding at a time: the next client waits until a later
    census shows the started one holding its lease, or back on link-local with
    no lease row after `SP2_START_SAMPLES` readings.

    The first reading and the last one are complete censuses. With `short`, the
    readings between them observe only the started and the next client, the
    server policy and the end of each lease table. A complete census decides
    whatever a short reading does not confirm, before any other start.
    """
    blocked: dict[str, str] = {}
    pending = dict(clients)
    expected_macs: dict[str, str] = {}
    started: set[str] = set()
    confirmed: set[str] = set()
    outstanding, samples = "", 0
    lease_ids = tuple(client.lease.id for client in clients.values())
    index = 0
    known: Mapping[str, LeaseScan] = {}
    macs: dict[str, str] = {}
    counts = {"complete_censuses": 0, "short_reads": 0}

    def judge(
        sample: AcquisitionSample, server: object, subjects: Collection[str]
    ) -> tuple[EligibleCohort, tuple[str, ...]]:
        cohort = classify_recovery_clients(
            target.client_pools, sample, server, target.subject, subjects
        )
        return cohort, _recovery_causes(
            target,
            clients,
            subjects,
            sample,
            cohort,
            expected_macs,
            started,
            confirmed,
        )

    def finish(sample: AcquisitionSample, cohort: EligibleCohort) -> DhcpRecoveryResult:
        """Block each confirmed client that this complete census no longer shows."""
        for name in sorted(confirmed):
            state = cohort.observations[name]
            if state != "assigned_observer":
                blocked[clients[name].lease.id] = "dhcp_recovery_final:" + state
        if not persist(
            {
                "event": "recovery_ended",
                "sample": sample.index,
                "clients": len(clients),
                "blocked": len(blocked),
                "leases": {name: len(scan.rows) for name, scan in known.items()},
                **counts,
            }
        ):
            return DhcpRecoveryResult(
                dict.fromkeys(lease_ids, "dhcp_recovery_observation_unpersisted")
            )
        return DhcpRecoveryResult(blocked, expected_macs=expected_macs)

    while True:
        index += 1
        undecided = ""
        step = (
            DhcpStep(
                known,
                outstanding,
                expected_macs[clients[outstanding].lease.id] if outstanding else "",
                next(iter(pending)),
            )
            if short is not None and known and pending
            else None
        )
        try:
            if step is None or short is None:
                sample, server = read_census(target, index)
            else:
                sample, server = short.step(target, step, index)
            cohort, causes = judge(sample, server, step.clients if step else clients)
            if step is not None and short is not None:
                counts["short_reads"] += 1
                doubts = causes + _step_doubts(
                    step, sample, cohort, macs, samples + 1 >= SP2_START_SAMPLES
                )
                if outstanding and samples + 1 >= SP2_START_SAMPLES:
                    # The last reading decides the exchange. The census below
                    # judges the whole cohort but cannot settle this start.
                    state = cohort.observations[outstanding]
                    if state not in {"assigned_observer", "eligible"}:
                        undecided = state
                if doubts:
                    # The record keeps what this reading showed even when the
                    # complete census that decides does not show it again.
                    if not persist(
                        {
                            "event": "step_unconfirmed",
                            "sample": index,
                            "causes": doubts,
                            "refused_scans": _refused_scans(sample),
                        }
                    ):
                        return DhcpRecoveryResult(
                            dict.fromkeys(
                                lease_ids, "dhcp_recovery_observation_unpersisted"
                            )
                        )
                    step = None
                    sample, server = short.recheck(target, index)
                    cohort, causes = judge(sample, server, clients)
        except Exception as exc:
            persist({"event": "census_unobserved", "exception": type(exc).__name__})
            return DhcpRecoveryResult(
                dict.fromkeys(lease_ids, "dhcp_recovery_census_unobserved")
            )
        if step is None:
            counts["complete_censuses"] += 1
            macs = {
                name: normalized_mac(reading.mac)
                for name, reading in sample.readings.items()
                if reading.observed
            }
        known = sample.scans
        if sample.superseded and not persist(
            {
                "event": "passive_scans_refused",
                "sample": sample.index,
                "refused_scans": [_refused_scans(item) for item in sample.superseded],
            }
        ):
            return DhcpRecoveryResult(
                dict.fromkeys(lease_ids, "dhcp_recovery_observation_unpersisted")
            )
        if causes:
            persist(
                {
                    "event": "shared_refusal",
                    "sample": sample.index,
                    "causes": causes,
                    "refused_scans": _refused_scans(sample),
                }
            )
            return DhcpRecoveryResult(
                dict.fromkeys(
                    lease_ids,
                    "dhcp_recovery_shared_refusal",
                )
            )
        if outstanding:
            samples += 1
            state = undecided or cohort.observations[outstanding]
            held = state == "assigned_observer"
            if not held and samples < SP2_START_SAMPLES:
                continue
            # Eligible again: link-local with no lease row, so its exchange ended.
            ended = held or state == "eligible"
            reading = sample.readings.get(outstanding)
            persisted = persist(
                {
                    "event": "start_settled" if ended else "start_unsettled",
                    "sample": sample.index,
                    "expectation_id": clients[outstanding].lease.id,
                    "state": state,
                    "samples": samples,
                    "ipv4": reading.ipv4 if reading else "",
                }
            )
            if not persisted:
                return DhcpRecoveryResult(
                    dict.fromkeys(lease_ids, "dhcp_recovery_settling_unpersisted")
                )
            if not ended:
                # The reading of an unsettled start was complete or rechecked.
                for client in pending.values():
                    blocked[client.lease.id] = "dhcp_recovery_start_unsettled"
                return finish(sample, cohort)
            if held:
                confirmed.add(outstanding)
            outstanding = ""
        eligible = set(cohort.eligible)
        for name in tuple(pending) if step is None else ():
            if name in eligible:
                continue
            client = pending.pop(name)
            state = cohort.observations[name]
            if state == "assigned_observer":
                expected_macs[client.lease.id] = sample.readings[name].mac
                confirmed.add(name)
            else:
                blocked[client.lease.id] = "dhcp_recovery:" + state
        if not pending:
            # A step needs a pending client, so this reading was complete.
            return finish(sample, cohort)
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
            outstanding, samples = name, 0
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
