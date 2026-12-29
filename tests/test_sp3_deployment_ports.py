"""Deployment boundary controls using the real offline composers and stores."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from poe_delivery_capabilities import compose_delivery_qualified_cp_scale_canonical
from test_e95_physical_deployment_manifest import _double_port_inventory
from test_server_pt_commissioning import BUILD, _qualified_trunk_catalog, _setup_case

from packet_tracer_mcp.adapters.cli.cp_scale_composition import (
    CPScaleCapabilityAdapters,
)
from packet_tracer_mcp.application.use_cases.compile_control_plane import (
    compile_enterprise_control_plane,
)
from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    CPScaleCanonicalStage,
    CPScaleCanonicalTarget,
    CPScaleForwardingAuthority,
    project_cp_scale_canonical_stage,
)
from packet_tracer_mcp.application.use_cases.setup_server_pt_commissioning import (
    run_server_pt_setup,
)
from packet_tracer_mcp.infrastructure.catalog.control_plane_capabilities import (
    packet_tracer_control_plane_capabilities,
)
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    backend_verified_port_inventory,
)
from packet_tracer_mcp.infrastructure.persistence.deployment_manifest_store import (
    DeploymentManifestStore,
    ManifestPersistenceError,
)


@pytest.mark.parametrize(
    ("fault", "reason", "opened"),
    (
        ("admission", "setup_admission:closed", False),
        ("e4", "e4_not_verified:", False),
        ("retain", "e4_persistence_failed:OSError", False),
        ("open", "manifest_persistence_failed:OSError", True),
        ("no_writer", "manifest_persistence_failed:ManifestPersistenceError", True),
        ("no_path", "manifest_persistence_failed:ManifestPersistenceError", True),
        ("save", "manifest_persistence_failed:ManifestPersistenceError", True),
        ("read", "manifest_persistence_failed:ValueError", True),
        ("missing", "manifest_reload_mismatch", True),
        ("foreign", "manifest_reload_mismatch", True),
        ("expired", "setup_admission:expired", True),
        ("ok", "", True),
    ),
)
def test_setup_opens_only_the_injected_store_after_retained_e4(
    tmp_path_factory, fault: str, reason: str, opened: bool
):
    """No early open, fallback, credential leak or E5 after a failed handoff."""
    tmp_path = tmp_path_factory.mktemp("d")
    store, _, topology, physical, configuration, fingerprint = _setup_case(tmp_path)
    events = []

    def retain(attempt_id, result):
        if fault == "retain":
            raise OSError("sensitive")
        return store.save_e4(attempt_id, result)

    # This port deliberately has no filesystem root.
    records = SimpleNamespace(
        load_bundle=store.load_bundle,
        save_baseline=store.save_baseline,
        save_e4=retain,
        save_configuration_plan=store.save_configuration_plan,
        save_e5=store.save_e5,
    )

    class Manifests(DeploymentManifestStore):
        def save_verified(self, manifest):
            events.append("save")
            if fault == "save":
                raise ManifestPersistenceError("sensitive")
            path = super().save_verified(manifest)
            return None if fault == "no_path" else path

        def latest_by_deployment_id(self, deployment_id):
            events.append("reload")
            if fault == "read":
                raise ValueError("sensitive")
            if fault == "missing":
                return None
            saved = super().latest_by_deployment_id(deployment_id)
            if fault == "foreign":
                return saved.model_copy(update={"deployment_id": "other"})
            return saved

    def manifests():
        assert store.load_e4("attempt-01").manifest is not None
        events.append("open")
        if fault == "open":
            raise OSError("sensitive")
        if fault == "no_writer":
            return None
        return Manifests(tmp_path / "injected")

    def admit():
        if fault == "admission":
            return ("closed",)
        if fault == "expired" and events:
            return ("expired",)
        return ()

    result = run_server_pt_setup(
        "attempt-01",
        deployment_id="deploy-c31-01",
        store=records,
        manifest_store_factory=manifests,
        physical_runtime=physical,
        configuration_runtime=configuration,
        environment_fingerprint=fingerprint,
        admission=admit,
        port_inventory=(
            backend_verified_port_inventory
            if fault == "e4"
            else _double_port_inventory(topology)
        ),
        capability_catalog=_qualified_trunk_catalog(),
    )
    assert result.ready == (fault == "ok")
    assert result.reason.startswith(reason)
    assert "sensitive" not in result.reason
    assert not (tmp_path / "data" / "deployments").exists()
    assert events.count("open") == int(opened)
    assert bool(configuration.apply_calls) == result.ready
    if opened:
        assert store.load_e4("attempt-01") == result.physical
        expected = {"open": 1, "no_writer": 1, "save": 2, "no_path": 2}.get(fault, 3)
        assert events == ["open", "save", "reload"][:expected]
    if result.ready:
        assert Path(result.manifest_path).is_relative_to(tmp_path / "injected")
        assert store.load_e5("attempt-01") == result.configuration
    elif not opened and fault != "retain":
        assert physical.effects == []


def test_cp_scale_catalog_creation_stays_lazy_and_root_bound(tmp_path):
    """Do not acquire a snapshot store during CLI wiring or reuse a foreign one."""
    with patch(
        CPScaleCapabilityAdapters.__module__ + ".CapabilitySnapshotStore"
    ) as open_store:
        adapter = CPScaleCapabilityAdapters(tmp_path / "first")
        second = CPScaleCapabilityAdapters(tmp_path / "second")
        open_store.assert_not_called()
        assert adapter.store is adapter.store
        assert adapter.verified_store is adapter.verified_store
        assert second.store is second.store
        assert [call.args[0] for call in open_store.call_args_list] == [
            tmp_path / "first" / "data" / "capabilities",
            tmp_path
            / "first"
            / "docs"
            / "reference"
            / "cp-scale"
            / "call-capabilities",
            tmp_path / "second" / "data" / "capabilities",
        ]


@pytest.mark.parametrize("empty", [True, False])
def test_cp_scale_projections_preserve_supplied_control_evidence(empty):
    """An absent catalog row must never reappear via an implicit stage default."""
    profiles = {} if empty else packet_tracer_control_plane_capabilities(BUILD)
    if profiles:
        profiles.pop("3560-24PS")
    expected = deepcopy(profiles)
    composition = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=BUILD,
        control_plane_capabilities=profiles,
    )
    assert composition.valid, composition.issues
    profiles.clear()
    with patch(
        "packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical."
        "compile_enterprise_control_plane",
        wraps=compile_enterprise_control_plane,
    ) as compile_stage:
        for stage in CPScaleCanonicalStage:
            project_cp_scale_canonical_stage(composition, stage)
            assert compile_stage.call_args.kwargs["capabilities"] == expected
            project_cp_scale_canonical_stage(
                composition, stage, control_plane_capabilities={}
            )
            assert compile_stage.call_args.kwargs["capabilities"] == {}


@pytest.mark.parametrize(
    "missing", ["manifest_store_factory", "capability_catalog", "port_inventory"]
)
@pytest.mark.parametrize("binding", [None, object()])
def test_setup_cannot_start_without_a_bound_backend(tmp_path, missing, binding):
    """Missing or uncallable backend inputs must block even the E4 mutations."""
    store, _, topology, physical, configuration, fingerprint = _setup_case(tmp_path)
    bindings = dict(
        port_inventory=_double_port_inventory(topology),
        manifest_store_factory=lambda: DeploymentManifestStore(tmp_path / "blocked"),
        capability_catalog=_qualified_trunk_catalog(),
    )
    bindings[missing] = binding
    result = run_server_pt_setup(
        "attempt-01",
        deployment_id="deploy-c31-01",
        store=store,
        physical_runtime=physical,
        configuration_runtime=configuration,
        environment_fingerprint=fingerprint,
        admission=lambda: (),
        **bindings,
    )
    assert result.reason == "setup_backend_unavailable"
    assert not physical.effects
    assert not configuration.apply_calls
    assert not (tmp_path / "blocked").exists()


def test_empty_catalog_view_cannot_be_replaced_during_commissioning(tmp_path_factory):
    """A supplied catalog binding takes precedence even if its cache is empty."""
    tmp_path = tmp_path_factory.mktemp("c")
    store, _, topology, physical, configuration, fingerprint = _setup_case(tmp_path)
    delegate = _qualified_trunk_catalog()
    requests = []

    class Catalog:
        def __bool__(self):
            return False

        def hardware_candidates(self, category, packet_tracer_version):
            requests.append(packet_tracer_version)
            return delegate.hardware_candidates(category, packet_tracer_version)

        def capabilities_for(self, model_name, packet_tracer_version):
            requests.append(packet_tracer_version)
            return delegate.capabilities_for(model_name, packet_tracer_version)

    result = run_server_pt_setup(
        "attempt-01",
        deployment_id="deploy-c31-01",
        store=store,
        manifest_store_factory=lambda: DeploymentManifestStore(tmp_path / "catalog"),
        physical_runtime=physical,
        configuration_runtime=configuration,
        environment_fingerprint=fingerprint,
        admission=lambda: (),
        port_inventory=_double_port_inventory(topology),
        capability_catalog=Catalog(),
    )
    assert set(requests) == {BUILD}
    assert result.ready, result.reason


@pytest.mark.parametrize("route", ["enterprise", "cp-scale"])
@pytest.mark.parametrize("fault", ["absent", "model", "category", "unknown"])
def test_catalog_identity_is_checked_before_e5(route, fault):
    """A foreign or absent PC profile cannot grant the plan new capabilities."""
    from poe_delivery_capabilities import delivery_qualified_capability_catalog
    from test_enterprise_reference_composition import _intent

    from packet_tracer_mcp.adapters.cli.cp_scale_composition import (
        compose_cp_scale_canonical,
    )
    from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
        compose_enterprise_reference,
    )
    from packet_tracer_mcp.domain.enterprise.models.capabilities import (
        CapabilityStatus,
        DeviceCapabilities,
    )

    delegate = delivery_qualified_capability_catalog()
    readings = []

    class Catalog:
        def __bool__(self):
            return False

        def hardware_candidates(self, category, packet_tracer_version):
            return delegate.hardware_candidates(category, packet_tracer_version)

        def capabilities_for(self, model_name, packet_tracer_version):
            readings.append((model_name, packet_tracer_version))
            current = delegate.capabilities_for(model_name, packet_tracer_version)
            if model_name != "PC-PT":
                return current
            if fault == "absent":
                return None
            if fault == "unknown":
                return DeviceCapabilities(model=model_name, category=current.category)
            return current.model_copy(
                update={
                    fault: "unrelated",
                    "supports_routing": CapabilityStatus.SUPPORTED,
                }
            )

    if route == "cp-scale":
        composition = compose_cp_scale_canonical(
            packet_tracer_version=BUILD,
            capability_catalog=Catalog(),
        )
    else:
        composition = compose_enterprise_reference(
            _intent(),
            packet_tracer_version=BUILD,
            capability_catalog=Catalog(),
        )
    assert composition.topology is not None
    devices = {d.model: d.category for d in composition.topology.devices}
    assert readings == [(model, BUILD) for model in sorted(devices)]
    profile = composition.capabilities["PC-PT"]
    assert profile.model == "PC-PT"
    assert profile.category == devices["PC-PT"]
    assert profile.supports_routing is CapabilityStatus.UNKNOWN
    if fault == "unknown":
        assert composition.valid, composition.issues
    else:
        assert not composition.valid
        assert composition.configuration is None
        assert composition.issues == [
            "Capability catalog identity unavailable for PC-PT."
        ]


@pytest.mark.parametrize(
    "kind", (CPScaleCanonicalStage, CPScaleCanonicalTarget, CPScaleForwardingAuthority)
)
def test_public_enum_text_and_width_survive_adapter_extraction(kind):
    """Preserve qualified member labels even in a fixed-width report."""
    for member in kind:
        label = f"{kind.__name__}.{member.name}"
        assert str(member) == label
        assert f"{member:>60}" == label.rjust(60)


def test_manifest_staging_fits_the_content_address(tmp_path, monkeypatch):
    """An exclusive temporary file must fit wherever the immutable record fits."""
    from test_e95_deployment_manifest_store import _manifest

    opened = []
    original = Path.open

    def capture(path, mode="r", *args, **kwargs):
        if mode == "x":
            opened.append(path)
        return original(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", capture)
    store = DeploymentManifestStore(tmp_path)
    manifest = _manifest(deployment_id="deploy-c31-01")
    final = store.save_verified(manifest)
    (temporary,) = opened
    assert temporary.parent == final.parent
    assert len(temporary.name) <= len(final.name)
    assert temporary.suffix == ".tmp" and not temporary.exists()
    assert store.latest_by_deployment_id(manifest.deployment_id) == manifest
    assert store.save_verified(manifest) == final
    assert len(opened) == 1
