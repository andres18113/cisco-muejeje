"""Check where enterprise catalog evidence enters planning and service runs."""

from __future__ import annotations

import pytest

from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from packet_tracer_mcp.application.use_cases.plan_enterprise_hardware import (
    capability_catalog_for,
    plan_enterprise_hardware,
)
from packet_tracer_mcp.infrastructure.catalog import enterprise_capabilities
from tests.test_apply_enterprise_services import _harness
from tests.test_enterprise_preferred_router_model import _enterprise
from tests.test_enterprise_reference_composition import _intent

_BUILD = "9.0.1.0858"


class _Snapshots:
    def __init__(self):
        self.reads = []

    def list_verified(self, version):
        self.reads.append(("verified", version))
        return []

    def list_runtime(self, version):
        self.reads.append(("runtime", version))
        return []


def _forbid_store():
    pytest.fail("this request cannot acquire the default snapshot store")


def test_unversioned_planning_ignores_even_an_available_snapshot_source(monkeypatch):
    """Keep an omitted version distinct from a blank or unknown version."""
    monkeypatch.setattr(
        enterprise_capabilities, "CapabilitySnapshotStore", _forbid_store
    )
    snapshots = _Snapshots()
    result = plan_enterprise_hardware(_enterprise(), capability_store=snapshots)
    assert result.packet_tracer_version is None
    assert result.switch_candidates and result.router_candidates
    assert not snapshots.reads
    for blank in ("", "   "):
        with pytest.raises(ValueError, match="exact Packet Tracer version"):
            capability_catalog_for(blank)


def test_only_the_bound_version_reads_the_supplied_snapshot_source(monkeypatch):
    """Keep exact-build filtering and provider order on the real adapter."""
    monkeypatch.setattr(
        enterprise_capabilities, "CapabilitySnapshotStore", _forbid_store
    )
    snapshots = _Snapshots()
    catalog = capability_catalog_for(_BUILD, capability_store=snapshots)
    assert not snapshots.reads
    assert catalog.capabilities_for("1941", "other-build") is not None
    assert not snapshots.reads
    assert catalog.capabilities_for("1941", _BUILD) is not None
    assert snapshots.reads == [
        ("verified", _BUILD),
        ("runtime", _BUILD),
        ("runtime", _BUILD),
        ("runtime", _BUILD),
    ]


def test_design_refusal_precedes_default_acquisition_and_errors_are_preserved(
    monkeypatch,
):
    """Resolve the default only after design and propagate store errors."""
    calls = []

    def failing_store():
        calls.append("store")
        raise OSError("fixture store unavailable")

    monkeypatch.setattr(
        enterprise_capabilities, "CapabilitySnapshotStore", failing_store
    )
    refused = compose_enterprise_reference(
        _intent(address_space="10.0.0.0/30"), packet_tracer_version=_BUILD
    )
    assert not refused.valid and refused.hardware is None
    assert calls == []
    with pytest.raises(OSError, match="fixture store unavailable"):
        compose_enterprise_reference(_intent(), packet_tracer_version=_BUILD)
    assert calls == ["store"]


@pytest.mark.parametrize("explicit", [False, True])
def test_service_limitations_distinguish_default_and_explicit_catalogs(
    tmp_path, explicit
):
    """Attribute an injected catalog even when it carries the same measured records."""
    harness = _harness(tmp_path)
    options = (
        {"device_capability_catalog": capability_catalog_for(harness.version)}
        if explicit
        else {}
    )
    result = harness.run(**options)
    assert harness.mutating_calls
    assert ("device_capability_catalog:injected" in result.limitations) is explicit
