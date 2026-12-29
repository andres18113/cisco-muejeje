"""Typed CP-SCALE LIVE preflight and bounded stage execution contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from ...domain.enterprise.models.configuration import ConfigurationPhase
from ...domain.enterprise.models.cp_scale_realtime import (
    CP_SCALE_REALTIME_FIELDS as CP_SCALE_REALTIME_FIELDS,
)
from ...domain.enterprise.models.cp_scale_realtime import (
    CPScaleRealtimeField as CPScaleRealtimeField,
)
from ...domain.enterprise.models.cp_scale_realtime import (
    CPScaleRealtimeState as CPScaleRealtimeState,
)
from ...domain.enterprise.models.deployment import (
    EnvironmentFingerprint,
)
from ...domain.enterprise.models.physical_deployment import (
    PhysicalDeploymentResult,
)
from ...domain.enterprise.models.voice_runtime import (
    PhoneExecutionMethod,
)
from ..ports.cp_scale_stage import (
    CPScaleConfigurationReport as CPScaleConfigurationReport,
)
from ..ports.cp_scale_stage import (
    CPScaleCoreForwardingObservation as CPScaleCoreForwardingObservation,
)
from ..ports.cp_scale_stage import (
    CPScaleDhcpStatisticsTarget,
    CPScaleObservationRecord,
    CPScaleStageContinuity,
)
from ..ports.cp_scale_stage import (
    CPScaleDiagnosticRecord as CPScaleDiagnosticRecord,
)
from ..ports.cp_scale_stage import (
    CPScaleDiagnosticRequest as CPScaleDiagnosticRequest,
)
from ..ports.cp_scale_stage import (
    CPScaleForwardingResult as CPScaleForwardingResult,
)
from ..ports.cp_scale_stage import (
    CPScaleLiveStageResult as CPScaleLiveStageResult,
)
from ..ports.cp_scale_stage import (
    CPScaleMutationScope as CPScaleMutationScope,
)
from ..ports.cp_scale_stage import (
    CPScaleRealtimeObservation as CPScaleRealtimeObservation,
)
from ..ports.cp_scale_stage import (
    CPScaleRealtimeWindow as CPScaleRealtimeWindow,
)
from ..ports.cp_scale_stage import (
    CPScaleRequiredObservation as CPScaleRequiredObservation,
)
from ..ports.cp_scale_stage import (
    CPScaleRereadScope as CPScaleRereadScope,
)
from ..ports.cp_scale_stage import (
    CPScaleSelectedSiteForwardingObservation as CPScaleSelectedSiteForwardingObservation,
)
from ..ports.cp_scale_stage import (
    CPScaleSiteForwardingObservation as CPScaleSiteForwardingObservation,
)
from ..ports.cp_scale_stage import (
    CPScaleStageReport as CPScaleStageReport,
)
from ..ports.cp_scale_stage import (
    CPScaleStageSecondaryFailure as CPScaleStageSecondaryFailure,
)
from ..ports.cp_scale_stage import (
    CPScaleUserForwardingObservation as CPScaleUserForwardingObservation,
)
from ..ports.cp_scale_stage import (
    CPScaleVoiceLifecycleEvent as CPScaleVoiceLifecycleEvent,
)
from ..ports.cp_scale_stage import (
    CPScaleVoiceStageResult as CPScaleVoiceStageResult,
)
from ..ports.cp_scale_topology import (
    CPScaleCanonicalStageProjection,
    CPScaleCanonicalTarget,
    CPScaleCanonicalTargetContract,
    CPScaleSiteForwardingCheck,
    CPScaleUserCommunicationCheck,
)
from ..use_cases.compose_enterprise_reference import EnterpriseReferenceComposition
from .process_identity import packet_tracer_version_path_error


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


class CPScaleCheckState(str, Enum):
    NOT_RUN = "not_run"
    PASSED = "passed"
    FAILED = "failed"


@dataclass(frozen=True)
class CPScaleCallObservabilityEvidence:
    """One FULL readiness fact derived from qualified provider evidence."""

    state: CPScaleCheckState
    required: bool = False
    expectation_results: tuple[str, ...] = ()
    provider_id: str = ""
    execution_method: PhoneExecutionMethod = PhoneExecutionMethod.UNOBSERVABLE
    packet_tracer_version: str = ""
    call_control_models: tuple[str, ...] = ()
    phone_models: tuple[str, ...] = ()
    qualification_run_identity: str = ""
    qualification_executed_sha: str = ""
    evidence_path: str = ""
    evidence_sha256: str = ""
    driver_source_sha256: str = ""
    error: str = ""

    @property
    def passed_coherently(self) -> bool:
        return bool(
            self.state is CPScaleCheckState.PASSED
            and self.required is True
            and self.expectation_results
            and len(set(self.expectation_results)) == len(self.expectation_results)
            and self.provider_id
            and self.execution_method is not PhoneExecutionMethod.UNOBSERVABLE
            and self.packet_tracer_version
            and self.call_control_models
            and self.phone_models
            and self.qualification_run_identity
            and _is_full_sha(self.qualification_executed_sha)
            and self.evidence_path
            and _is_sha256(self.evidence_sha256)
            and _is_sha256(self.driver_source_sha256)
            and not self.error
        )


class CPScaleQualificationStatus(str, Enum):
    QUALIFIED = "qualified"
    UNQUALIFIED = "unqualified"


@dataclass(frozen=True)
class CPScaleBackendQualificationPolicy:
    """What one backend build can govern inside FULL acceptance.

    The backend declares it; CP-SCALE only reads it. An UNQUALIFIED dimension
    keeps its expectations in the plan, but its observations are neither FAILED
    nor VERIFIED, and FULL records the dimension instead of requiring it. A
    backend that qualifies call behavior keeps the strict call gate.
    """

    backend: str
    backend_version: str
    voice_configuration: CPScaleQualificationStatus
    phone_registration: CPScaleQualificationStatus
    extension_binding: CPScaleQualificationStatus
    call_behavior: CPScaleQualificationStatus
    wireless_association: CPScaleQualificationStatus
    intersite_calling: bool

    def dimensions(self) -> dict[str, str | bool]:
        return {
            "voice_configuration": self.voice_configuration.value,
            "phone_registration": self.phone_registration.value,
            "extension_binding": self.extension_binding.value,
            "call_behavior": self.call_behavior.value,
            "wireless_association": self.wireless_association.value,
            "intersite_calling": self.intersite_calling,
        }


def qualification_policy_describes(
    policy: object,
    *,
    backend: str,
    backend_version: str,
) -> bool:
    """A declared policy governs a run only for the exact backend and build it observed."""
    return bool(
        isinstance(policy, CPScaleBackendQualificationPolicy)
        and isinstance(backend, str)
        and backend
        and isinstance(backend_version, str)
        and backend_version
        and policy.backend == backend
        and policy.backend_version == backend_version
    )


def call_observations_required(
    target: CPScaleCanonicalTargetContract,
    policy: CPScaleBackendQualificationPolicy | None,
) -> bool:
    """Whether the strict FULL call gate applies to this target and backend.

    Only an explicit backend declaration of UNQUALIFIED call behavior lifts the
    gate; an absent policy keeps it.
    """
    return bool(
        target.requires_call_observability
        and (
            policy is None
            or policy.call_behavior is not CPScaleQualificationStatus.UNQUALIFIED
        )
    )


class CPScalePreflightOutcome(str, Enum):
    """A local continuation decision, never product admission."""

    ADMITTED = "admitted"
    REJECTED = "rejected"


@dataclass(frozen=True)
class CPScaleLiveAuthorizationRequest:
    """One explicit operator authorization, scoped to one target and one SHA.

    Every canonical LIVE target requires its own; it never authorizes another
    target or another commit.
    """

    target: CPScaleCanonicalTarget | str
    authorized_sha: str


@dataclass(frozen=True)
class CPScaleLiveRequest:
    packet_tracer_version: str
    expected_head: str
    retain_on_full_verification: bool
    target_stage: CPScaleCanonicalTarget | str = (
        CPScaleCanonicalTarget.FULL_QUALIFICATION
    )
    live_authorization: CPScaleLiveAuthorizationRequest | None = None


@dataclass(frozen=True)
class CPScaleRuntimeEvidence:
    python_executable: str = ""
    package_file: str = ""
    loaded_namespaces: tuple[str, ...] = ()
    error: str = ""

    @property
    def coherent(self) -> bool:
        return bool(
            not self.error
            and isinstance(self.python_executable, str)
            and self.python_executable
            and isinstance(self.package_file, str)
            and self.package_file
            and isinstance(self.loaded_namespaces, tuple)
            and self.loaded_namespaces == ("packet_tracer_mcp",)
        )


@dataclass(frozen=True)
class CPScaleImportIsolationEvidence:
    state: CPScaleCheckState
    isolation_state: str = ""
    detail: str = ""
    error: str = ""

    @property
    def passed_coherently(self) -> bool:
        return bool(
            self.state is CPScaleCheckState.PASSED
            and isinstance(self.isolation_state, str)
            and self.isolation_state == "ISOLATED"
            and isinstance(self.detail, str)
            and self.detail
            and not self.error
        )


@dataclass(frozen=True)
class CPScaleRepositoryEvidence:
    state: CPScaleCheckState
    branch: str = ""
    upstream: str = ""
    head: str = ""
    upstream_head: str = ""
    source_tree: str = ""
    dirty: bool | None = None
    error: str = ""
    dirty_error: str = ""
    upstream_head_error: str = ""
    source_tree_error: str = ""

    @property
    def passed_coherently(self) -> bool:
        return bool(
            self.state is CPScaleCheckState.PASSED
            and isinstance(self.branch, str)
            and self.branch
            and isinstance(self.upstream, str)
            and self.upstream
            and isinstance(self.head, str)
            and self.head
            and isinstance(self.upstream_head, str)
            and self.upstream_head == self.head
            and isinstance(self.source_tree, str)
            and self.source_tree
            and self.dirty is False
            and not self.error
            and not self.dirty_error
            and not self.upstream_head_error
            and not self.source_tree_error
        )


@dataclass(frozen=True)
class CPScaleLiveAuthorizationEvidence:
    """Repository-bound provenance for one admitted target authorization."""

    authorized_target: CPScaleCanonicalTarget
    authorized_sha: str
    expected_head: str
    repository_head: str
    upstream_head: str
    source_tree: str

    @property
    def passed_coherently(self) -> bool:
        shas = (
            self.authorized_sha,
            self.expected_head,
            self.repository_head,
            self.upstream_head,
        )
        return bool(
            isinstance(self.authorized_target, CPScaleCanonicalTarget)
            and all(_is_full_sha(item) for item in shas)
            and len(set(shas)) == 1
            and _is_full_sha(self.source_tree)
        )


@dataclass(frozen=True)
class CPScaleProcessRecord:
    pid: int
    name: str
    main_window_handle: int
    product_version: str
    file_version: str
    executable_path: str

    @property
    def coherent(self) -> bool:
        return bool(
            isinstance(self.pid, int)
            and not isinstance(self.pid, bool)
            and self.pid > 0
            and isinstance(self.name, str)
            and self.name
            and isinstance(self.main_window_handle, int)
            and not isinstance(self.main_window_handle, bool)
            and isinstance(self.product_version, str)
            and isinstance(self.file_version, str)
            and (self.product_version or self.file_version)
            and isinstance(self.executable_path, str)
            and self.executable_path
        )


@dataclass(frozen=True)
class CPScaleProcessEvidence:
    state: CPScaleCheckState
    processes: tuple[CPScaleProcessRecord, ...] = ()
    error: str = ""

    @property
    def passed_coherently(self) -> bool:
        return bool(
            self.state is CPScaleCheckState.PASSED
            and isinstance(self.processes, tuple)
            and self.processes
            and all(
                isinstance(item, CPScaleProcessRecord) and item.coherent
                for item in self.processes
            )
            and not self.error
        )


@dataclass(frozen=True)
class CPScaleLiveSessionIdentity:
    """Only provenance available before any backend contact.

    ``backend`` and ``packet_tracer_version`` name the backend build this
    session's process readers observe; the run's EnvironmentFingerprint and any
    admitted qualification policy derive from exactly this pair.
    """

    run_identity: str
    started_at: datetime
    backend: str
    packet_tracer_version: str
    source_head: str
    source_tree: str
    branch: str
    upstream: str
    python_executable: str
    package_file: str
    loaded_namespace: str

    @property
    def coherent(self) -> bool:
        return bool(
            isinstance(self.run_identity, str)
            and self.run_identity
            and isinstance(self.started_at, datetime)
            and self.started_at.tzinfo is not None
            and isinstance(self.backend, str)
            and self.backend
            and isinstance(self.packet_tracer_version, str)
            and self.packet_tracer_version
            and isinstance(self.source_head, str)
            and self.source_head
            and isinstance(self.source_tree, str)
            and self.source_tree
            and isinstance(self.branch, str)
            and self.branch
            and isinstance(self.upstream, str)
            and self.upstream
            and isinstance(self.python_executable, str)
            and self.python_executable
            and isinstance(self.package_file, str)
            and self.package_file
            and self.loaded_namespace == "packet_tracer_mcp"
        )


@dataclass(frozen=True)
class CPScalePreflightResult:
    target: CPScaleCanonicalTargetContract
    runtime: CPScaleRuntimeEvidence
    import_isolation: CPScaleImportIsolationEvidence
    repository: CPScaleRepositoryEvidence
    process: CPScaleProcessEvidence
    identity: CPScaleLiveSessionIdentity | None
    issues: tuple[str, ...]
    live_authorization: CPScaleLiveAuthorizationEvidence | None = None
    call_observability: CPScaleCallObservabilityEvidence = field(
        default_factory=lambda: CPScaleCallObservabilityEvidence(
            state=CPScaleCheckState.NOT_RUN,
        ),
    )
    qualification_policy: CPScaleBackendQualificationPolicy | None = None

    @property
    def evidence_coherent(self) -> bool:
        identity = self.identity
        if not (
            isinstance(self.runtime, CPScaleRuntimeEvidence)
            and isinstance(
                self.import_isolation,
                CPScaleImportIsolationEvidence,
            )
            and isinstance(self.repository, CPScaleRepositoryEvidence)
            and isinstance(self.process, CPScaleProcessEvidence)
            and isinstance(identity, CPScaleLiveSessionIdentity)
            and isinstance(self.target, CPScaleCanonicalTargetContract)
        ):
            return False
        authorization = self.live_authorization
        policy = self.qualification_policy
        # An absent policy keeps the strict call gate; a declared one must
        # describe exactly the backend and build this session observed.
        call_observability_coherent = (
            self.call_observability.passed_coherently
            if call_observations_required(self.target, policy)
            else self.call_observability.state is CPScaleCheckState.NOT_RUN
        ) and (
            policy is None
            or qualification_policy_describes(
                policy,
                backend=identity.backend,
                backend_version=identity.packet_tracer_version,
            )
        )
        # Every canonical target runs only under an authorization for itself,
        # bound to the exact repository and session provenance observed here.
        authorization_coherent = (
            isinstance(authorization, CPScaleLiveAuthorizationEvidence)
            and authorization.passed_coherently
            and authorization.authorized_target is self.target.target
            and _authorization_matches_observed_provenance(
                authorization,
                self.repository,
                identity,
            )
        )
        return bool(
            self.runtime.coherent
            and self.import_isolation.passed_coherently
            and self.repository.passed_coherently
            and self.process.passed_coherently
            and identity.coherent
            and identity.source_head == self.repository.head
            and identity.source_tree == self.repository.source_tree
            and identity.branch == self.repository.branch
            and identity.upstream == self.repository.upstream
            and identity.python_executable == self.runtime.python_executable
            and identity.package_file == self.runtime.package_file
            and identity.loaded_namespace == self.runtime.loaded_namespaces[0]
            and authorization_coherent
            and call_observability_coherent
            and _processes_match_version_and_path(
                self.process.processes,
                identity.packet_tracer_version,
            )
        )

    @property
    def outcome(self) -> CPScalePreflightOutcome:
        checks = (
            self.import_isolation,
            self.repository,
            self.process,
        )
        all_passed = all(
            getattr(item, "state", None) is CPScaleCheckState.PASSED for item in checks
        )
        issues_are_typed = isinstance(self.issues, tuple) and all(
            isinstance(item, str) for item in self.issues
        )
        return (
            CPScalePreflightOutcome.ADMITTED
            if (
                issues_are_typed
                and not self.issues
                and all_passed
                and self.evidence_coherent
            )
            else CPScalePreflightOutcome.REJECTED
        )


def _is_full_sha(value: object) -> bool:
    return bool(
        isinstance(value, str)
        and len(value) == 40
        and all(character in "0123456789abcdef" for character in value)
    )


def _is_sha256(value: object) -> bool:
    return bool(
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _authorization_matches_observed_provenance(
    authorization: CPScaleLiveAuthorizationEvidence,
    repository: CPScaleRepositoryEvidence,
    identity: CPScaleLiveSessionIdentity,
) -> bool:
    """The observed repository and identity certify authorization, not itself.

    authorized SHA == expected HEAD == repository HEAD == upstream HEAD ==
    session source HEAD, with one source tree across all three records.
    """
    return bool(
        authorization.authorized_sha == repository.head
        and authorization.authorized_sha == repository.upstream_head
        and authorization.expected_head == repository.head
        and authorization.repository_head == repository.head
        and authorization.upstream_head == repository.upstream_head
        and authorization.authorized_sha == identity.source_head
        and authorization.expected_head == identity.source_head
        and authorization.source_tree == repository.source_tree
        and authorization.source_tree == identity.source_tree
    )


def _processes_match_version_and_path(
    processes: tuple[CPScaleProcessRecord, ...],
    expected_version: str,
) -> bool:
    return not packet_tracer_version_path_error(
        tuple(
            (
                item.product_version,
                item.file_version,
                item.executable_path,
            )
            for item in processes
        ),
        expected_version,
    )
