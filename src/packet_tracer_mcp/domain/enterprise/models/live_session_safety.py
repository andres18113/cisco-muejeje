"""Workspace identity and admission evidence shared by probes and safety rules."""

from __future__ import annotations

from enum import Enum, StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag

_INVENTORY_PARTS = 2


def encode_inventory_observation(
    semantic_fingerprint_value: str,
    backend_managed: list[str],
) -> str:
    """Keep the semantic fingerprint separate from backend-managed objects.

    A probe can cause Packet Tracer to create objects it keeps after cleanup.
    The original backend-managed objects still have to be present afterwards.
    """
    ordered = ";".join(sorted(set(backend_managed)))
    return f"{semantic_fingerprint_value}|{ordered}"


def decode_inventory_observation(value: str) -> tuple[str, frozenset[str]]:
    """Separate the semantic fingerprint from backend-managed identities."""
    if not value:
        return "", frozenset()
    parts = value.split("|", 1)
    if len(parts) != _INVENTORY_PARTS:
        # Legacy fingerprints did not record backend-managed objects.
        return value, frozenset()
    semantic, managed = parts
    return semantic, frozenset(item for item in managed.split(";") if item)


class LivePathIdentitySemantics(StrEnum):
    """Lexical path rules carried by persisted LIVE evidence."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    WINDOWS = "windows"
    POSIX = "posix"


class ActiveWorkspaceIdentityMethod(StrEnum):
    """Legacy source retained only to deserialize historical evidence."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    SCRIPT_MODULE_SELF_COMMAND_LINE = "script_module_self_command_line"


class ActiveWorkspaceBindingEvidence(BaseModel):
    """Legacy, non-authoritative Script Module launch metadata."""

    method: ActiveWorkspaceIdentityMethod
    pre_qualification_path: str | None = None
    post_integrity_path: str | None = None
    pre_qualification_instance_id: str | None = None
    post_integrity_instance_id: str | None = None
    pre_qualification_module_id: str | None = None
    post_integrity_module_id: str | None = None
    pre_qualification_module_name: str | None = None
    post_integrity_module_name: str | None = None


class LiveSessionSafetyMode(StrEnum):
    """Identify the workspace protection contract governing a session."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    GUARDED_PTS_COPY = "guarded_pts_copy"
    EPHEMERAL_UNTITLED_WORKSPACE = "ephemeral_untitled_workspace"


class LiveSessionSafetyEvidence(BaseModel):
    """Auditable outer-session admission evidence for one LIVE mutation."""

    path_identity_semantics: LivePathIdentitySemantics | None = None
    canonical_path: str | None = None
    canonical_pre_run_sha256: str | None = None
    canonical_observed_post_run_sha256: str | None = None
    canonical_verified_sha256: str | None = None
    disposable_path: str | None = None
    disposable_pre_run_sha256: str | None = None
    disposable_post_run_sha256: str | None = None
    # Retained for historical snapshot compatibility. Packet Tracer does not
    # expose the active Script Module .pts path through getCommandLineArg().
    active_workspace_binding: ActiveWorkspaceBindingEvidence | None = None
    unexpected_canonical_modification: bool | None = None
    disposable_modified: bool | None = None
    restoration_attempted: bool = False
    restoration_verified: bool | None = None
    runtime_healthy: bool | None = None
    crash_detected: bool | None = None
    integrity_verified: bool = False
    session_reusable: bool = False
    positive_claim_allowed: bool = False
    failure_reasons: list[str] = Field(default_factory=list)

    @property
    def mode(self) -> LiveSessionSafetyMode:
        """Identify the original guarded-copy evidence format."""
        return LiveSessionSafetyMode.GUARDED_PTS_COPY


class EphemeralUntitledWorkspaceSafetyEvidence(BaseModel):
    """Record the facts required to admit an ephemeral workspace."""

    model_config = ConfigDict(strict=True)

    mode: LiveSessionSafetyMode = LiveSessionSafetyMode.EPHEMERAL_UNTITLED_WORKSPACE
    initial_device_count: int | None = None
    final_device_count: int | None = None
    initial_link_count: int | None = None
    final_link_count: int | None = None
    initial_saved_filename: str | None = None
    final_saved_filename: str | None = None
    authorized_file_operations: tuple[str, ...] | None = None
    attempted_file_operations: tuple[str, ...] | None = None
    denied_file_operations: tuple[str, ...] | None = None
    invoked_file_operations: tuple[str, ...] | None = None
    completed_file_operations: tuple[str, ...] | None = None
    indeterminate_file_operations: tuple[str, ...] | None = None
    initial_inventory_fingerprint: str = ""
    final_inventory_fingerprint: str = ""
    fixture_removed: bool | None = None
    initial_realtime: bool | None = None
    final_realtime: bool | None = None
    packet_tracer_pids_before: tuple[int, ...] | None = None
    packet_tracer_pids_after: tuple[int, ...] | None = None
    bridge_healthy_before: bool | None = None
    bridge_healthy_after: bool | None = None
    mailbox_entries_before: tuple[str, ...] | None = None
    mailbox_entries_after: tuple[str, ...] | None = None
    source_branch_before: str = ""
    source_branch_after: str = ""
    source_head_before: str = ""
    source_head_after: str = ""
    source_tree_before: str = ""
    source_tree_after: str = ""
    worktree_clean_before: bool | None = None
    worktree_clean_after: bool | None = None
    runtime_healthy: bool | None = None
    crash_detected: bool | None = None
    integrity_verified: bool = False
    session_reusable: bool = False
    positive_claim_allowed: bool = False
    failure_reasons: list[str] = Field(default_factory=list)


def _live_session_safety_discriminator(value: object) -> str | None:
    if isinstance(value, EphemeralUntitledWorkspaceSafetyEvidence):
        return "ephemeral"
    if isinstance(value, LiveSessionSafetyEvidence):
        return "guarded"
    if isinstance(value, dict):
        mode = value.get("mode")
        if (
            isinstance(mode, str)
            and mode == LiveSessionSafetyMode.EPHEMERAL_UNTITLED_WORKSPACE.value
        ):
            return "ephemeral"
        if "mode" not in value:
            return "guarded"
    return None


LiveSessionSafetyAdmissionEvidence = Annotated[
    Annotated[EphemeralUntitledWorkspaceSafetyEvidence, Tag("ephemeral")]
    | Annotated[LiveSessionSafetyEvidence, Tag("guarded")],
    Discriminator(_live_session_safety_discriminator),
]
