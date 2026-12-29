"""Immutable qualification evidence and local consistency rules for CP-SCALE."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum, StrEnum

from .cp_scale_topology import (
    CPScaleCanonicalTarget,
)
from .voice_runtime import PhoneExecutionMethod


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


class CPScalePreflightOutcome(StrEnum):
    """A local continuation decision, never product admission."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    ADMITTED = "admitted"
    REJECTED = "rejected"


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
