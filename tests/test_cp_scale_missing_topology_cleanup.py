"""Preserve the primary composition refusal and verify the untouched workspace."""

from unittest.mock import Mock

import pytest

from packet_tracer_mcp.application.cp_scale_live.cleanup import CPScaleCleanup
from packet_tracer_mcp.application.cp_scale_live.run_contracts import CPScaleRunOutcome
from packet_tracer_mcp.domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceObservation,
)
from tests.test_cp_scale_live_terminal_persistence import _controlled_coordinator


def test_composition_refusal_still_records_both_cleanup_observations(tmp_path):
    """Reproduce the pre-deployment failure through real coordinator finalization."""
    fixture = _controlled_coordinator(tmp_path)
    composition = fixture.coordinator.backend.compose()
    composition.valid = False
    composition.issues = ("no canonical topology",)
    composition.topology = None

    result = fixture.coordinator.run(fixture.request)

    assert result.outcome is CPScaleRunOutcome.FAILED
    assert (
        "Canonical composition failed: no canonical topology" in result.primary_failure
    )
    assert result.cleanup is not None and result.cleanup.verified
    assert result.cleanup.mutations == ()
    assert result.cleanup.first is not result.cleanup.second
    assert [
        call for call in fixture.calls if call.startswith(("workspace:", "remove:"))
    ] == [
        "workspace:1",
        "workspace:2",
        "workspace:3",
    ]


@pytest.mark.parametrize("bad_read", [0, 1])
def test_missing_topology_never_waives_restoration_evidence(bad_read):
    """Either unobserved workspace blocks restoration, even before deployment."""
    physical = Mock()
    reads = [PhysicalWorkspaceObservation(observed=i != bad_read) for i in range(2)]
    physical.observe_workspace.side_effect = reads
    result = CPScaleCleanup().restore(
        physical, None, frozenset(), PhysicalWorkspaceObservation()
    )
    assert not result.verified and result.restoration_error
    assert result.first is reads[0] and result.second is reads[1]
    physical.remove_device.assert_not_called()


def test_owned_device_without_a_topology_never_grants_cleanup():
    """Refuse unverifiable ownership without guessing what to remove."""
    physical = Mock()
    result = CPScaleCleanup().restore(
        physical, None, frozenset({"attempted"}), PhysicalWorkspaceObservation()
    )
    assert not result.verified and "topology" in result.error.lower()
    physical.remove_device.assert_not_called()
