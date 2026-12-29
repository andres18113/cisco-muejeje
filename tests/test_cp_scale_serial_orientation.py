"""Check the CP-SCALE choice of a fresh or inherited serial observation."""

from types import SimpleNamespace

import pytest

from packet_tracer_mcp.application.use_cases.observe_serial_orientation import (
    SerialControllerObservation,
    SerialOrientationStatus,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    SerialEndpointOrientation,
)
from packet_tracer_mcp.infrastructure.execution.serial_orientation_runtime import (
    PacketTracerSerialOrientationRuntime,
)
from packet_tracer_mcp.infrastructure.observation.cp_scale_live import (
    PacketTracerCPScaleObservations,
)
from tests.test_e95_serial_orientation_observer import (
    _manifest,
    _observation,
    _topology,
)


def _adapter(monkeypatch, *, fail_first=False):
    calls = []

    def read(self, device_name, interface):
        calls.append((device_name, interface))
        if fail_first and len(calls) == 1:
            raise TimeoutError("incomplete fixture")
        return _observation(
            device_name,
            SerialEndpointOrientation.DCE
            if device_name == "MCP-R1"
            else SerialEndpointOrientation.DTE,
            interface=interface,
        )

    monkeypatch.setattr(
        PacketTracerSerialOrientationRuntime, "observe_serial_controller", read
    )
    transport = SimpleNamespace(send_and_wait=lambda *_: pytest.fail("unexpected IOS"))
    return PacketTracerCPScaleObservations(transport, object()), calls


@pytest.mark.parametrize("fault", ["", "current_hash", "verified_hash", "endpoint"])
def test_inherited_serial_orientation_never_requeries_even_on_refusal(
    monkeypatch, fault
):
    """Keep readers idle for both successful and rejected manifest inheritance."""
    adapter, calls = _adapter(monkeypatch)
    topology = _topology()
    projection = SimpleNamespace(topology=topology)
    manifest = _manifest(topology)
    first = adapter.serial_orientation(projection, manifest, None, None)
    assert first.verified and not first.reused
    assert calls == [("MCP-R1", "Serial0/0/0"), ("MCP-R2", "Serial0/0/0")]
    assert str(first.status) == f"{first.status}" == "SerialOrientationStatus.VERIFIED"
    calls.clear()
    prior = first.oriented_manifest
    if fault == "current_hash":
        manifest.semantic_hash = "stale"
    if fault == "verified_hash":
        prior.semantic_hash = "stale"
    if fault == "endpoint":
        projection.topology = topology.model_copy(deep=True)
        projection.topology.links[0].port_b = "Serial0/0/1"
    current_dump, prior_dump = manifest.model_dump(), prior.model_dump()
    result = adapter.serial_orientation(projection, manifest, topology, prior)
    assert not calls
    assert result.observations == []
    assert manifest.model_dump() == current_dump and prior.model_dump() == prior_dump
    assert result.inherited_from_manifest_semantic_hash == prior.semantic_hash
    if fault:
        reason = {
            "current_hash": "Current DeploymentManifest semantic hash is invalid.",
            "verified_hash": "VERIFIED DeploymentManifest semantic hash is invalid.",
            "endpoint": "Current serial topology differs from the VERIFIED serial topology.",
        }[fault]
        assert reason in result.errors
        assert result.status is SerialOrientationStatus.FAILED
        assert not result.reused and result.oriented_manifest is None
    else:
        assert result.verified and result.reused
        assert result.oriented_manifest == prior
        assert result.oriented_manifest is not prior


def test_first_controller_failure_preserves_second_read_and_denies_manifest(
    monkeypatch,
):
    """Retain the failure as evidence while preserving one read per binding."""
    adapter, calls = _adapter(monkeypatch, fail_first=True)
    topology = _topology()
    result = adapter.serial_orientation(
        SimpleNamespace(topology=topology), _manifest(topology), None, None
    )
    assert calls == [("MCP-R1", "Serial0/0/0"), ("MCP-R2", "Serial0/0/0")]
    assert not result.verified and result.oriented_manifest is None
    missing, complete = result.observations
    assert (
        missing.message
        == "Serial controller observation raised TimeoutError: incomplete fixture"
    )
    expected = SerialControllerObservation(
        device_name="MCP-R1", interface="Serial0/0/0", message=missing.message
    )
    assert (
        missing.model_dump(include=set(type(expected).model_fields))
        == expected.model_dump()
    )
    assert complete.observed and complete.orientation is SerialEndpointOrientation.DTE
