"""Mutation, voice and final disposition records shared with CP-SCALE publishers."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, StrEnum

from pydantic import BaseModel, Field

from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConvergenceOutcome,
)


@dataclass(frozen=True)
class CanonicalMutationSurfaceAudit:
    """Observed dispatch and journals of one surface against its delta."""

    surface: str
    authorized_mutation_ids: tuple[str, ...]
    retained_action_ids: tuple[str, ...]
    dispatched_mutation_ids: tuple[str, ...]
    journaled_action_ids: tuple[str, ...]
    replayed_retained_ids: tuple[str, ...]
    unauthorized_mutation_ids: tuple[str, ...]
    unattested_mutation_ids: tuple[str, ...]
    errors: tuple[str, ...]

    @property
    def verified(self) -> bool:
        """Check the observed surface for replay, unauthorized work and missing evidence."""
        return not (
            self.replayed_retained_ids
            or self.unauthorized_mutation_ids
            or self.unattested_mutation_ids
            or self.errors
        )


@dataclass(frozen=True)
class CanonicalMutationReplayAudit:
    """`NO_MUTATION_REPLAY` for one stage, or the exact reason it is not."""

    stage: str
    surfaces: tuple[CanonicalMutationSurfaceAudit, ...]

    @property
    def verified(self) -> bool:
        """Require at least one surface and a clean audit on every surface."""
        return bool(self.surfaces) and all(item.verified for item in self.surfaces)

    @property
    def claim(self) -> str:
        """Report the stage verdict supported by the surface audits."""
        return "NO_MUTATION_REPLAY" if self.verified else "MUTATION_REPLAY_DETECTED"

    @property
    def replayed_retained_ids(self) -> tuple[str, ...]:
        """Qualify each replayed identifier with its mutation surface."""
        return tuple(
            f"{item.surface}:{identifier}"
            for item in self.surfaces
            for identifier in item.replayed_retained_ids
        )

    def compact_summary(self) -> dict[str, object]:
        """Expose stage and surface findings for the run report."""
        return {
            "stage": self.stage,
            "claim": self.claim,
            "verified": self.verified,
            "surfaces": [
                {
                    "surface": item.surface,
                    "verified": item.verified,
                    "authorized_mutation_ids": list(item.authorized_mutation_ids),
                    "retained_action_ids": list(item.retained_action_ids),
                    "dispatched_mutation_ids": list(item.dispatched_mutation_ids),
                    "journaled_action_ids": list(item.journaled_action_ids),
                    "replayed_retained_ids": list(item.replayed_retained_ids),
                    "unauthorized_mutation_ids": list(item.unauthorized_mutation_ids),
                    "unattested_mutation_ids": list(item.unattested_mutation_ids),
                    "errors": list(item.errors),
                }
                for item in self.surfaces
            ],
        }


class CPScaleFinalDisposition(StrEnum):
    """What a fully verified canonical workspace does at the final gate."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    CLEANUP = "cleanup"
    RETAIN = "retain"


class CPScaleVoiceAccessGroupEvidence(BaseModel):
    """Per-switch interface observations for a specific voice VLAN."""

    switch: str
    voice_vlan_id: int
    expected_interfaces: list[str] = Field(default_factory=list)
    verified_fwd_interfaces: list[str] = Field(default_factory=list)
    missing_interfaces: list[str] = Field(default_factory=list)
    #: Ports the network itself reported as not forwarding, on an
    #: authority that ran to its own end.  This is a verdict.
    non_fwd_interfaces: dict[str, str] = Field(default_factory=dict)
    #: The last state seen for ports whose convergence authority never
    #: finished.  Retained as observation, never counted as a failure.
    unresolved_interfaces: dict[str, str] = Field(default_factory=dict)
    sample_count: int = 0
    elapsed_ms: int = 0
    terminal_authority: str = "UNOBSERVABLE"
    terminal_failure_dimension: str = "GROUP_EVIDENCE_MISSING"
    convergence_outcome: ConvergenceOutcome = ConvergenceOutcome.UNKNOWN
    learning_extension_stop_reason: str = ""
    status: ActionExecutionStatus = ActionExecutionStatus.UNOBSERVABLE


class CPScaleFailedPhoneIdentity(BaseModel):
    """Identity and observed failure boundary for an individual phone."""

    phone_id: str
    phone_name: str = ""
    stage: str
    site_id: str = ""
    switch: str = ""
    port: str = ""
    voice_vlan_id: int = 0
    ipv4: str = ""
    binding_state: str = "UNOBSERVABLE"
    sccp_state: str = "UNOBSERVABLE"
    first_contradicted_boundary: str


class CPScaleCanonicalVoiceEvidence(BaseModel):
    """Correlated access, registration and call evidence for canonical voice."""

    stage: str
    expected_phone_count: int = 0
    network_foundation_status: ActionExecutionStatus = ActionExecutionStatus.UNKNOWN
    voice_bootstrap_status: ActionExecutionStatus = ActionExecutionStatus.UNKNOWN
    voice_signal_status: ActionExecutionStatus = ActionExecutionStatus.UNKNOWN
    phone_access_group_count: int = 0
    phone_access_fwd_expected: int = 0
    phone_access_fwd_verified: int = 0
    phone_access_fwd_failed: int = 0
    phone_access_fwd_unobservable: int = 0
    phone_access_fwd_groups: list[CPScaleVoiceAccessGroupEvidence] = Field(
        default_factory=list,
    )
    phone_access_fwd_max_duration_ms: int = 0
    lifecycle_events: list[str] = Field(default_factory=list)
    registration_started_after_fwd_barrier: bool | None = None
    voice_svi_present_count: int = 0
    dhcp_enabled_count: int = 0
    addressed_count: int = 0
    registration_identity_errors: list[str] = Field(default_factory=list)
    binding_evidence_complete: bool = False
    voice_dhcp_binding_count: int = 0
    matching_binding_count: int = 0
    sccp_registered_count: int = 0
    sccp_failed_count: int = 0
    sccp_unobservable_count: int = 0
    expected_call_count: int = 0
    call_verified_count: int = 0
    call_failed_count: int = 0
    call_unobservable_count: int = 0
    call_identity_errors: list[str] = Field(default_factory=list)
    failed_phone_identities: list[CPScaleFailedPhoneIdentity] = Field(
        default_factory=list,
    )
    first_contradicted_boundary: str = "NOT_ESTABLISHED"
    complete: bool = False
