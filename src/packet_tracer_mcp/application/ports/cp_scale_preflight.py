"""Typed observations, identity checks and reader ports for CP-SCALE preflight.

The coordinator orders the reads. These contracts check the resulting evidence
without touching the filesystem, the process table or the Packet Tracer session.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, StrEnum
from pathlib import Path
from typing import Protocol

from ...domain.enterprise.models.voice_runtime import PhoneExecutionMethod
from .cp_scale_topology import CPScaleCanonicalTarget, CPScaleCanonicalTargetContract

ProcessVersionPath = tuple[object, object, object]


def packet_tracer_version_path_error(
    processes: Sequence[ProcessVersionPath],
    expected_version: str,
) -> str:
    """Return the shared fail-closed version/path decision.

    ``ProductVersion`` legitimately falls back to ``FileVersion`` when it is
    absent or empty. Other value types are not evidence and are never coerced.
    """
    if not processes:
        return "No running Packet Tracer process was observed."

    versions: set[str] = set()
    paths: set[str] = set()
    for product_version, file_version, executable_path in processes:
        if product_version is not None and not isinstance(product_version, str):
            return "Packet Tracer version evidence has an invalid type."
        if file_version is not None and not isinstance(file_version, str):
            return "Packet Tracer version evidence has an invalid type."
        if not isinstance(executable_path, str):
            return "Packet Tracer executable path evidence has an invalid type."
        versions.add((product_version or "") or (file_version or ""))
        paths.add(executable_path)

    if (
        not isinstance(expected_version, str)
        or not expected_version
        or len(versions) != 1
        or not all(value.startswith(expected_version) for value in versions)
    ):
        return f"Packet Tracer version mismatch: {sorted(versions)!r}."
    if len(paths) != 1 or not next(iter(paths), ""):
        return f"Packet Tracer executable identity is ambiguous: {sorted(paths)!r}."
    return ""


class CPScaleCheckState(StrEnum):
    """Distinguish a skipped check from a positive or negative reading."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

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
        """Require the qualified provider, covered expectations and evidence hashes."""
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


class CPScaleQualificationStatus(StrEnum):
    """Describe whether the backend has qualified a specific dimension."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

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
        """Return each declared dimension in persisted form."""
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
    """Match the policy to the exact observed backend and build."""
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


class CPScalePreflightOutcome(StrEnum):
    """A local continuation decision, never product admission."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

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
    """Bind the selected target and execution mode to an expected commit."""

    packet_tracer_version: str
    expected_head: str
    retain_on_full_verification: bool
    target_stage: CPScaleCanonicalTarget | str = (
        CPScaleCanonicalTarget.FULL_QUALIFICATION
    )
    live_authorization: CPScaleLiveAuthorizationRequest | None = None


@dataclass(frozen=True)
class CPScaleRuntimeEvidence:
    """Record interpreter, package and namespace observations."""

    python_executable: str = ""
    package_file: str = ""
    loaded_namespaces: tuple[str, ...] = ()
    error: str = ""

    @property
    def coherent(self) -> bool:
        """Require the interpreter and the sole production package namespace."""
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
    """Record the import isolation result for this checkout."""

    state: CPScaleCheckState
    isolation_state: str = ""
    detail: str = ""
    error: str = ""

    @property
    def passed_coherently(self) -> bool:
        """Require an isolated observation with details and no error."""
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
    """Record the source snapshot and independent observation errors."""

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
        """Require a clean, pushed and fully observed source snapshot."""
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
        """Require one exact authorized commit and a full source tree ID."""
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
    """Describe one process without inferring authority from a window handle."""

    pid: int
    name: str
    main_window_handle: int
    product_version: str
    file_version: str
    executable_path: str

    @property
    def coherent(self) -> bool:
        """Check the typed process fields needed to establish version and path."""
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
    """Retain the process cohort and any failed inspection."""

    state: CPScaleCheckState
    processes: tuple[CPScaleProcessRecord, ...] = ()
    error: str = ""

    @property
    def passed_coherently(self) -> bool:
        """Require an observed cohort of coherent process records."""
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
        """Require complete session provenance and a timezone-aware start."""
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
    """Keep the complete local evidence for one continuation decision."""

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
        """Correlate the request with the runtime, source and observed processes."""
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
        """Permit local continuation only when all required checks agree."""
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
    """Validate the authorization against observed repository and session data.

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


def process_record_mapping(record: CPScaleProcessRecord) -> dict[str, object]:
    """Retain every process field consumed or persisted by the current runner."""
    return {
        "ProcessName": record.name,
        "Id": record.pid,
        "MainWindowHandle": record.main_window_handle,
        "ProductVersion": record.product_version,
        "FileVersion": record.file_version,
        "Path": record.executable_path,
    }


@dataclass(frozen=True)
class CPScaleImportIsolationObservation:
    """Describe the isolation state read before inspecting the repository."""

    isolated: bool
    isolation_state: str
    detail: str = ""
    error: str = ""


@dataclass(frozen=True)
class CPScaleRepositoryObservation:
    """Capture the observed Git references, cleanliness and source tree."""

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


@dataclass(frozen=True)
class CPScaleProcessObservation:
    """Report the validated process rows or the inspection error."""

    processes: tuple[CPScaleProcessRecord, ...] = ()
    error: str = ""


class CPScaleRuntimeReader(Protocol):
    """Read the current interpreter and package identities."""

    def read(self) -> CPScaleRuntimeEvidence:
        """Read the current runtime identity."""


class CPScaleImportIsolationReader(Protocol):
    """Check imports against one governed checkout."""

    def read(self, governed_root: Path) -> CPScaleImportIsolationObservation:
        """Read the checkout isolation result."""


class CPScaleRepositoryReader(Protocol):
    """Inspect the source snapshot in the governed checkout."""

    def read(self, governed_root: Path) -> CPScaleRepositoryObservation:
        """Read the repository identity and its associated errors."""


class CPScaleProcessReader(Protocol):
    """Enumerate the local Packet Tracer process cohort."""

    def read(self) -> CPScaleProcessObservation:
        """Read the process cohort without starting a session."""


class CPScaleCallObservabilityReader(Protocol):
    """Check readiness of a call observer for one backend build."""

    def read(
        self,
        packet_tracer_version: str,
    ) -> CPScaleCallObservabilityEvidence:
        """Read the qualified provider evidence for this build."""
