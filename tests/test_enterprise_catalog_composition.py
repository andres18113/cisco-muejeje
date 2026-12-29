"""Check where enterprise catalog evidence enters planning and service runs."""

from __future__ import annotations

import pytest

from packet_tracer_mcp.adapters.enterprise import capability_catalog_for
from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from packet_tracer_mcp.application.use_cases.plan_enterprise_hardware import (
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
    result = plan_enterprise_hardware(
        capability_catalog_for, _enterprise(), capability_store=snapshots
    )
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
        capability_catalog_for,
        _intent(address_space="10.0.0.0/30"),
        packet_tracer_version=_BUILD,
    )
    assert not refused.valid and refused.hardware is None
    assert calls == []
    with pytest.raises(OSError, match="fixture store unavailable"):
        compose_enterprise_reference(
            capability_catalog_for, _intent(), packet_tracer_version=_BUILD
        )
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


@pytest.mark.parametrize("injected", [True, False])
def test_use_case_resolves_the_factory_only_for_an_omitted_catalog(injected):
    """Use a single source for both hardware categories and topology profiles."""
    calls = []
    snapshots = _Snapshots()

    class Catalog(enterprise_capabilities.EnterpriseCapabilityAdapter):
        def __bool__(self):
            return False

        def hardware_candidates(self, category, packet_tracer_version=None):
            """Track which catalog received each hardware request."""
            calls.append((category, packet_tracer_version))
            return super().hardware_candidates(category, packet_tracer_version)

    catalog = Catalog()

    def default(version, *, capability_store):
        calls.append(("factory", version, capability_store))
        return catalog

    composition = compose_enterprise_reference(
        default,
        _intent(),
        packet_tracer_version=_BUILD,
        capability_store=snapshots,
        capability_catalog=catalog if injected else None,
    )
    assert composition.valid and composition.capabilities
    assert calls == [
        *([] if injected else [("factory", _BUILD, snapshots)]),
        ("switch", _BUILD),
        ("router", _BUILD),
    ]
    assert not snapshots.reads


def test_explicit_hardware_catalog_alone_controls_candidate_selection():
    """Skip the default even if the explicit catalog has no measured evidence."""

    def forbid(*args, **kwargs):
        pytest.fail("explicit evidence forbids a fallback catalog")

    result = plan_enterprise_hardware(
        forbid,
        _enterprise(),
        packet_tracer_version=_BUILD,
        capability_catalog=capability_catalog_for(None),
    )
    assert result.packet_tracer_version == _BUILD
    assert result.switch_candidates and result.router_candidates


def test_registered_composition_defers_default_store_until_a_version_is_requested(
    monkeypatch,
):
    """Keep registration, malformed requests and unversioned planning offline."""
    import json

    from tests.test_enterprise_composition_tool import _intent_json, _registered_tools

    stores = []

    def open_store():
        snapshots = _Snapshots()
        stores.append(snapshots)
        return snapshots

    monkeypatch.setattr(enterprise_capabilities, "CapabilitySnapshotStore", open_store)
    tool = _registered_tools()["pt_compose_enterprise_reference"]
    assert set(tool.parameters["properties"]) == {
        "intent_json",
        "packet_tracer_version",
    }
    assert not json.loads(tool.fn(intent_json="{", packet_tracer_version=_BUILD))[
        "valid"
    ]
    assert json.loads(tool.fn(intent_json=_intent_json()))["valid"]
    assert not stores
    summary = json.loads(
        tool.fn(intent_json=_intent_json(), packet_tracer_version=_BUILD)
    )
    assert summary["valid"] and summary["devices"] == 41
    assert len(stores) == 1
    assert {version for _, version in stores[0].reads} == {_BUILD}


def test_rejected_workspace_withholds_the_default_catalog(monkeypatch):
    """Keep evidence acquisition behind the original execution preflight."""
    from tests.test_enterprise_reference_execution import (
        EnterpriseExecutionStage,
        PhysicalWorkspaceObservation,
        _isolated_preflight,
        _RecordingPhysicalRuntime,
        _run,
    )

    monkeypatch.setattr(
        enterprise_capabilities, "CapabilitySnapshotStore", _forbid_store
    )
    physical = _RecordingPhysicalRuntime(
        workspace=PhysicalWorkspaceObservation(observed=False, message="incomplete")
    )
    result = _run(physical, preflight=_isolated_preflight())
    assert result.stopped_at is EnterpriseExecutionStage.WORKSPACE_INVENTORY
    assert not result.mutated
    assert physical.calls == ["observe_workspace"]


def test_public_binding_hides_the_default_factory_but_keeps_explicit_catalogs():
    """Preserve the two Python entry points' caller-selected catalog arguments."""
    from inspect import signature

    from packet_tracer_mcp.adapters import enterprise
    from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
        apply_enterprise_services,
    )

    for public, operation in (
        (enterprise.compose_enterprise_reference, compose_enterprise_reference),
        (enterprise.apply_enterprise_services, apply_enterprise_services),
    ):
        core = signature(operation)
        caller_inputs = list(core.parameters.values())[1:]
        assert signature(public) == core.replace(parameters=caller_inputs)
        assert "catalog_factory" not in signature(public).parameters
    assert (
        "device_capability_catalog"
        in signature(enterprise.apply_enterprise_services).parameters
    )
    assert (
        "capability_catalog"
        in signature(enterprise.compose_enterprise_reference).parameters
    )
