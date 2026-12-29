"""CP-SCALE preflight requests, typed observations and reader contracts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ...domain.enterprise.models.cp_scale_preflight import (
    CPScaleCallObservabilityEvidence,
    CPScaleProcessRecord,
    CPScaleRuntimeEvidence,
)
from ...domain.enterprise.models.cp_scale_topology import (
    CPScaleCanonicalTarget,
)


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
