"""Evidence for orienting deployed serial links without changing physical identity."""

from __future__ import annotations

from enum import Enum, StrEnum

from pydantic import BaseModel, Field

from .deployment import DeploymentManifest, SerialEndpointOrientation


class SerialControllerObservation(BaseModel):
    """One exact serial controller observation from the current command window.

    The evidence dimensions stay separate on purpose.  ``complete`` is not
    ``not truncated``: a read that walked three pager pages and closed on a
    prompt is complete *and* was paginated, while a read whose bounded
    continuation ran out is truncated even though its first page survives.
    Every dimension defaults to the refusing value.
    """

    device_name: str
    interface: str
    orientation: SerialEndpointOrientation = SerialEndpointOrientation.UNRESOLVED
    clock_rate_bps: int | None = None
    observed: bool = False
    executed: bool = False
    fresh_evidence: bool = False
    complete: bool = False
    truncated: bool = False
    parseable: bool = False
    interface_identity_match: bool = False
    pages_captured: int = 0
    pagination: str = ""
    evidence_method: str = ""
    message: str = ""


class SerialEndpointOrientationEvidence(BaseModel):
    """Bind one observation to a semantic device and its serial link."""

    semantic_link_id: str
    semantic_device_id: str
    device_name: str
    interface: str
    orientation: SerialEndpointOrientation
    clock_rate_bps: int | None = None
    observed: bool
    executed: bool = False
    fresh_evidence: bool
    complete: bool = False
    truncated: bool
    parseable: bool = False
    interface_identity_match: bool = False
    pages_captured: int = 0
    pagination: str = ""
    evidence_method: str = ""
    message: str = ""


class SerialOrientationStatus(StrEnum):
    """Describe the result of resolving every requested orientation."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    VERIFIED = "verified"
    FAILED = "failed"


class SerialOrientationResult(BaseModel):
    """Report an oriented copy or the evidence that refused orientation."""

    status: SerialOrientationStatus
    source_manifest_semantic_hash: str
    physical_topology_hash: str
    oriented_manifest: DeploymentManifest | None = None
    observations: list[SerialEndpointOrientationEvidence] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    reused: bool = False
    inherited_from_manifest_semantic_hash: str = ""

    @property
    def verified(self) -> bool:
        """Require both the verified state and an oriented manifest."""
        return (
            self.status is SerialOrientationStatus.VERIFIED
            and self.oriented_manifest is not None
        )

    def compact_summary(self) -> dict[str, object]:
        """Project the semantic identities and outcome for reporting."""
        return {
            "status": self.status.value,
            "source_manifest_semantic_hash": self.source_manifest_semantic_hash,
            "physical_topology_hash": self.physical_topology_hash,
            "oriented_manifest_semantic_hash": (
                self.oriented_manifest.semantic_hash if self.oriented_manifest else ""
            ),
            "observation_count": len(self.observations),
            "reused": self.reused,
            "inherited_from_manifest_semantic_hash": (
                self.inherited_from_manifest_semantic_hash
            ),
            "errors": list(self.errors),
        }
