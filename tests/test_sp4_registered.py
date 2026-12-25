"""SP-4 acceptance must match the exact registered source, inputs and catalogs."""

from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters.cli import service_qualification as cli
from packet_tracer_mcp.adapters.cli.sp4_fixtures import sp4_fixture
from packet_tracer_mcp.application.server_service_qualification.contracts import (
    campaign_admits_stage,
)
from packet_tracer_mcp.application.use_cases import sp4_acceptance as live
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    stage_definition,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
)


@pytest.mark.parametrize("episode", [1, 2])
def test_stage_requires_own_registered_entry(episode, tmp_path):
    """Production boundaries must bind the registered handler and the exact campaign."""
    entry = cli.production_boundaries(tmp_path)
    definition = stage_definition(f"SP4-E{episode}")
    assert callable(entry.sp4_product_entry)
    assert campaign_admits_stage(live.ID, definition)
    assert not campaign_admits_stage("SERVER-PT-SP4-04", definition)
    assert not campaign_admits_stage(live.ID, stage_definition("SP4-P"))


@pytest.mark.parametrize(
    "field",
    [
        "manifest_hash",
        "service_semantic_hash",
        "configuration_semantic_hash",
        "catalog",
        "configuration_result",
        "service_result",
        "injection",
    ],
)
def test_admission_rejects_different_evidence(field):
    """Change each independently reloaded link in the product record."""
    fixture = sp4_fixture(1, live.BUILD, "observed")
    digest = capability_snapshot_hash(fixture.service_capabilities)
    applied = SimpleNamespace(
        runtime_context=SimpleNamespace(capability_snapshot_hash=digest)
    )
    record = SimpleNamespace(
        manifest_hash=fixture.manifest.semantic_hash,
        configuration_semantic_hash=fixture.configuration_plan.semantic_hash,
        service_semantic_hash=fixture.service_plan.semantic_hash,
        limitations=[],
        configuration_result=applied,
        service_result=applied,
        capability_snapshot=SimpleNamespace(
            catalog_hash=digest,
            provenance_by_key=cli.provenance_by_key(fixture.service_capabilities),
            packet_tracer_version=live.BUILD,
        ),
    )
    assert cli.sp4_record_matches(record, fixture.manifest, fixture)
    if field == "catalog":
        record.capability_snapshot.catalog_hash = "foreign"
    elif field == "injection":
        record.limitations.append("device_capability_catalog:injected")
    elif field.endswith("_result"):
        setattr(record, field, None)
    else:
        setattr(record, field, "foreign")
    assert not cli.sp4_record_matches(record, fixture.manifest, fixture)


@pytest.mark.parametrize("episode", [1, 2])
@pytest.mark.parametrize("channel", ["http", "file"])
def test_registered_product_round_trip(episode, channel, monkeypatch, tmp_path):
    """Exercise the real handler, admission and durable comparison with offline ports."""
    from service_entry_fixture import (
        EndpointObserver,
        IsolationPreflight,
        RecordingServiceRuntime,
    )
    from test_sp1_routed_scale import _PlanRouters, _ScaleConfigurationRuntime

    from packet_tracer_mcp.adapters.cli.sp4_fixtures import EnvironmentFingerprint
    from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
        ServiceStageRuntimes,
        TransportSelection,
    )

    fixture = sp4_fixture(episode, live.BUILD, "offline")
    configuration = _ScaleConfigurationRuntime(targets=fixture.inventory)
    configuration.routers = _PlanRouters(fixture.configuration_plan)
    runtime = RecordingServiceRuntime(targets=fixture.inventory)

    def session(_root, _bound, build, store):
        return lambda: cli.ServiceInvocationBinding(
            runtimes=ServiceStageRuntimes(
                configuration=configuration, services=runtime
            ),
            record_store=store,
            environment_fingerprint=EnvironmentFingerprint(
                backend="packet_tracer", backend_version=build
            ),
            transport_selection=TransportSelection(channel=channel),
            source_tree=cli.SourceTreeIdentity(
                sha="a" * 40, tree="b" * 40, dirty=False
            ),
            endpoint_observer=EndpointObserver(),
        )

    monkeypatch.setattr(
        cli.service_tools, "ImportIsolationPreflight", lambda root: IsolationPreflight()
    )
    monkeypatch.setattr(cli, "observe_sp2_public_manifest", lambda *_: fixture.manifest)
    monkeypatch.setattr(cli, "_registered_sp2_session", session)
    facts = {}
    result = cli._sp4_registered(tmp_path, None, fixture, facts)
    if channel == "http":
        assert result.refusal_code.value == "service_path_unsupported"
        assert (
            result.capability_snapshot.catalog_hash == facts["service_catalog_sha256"]
        )
        assert not configuration.applied and not runtime.applied
        assert facts["handler"] == "pt_apply_enterprise_services"
        return
    assert result.status.value == "verified", (
        result.refusal_code,
        result.blocked_reason,
    )
    assert facts["record_matches"]
    assert set(facts["inputs"]) == {
        "intent_json",
        "deployment_id",
        "packet_tracer_version",
        "run_label",
    }
    assert len(result.clients) == len(fixture.clients)


def test_sp4_catalog_is_opt_in_and_build_specific():
    """Keep the complete prior snapshot and require exact measured client records."""
    catalog = cli.packet_tracer_service_capabilities
    previous = catalog(live.BUILD)
    current = catalog(live.BUILD, named_services=True)
    other = catalog("unsupported", named_services=True)
    keys = {"PC-PT:nslookup", "PC-PT:sp4_https_client"}
    assert current.keys() - previous.keys() == keys
    assert {k: v for k, v in current.items() if k not in keys} == previous
    for key in keys:
        assert current[key].build == live.BUILD
        assert current[key].provenance.value == "recorded_run"
        assert current[key].support.value == "supported"
        assert other[key].support.value == "unknown"
