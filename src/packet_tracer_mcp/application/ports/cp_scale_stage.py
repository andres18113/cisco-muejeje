"""Evidence delivered by the stage executor and its observation adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from ...domain.enterprise.models.configuration_runtime import (
    ActionApplicationResult,
    ActionExecutionStatus,
    ConfigurationApplicationResult,
)
from ...domain.enterprise.models.control_plane_runtime import (
    ControlPlaneApplicationResult,
)
from ...domain.enterprise.models.cp_scale_realtime import CPScaleRealtimeState
from ...domain.enterprise.models.cp_scale_topology import (
    CPScaleCanonicalStage,
    CPScaleCanonicalStageProjection,
    CPScaleSiteForwardingCheck,
    CPScaleUserCommunicationCheck,
)
from ...domain.enterprise.models.deployment import DeploymentManifest
from ...domain.enterprise.models.forwarding import ForwardingEndpointBinding
from ...domain.enterprise.models.physical_deployment import (
    PhysicalDeploymentResult,
    PhysicalWorkspaceObservation,
)
from ...domain.enterprise.models.serial_orientation import SerialOrientationResult
from ...domain.enterprise.models.voice_runtime import VoiceApplicationResult
from ...domain.models.plans import TopologyPlan
from ...domain.models.typed_ping import TypedPingResult
from .cp_scale_qualification import (
    CanonicalMutationReplayAudit,
    CPScaleCanonicalVoiceEvidence,
)


@dataclass(frozen=True)
class CPScaleStageContinuity:
    """Caller-owned replacement snapshot; no runtime or session ownership."""

    previous_projection: CPScaleCanonicalStageProjection | None = None
    previous_configuration: ConfigurationApplicationResult | None = None
    previous_voice_action_results: tuple[ActionApplicationResult, ...] = ()
    previous_control_plane_action_results: tuple[ActionApplicationResult, ...] = ()
    verified_serial_topology: TopologyPlan | None = None
    verified_serial_manifest: DeploymentManifest | None = None
    last_workspace: PhysicalWorkspaceObservation | None = None


@dataclass(frozen=True)
class CPScaleObservationRecord:
    """One bounded read with named provenance and its raw observation evidence."""

    kind: str
    stage: CPScaleCanonicalStage
    provenance: str
    status: str
    evidence: dict[str, object]
    error: str = ""


@dataclass(frozen=True)
class CPScaleRealtimeObservation:
    """One required stage boundary with typed Realtime state and no new authority."""

    kind: Literal["voice_window_before", "voice_window_after"]
    stage: CPScaleCanonicalStage
    provenance: str
    status: str
    state: CPScaleRealtimeState | None
    error: str = ""
    authority: Literal["REQUIRED_STAGE_OBSERVATION"] = field(
        default="REQUIRED_STAGE_OBSERVATION",
        init=False,
    )


CPScaleRequiredObservation = CPScaleObservationRecord | CPScaleRealtimeObservation


@dataclass(frozen=True)
class CPScaleStageSecondaryFailure:
    """One later observation failure; never an acceptance or first-cause claim."""

    operation: str
    error: str


@dataclass(frozen=True)
class CPScaleDiagnosticRequest:
    """Bind diagnostic access to the stage and its recorded failure."""

    projection: CPScaleCanonicalStageProjection
    voice: CPScaleVoiceStageResult
    realtime_failure_established: bool


@dataclass(frozen=True)
class CPScaleDiagnosticRecord:
    """Diagnostic evidence has no acceptance or primary-failure field."""

    stage: CPScaleCanonicalStage
    evidence: dict[str, object]
    initial_mode: str = ""
    final_mode: str = ""
    attempted_mutations: tuple[str, ...] = ()
    restoration_verified: bool = False
    error: str = ""
    authority: str = field(default="DIAGNOSTIC_ONLY", init=False)


@dataclass(frozen=True)
class CPScaleDhcpStatisticsTarget:
    """Identify the voice DHCP counter and its independent control."""

    device_name: str
    interface: str = ""
    segment_id: str = ""
    control_interface: str = ""
    control_segment_id: str = ""


@dataclass(frozen=True)
class CPScaleVoiceStageResult:
    """Preserve voice application results and any post-failure diagnostics."""

    result: VoiceApplicationResult | None
    staged: bool
    error: str = ""
    reason: str = ""
    runtime_diagnostics: CPScaleObservationRecord | None = None


@dataclass(frozen=True)
class CPScaleMutationScope:
    """Separate new action identifiers from earlier retained actions."""

    configuration: tuple[str, ...]
    retained_configuration: tuple[str, ...]
    control_plane: tuple[str, ...]
    retained_control_plane: tuple[str, ...]
    voice: tuple[str, ...]
    retained_voice: tuple[str, ...]


@dataclass(frozen=True)
class CPScaleRereadScope:
    """Record the scope established by an independent configuration reread."""

    verified: bool
    mutation_action_ids: tuple[str, ...] = ()
    retained_action_ids: tuple[str, ...] = ()
    retained_deferred_voice_action_ids: tuple[str, ...] = ()
    error: str = ""


@dataclass(frozen=True)
class CPScaleConfigurationReport:
    """Collect the configuration observations needed for publication."""

    contradictions: tuple[str, ...] = ()
    serial_interfaces: CPScaleObservationRecord | None = None
    reread_scope: CPScaleRereadScope | None = None
    acceptance_error: str | None = None


@dataclass(frozen=True)
class CPScaleVoiceLifecycleEvent:
    """Order one voice transition by sequence and observation time."""

    event: str
    sequence: int
    monotonic_ns: int
    recorded_at: datetime


@dataclass(frozen=True)
class CPScaleRealtimeWindow:
    """Pair the observations around a voice execution window."""

    before: CPScaleRealtimeObservation
    after: CPScaleRealtimeObservation | None = None
    verified: bool = False
    failure_reason: str = ""


@dataclass(frozen=True)
class CPScaleCoreForwardingObservation:
    """Record the ordered forwarding attempts made by a core device."""

    source_device_name: str
    destination_ipv4: str
    attempts: tuple[TypedPingResult, ...]
    verified: bool


@dataclass(frozen=True)
class CPScaleSiteForwardingObservation:
    """Associate an inter-site check with every attempt and its verdict."""

    check: CPScaleSiteForwardingCheck
    attempts: tuple[TypedPingResult, ...]
    verified: bool


@dataclass(frozen=True)
class CPScaleSelectedSiteForwardingObservation(CPScaleSiteForwardingObservation):
    """Preserve dynamic endpoint evidence with the inter-site verdict."""

    status: ActionExecutionStatus
    destination_binding: ForwardingEndpointBinding | None = None
    probes: tuple[object, ...] = ()
    error: str = ""


@dataclass(frozen=True)
class CPScaleUserForwardingObservation:
    """A PC-origin measurement with both endpoint bindings kept distinct."""

    check: CPScaleUserCommunicationCheck
    attempts: tuple[TypedPingResult, ...]
    status: ActionExecutionStatus
    verified: bool
    source_binding: ForwardingEndpointBinding | None = None
    destination_binding: ForwardingEndpointBinding | None = None
    probes: tuple[object, ...] = ()
    error: str = ""


@dataclass(frozen=True)
class CPScaleForwardingResult:
    """Track each required forwarding direction and its observations."""

    core_verified: bool
    core: tuple[CPScaleCoreForwardingObservation, ...]
    site: tuple[CPScaleSiteForwardingObservation, ...] = ()
    site_verified: bool | None = None
    first_failure: str = ""
    error: str = ""
    user: tuple[CPScaleUserForwardingObservation, ...] = ()
    user_verified: bool | None = None
    user_first_failure: str = ""

    @property
    def verified(self) -> bool:
        """Require the core and every requested forwarding scope to pass."""
        return (
            self.core_verified
            and self.site_verified is not False
            and self.user_verified is not False
        )


@dataclass(frozen=True)
class CPScaleStageReport:
    """Closed reporting facts, never a second copy of application journals."""

    scope: CPScaleMutationScope | None
    configuration: CPScaleConfigurationReport | None
    voice: CPScaleVoiceStageResult | None
    lifecycle: tuple[CPScaleVoiceLifecycleEvent, ...]
    realtime: CPScaleRealtimeWindow | None
    canonical_voice: CPScaleCanonicalVoiceEvidence | None
    canonical_voice_error: str
    forwarding: CPScaleForwardingResult | None
    workspace_first: PhysicalWorkspaceObservation | None
    workspace_second: PhysicalWorkspaceObservation | None
    workspace_verified: bool | None
    site_forwarding_checks: tuple[CPScaleSiteForwardingCheck, ...]
    user_forwarding_checks: tuple[CPScaleUserCommunicationCheck, ...] = ()


@dataclass(frozen=True)
class CPScaleLiveStageResult:
    """Typed authority survives failures; evidence is a compatibility view only.

    The executor owns this snapshot. It keeps each application attempt once;
    `configuration` refers to the last attempt, it is never reconstructed from
    the reporting view. Retry bounds remain owned by the existing applicators.
    """

    stage: CPScaleCanonicalStage
    outcome: str
    projection: CPScaleCanonicalStageProjection
    deployment: PhysicalDeploymentResult
    delta_deployment: PhysicalDeploymentResult | None
    manifest: DeploymentManifest | None
    workspace: PhysicalWorkspaceObservation | None
    configuration: ConfigurationApplicationResult | None
    configuration_accepted: bool
    configuration_attempts: tuple[ConfigurationApplicationResult, ...]
    control_plane: ControlPlaneApplicationResult | None
    voice: VoiceApplicationResult | None
    replay_audit: CanonicalMutationReplayAudit | None
    orientation: SerialOrientationResult | None
    required_observations: tuple[CPScaleRequiredObservation, ...]
    diagnostics: tuple[CPScaleDiagnosticRecord, ...]
    first_failed_boundary: str | None
    failure: str
    continuity: CPScaleStageContinuity
    report: CPScaleStageReport
    secondary_failures: tuple[CPScaleStageSecondaryFailure, ...] = ()

    @property
    def forwarding(self) -> tuple[CPScaleSiteForwardingObservation, ...]:
        """Return the inter-site checks recorded by this stage."""
        return self.report.forwarding.site if self.report.forwarding else ()
