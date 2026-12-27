"""Required-check and pre-persistence verdicts for Enterprise service runs."""

from collections.abc import Sequence

from ..models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
)
from ..models.service_entry import (
    ClientCheckRow,
    ClientServiceOutcome,
    ServiceEntryRefusal,
    ServiceRunStatus,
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
