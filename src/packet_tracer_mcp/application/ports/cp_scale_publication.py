"""Frozen CP-SCALE evidence snapshots and the publisher that consumes them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ...domain.enterprise.models.cp_scale_topology import (
    CPScaleCanonicalStageProjection,
    CPScaleCanonicalStageTransition,
)
from ...domain.enterprise.models.discovery import CapabilitySnapshot
from ...domain.enterprise.models.physical_deployment import (
    PhysicalDeploymentResult,
    PhysicalMutationResult,
    PhysicalWorkspaceObservation,
)
from ...domain.enterprise.services.cp_scale_admission import (
    CPScalePreflightResult,
)
from .cp_scale_archive import CPScaleEvidenceArchive
from .cp_scale_failure import CPScaleStageFailure
from .cp_scale_qualification import CPScaleFinalDisposition
from .cp_scale_repository import CPScaleCheckpointRepository, CPScaleRepositoryState
from .cp_scale_session import CPScaleBridgeStatus, CPScaleCleanupRealtime
from .cp_scale_stage import CPScaleLiveStageResult, CPScaleObservationRecord


@dataclass(frozen=True)
class CPScaleStageProgress:
    """Pair a planned stage with the progress available at publication time."""

    projection: CPScaleCanonicalStageProjection
    delta: PhysicalDeploymentResult | None = None
    deployment: PhysicalDeploymentResult | None = None
    transition: CPScaleCanonicalStageTransition | None = None
    result: CPScaleLiveStageResult | None = None
    dhcp_baseline: CPScaleObservationRecord | None = None
    failed: bool = False
    failure_details: CPScaleStageFailure | None = None


@dataclass(frozen=True)
class CPScaleCleanupResult:
    """Record workspace restoration and its two independent observations."""

    verified: bool
    restoration_error: str = ""
    mutations: tuple[PhysicalMutationResult, ...] | None = None
    first: PhysicalWorkspaceObservation | None = None
    second: PhysicalWorkspaceObservation | None = None
    error: str = ""


@dataclass(frozen=True)
class CPScaleCapabilityProbe:
    """Identify a measured model, its required capabilities and any read error."""

    model: str
    required: tuple[str, ...]
    snapshot: CapabilitySnapshot
    cached: bool
    error: str


@dataclass(frozen=True)
class CPScaleCapabilityQualification:
    """Record the session and cleanup evidence for a capability check."""

    requirements: tuple[tuple[str, tuple[str, ...]], ...]
    sessions: tuple[CPScaleCapabilityProbe, ...]
    first: PhysicalWorkspaceObservation | None = None
    second: PhysicalWorkspaceObservation | None = None
    restoration_error: str = ""
    unresolved: tuple[str, ...] | None = None


@dataclass(frozen=True)
class CPScaleResumeGate:
    """Retain both workspace readbacks when resuming an interrupted build."""

    before_stage: str
    bridge: CPScaleBridgeStatus
    observations: tuple[PhysicalWorkspaceObservation, ...]
    errors: tuple[str, ...]


@dataclass(frozen=True)
class CPScaleRunReplayAudit:
    """Aggregate mutation evidence across all audited stages."""

    audited_stages: tuple[str, ...]
    stages_without_verified_audit: tuple[str, ...]
    replayed_retained_ids: tuple[str, ...]

    @property
    def verified(self) -> bool:
        """Require an audit for every reached stage."""
        return not self.stages_without_verified_audit


@dataclass(frozen=True)
class CPScaleCleanupAttestation:
    """Bind cleanup and replay evidence to the archived precleanup receipt."""

    run_identity: str
    source_head: str
    precleanup: CPScaleEvidenceArchive | None
    cleanup: CPScaleCleanupResult | None
    realtime: CPScaleCleanupRealtime
    completed_at: datetime
    closure: str = ""
    failure: str | None = None
    target_stage: str = ""
    closure_scope: str = ""
    replay: CPScaleRunReplayAudit | None = None


@dataclass(frozen=True)
class CPScaleRunReport:
    """Publication facts owned by one execution, bounded by its target contract.

    Stages reference the original results and journals; serializers alone
    expand them. Archives contain receipts once per reached phase.
    """

    preflight: CPScalePreflightResult
    run_identity: str
    started_at: datetime
    packet_tracer_version: str
    stages: tuple[CPScaleStageProgress, ...] = ()
    presentation_retained: bool = False
    hard_stop: str = ""
    failure: str = ""
    http_bridge: CPScaleBridgeStatus | None = None
    baseline: PhysicalWorkspaceObservation | None = None
    capability_prequalification: CPScaleCapabilityQualification | None = None
    active_stage: CPScaleStageProgress | None = None
    branch_transition: CPScaleCanonicalStageTransition | None = None
    resume_gates: tuple[CPScaleResumeGate, ...] = ()
    network_boundaries: tuple[tuple[str, CPScaleObservationRecord], ...] = ()
    live_devices: int | None = None
    live_links: int | None = None
    no_mutation_replay: CPScaleRunReplayAudit | None = None
    final_disposition: CPScaleFinalDisposition | None = None
    closure_scope: str = ""
    closure: str = ""
    completed_at: datetime | None = None
    cleanup_completed_at: datetime | None = None
    cleanup: CPScaleCleanupResult | None = None
    cleanup_realtime: CPScaleCleanupRealtime | None = None
    canonical_evidence_precleanup: CPScaleEvidenceArchive | None = None
    cleanup_attestation: CPScaleEvidenceArchive | None = None
    archives: tuple[CPScaleEvidenceArchive, ...] = ()
    precleanup_archive_error: str = ""
    cleanup_archive_error: str = ""
    secondary_failures: tuple[str, ...] = ()
    finalization_errors: tuple[str, ...] = ()
    checkpoint: str = ""
    checkpoint_at: datetime | None = None
    checkpoint_repository: CPScaleRepositoryState | None = None
    checkpoint_resume_repository: CPScaleCheckpointRepository | None = None

    @property
    def completed_stage_limit(self) -> int:
        """Limit completed stages to the authorized target."""
        return len(self.preflight.target.execution_stages)

    @property
    def archive_phase_limit(self) -> int:
        """Bound the archive to the precleanup and final cleanup phases."""
        return 2


class CPScaleEvidencePort(Protocol):
    """Accept immutable reports without taking ownership of the session."""

    def write_progress(self, report: CPScaleRunReport) -> None:
        """Publish the latest run snapshot."""

    def checkpoint(
        self, stage: str, report: CPScaleRunReport, *, final: bool = False
    ) -> None:
        """Publish a checkpoint at a known stage boundary."""

    def archive(
        self,
        phase: str,
        payload: CPScaleRunReport | CPScaleCleanupAttestation,
        *,
        run_identity: str,
    ) -> CPScaleEvidenceArchive:
        """Store the phase once and return its receipt."""
