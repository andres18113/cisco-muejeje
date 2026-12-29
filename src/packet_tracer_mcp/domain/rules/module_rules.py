"""Validate all classic expansion module targets before any power change."""

from collections.abc import Sequence

from ..models.errors import ErrorCode, PlanError, ValidationResult


def validate_module_targets(
    devices: list[dict],
    requirements: Sequence[tuple[str, Sequence[str] | None]],
) -> ValidationResult:
    """Require a unique target and positive evidence for each model restriction."""
    targets = {name for name, _ in requirements}
    observed = {}
    for device in devices:
        name = device.get("name")
        if not isinstance(name, str) or not name:
            return ValidationResult(
                errors=[
                    PlanError(
                        ErrorCode.VALIDATION_ERROR,
                        "The device inventory is incomplete.",
                    )
                ]
            )
        if name not in targets:
            continue
        if name in observed:
            return ValidationResult(
                errors=[
                    PlanError(
                        ErrorCode.DUPLICATE_DEVICE_NAME,
                        "The module target is ambiguous.",
                        name,
                    )
                ]
            )
        observed[name] = device.get("model")
    for name, models in requirements:
        if name not in observed:
            return ValidationResult(
                errors=[
                    PlanError(
                        ErrorCode.DEVICE_NOT_FOUND,
                        "The module target was not observed.",
                        name,
                    )
                ]
            )
        if models and observed[name] not in models:
            return ValidationResult(
                errors=[
                    PlanError(
                        ErrorCode.UNKNOWN_DEVICE_MODEL,
                        "A compatible target model was not confirmed.",
                        name,
                    )
                ]
            )
    return ValidationResult()
