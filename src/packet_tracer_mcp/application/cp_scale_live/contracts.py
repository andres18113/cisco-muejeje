"""Bounded stage execution inputs and the public CP-SCALE evidence contracts."""

from __future__ import annotations

from dataclasses import dataclass, field

from ...domain.enterprise.models.configuration import ConfigurationPhase
from ...domain.enterprise.models.cp_scale_preflight import (
    CPScaleBackendQualificationPolicy,
    CPScaleCallObservabilityEvidence,
    CPScaleCheckState,
    CPScaleImportIsolationEvidence,
    CPScaleLiveAuthorizationEvidence,
    CPScaleLiveSessionIdentity,
    CPScalePreflightOutcome,
    CPScaleProcessEvidence,
    CPScaleProcessRecord,
    CPScaleQualificationStatus,
    CPScaleRepositoryEvidence,
    CPScaleRuntimeEvidence,
)
from ...domain.enterprise.models.cp_scale_realtime import (
    CP_SCALE_REALTIME_FIELDS,
    CPScaleRealtimeField,
    CPScaleRealtimeState,
)
from ...domain.enterprise.models.cp_scale_topology import (
    CPScaleCanonicalStage,
    CPScaleCanonicalStageProjection,
    CPScaleCanonicalTarget,
    CPScaleCanonicalTargetContract,
    CPScaleSiteForwardingCheck,
    CPScaleUserCommunicationCheck,
)
from ...domain.enterprise.models.deployment import EnvironmentFingerprint
from ...domain.enterprise.models.physical_deployment import PhysicalDeploymentResult
from ...domain.enterprise.services.cp_scale_admission import (
    CPScalePreflightResult,
    call_observations_required,
    packet_tracer_version_path_error,
    qualification_policy_describes,
)
from ..ports.cp_scale_preflight import (
    CPScaleLiveAuthorizationRequest,
    CPScaleLiveRequest,
)
from ..ports.cp_scale_stage import (
    CPScaleConfigurationReport,
    CPScaleCoreForwardingObservation,
    CPScaleDhcpStatisticsTarget,
    CPScaleDiagnosticRecord,
    CPScaleDiagnosticRequest,
    CPScaleForwardingResult,
    CPScaleLiveStageResult,
    CPScaleMutationScope,
    CPScaleObservationRecord,
    CPScaleRealtimeObservation,
    CPScaleRealtimeWindow,
    CPScaleRequiredObservation,
    CPScaleRereadScope,
    CPScaleSelectedSiteForwardingObservation,
    CPScaleSiteForwardingObservation,
    CPScaleStageContinuity,
    CPScaleStageReport,
    CPScaleStageSecondaryFailure,
    CPScaleUserForwardingObservation,
    CPScaleVoiceLifecycleEvent,
    CPScaleVoiceStageResult,
)
from ..use_cases.compose_enterprise_reference import EnterpriseReferenceComposition

__all__ = [
    "CP_SCALE_REALTIME_FIELDS",
    "CPScaleBackendQualificationPolicy",
    "CPScaleCallObservabilityEvidence",
    "CPScaleCanonicalStage",
    "CPScaleCanonicalStageProjection",
    "CPScaleCanonicalTarget",
    "CPScaleCanonicalTargetContract",
    "CPScaleCheckState",
    "CPScaleConfigurationReport",
    "CPScaleCoreForwardingObservation",
    "CPScaleDhcpStatisticsTarget",
    "CPScaleDiagnosticRecord",
    "CPScaleDiagnosticRequest",
    "CPScaleForwardingResult",
    "CPScaleImportIsolationEvidence",
    "CPScaleLiveAuthorizationEvidence",
    "CPScaleLiveAuthorizationRequest",
    "CPScaleLiveRequest",
    "CPScaleLiveSessionIdentity",
    "CPScaleLiveStageResult",
    "CPScaleMutationScope",
    "CPScaleObservationRecord",
    "CPScalePreflightOutcome",
    "CPScalePreflightResult",
    "CPScaleProcessEvidence",
    "CPScaleProcessRecord",
    "CPScaleQualificationStatus",
    "CPScaleRealtimeField",
    "CPScaleRealtimeObservation",
    "CPScaleRealtimeState",
    "CPScaleRealtimeWindow",
    "CPScaleRepositoryEvidence",
    "CPScaleRequiredObservation",
    "CPScaleRereadScope",
    "CPScaleRuntimeEvidence",
    "CPScaleSelectedSiteForwardingObservation",
    "CPScaleSiteForwardingCheck",
    "CPScaleSiteForwardingObservation",
    "CPScaleStageContinuity",
    "CPScaleStageExecutionInput",
    "CPScaleStageReport",
    "CPScaleStageSecondaryFailure",
    "CPScaleUserCommunicationCheck",
    "CPScaleUserForwardingObservation",
    "CPScaleVoiceLifecycleEvent",
    "CPScaleVoiceStageResult",
    "call_observations_required",
    "packet_tracer_version_path_error",
    "qualification_policy_describes",
]


@dataclass(frozen=True)
class CPScaleStageExecutionInput:
    """Bind one execution to a projection, deployment and prior observations."""

    projection: CPScaleCanonicalStageProjection
    composition: EnterpriseReferenceComposition
    deployment: PhysicalDeploymentResult
    delta_deployment: PhysicalDeploymentResult | None
    fingerprint: EnvironmentFingerprint
    packet_tracer_version: str
    continuity: CPScaleStageContinuity = field(default_factory=CPScaleStageContinuity)
    dhcp_statistics_target: CPScaleDhcpStatisticsTarget | None = None
    dhcp_statistics_baseline: CPScaleObservationRecord | None = None
    network_boundaries: tuple[CPScaleObservationRecord, ...] = ()
    site_forwarding_checks: tuple[CPScaleSiteForwardingCheck, ...] = ()
    user_forwarding_checks: tuple[CPScaleUserCommunicationCheck, ...] = ()

    @property
    def configuration_attempt_limit(self) -> int:
        """Initial application, one zero-mutation reread, optional Voice signal."""
        return 2 + int(bool(self.projection.voice and self.projection.voice.actions))

    @property
    def diagnostic_attempt_limit(self) -> int:
        """Allow one diagnostic only for a stage with voice actions."""
        return int(bool(self.projection.voice and self.projection.voice.actions))

    @property
    def secondary_failure_limit(self) -> int:
        """One error each for bindings, statistics and correlation after Voice."""
        return 3 * self.diagnostic_attempt_limit

    @property
    def required_observation_limit(self) -> int:
        """Plan-derived cap, not a count inferred from the adapter's output.

        Before/after physical (2), serial (1), STP (2), bindings (1),
        one observation per declared L2 phase, and Voice mode pair/exchange (3).
        Rereads authorize no mutation-phase callbacks. Workspace's two reads
        and forwarding attempts have their own typed result slots.
        """
        phases = {action.phase for action in self.projection.configuration.actions}
        l2_count = sum(
            phase in phases
            for phase in (
                ConfigurationPhase.L2_DEFINITIONS,
                ConfigurationPhase.L2_INTERFACES,
            )
        )
        return 6 + l2_count + 3 * self.diagnostic_attempt_limit
