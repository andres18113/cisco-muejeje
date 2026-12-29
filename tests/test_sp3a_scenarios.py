"""Offline SP-3A scenarios through the public use case and generated JavaScript."""

import secrets

import pytest
from service_entry_fixture import (
    BACKEND_VERSION,
    FINGERPRINT,
    EndpointObserver,
    IsolationPreflight,
    ManifestStore,
    RecordingConfigurationRuntime,
)
from test_service_mail_script_harness import SERVER, _client, _MailEngine, _needs_node

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.enterprise import apply_enterprise_services
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    ServiceStageRuntimes,
    TransportSelection,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import ConfigureEmailClient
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


class _StaticLab(RecordingConfigurationRuntime):
    """Answer each fake E5 read with the address applied on that device."""

    def verify(self, expectations):
        """Keep all other fields and status limits of the E5 fake."""
        rows = super().verify(expectations)
        static = {
            a.device_name: a
            for a in self.rendered
            if isinstance(a, SetEndpointStaticAddress)
        }
        for item, row in zip(expectations, rows, strict=True):
            if item.expected.get("mode") == "static":
                applied = static[item.device_name]
                row.convergence.details["last_observation"].update(
                    ipv4=applied.ipv4,
                    netmask=applied.netmask,
                    interface=applied.interface,
                )
        return rows


def _check_stub(fixture, engine, credentials):
    # Prevent pytest's assertion rewriting from rendering a device or credential.
    if (
        engine.state["sends"]
        or engine.state["forbidden_calls"]
        or "sendMail.before" in engine.state["calls"]
    ):
        pytest.fail("Configuration attempted mail activity or a forbidden reader.")
    server = engine.state["devices"][fixture.mail_host]
    if (
        server["smtp"] != {"enabled": True, "domain": fixture.domain}
        or server["pop3"]["enabled"] is not True
    ):
        pytest.fail(
            "The configured server state differs from the selected mail services."
        )
    if len(server["accounts"]) != len(fixture.clients) or len(
        engine.state["add_user_calls"]
    ) != len(fixture.clients):
        pytest.fail("Expected one account creation per client.")
    for action in fixture.service_plan.actions:
        if not isinstance(action, ConfigureEmailClient):
            continue
        client = engine.state["devices"][action.host_device_name]["email"]
        account = server["accounts"].get(action.username)
        value = credentials[secret_environment_name(action.secret_ref)]
        if not account or account["password"] != value or account["mails"]:
            pytest.fail("Wrong account association or non-empty mailbox.")
        if client != {
            "name": action.display_name,
            "user": action.username,
            "mailId": action.mail_id,
            "smtp": action.smtp_server,
            "pop3": action.pop3_server,
            "password": value,
        }:
            pytest.fail("Incorrect mail profile on the simulated PC.")


@pytest.mark.parametrize("episode", [1, 2, 3])
def test_sp3a_public_scenario(tmp_path, episode):
    """Run the real service runtime against Node with no candidate capability overrides."""
    _needs_node()
    fixture = sp3a_fixture(episode, BACKEND_VERSION, "trial")
    config = _StaticLab(targets=list(fixture.inventory))
    engine = _MailEngine()
    engine.state["devices"] = {
        fixture.mail_host: engine.state["devices"][SERVER],
        **{name: _client() for name in fixture.clients},
    }
    credentials = {
        secret_environment_name(ref): secrets.token_hex(16)
        for ref in fixture.secret_refs
    }
    resolver = EnvironmentSecretResolver(credentials)
    runtime = PacketTracerEnterpriseServiceRuntime(
        lambda: [target.model_dump(mode="json") for target in fixture.inventory],
        lambda script, timeout: None,
        dispatch_and_wait=engine.dispatch_and_wait,
        secret_resolver=resolver,
        mail_timeout_seconds=0.0,
    )
    store = ServiceRunRecordStore(tmp_path)
    result = apply_enterprise_services(
        fixture.intent_json,
        deployment_id=fixture.manifest.deployment_id,
        packet_tracer_version=BACKEND_VERSION,
        runtimes=ServiceStageRuntimes(configuration=config, services=runtime),
        manifest_store=ManifestStore(manifest=fixture.manifest),
        record_store=store,
        import_preflight=IsolationPreflight(),
        environment_fingerprint=FINGERPRINT,
        transport_selection=TransportSelection(channel="http"),
        endpoint_observer=EndpointObserver(address=""),
        source_tree=SourceTreeIdentity(sha="test-source", dirty=True),
        secret_resolver=resolver,
    )
    for payload in (
        result.model_dump_json().encode(),
        *(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()),
    ):
        if any(value.encode() in payload for value in credentials.values()):
            pytest.fail(
                "A synthetic credential reached the output or persistent storage."
            )
    _check_stub(fixture, engine, credentials)
    assert result.refusal_code is ServiceEntryRefusal.NONE
    assert result.status is ServiceRunStatus.PARTIAL
    assert len(result.services) == 2
    for service in result.services:
        assert service.direct_readback_status is ActionExecutionStatus.VERIFIED
        assert service.behavioral_status is ActionExecutionStatus.UNKNOWN
    assert {c.deployed_name for c in result.clients} == set(fixture.clients)
    for client in result.clients:
        assert [
            (row.kind.value, row.status)
            for outcome in client.results.values()
            for row in outcome.checks
        ] == [("email_client_state", ActionExecutionStatus.VERIFIED)]
    stored = store.load(result.deployment_id, result.run_id)
    assert stored.run_id == result.run_id
    assert not stored.e5_effect_uncertain
    assert stored.service_result.status.value == "partial"
    assert sorted(
        row.cause for row in stored.service_result.action_results if row.cause
    ) == sorted(
        [
            "footprint_partial:email_account_credential",
            "footprint_partial:email_client_password",
        ]
        * len(fixture.clients)
    )
    assert all(o.required for c in stored.clients for o in c.results.values())
    assert stored.transport == "http"
    assert stored.service_semantic_hash == fixture.service_plan.semantic_hash
    assert stored.clients == result.clients
    assert stored.services == result.services
    assert set(stored.selected_action_ids) == {
        a.id for a in fixture.service_plan.actions
    }
