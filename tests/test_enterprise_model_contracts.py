"""Preserve deployment and observation identities across model boundaries."""

from __future__ import annotations

import json
from typing import get_type_hints

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    RuntimeConfigurationTarget,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    DeploymentManifest,
    IdentityMethod,
    SerialEndpointOrientation,
)
from packet_tracer_mcp.domain.enterprise.models.discovery import (
    CleanupStatus,
    EphemeralUntitledWorkspaceSafetyEvidence,
    LiveSessionSafetyEvidence,
    LiveSessionSafetyMode,
    ProbeContext,
)
from packet_tracer_mcp.domain.enterprise.rules.live_session_safety import (
    validate_live_session_positive_admission,
)


def test_manifest_target_annotations_resolve_to_the_existing_runtime_model() -> None:
    """Expose the same inventory model to manifest readers and configuration."""
    hints = get_type_hints(DeploymentManifest.resolve_target)
    assert hints["inventory"] == list[RuntimeConfigurationTarget]
    assert hints["return"] is RuntimeConfigurationTarget


@pytest.mark.parametrize(
    ("value", "display", "wire"),
    [
        (IdentityMethod.RUNTIME_ID, "IdentityMethod.RUNTIME_ID", "runtime_id"),
        (SerialEndpointOrientation.DCE, "SerialEndpointOrientation.DCE", "dce"),
        (CleanupStatus.CLEAN, "CleanupStatus.CLEAN", "clean"),
        (
            LiveSessionSafetyMode.GUARDED_PTS_COPY,
            "LiveSessionSafetyMode.GUARDED_PTS_COPY",
            "guarded_pts_copy",
        ),
    ],
)
def test_enum_display_and_serialized_values_remain_distinct(value, display, wire):
    """Keep historical messages and JSON evidence independent."""
    assert str(value) == display
    assert f"{value:>50}" == f"{display:>50}"
    assert json.loads(json.dumps(value)) == wire


@pytest.mark.parametrize(
    "evidence",
    [LiveSessionSafetyEvidence(), EphemeralUntitledWorkspaceSafetyEvidence()],
)
def test_snapshot_admission_and_reuse_share_evidence_types(evidence) -> None:
    """Reject incomplete evidence after decoding either historical session shape."""
    context = ProbeContext(probe_id="probe", device_model="example")
    assert context.reusable
    context.live_session_safety = evidence
    loaded = ProbeContext.model_validate_json(context.model_dump_json())
    assert type(loaded.live_session_safety) is type(evidence)
    assert loaded.live_session_safety is not None
    assert not validate_live_session_positive_admission(
        loaded.live_session_safety
    ).is_valid
    assert not loaded.reusable
