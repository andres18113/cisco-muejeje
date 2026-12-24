"""Execute protected DHCP recovery before dependent service verification."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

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
from ...domain.enterprise.services.dhcp_lease_evidence import (
    LeaseRow,
    LeaseScan,
    normalized_mac,
)
from ...domain.enterprise.services.sp2_acquisition_discriminator import (
    AcquisitionSample,
    acquisition_client_state,
    binding_agrees,
    binding_observed,
)
from ...domain.enterprise.services.sp2_eligible_acquisition import (
    EligibleCohort,
    classify_recovery_clients,
)
from .dhcp_recovery_census import (
    SETTLING_INDEX,
    CensusInterrupted,
    DhcpRecoveryCensusTarget,
    DhcpShortReads,
    DhcpStep,
)
from .dhcp_recovery_evidence import lease_identity, reading_evidence

#: States of a started client that say nothing is wrong: it holds its lease, it
#: is back on link-local without one, or it is still asking.
_EXPECTED_STATES = frozenset({"assigned_observer", "eligible", "ineligible:no_address"})

DhcpCensusReader = Callable[
    [DhcpRecoveryCensusTarget, int], tuple[AcquisitionSample, object]
]


@dataclass(frozen=True)
class DhcpRecoveryResult:
    """Refusals by lease expectation and any unresolved acquisition effect."""

    blocked: Mapping[str, str] = field(default_factory=dict)
    outcome_unknown: bool = False
    expected_macs: Mapping[str, str] = field(default_factory=dict)
    #: The address of each lease that the final complete census showed.
    expected_addresses: Mapping[str, str] = field(default_factory=dict)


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
        failure, samples = _interruption(exc)
        event = {"event": "clients_unobserved", "exception": failure}
        if samples:
            event["states"] = _client_states(target, samples[-1])
            event["asking"] = list(target.still_asking(samples[-1]))
        persist(event)
        return f"dhcp_clients_unobserved:{failure}"
    asking = target.still_asking(sample)
    persisted = persist(
        {
            "event": "clients_not_settled" if asking else "clients_settled",
            "waited_seconds": sample.wait_seconds,
            "states": _client_states(target, sample),
            "asking": list(asking),
            "causes": list(sample.read_causes),
        }
    )
    if asking:
        return f"dhcp_clients_not_settled:{len(asking)}:{asking[0]}"
    return "" if persisted else "dhcp_settling_unpersisted"


def _client_states(
    target: DhcpRecoveryCensusTarget, sample: AcquisitionSample
) -> dict[str, int]:
    """Count the clients of one settling reading by state."""
    states = Counter(
        acquisition_client_state(sample.readings.get(name))
        for name, _port in target.clients
    )
    return dict(sorted(states.items()))


def _interruption(exc: Exception) -> tuple[str, tuple[AcquisitionSample, ...]]:
    """Return the type of a reading failure and what was read before it."""
    if isinstance(exc, CensusInterrupted):
        return type(exc.cause).__name__, exc.samples
    return type(exc).__name__, ()


def _recovery_causes(
    target: DhcpRecoveryCensusTarget,
    clients: Mapping[str, DhcpRecoveryClient],
    subjects: Collection[str],
    sample: AcquisitionSample,
    cohort: EligibleCohort,
    expected_macs: Mapping[str, str],
    started: Collection[str],
    confirmed: Mapping[str, LeaseRow],
) -> tuple[str, ...]:
    """Name each contradiction, excusing only a started client's own new row.

    `confirmed` holds the lease that a reading showed for each client that has
    one. The same row must stay in the same pool (S19).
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
    for name, lease in confirmed.items():
        pool = target.client_pools[name].effective_pool_name
        if pool not in sample.complete_pools:
            continue
        rows = sample.scans[pool].rows_with_normalized_mac(lease.mac)
        if not rows:
            contradictions.append(f"dhcp_recovery_lease_lost:{name}")
        elif [lease_identity(row) for row in rows] != [lease_identity(lease)]:
            contradictions.append(f"dhcp_recovery_lease_changed:{name}")
    return tuple(
        cause for cause in cohort.causes if cause not in pending_lease_rows
    ) + tuple(contradictions)


def _start_doubts(
    name: str, sample: AcquisitionSample, cohort: EligibleCohort
) -> tuple[str, ...]:
    """Name why this reading is not one observation of the started client (S20)."""
    if not name:
        return ()
    reading = sample.readings.get(name)
    if reading is None or not reading.observed:
        return (f"started_client_unobserved:{name}",)
    binding = sample.bindings_by_client.get(name)
    if not binding_observed(binding):
        return (f"binding_unobserved:{name}",)
    if not binding_agrees(binding, reading):
        return (f"binding_differs:{name}",)
    state = cohort.observations[name]
    if state not in _EXPECTED_STATES:
        return (f"started_client_state:{name}:{state}",)
    return ()


def _next_doubts(
    step: DhcpStep,
    sample: AcquisitionSample,
    cohort: EligibleCohort,
    macs: Mapping[str, str],
) -> tuple[str, ...]:
    """Name why the next client may not be started from this short reading."""
    name = step.upcoming
    state = cohort.observations[name]
    reading = sample.readings.get(name)
    if state != "eligible":
        return (f"next_client_not_eligible:{name}:{state}",)
    if reading is None or normalized_mac(reading.mac) != macs.get(name):
        return (f"next_client_identity_changed:{name}",)
    return ()


def _concerned(
    cohort: EligibleCohort, confirmed: Collection[str], outstanding: str
) -> list[str]:
    """Name the clients whose own state is part of a doubt."""
    return [
        name
        for name, state in cohort.observations.items()
        if (name in confirmed and state != "assigned_observer")
        or (name == outstanding and state not in ("assigned_observer", "eligible"))
        or (name not in confirmed and state == "unobserved")
    ]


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
    withheld: Mapping[str, str] | None = None,
) -> DhcpRecoveryResult:
    """Resolve or start each member once, with write-ahead and no blind retry.

    One start is outstanding at a time: the next client waits until a paced
    reading shows the started one holding its lease, or back on link-local with
    no lease row after `SP2_START_SAMPLES` readings. Only such a reading settles
    a start, and only without a doubt about that client or the shared state.

    The first reading and the last one are complete censuses. With `short`, the
    readings between them observe only the started and the next client, the
    server policy and the end of each lease table. A complete census decides
    whatever a short reading does not confirm, before any other start. It judges
    the cohort and never settles the outstanding start.

    `withheld` names, by lease, the clients that must not be started and why.
    """
    blocked: dict[str, str] = dict(withheld or {})
    pending = {
        name: client
        for name, client in clients.items()
        if client.lease.id not in blocked
    }
    expected_macs: dict[str, str] = {}
    started: set[str] = set()
    confirmed: dict[str, LeaseRow] = {}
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

    def confirm(name: str, sample: AcquisitionSample) -> None:
        """Remember the exact lease that this reading showed."""
        scan = sample.scans[target.client_pools[name].effective_pool_name]
        [confirmed[name]] = scan.rows_with_normalized_mac(sample.readings[name].mac)

    def doubtful(
        sample: AcquisitionSample, cohort: EligibleCohort, causes: tuple[str, ...]
    ) -> bool:
        """Record a reading that confirmed less than it should; return if kept."""
        return persist(
            {
                "event": "step_unconfirmed",
                "sample": sample.index,
                "reading": "complete" if step is None else "short",
                "causes": causes,
                **reading_evidence(
                    sample,
                    known=known,
                    clients=_concerned(cohort, confirmed, outstanding),
                ),
            }
        )

    def finish(sample: AcquisitionSample, cohort: EligibleCohort) -> DhcpRecoveryResult:
        """Block each confirmed client that this complete census no longer shows."""
        for name in clients:
            state = cohort.observations[name]
            if name in confirmed and state != "assigned_observer":
                blocked[clients[name].lease.id] = "dhcp_recovery_final:" + state
            elif name in started and state == "assigned_observer":
                confirm(name, sample)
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
        return DhcpRecoveryResult(
            blocked,
            expected_macs=expected_macs,
            expected_addresses={
                clients[name].lease.id: lease.ip
                for name, lease in confirmed.items()
                if clients[name].lease.id not in blocked
            },
        )

    while True:
        index += 1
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
            doubts = () if causes else _start_doubts(outstanding, sample, cohort)
            # Only this paced reading can settle the start. A census that
            # follows it judges the cohort (S18).
            paced = "" if causes or doubts else cohort.observations.get(outstanding, "")
            if step is not None and short is not None:
                counts["short_reads"] += 1
                doubts += causes + _next_doubts(step, sample, cohort, macs)
                if (
                    outstanding
                    and samples + 1 >= SP2_START_SAMPLES
                    and paced not in ("assigned_observer", "eligible")
                ):
                    doubts += (f"started_client_unsettled:{outstanding}",)
                if doubts:
                    # The record keeps what this reading showed even when the
                    # census does not show it again.
                    if not doubtful(sample, cohort, doubts):
                        return DhcpRecoveryResult(
                            dict.fromkeys(
                                lease_ids, "dhcp_recovery_observation_unpersisted"
                            )
                        )
                    step = None
                    sample, server = short.recheck(target, index)
                    cohort, causes = judge(sample, server, clients)
                    doubts = (
                        () if causes else _start_doubts(outstanding, sample, cohort)
                    )
        except Exception as exc:
            failure, seen = _interruption(exc)
            event: dict[str, Any] = {"event": "census_unobserved", "exception": failure}
            if observed := [
                item for part in seen if (item := reading_evidence(part, known=known))
            ]:
                event["observed"] = observed
            persist(event)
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
            if not causes:
                doubts += tuple(
                    f"confirmed_client_not_shown:{name}:{cohort.observations[name]}"
                    for name in confirmed
                    if cohort.observations[name] != "assigned_observer"
                )
                if doubts and not doubtful(sample, cohort, doubts):
                    return DhcpRecoveryResult(
                        dict.fromkeys(
                            lease_ids, "dhcp_recovery_observation_unpersisted"
                        )
                    )
        superseded = [
            item for part in sample.superseded if (item := reading_evidence(part))
        ]
        if superseded and not persist(
            {
                "event": "passive_scans_refused",
                "sample": sample.index,
                "refused_scans": [item.get("refused_scans", {}) for item in superseded],
                "clients": [item.get("clients", []) for item in superseded],
            }
        ):
            return DhcpRecoveryResult(
                dict.fromkeys(lease_ids, "dhcp_recovery_observation_unpersisted")
            )
        if causes:
            policy = any(cause.startswith("server_") for cause in causes)
            persist(
                {
                    "event": "shared_refusal",
                    "sample": sample.index,
                    "causes": causes,
                    **reading_evidence(
                        sample,
                        known=known,
                        clients=_concerned(cohort, confirmed, outstanding),
                        server=server if policy else None,
                    ),
                }
            )
            return DhcpRecoveryResult(
                dict.fromkeys(
                    lease_ids,
                    "dhcp_recovery_shared_refusal",
                )
            )
        known = sample.scans
        if outstanding:
            samples += 1
            state = cohort.observations[outstanding]
            # The census that may have followed must agree with the paced reading.
            shown = paced if paced == state else ""
            held = shown == "assigned_observer"
            if not held and samples < SP2_START_SAMPLES:
                continue
            # Eligible again: link-local with no lease row, so its exchange ended.
            ended = held or shown == "eligible"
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
                confirm(outstanding, sample)
            outstanding = ""
        eligible = set(cohort.eligible)
        for name in tuple(pending) if step is None else ():
            if name in eligible:
                continue
            client = pending.pop(name)
            state = cohort.observations[name]
            if state == "assigned_observer":
                expected_macs[client.lease.id] = sample.readings[name].mac
                confirm(name, sample)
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
