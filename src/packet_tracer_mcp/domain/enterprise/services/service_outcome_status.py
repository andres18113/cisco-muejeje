"""Client coverage, service outcomes and the pre-persistence verdict for a service run."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
)
from ..models.service_entry import (
    ClientCheckOutcome,
    ClientCheckRow,
    ClientServiceOutcome,
    ServiceEntryOutcome,
    ServiceEntryRefusal,
    ServiceRunStatus,
)
from ..models.service_plan import (
    ServiceDefinition,
    ServicePlan,
    ServiceVerificationExpectation,
)
from ..models.service_runtime import ServiceApplicationResult


def aggregate_required(checks: Sequence[ClientCheckRow]) -> ActionExecutionStatus:
    """Aggregate one set of client rows over the REQUIRED ones only.

    An optional row is reported and never counted. It cannot drag a verified
    service down, and it cannot lift an unverified one either: a reader with no
    evidence contributes no evidence in either direction.
    """
    required = [item for item in checks if item.required]
    if not required:
        return ActionExecutionStatus.UNKNOWN
    if any(item.status is ActionExecutionStatus.FAILED for item in required):
        return ActionExecutionStatus.FAILED
    if all(item.status is ActionExecutionStatus.VERIFIED for item in required):
        return ActionExecutionStatus.VERIFIED
    if any(
        item.status is ActionExecutionStatus.DEPENDENCY_BLOCKED for item in required
    ):
        return ActionExecutionStatus.PARTIAL
    if all(item.status is ActionExecutionStatus.UNKNOWN for item in required):
        return ActionExecutionStatus.UNKNOWN
    return ActionExecutionStatus.PARTIAL


def overall_status(
    clients: Sequence[ClientServiceOutcome],
    service_result: ServiceApplicationResult | None,
    *,
    e5_effect_uncertain: bool,
    refusal_code: ServiceEntryRefusal = ServiceEntryRefusal.NONE,
) -> ServiceRunStatus:
    """Classify execution before the application tries to persist its verdict.

    Either E5 uncertainty signal overrides E6. A missing E6 result otherwise
    reports failure. Only required client services contribute to the verdict.
    """
    if refusal_code is ServiceEntryRefusal.E5_EFFECT_UNCERTAIN or e5_effect_uncertain:
        return ServiceRunStatus.UNKNOWN
    if service_result is None:
        return ServiceRunStatus.FAILED
    if (
        service_result.status is ConfigurationApplicationStatus.FAILED
        or service_result.failure_code
        is ConfigurationFailureCode.POSTCONDITION_UNSATISFIED
    ):
        return ServiceRunStatus.FAILED
    if service_result.failure_code in {
        ConfigurationFailureCode.OUTCOME_UNKNOWN,
        ConfigurationFailureCode.SESSION_FAILED,
    }:
        return ServiceRunStatus.UNKNOWN
    statuses = [
        outcome.status
        for client in clients
        for outcome in client.results.values()
        if outcome.required
    ]
    if any(item is ActionExecutionStatus.FAILED for item in statuses):
        return ServiceRunStatus.FAILED
    if service_result.status in {
        ConfigurationApplicationStatus.PARTIAL,
        ConfigurationApplicationStatus.SKIPPED,
    }:
        return ServiceRunStatus.PARTIAL
    if statuses and all(item is ActionExecutionStatus.VERIFIED for item in statuses):
        return ServiceRunStatus.VERIFIED
    if statuses and all(item is ActionExecutionStatus.UNKNOWN for item in statuses):
        return ServiceRunStatus.UNKNOWN
    return ServiceRunStatus.PARTIAL


@dataclass
class ClientRowAssemblyMetrics:
    """Deterministic operation counts for the linear reporting boundary."""

    expectations_indexed: int = 0
    memberships_indexed: int = 0
    pairs_assembled: int = 0
    check_lookups: int = 0


#: Refusals that stop a run after its first effect. Their checks were planned and
#: admitted, so they stay `not_executed`.
_REFUSED_AFTER_EFFECTS = (
    ServiceEntryRefusal.EFFECT_HALTED,
    ServiceEntryRefusal.E5_EFFECT_UNCERTAIN,
    ServiceEntryRefusal.E5_CONTRADICTION,
)


def client_rows(
    plan: ServicePlan,
    service_result: ServiceApplicationResult | None,
    services: Sequence[ServiceDefinition],
    deployed_names: dict[str, str],
    models: dict[str, str],
    ineligible: dict[str, list[str]] | None = None,
    metrics: ClientRowAssemblyMetrics | None = None,
    refusal: ServiceEntryRefusal = ServiceEntryRefusal.NONE,
    withheld: Mapping[str, str] | None = None,
) -> list[ClientServiceOutcome]:
    """Assemble one row per selected client per service it was selected for.

    R-COV-01 expressed in code: the aggregation walks the SELECTED clients, not
    the rows that happen to exist. A client whose service was skipped, blocked
    or never observed still appears, with the reason, because a client silently
    missing from a response reads as a client that was fine. `refusal` is written
    on every pair, because a service may plan no check for its clients. It is also
    the cause of every check, unless the run had already started its effects.
    `withheld` names the failed relay of each client behind one (S24). It stays
    the cause of their checks, whatever stopped the run later.
    """
    withheld = withheld or {}
    refused = refusal not in (ServiceEntryRefusal.NONE, *_REFUSED_AFTER_EFFECTS)
    rows_by_expectation = {
        item.expectation_id: item
        for item in (service_result.verification_results if service_result else [])
    }
    ineligible = ineligible or {}
    expectations_by_pair: dict[
        tuple[str, str], list[ServiceVerificationExpectation]
    ] = {}
    for expectation in plan.verification_expectations:
        if metrics is not None:
            metrics.expectations_indexed += 1
        expectations_by_pair.setdefault(
            (expectation.service_id, expectation.client_device_id), []
        ).append(expectation)
    services_by_client: dict[str, list[ServiceDefinition]] = {}
    for service in services:
        for client_id in service.client_device_ids:
            if metrics is not None:
                metrics.memberships_indexed += 1
            services_by_client.setdefault(client_id, []).append(service)

    outcomes: list[ClientServiceOutcome] = []
    for client_id in sorted(services_by_client):
        results: dict[str, ClientCheckOutcome] = {}
        for service in services_by_client[client_id]:
            if metrics is not None:
                metrics.pairs_assembled += 1
            checks: list[ClientCheckRow] = []
            service_limitations = [
                f"service_ineligible:{item}" for item in ineligible.get(service.id, [])
            ]
            for expectation in expectations_by_pair.get((service.id, client_id), ()):
                if metrics is not None:
                    metrics.check_lookups += 1
                row = rows_by_expectation.get(expectation.id)
                if (
                    row is None
                    and client_id in withheld
                    and service.id not in ineligible
                ):
                    checks.append(
                        ClientCheckRow(
                            expectation_id=expectation.id,
                            kind=expectation.kind,
                            required=expectation.required,
                            status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                            cause=withheld[client_id],
                            failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        )
                    )
                    continue
                if row is None:
                    checks.append(
                        ClientCheckRow(
                            expectation_id=expectation.id,
                            kind=expectation.kind,
                            required=expectation.required,
                            status=ActionExecutionStatus.SKIPPED,
                            cause=(
                                "service_ineligible"
                                if service.id in ineligible
                                else f"run_refused:{refusal.value}"
                                if refused
                                else "not_executed"
                            ),
                            limitations=(
                                service_limitations
                                if service.id in ineligible
                                else ["service_not_applied"]
                            ),
                        )
                    )
                    continue
                checks.append(
                    ClientCheckRow(
                        expectation_id=expectation.id,
                        kind=expectation.kind,
                        required=expectation.required,
                        status=row.status,
                        observation=row.observation,
                        cause=row.cause,
                        claim_level=row.claim_level,
                        fresh_evidence=row.fresh_evidence,
                        failure_code=row.failure_code,
                        limitations=list(row.limitations),
                    )
                )
            results[service.id] = ClientCheckOutcome(
                service_id=service.id,
                service_type=service.service_type,
                status=(
                    ActionExecutionStatus.SKIPPED
                    if service.id in ineligible or refused
                    else aggregate_required(checks)
                ),
                required=service.required,
                checks=checks,
                limitations=sorted(
                    {
                        *service_limitations,
                        *(item for check in checks for item in check.limitations),
                        *(
                            [f"run_refused:{refusal.value}"]
                            if refusal is not ServiceEntryRefusal.NONE
                            else []
                        ),
                        *([] if checks else ["no_client_check_planned"]),
                    }
                ),
            )
        outcomes.append(
            ClientServiceOutcome(
                client_device_id=client_id,
                deployed_name=deployed_names.get(client_id, ""),
                model=models.get(client_id, ""),
                results=results,
            )
        )
    return outcomes


def service_outcomes(
    plan: ServicePlan,
    service_result: ServiceApplicationResult | None,
    eligible: Sequence[ServiceDefinition],
    ineligible: dict[str, list[str]],
) -> list[ServiceEntryOutcome]:
    """Report every requested service, including the ones that were excluded."""
    by_id = {
        item.service_id: item
        for item in (service_result.services if service_result else [])
    }
    eligible_ids = {item.id for item in eligible}
    outcomes: list[ServiceEntryOutcome] = []
    for service in plan.services:
        if service.id not in eligible_ids:
            outcomes.append(
                ServiceEntryOutcome(
                    service_id=service.id,
                    service_type=service.service_type,
                    usability_status=ActionExecutionStatus.SKIPPED,
                    application_status=ActionExecutionStatus.SKIPPED,
                    required=service.required,
                    selected_clients=list(service.client_device_ids),
                    limitations=[
                        f"service_ineligible:{item}"
                        for item in ineligible.get(service.id, ["capability_unknown"])
                    ],
                )
            )
            continue
        observed = by_id.get(service.id)
        unknown = ActionExecutionStatus.UNKNOWN
        outcomes.append(
            ServiceEntryOutcome(
                service_id=service.id,
                service_type=service.service_type,
                usability_status=(observed.usability_status if observed else unknown),
                application_status=(
                    observed.application_status if observed else unknown
                ),
                direct_readback_status=(
                    observed.direct_readback_status if observed else unknown
                ),
                behavioral_status=(observed.behavioral_status if observed else unknown),
                required=service.required,
                selected_clients=list(service.client_device_ids),
            )
        )
    return outcomes
