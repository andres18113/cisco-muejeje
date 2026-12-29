"""Failures shared by CP-SCALE adapters and the application coordinator."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CPScaleStageFailure:
    """Identify a stage and the first boundary that failed."""

    stage: str
    first_failed_boundary: str
    stage_outcome: str | None = None


class CanonicalLiveFailure(RuntimeError):
    """One governed operation failed after the session acquired its facts."""

    def __init__(
        self,
        message: str,
        *,
        partial_stage: CPScaleStageFailure | None = None,
    ) -> None:
        """Retain the original message and any partial stage details."""
        super().__init__(message)
        self.partial_stage = partial_stage
