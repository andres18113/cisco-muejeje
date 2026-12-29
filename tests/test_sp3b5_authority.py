"""Check the authorization evidence on the real offline paired setup path."""

import secrets
from dataclasses import replace

import pytest
from service_entry_fixture import EndpointObserver, IsolationPreflight, ManifestStore
from test_service_mail_script_harness import SERVER, _client, _MailEngine, _needs_node
from test_sp3a_scenarios import _StaticLab

from packet_tracer_mcp.adapters.cli.mail_setup_authority import verify_mail_setup
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.enterprise import apply_enterprise_services
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    ServiceStageRuntimes,
    TransportSelection,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    EnvironmentFingerprint,
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)
from packet_tracer_mcp.infrastructure.execution.secret_resolver import (
    EnvironmentSecretResolver,
    secret_environment_name,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)

BUILD = "9.0.1.0858"
SCOPE = "sp3b5-a1-01"


@pytest.fixture(scope="module")
def setup_record(tmp_path_factory):
    """Create one completed, silent paired record via the product writer."""
    return write_setup(tmp_path_factory, sp3a_fixture(1, BUILD, SCOPE), SCOPE)


def write_setup(tmp_path_factory, fixture, scope):
    """Exercise the public writer for a scoped paired fixture."""
    _needs_node()
    fingerprint = EnvironmentFingerprint(
        backend_version=BUILD, bridge_transport="http", runtime_mode="logical-workspace"
    )
    manifest = build_deployment_manifest(
        fixture.topology,
        list(fixture.inventory),
        fingerprint=fingerprint,
        deployment_id=fixture.manifest.deployment_id,
    )
    engine = _MailEngine()
    engine.state["devices"] = {
        fixture.mail_host: engine.state["devices"][SERVER],
        **{pc: _client() for pc in fixture.clients},
    }
    resolver = EnvironmentSecretResolver(
        {secret_environment_name(k): secrets.token_hex(16) for k in fixture.secret_refs}
    )
    runtime = PacketTracerEnterpriseServiceRuntime(
        lambda: [d.model_dump(mode="json") for d in fixture.inventory],
        lambda js, t: None,
        dispatch_and_wait=engine.dispatch_and_wait,
        secret_resolver=resolver,
    )
    store = ServiceRunRecordStore(tmp_path_factory.mktemp("setup"))
    source = SourceTreeIdentity(sha="1" * 40, tree="2" * 40, dirty=False)
    result = apply_enterprise_services(
        fixture.intent_json,
        deployment_id=manifest.deployment_id,
        packet_tracer_version=BUILD,
        run_label=scope.upper(),
        runtimes=ServiceStageRuntimes(
            configuration=_StaticLab(targets=list(fixture.inventory)), services=runtime
        ),
        manifest_store=ManifestStore(manifest=manifest),
        record_store=store,
        import_preflight=IsolationPreflight(),
        environment_fingerprint=fingerprint,
        transport_selection=TransportSelection(channel="http"),
        endpoint_observer=EndpointObserver(address=""),
        source_tree=source,
        secret_resolver=resolver,
    )
    assert not engine.state["sends"]
    _, _, digest = store.load_evidence(manifest.deployment_id, result.run_id)
    return (
        store,
        fixture,
        manifest,
        dict(
            run_id=result.run_id,
            record_sha256=digest,
            source_sha=source.sha,
            source_tree=source.tree,
        ),
    )


def test_read_only_binding(setup_record):
    """An authorized setup must match the exact, unmodified bytes on disk."""
    store, fixture, manifest, params = setup_record
    path = store.path_for(manifest.deployment_id, params["run_id"])
    before = path.read_bytes()
    assert verify_mail_setup(store, fixture, manifest, **params)
    assert path.read_bytes() == before
    for key in params:
        altered = dict(params)
        altered[key] = "f" * len(params[key])
        assert not verify_mail_setup(store, fixture, manifest, **altered)
    assert not verify_mail_setup(
        store,
        replace(fixture, secret_refs=fixture.secret_refs[::-1]),
        manifest,
        **params,
    )
    manifest = manifest.model_copy(deep=True)
    manifest.bindings[0].deployed_name = "other"
    assert not verify_mail_setup(store, fixture, manifest, **params)


@pytest.mark.parametrize(
    "fault",
    [
        "dirty",
        "file",
        "version",
        "label",
        "service",
        "configuration",
        "topology",
        "extra",
        "duplicate",
        "fresh",
        "partial",
        "outcome",
        "authority",
        "mapping",
        "client_check",
        "service_axes",
        "send",
        "guard",
    ],
)
def test_equivocation_does_not_create_setup_authority(setup_record, monkeypatch, fault):
    """Even with a matching outer receipt, drift inside the record must refuse."""
    store, fixture, manifest, params = setup_record
    record, path, digest = store.load_evidence(manifest.deployment_id, params["run_id"])
    monkeypatch.setattr(store, "load_evidence", lambda *_: (record, path, digest))
    srv = record.service_result
    if fault == "dirty":
        record.source_tree.dirty = True
    elif fault == "file":
        record.transport = "file"
    elif fault == "version":
        record.packet_tracer_version = "9.0.1.0000"
    elif fault == "label":
        record.run_label = "OTHER"
    elif fault == "service":
        record.service_semantic_hash = "0" * 64
    elif fault == "configuration":
        record.configuration_semantic_hash = "0" * 64
    elif fault == "topology":
        record.physical_topology_hash = "0" * 64
    elif fault == "extra":
        record.selected_action_ids.append("send")
    elif fault == "duplicate":
        srv.action_results[-1] = srv.action_results[0]
    elif fault == "fresh":
        srv.verification_results[0].fresh_evidence = False
    elif fault == "partial":
        srv.verification_results.pop()
    elif fault == "outcome":
        srv.action_results[0].attempted = False
    elif fault == "authority":
        record.capability_snapshot.catalog_hash = "0" * 64
    elif fault == "mapping":
        record.clients[-1].deployed_name = record.clients[0].deployed_name
    elif fault == "client_check":
        record.clients[-1].results = record.clients[0].results
    elif fault == "service_axes":
        left, right = record.services
        left.service_id, right.service_id = right.service_id, left.service_id
    elif fault == "send":
        record.nonces["foreign"] = "0" * 32
    elif fault == "guard":
        record.e5_effect_uncertain = True
    assert not verify_mail_setup(store, fixture, manifest, **params)


def test_unavailable_evidence_hides_provider_detail(
    setup_record, monkeypatch, capsys, caplog
):
    """Missing storage authority is a refusal, with no provider text."""
    store, fixture, manifest, params = setup_record

    def broken(*args):
        raise OSError("private-store-diagnostic")

    monkeypatch.setattr(store, "load_evidence", broken)
    assert not verify_mail_setup(store, fixture, manifest, **params)
    captured = capsys.readouterr()
    assert "private-store-diagnostic" not in captured.err + captured.out + caplog.text
