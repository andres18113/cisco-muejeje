"""Share the outcome and the bounded wait every E5 verification reports with."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from ...domain.enterprise.models.configuration import VerificationExpectation
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    FieldVerificationStatus,
    RuntimeVerification,
)
from ...domain.enterprise.models.discovery import DeviceInitializationResult


class ConvergenceWait(Protocol):
    """Poll one inspection under the runtime's interval and wait controls."""

    def __call__(
        self, inspect: Callable[[], dict], *, timeout_seconds: float
    ) -> DeviceInitializationResult:
        """Return how the wait for that inspection ended."""


def unobservable_verification(
    expectation: VerificationExpectation,
    *,
    message: str = "",
    extra_fields: tuple[str, ...] = (),
    evidence_method: str = "runtime_observability_limit",
) -> RuntimeVerification:
    """Report that no claimed field was read, which contradicts none of them."""
    fields = {
        field: FieldVerificationStatus.UNOBSERVABLE
        for field in (*expectation.expected, *extra_fields)
    }
    return RuntimeVerification(
        expectation_id=expectation.id,
        status=ActionExecutionStatus.UNOBSERVABLE,
        evidence_method=evidence_method,
        fresh_evidence=False,
        fields=fields,
        message=message
        or (f"No independent getter is registered for {expectation.kind.value}."),
    )


def expected_integer(expectation: VerificationExpectation, name: str) -> int:
    """Return one required whole number of a claim, or refuse the claim."""
    declared: Any = expectation.expected[name]
    return int(declared)


def field_outcome(matches: object) -> FieldVerificationStatus:
    """Decide one field that was read: it matches the plan or contradicts it."""
    return (
        FieldVerificationStatus.VERIFIED if matches else FieldVerificationStatus.FAILED
    )


def action_outcome(verified: object) -> ActionExecutionStatus:
    """Decide one expectation whose every field was read."""
    return ActionExecutionStatus.VERIFIED if verified else ActionExecutionStatus.FAILED
