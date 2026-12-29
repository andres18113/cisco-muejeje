"""Persisted Server-PT records shared by commissioning and its storage adapters."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ...domain.enterprise.models.capabilities import CapabilityStatus
from ...domain.enterprise.models.discovery import (
    CapabilityProbeResult,
    CapabilityVerificationMethod,
    ProbeExecutionStatus,
)
from ...domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceObservation,
    physical_workspace_restoration_matches,
)
from ...domain.enterprise.models.port_inventory import BackendVerifiedPortInventory
from ...domain.enterprise.models.port_qualification import (
    PortInventoryQualificationResult,
)

SERVER_PT_BUILD = "9.0.1.0858"
C31_CAMPAIGN_ID = "SERVER-PT-C31-COMMISSION-01"
C31_CHARTER_SHA256 = "7dbc5bbcd575bb0e9bcdac49fa003be6597e5b89e0742790c54237222fe8a200"


class ServerPtCommissioningBundle(BaseModel):
    """Full exported product inputs and identities; no runtime claim is implied."""

    schema_version: int = 1
    build: str
    client_count: int
    site_count: int
    marker: str
    intent_json: str
    intent_sha256: str
    topology_json: str
    topology_sha256: str
    physical_topology_hash: str
    configuration_semantic_hash: str
    setup_action_ids: list[str] = Field(default_factory=list)
    setup_action_types: dict[str, int] = Field(default_factory=dict)


class ServerPtPrequalificationResult(BaseModel):
    """Complete preliminary measurements; no catalog is changed here."""

    port_qualification: PortInventoryQualificationResult | None = None
    server_port_inventory: BackendVerifiedPortInventory | None = None
    trunk_probe: CapabilityProbeResult | None = None
    trunk_baseline: PhysicalWorkspaceObservation | None = None
    first_restoration: PhysicalWorkspaceObservation | None = None
    second_restoration: PhysicalWorkspaceObservation | None = None
    trunk_name: str = ""
    trunk_cleanup_applied: bool = False
    errors: list[str] = Field(default_factory=list)

    @property
    def ready_for_catalog_review(self) -> bool:
        """Whether both observations and both cleanup reads warrant review."""
        probe = self.trunk_probe
        baseline = self.trunk_baseline
        first = self.first_restoration
        second = self.second_restoration
        return bool(
            not self.errors
            and self.port_qualification is not None
            and self.port_qualification.restored is True
            and self.server_port_inventory is not None
            and probe is not None
            and probe.capability == "supports_trunk"
            and probe.status is CapabilityStatus.SUPPORTED
            and probe.execution_status is ProbeExecutionStatus.VERIFIED
            and probe.verified
            and probe.verification_method
            is CapabilityVerificationMethod.CLI_PLUS_READBACK
            and probe.packet_tracer_version == SERVER_PT_BUILD
            and self.trunk_cleanup_applied
            and baseline is not None
            and first is not None
            and second is not None
            and physical_workspace_restoration_matches(baseline, first)
            and physical_workspace_restoration_matches(baseline, second)
        )


class ServerPtPhaseGrant(BaseModel):
    """One sealed preliminary, setup or cleanup phase; no implied support."""

    schema_version: int = 1
    campaign_id: str = C31_CAMPAIGN_ID
    phase: Literal["prequalification", "setup", "cleanup"]
    authorization_id: str
    charter_sha256: str = C31_CHARTER_SHA256
    operator_extensions: list[str] = Field(
        default_factory=lambda: [
            "server_pt_port_qualification",
            "2950t_24_trunk_qualification",
        ]
    )
    attempt_id: str
    marker: str
    deployment_id: str
    source_sha: str
    source_tree: str
    #: The upstream observed with the source. Delivery requires it to equal
    #: `source_sha`; experimental records it without requiring publication.
    source_upstream_head: str = ""
    #: `delivery` carries an exact-SHA CI run; `experimental` carries none
    #: (`ci_run_id` 0, empty URL) and can never be re-derived as delivery.
    execution_purpose: Literal["delivery", "experimental"] = "delivery"
    ci_run_id: int
    ci_url: str
    build: str = SERVER_PT_BUILD
    channel: str = "file"
    process_id: int
    process_path: str
    process_incarnation: str
    bundle_sha256: str = ""
    prequalification_sha256: str = ""
    prequalification_attempt_id: str = ""
    max_operations: int
    max_seconds: int
    reserve_operations: int = 0
    reserve_seconds: int = 0
    device_targets: list[str] = Field(default_factory=list)
    link_targets: list[str] = Field(default_factory=list)
    configuration_actions: list[str] = Field(default_factory=list)
    permitted_effects: list[str] = Field(default_factory=list)
    exclusive_disposable_lab: bool = True
    local_fence_limitation_accepted: bool = True
