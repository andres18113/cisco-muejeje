"""Optional classic inventory validation before any transport effect."""

from collections.abc import Callable

from ...domain.models.errors import ErrorCode, PlanError, ValidationResult


def check_topology(
    query: Callable[[], list[dict]] | None,
    validate: Callable[[list[dict]], ValidationResult],
    device: str,
) -> ValidationResult:
    """Allow static previews and refuse a failed inventory check without leaking details."""
    if query is None:
        return ValidationResult()
    try:
        return validate(query())
    except Exception:
        return ValidationResult(
            errors=[
                PlanError(
                    code=ErrorCode.VALIDATION_ERROR,
                    device=device,
                    message="Topology validation unavailable.",
                )
            ]
        )
