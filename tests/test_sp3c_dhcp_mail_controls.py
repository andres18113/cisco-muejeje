"""Offline controls for the boundary between native DHCP and direct-IP mail."""

import asyncio
import json
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP
from service_entry_fixture import IsolationPreflight

from packet_tracer_mcp.adapters.cli.service_qualification import (
    _native_dhcp_http_intent,
)
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.cli.sp4_fixtures import _inventory
from packet_tracer_mcp.adapters.enterprise import compose_enterprise_reference
from packet_tracer_mcp.adapters.mcp import service_tools
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    _e5_capability_gaps,
    _e5_closure,
    _plan_for,
    _service_eligibility,
)
from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    EnterpriseReferenceComposition,
)
from packet_tracer_mcp.application.use_cases.service_path_admission import (
    path_admission,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    DeploymentManifest,
    EnvironmentFingerprint,
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal as Refusal,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    ConfigureServerDhcpPool,
    ServiceType,
    secret_refs,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind as Kind,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)
from packet_tracer_mcp.infrastructure.execution.secret_resolver import (
    EnvironmentSecretResolver,
)
from packet_tracer_mcp.infrastructure.persistence.deployment_manifest_store import (
    DeploymentManifestStore,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)

BUILD = "9.0.1.0858"
SERVER = "192.0.2.10"


def _intent(*, mail: bool = True, dhcp: bool = True) -> EnterpriseIntent:
    """Keep the SP-2 allocation policy, replacing the web probe with A1 setup."""
    payload = _native_dhcp_http_intent(selected_count=2).model_dump(mode="json")
    site = payload["sites"][0]
    network, _web = site["services"]
    site["services"] = [network] if dhcp else []
    if mail:
        pair = sp3a_fixture(1, BUILD, "sp3c-a1-42", private_a1=True)
        smtp, pop3 = json.loads(pair.intent_json)["sites"][0]["services"]
        for service in smtp, pop3:
            service.update(host_device_id=network["host_device_id"], address=SERVER)
        smtp["client_device_ids"] = network["client_device_ids"]
        for client, device in zip(
            smtp["email_clients"], network["client_device_ids"], strict=True
        ):
            client["client_device_id"] = device
        site["services"].extend([smtp, pop3])
    return EnterpriseIntent.model_validate(payload)


def _environment(channel: str) -> EnvironmentFingerprint:
    return EnvironmentFingerprint(
        backend_version=BUILD,
        bridge_transport=channel,
        runtime_mode="logical-workspace",
    )


def _deployment(channel: str) -> DeploymentManifest:
    topology = compose_enterprise_reference(
        _intent(), packet_tracer_version=BUILD
    ).topology
    assert topology is not None
    return build_deployment_manifest(
        topology,
        list(_inventory(topology)),
        fingerprint=_environment(channel),
        deployment_id="qualification/offline-dhcp-mail",
    )


def _compile(intent: EnterpriseIntent, channel: str) -> EnterpriseReferenceComposition:
    return compose_enterprise_reference(
        intent,
        packet_tracer_version=BUILD,
        deployment_manifest=_deployment(channel),
        services=True,
        service_capabilities=packet_tracer_service_capabilities(
            BUILD, mail_configuration_channel="http" if channel == "http" else ""
        ),
    )


def test_shared_e5_does_not_grant_a_standalone_mail_projection() -> None:
    """Both client profiles require their own verified lease, gateway and resolver."""
    network = _compile(_intent(mail=False), "file")
    mixed = _compile(_intent(), "http")
    assert not network.issues and not mixed.issues
    config, plan = mixed.configuration, mixed.services
    assert config is not None and plan is not None and mixed.topology is not None
    assert network.topology == mixed.topology and network.configuration == config
    eligible, blocked, writers = _service_eligibility(plan, mixed.service_capabilities)
    assert not blocked
    assert {s.service_type for s in eligible} == {
        ServiceType.DHCP,
        ServiceType.SMTP,
        ServiceType.POP3,
    }
    dhcp = [s for s in eligible if s.service_type is ServiceType.DHCP]
    mail = [s for s in eligible if s.service_type is not ServiceType.DHCP]
    closure = _e5_closure(config, plan, eligible)
    assert len(closure) == 7 and closure == _e5_closure(config, plan, dhcp)
    assert not _e5_capability_gaps(config, closure, mixed.capabilities)
    unsupported, _ = path_admission(config, plan, eligible, links=mixed.topology.links)
    assert not unsupported

    file_plan = _plan_for(plan, dhcp, writers)
    assert len(file_plan.actions) == 2 and not secret_refs(file_plan.actions)
    (pool,) = (a for a in file_plan.actions if isinstance(a, ConfigureServerDhcpPool))
    assert pool.effective_pool_name == "serverPool" and pool.dns_server == SERVER
    assert len(secret_refs(plan.actions)) == 2
    assert {item.kind for item in plan.verification_expectations} == {
        Kind.DHCP_SERVER_STATE,
        Kind.DHCP_LEASE,
        Kind.CLIENT_GATEWAY,
        Kind.CLIENT_DNS_SERVER,
        Kind.DIRECT_SERVICE_STATE,
        Kind.EMAIL_CLIENT_STATE,
    }
    checks = {item.id: item for item in file_plan.verification_expectations}
    assert len(checks) == 7
    clients = [a for a in plan.actions if isinstance(a, ConfigureEmailClient)]
    assert len({client.host_device_id for client in clients}) == len(clients) == 2
    states = {
        item.client_device_id: item
        for item in plan.verification_expectations
        if item.kind is Kind.EMAIL_CLIENT_STATE
    }
    for client in clients:
        assert client.smtp_server == client.pop3_server == SERVER
        for field in (client.username, client.mail_id, client.secret_ref):
            assert field not in file_plan.model_dump_json()
        expected = {Kind.DHCP_LEASE, Kind.CLIENT_GATEWAY, Kind.CLIENT_DNS_SERVER}
        deps = [checks[key] for key in client.verification_dependencies]
        assert len(deps) == 3 and {item.kind for item in deps} == expected
        assert all(
            item.required and item.client_device_id == client.host_device_id
            for item in deps
        )
        state = states[client.host_device_id]
        assert state.required and set(state.depends_on) == set(
            client.verification_dependencies
        )

    with pytest.raises(ValueError, match="missing verification dependencies"):
        _plan_for(plan, mail, writers)
    unsupported, _ = path_admission(config, plan, mail, links=mixed.topology.links)
    assert set(unsupported) == {
        f"{c.service_id}:{c.host_device_id}:dhcp" for c in clients
    }
    reduced = _compile(_intent(dhcp=False), "http")
    assert reduced.configuration is None
    assert any("No DHCP server device exists" in str(issue) for issue in reduced.issues)


@pytest.mark.parametrize(
    ("deployed", "selected", "dhcp", "step", "code"),
    [
        ("file", "file", True, "A7", Refusal.SECRET_TRANSPORT_UNAVAILABLE),
        ("http", "http", True, "A9", Refusal.SERVICE_PATH_UNSUPPORTED),
        ("file", "http", True, "A8", Refusal.ENVIRONMENT_FINGERPRINT_MISMATCH),
        ("http", "http", False, "A7", Refusal.COMPOSITION_FAILED),
    ],
)
def test_registered_tool_refuses_before_credentials_or_effects(
    deployed: str,
    selected: str,
    dhcp: bool,
    step: str,
    code: Refusal,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prove the earliest applicable refusal with normal selection and local records."""
    manifest = _deployment(deployed)
    # Leave room for both 64-character manifest path components on Windows.
    tmp_path = tmp_path_factory.mktemp("dh")
    manifests = DeploymentManifestStore(tmp_path / "d")
    manifests.save_verified(manifest)
    records = ServiceRunRecordStore(tmp_path / "records")
    isolation = IsolationPreflight()
    monkeypatch.setattr(
        service_tools, "ImportIsolationPreflight", lambda _root: isolation
    )
    monkeypatch.setattr(
        service_tools,
        "observe_source_tree",
        lambda _root: SourceTreeIdentity(sha="offline", dirty=True),
    )
    resolve = Mock(side_effect=AssertionError("Unexpected credential resolution"))
    monkeypatch.setattr(EnvironmentSecretResolver, "resolve", resolve)
    bridge = Mock(side_effect=AssertionError("Unexpected bridge or inventory access"))
    pick = Mock(return_value=selected)
    mcp = FastMCP("offline-dhcp-mail")
    service_tools.register_service_tools(
        mcp,
        send_and_wait=bridge,
        dispatch_and_wait=bridge,
        send_payload=bridge,
        query_inventory=bridge,
        pick_channel=pick,
        observe_environment=_environment,
        manifest_store_factory=lambda: manifests,
        record_store_factory=lambda: records,
    )
    rendered = asyncio.run(
        mcp.call_tool(
            "pt_apply_enterprise_services",
            {
                "intent_json": _intent(dhcp=dhcp).model_dump_json(),
                "deployment_id": manifest.deployment_id,
                "packet_tracer_version": BUILD,
                "run_label": "offline DHCP mail refusal",
            },
        )
    )
    result = json.loads(rendered[0][0].text)
    assert result["status"] == "refused" and result["refusal_code"] == code.value
    record = records.load(manifest.deployment_id, result["run_id"])
    assert record.bound and record.manifest_hash == manifest.semantic_hash
    assert record.transport == selected
    assert record.environment_fingerprint_hash == _environment(selected).semantic_hash
    assert record.status.value == "refused" and record.refusal_code is code
    assert [(r.step, r.code) for r in record.admission.refusals] == [(step, code)]
    reason = {
        Refusal.SECRET_TRANSPORT_UNAVAILABLE: "authenticated HTTP",
        Refusal.SERVICE_PATH_UNSUPPORTED: "DHCP bindings",
        Refusal.ENVIRONMENT_FINGERPRINT_MISMATCH: "DeploymentManifest",
        Refusal.COMPOSITION_FAILED: "No DHCP server device exists",
    }
    assert reason[code] in record.admission.refusals[0].detail
    assert not record.e5_effect_scope.mutated and not record.e5_effect_scope.retained
    assert not record.e5_effect_uncertain and not record.nonces
    assert record.configuration_result is None and record.service_result is None
    assert isolation.calls == 1
    pick.assert_called_once_with()
    bridge.assert_not_called()
    resolve.assert_not_called()
