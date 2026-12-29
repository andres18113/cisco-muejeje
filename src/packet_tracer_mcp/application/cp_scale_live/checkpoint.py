"""Checkpoint policy returns narrow facts; publication is coordinator-owned."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum, StrEnum
from typing import Protocol

from ..ports.cp_scale_publication import CPScaleEvidencePort
from ..ports.cp_scale_repository import (
    CPScaleCheckpointRepository,
    CPScaleCheckpointRepositoryPort,
    CPScaleRepositoryState,
)
from ..use_cases.qualify_cp_scale_live import canonical_checkpoint_repository_error
from .run_contracts import CPScaleRunReport


class CPScaleCheckpointDecision(StrEnum):
    """Choose whether to proceed immediately or retain the checkpoint."""

    # Preserve the original Enum rendering in reports and formatted messages.
    __str__ = Enum.__str__
    __format__ = Enum.__format__

    CONTINUE = "continue"
    RETAIN = "retain"


@dataclass(frozen=True)
class CPScaleCheckpointPrepared:
    """Capture the current repository identity before publishing a checkpoint."""

    stage: str
    at: datetime
    repository: CPScaleRepositoryState | None


@dataclass(frozen=True)
class CPScaleCheckpointPrompt:
    """Report the retained topology counts for the operator decision."""

    stage: str
    devices: int
    links: int


@dataclass(frozen=True)
class CPScaleCheckpointResumption:
    """Pair the observations made on resume with any policy refusal."""

    repository: CPScaleCheckpointRepository | None
    error: str


class CPScaleCheckpointConsolePort(Protocol):
    """Request a decision without exposing mutable run evidence."""

    def decide(self, prompt: CPScaleCheckpointPrompt) -> CPScaleCheckpointDecision:
        """Return the operator decision for this checkpoint."""


class CPScaleCheckpoint:
    """Decide whether the current checkout may continue the retained run."""

    def __init__(
        self,
        *,
        repository: CPScaleCheckpointRepositoryPort,
        console: CPScaleCheckpointConsolePort,
        persistence: CPScaleEvidencePort,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Bind the checkpoint dependencies without performing I/O."""
        self.repository = repository
        self.console = console
        self.persistence = persistence
        self.clock = clock

    def prepare(self, stage: str) -> CPScaleCheckpointPrepared:
        """Capture repository provenance and time before publication."""
        return CPScaleCheckpointPrepared(stage, self.clock(), self.repository.read())

    def publish_and_prompt(
        self, prepared: CPScaleCheckpointPrepared, publication: CPScaleRunReport
    ) -> CPScaleCheckpointDecision:
        """Persist both views before prompting the operator."""
        self.persistence.write_progress(publication)
        self.persistence.checkpoint(prepared.stage, publication)
        return self.console.decide(
            CPScaleCheckpointPrompt(
                prepared.stage,
                publication.live_devices or 0,
                publication.live_links or 0,
            )
        )

    def resume(self, session_source_head: str) -> CPScaleCheckpointResumption:
        """Apply the checkpoint policy to fresh repository observations."""
        resumed = self.repository.resumed(session_source_head)
        error = canonical_checkpoint_repository_error(
            branch=resumed.repository.branch,
            upstream=resumed.repository.upstream,
            head=resumed.repository.head,
            upstream_head=resumed.upstream_head,
            dirty=resumed.dirty,
            governed_source_changed=resumed.governed_source_changed,
        )
        failure = (
            "Checkpoint may not advance: "
            + (resumed.repository.error + " " if resumed.repository.error else "")
            + error
            if resumed.repository.error or error
            else ""
        )
        return CPScaleCheckpointResumption(resumed, failure)

    def publish_resumed(
        self, resumed: CPScaleCheckpointResumption, publication: CPScaleRunReport
    ) -> None:
        """Record the resumed snapshot without prompting again."""
        self.persistence.write_progress(publication)
