"""Correlate independent capability, runtime, process and authorization evidence.

Every input is a recorded value. These decisions neither inspect the host nor
grant a session and can also be checked against an archived observation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from ..models.cp_scale_preflight import (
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
from ..models.cp_scale_topology import (
    CPScaleCanonicalTargetContract,
)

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
