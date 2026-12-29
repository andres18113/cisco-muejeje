"""Progress and terminal results returned to the CP-SCALE operator."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, StrEnum

from ...domain.enterprise.models.cp_scale_preflight import (
    CPScaleLiveSessionIdentity,
)
from ...domain.enterprise.models.cp_scale_topology import (
    CPScaleCanonicalStage,
    CPScaleCanonicalTarget,
)
from ..ports.cp_scale_archive import CPScaleEvidenceArchive
from ..ports.cp_scale_publication import (
    CPScaleCapabilityProbe,
    CPScaleCapabilityQualification,
    CPScaleCleanupAttestation,
    CPScaleCleanupResult,
    CPScaleResumeGate,
    CPScaleRunReplayAudit,
    CPScaleRunReport,
    CPScaleStageProgress,
)
from ..ports.cp_scale_qualification import CPScaleFinalDisposition
from ..ports.cp_scale_session import CPScaleBridgeStatus, CPScaleCleanupRealtime
from ..ports.cp_scale_stage import CPScaleLiveStageResult

__all__ = [
    "CPScaleBridgeStatus",
    "CPScaleCapabilityProbe",
    "CPScaleCapabilityQualification",
    "CPScaleCleanupAttestation",
    "CPScaleCleanupRealtime",
    "CPScaleCleanupResult",
    "CPScaleLiveFinalResult",
    "CPScaleLiveProgress",
    "CPScaleResumeGate",
    "CPScaleRunOutcome",
    "CPScaleRunReplayAudit",
    "CPScaleRunReport",
    "CPScaleStageProgress",
    "CPScaleTerminalEvent",
    "stage_secondary_failures",
]


class CPScaleRunOutcome(StrEnum):
    """Distinguish refusal before admission from an execution failure."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"


class CPScaleTerminalEvent(StrEnum):
    """Name the verified closure or explicit retention disposition."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    ROUTER0_CLEANED = "ROUTER0_BRANCH_VERIFIED_AND_CLEANED"
    ROUTER3_CLEANED = "ROUTER3_BRANCH_VERIFIED_AND_CLEANED"
    FULL_QUALIFICATION_CLEANED = "CP_SCALE_FULL_QUALIFICATION_VERIFIED_AND_CLEANED"
    CANONICAL_CLEANED = "CANONICAL_VERIFIED_AND_CLEANED"
    RETAINED = "PRESENTATION_RETAINED"


@dataclass(frozen=True)
class CPScaleLiveProgress:
    """Report the stages reached and the first failed boundary."""

    target: CPScaleCanonicalTarget
    completed_stages: tuple[CPScaleLiveStageResult, ...]
    active_stage: CPScaleCanonicalStage | None
    first_failed_boundary: str | None
    checkpoint_stage: str | None
    remaining_reconciled: bool


@dataclass(frozen=True)
class CPScaleLiveFinalResult:
    """Present the final disposition without retaining mutable runtime objects."""

    identity: CPScaleLiveSessionIdentity | None
    outcome: CPScaleRunOutcome
    target: CPScaleCanonicalTarget
    progress: CPScaleLiveProgress
    final_disposition: CPScaleFinalDisposition | None
    closure: str | None
    presentation_retained: bool
    cleanup: CPScaleCleanupResult | None
    cleanup_realtime: CPScaleCleanupRealtime | None
    archives: tuple[CPScaleEvidenceArchive, ...]
    primary_failure: str | None
    secondary_failures: tuple[str, ...]

    @classmethod
    def from_report(
        cls, outcome: CPScaleRunOutcome, report: CPScaleRunReport
    ) -> CPScaleLiveFinalResult:
        """Derive the terminal result from the last publication snapshot."""
        stages = tuple(item.result for item in report.stages if item.result is not None)
        return cls(
            report.preflight.identity,
            outcome,
            report.preflight.target.target,
            CPScaleLiveProgress(
                report.preflight.target.target,
                stages,
                report.active_stage.projection.stage if report.active_stage else None,
                next(
                    (
                        item.first_failed_boundary
                        for item in stages
                        if item.first_failed_boundary
                    ),
                    None,
                ),
                report.checkpoint or None,
                any(
                    item.projection.stage is CPScaleCanonicalStage.REMAINING
                    and not item.failed
                    for item in report.stages
                ),
            ),
            report.final_disposition,
            report.closure or None,
            report.presentation_retained,
            report.cleanup,
            report.cleanup_realtime,
            report.archives,
            report.failure or report.hard_stop or None,
            report.secondary_failures + report.finalization_errors,
        )


def stage_secondary_failures(result: CPScaleLiveStageResult) -> tuple[str, ...]:
    """Label secondary failures with their stage and operation."""
    prefix = "stage:" + result.stage.value + ":"
    return tuple(
        prefix + item.operation + ": " + item.error
        for item in result.secondary_failures
    ) + tuple(
        prefix + "diagnostic: " + item.error
        for item in result.diagnostics
        if item.error
    )
