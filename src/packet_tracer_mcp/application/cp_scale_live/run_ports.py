"""Effect boundaries consumed by the CP-SCALE coordinator."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from ..ports.cp_scale_publication import (
    CPScaleEvidencePort as CPScaleEvidencePort,
)

if TYPE_CHECKING:
    from .checkpoint import (
        CPScaleCheckpointDecision,
        CPScaleCheckpointPrepared,
        CPScaleCheckpointResumption,
    )

from .contracts import (
    CPScaleLiveRequest,
    CPScaleLiveStageResult,
    CPScalePreflightResult,
    CPScaleStageExecutionInput,
)
from .run_contracts import (
    CPScaleRunReport,
    CPScaleTerminalEvent,
)


class CPScalePreflightPort(Protocol):
    """Inspect the requested episode before admission."""

    def inspect(
        self, request: CPScaleLiveRequest, *, run_identity: str, started_at: datetime
    ) -> CPScalePreflightResult:
        """Return the admission evidence for this run."""


class CPScaleStageExecutorPort(Protocol):
    """Execute an admitted stage."""

    def execute(self, request: CPScaleStageExecutionInput) -> CPScaleLiveStageResult:
        """Return bounded observations of the stage execution."""


class CPScaleCheckpointPort(Protocol):
    """Qualify operator checkpoints and resumption."""

    def prepare(self, stage: str) -> CPScaleCheckpointPrepared:
        """Inspect the repository before a checkpoint."""

    def publish_and_prompt(
        self, prepared: CPScaleCheckpointPrepared, publication: CPScaleRunReport
    ) -> CPScaleCheckpointDecision:
        """Publish the prompt with its exact evidence snapshot."""

    def resume(self, session_source_head: str) -> CPScaleCheckpointResumption:
        """Verify the received resumption against the expected source."""

    def publish_resumed(
        self, resumed: CPScaleCheckpointResumption, publication: CPScaleRunReport
    ) -> None:
        """Publish the resumption decision."""


class CPScalePresentationPort(Protocol):
    """Expose operator-visible terminal events."""

    def core_rematerialized(self) -> None:
        """Report restoration of the routing core."""

    def terminal(self, event: CPScaleTerminalEvent, report: CPScaleRunReport) -> None:
        """Present the terminal event and final report."""

    def finalization_incomplete(self, report: CPScaleRunReport) -> None:
        """Report any failure to finalize evidence."""
