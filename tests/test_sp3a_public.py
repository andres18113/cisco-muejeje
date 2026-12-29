"""Registered SP-3A configuration over the production catalog and simulated PT."""

import json
import os
import secrets

import pytest
import test_service_tools_surface as surface
from service_entry_fixture import DEPLOYMENT_ID, SERVER_ADDRESS
from test_service_mail_integration import DOMAIN, PC_NAMES, SERVER_NAME
from test_service_mail_script_harness import PC1, PC2, SERVER, _MailEngine, _needs_node

from packet_tracer_mcp.domain.enterprise.models.service_entry import ServiceEntryRefusal
from packet_tracer_mcp.infrastructure.execution.secret_resolver import (
    secret_environment_name,
    secret_forms,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)


def _configuration(smtp="state_only", pop3="state_only"):
    """Keep the preceding DNS and HTTP workload in the one-segment fixture."""
    payload = json.loads(surface._mail_intent(required=True))
    for service, mode in zip(
        payload["sites"][0]["services"][-2:], (smtp, pop3), strict=True
    ):
        service["verification_mode"] = mode
    return json.dumps(payload)


def _registered(
    monkeypatch, tmp_path, *, channel="http", missing=False, drift=False, **options
):
    """Only simulated bridge responses change. Mail scripts run in the Node harness."""
    _needs_node()
    mcp, bridge = surface._registered_product_simulation(
        monkeypatch, tmp_path, channel=channel, **options
    )
    engine = _MailEngine()
    devices = engine.state["devices"]
    engine.state["devices"] = {
        SERVER_NAME: devices[SERVER],
        PC_NAMES[0]: devices[PC1],
        PC_NAMES[1]: devices[PC2],
    }
    for index in (1, 2):
        key = secret_environment_name(f"mail.user{index}")
        if index == 2 and missing:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, secrets.token_hex(16))
    original = bridge.dispatch_and_wait

    def dispatch(script, timeout):
        if drift and "out.fields=" in script and PC_NAMES[1] in script:
            engine.client(PC_NAMES[1])["smtp"] = "198.18.160.99"
        if any(name in script for name in surface._MAIL_MEMBERS):
            outcome = engine.dispatch_and_wait(script, timeout)
            http = engine.state["devices"][SERVER_NAME].get("HttpServer")
            if http and "index.html" in http["entries"]:
                bridge.page_content = http["entries"]["index.html"]
            return outcome
        return original(script, timeout)

    monkeypatch.setattr(bridge, "dispatch_and_wait", dispatch)
    return mcp, bridge, engine


def _check_privacy(tmp_path, caplog, intent, answer, engine):
    """Check each synthetic value without rendering it even on assertion failure."""
    texts = [intent, answer, caplog.text, *engine.reports]
    artifacts = [p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()]
    for index in (1, 2):
        value = os.environ.get(secret_environment_name(f"mail.user{index}"))
        if value and any(
            any(form in text for text in texts if text)
            or any(form.encode() in data for data in artifacts)
            for form in secret_forms(value)
        ):
            pytest.fail("A credential reached external evidence")


def _assert_no_transmission(engine):
    assert not engine.state["sends"]
    assert not engine.state["forbidden_calls"]
    assert not engine.claims()
    assert not any(
        name in script
        for script in engine.scripts
        for name in ("sendMail", "receiveMail", "getMailIpc", "registerEvent")
    )


@pytest.mark.parametrize("mode", ["state_only", "configure_only"])
def test_public_configuration_without_mail_traffic(monkeypatch, tmp_path, caplog, mode):
    """Each paired mode configures the same PC cohort and no mail is sent."""
    mcp, bridge, engine = _registered(monkeypatch, tmp_path)
    intent = _configuration(mode, mode)
    answer = surface._call_enterprise_services_text(mcp, intent)
    _check_privacy(tmp_path, caplog, intent, answer, engine)
    result = json.loads(answer)
    assert result["refusal_code"] == ServiceEntryRefusal.NONE.value
    assert result["transport"] == "http"
    _assert_no_transmission(engine)
    assert not bridge.unhandled
    server = engine.state["devices"][SERVER_NAME]
    assert server["smtp"] == {"domain": DOMAIN, "enabled": True}
    assert server["pop3"]["enabled"] is True
    assert set(server["accounts"]) == {"user1", "user2"}
    assert sorted(engine.state["add_user_calls"]) == ["user1", "user2"]
    assert bridge.addresses[SERVER_NAME][0] == SERVER_ADDRESS
    assert len({bridge.addresses[name][0] for name in (SERVER_NAME, *PC_NAMES)}) == 3
    for index, pc in enumerate(PC_NAMES, 1):
        user = f"user{index}"
        fields = engine.client(pc)
        assert fields["name"] == fields["user"] == user
        assert fields["mailId"] == f"{user}@{DOMAIN}"
        assert fields["smtp"] == fields["pop3"] == SERVER_ADDRESS
        value = os.environ[secret_environment_name(f"mail.{user}")]
        if fields["password"] != value or server["accounts"][user]["password"] != value:
            pytest.fail("Credential assigned to the wrong client or account")
    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result["run_id"])
    assert stored.configuration_result is not None
    for services in (
        result["services"],
        [row.model_dump(mode="json") for row in stored.service_result.services],
    ):
        mail = [item for item in services if item["service_type"] in {"smtp", "pop3"}]
        assert len(mail) == 2
        assert all(item["usability_status"] != "verified" for item in mail)
        assert all(item["behavioral_status"] != "verified" for item in mail)
    rows = stored.service_result.verification_results
    assert not any(
        row.action_id.startswith("svc/email-send/")
        for row in stored.service_result.action_results
    )
    assert any("credential_claim:unverified" in row.limitations for row in rows)
    for row in _client_checks(result).values():
        assert row["observation"] == "observed"
        assert "password_not_read" in row["limitations"]
    assert {
        item["service_type"]: item["direct_readback_status"]
        for item in result["services"]
        if item["service_type"] in ("smtp", "pop3")
    } == {"smtp": "verified", "pop3": "verified"}
    assert all(
        item["usability_status"] == "verified"
        for item in result["services"]
        if item["service_type"] in {"dns", "http"}
    )


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"channel": "file"}, ServiceEntryRefusal.SECRET_TRANSPORT_UNAVAILABLE),
        ({"missing": True}, ServiceEntryRefusal.SECRET_UNRESOLVED),
        (
            {"application_version": "9.0.1.9999"},
            ServiceEntryRefusal.ENVIRONMENT_FINGERPRINT_MISMATCH,
        ),
    ],
)
def test_public_mail_refusal_precedes_e5(
    monkeypatch, tmp_path, caplog, options, expected
):
    """An unavailable authenticated channel or any missing ref excludes all effects."""
    mcp, bridge, engine = _registered(monkeypatch, tmp_path, **options)
    intent = _configuration()
    answer = surface._call_enterprise_services_text(mcp, intent)
    _check_privacy(tmp_path, caplog, intent, answer, engine)
    assert json.loads(answer)["refusal_code"] == expected.value
    assert not (bridge.send_payloads or bridge.dispatch_payloads or engine.scripts)


@pytest.mark.parametrize(
    "modes", [("state_only", "configure_only"), ("configure_only", "state_only")]
)
def test_public_mixed_state_only_never_sends(monkeypatch, tmp_path, modes):
    """An incomplete opt-in must never fall through into the default send plan."""
    mcp, bridge, engine = _registered(monkeypatch, tmp_path)
    result = surface._call_enterprise_services(mcp, _configuration(*modes))
    assert result["refusal_code"] == ServiceEntryRefusal.COMPOSITION_FAILED.value
    assert not (bridge.send_payloads or bridge.dispatch_payloads or engine.scripts)


def test_public_drift_after_setters_denies_client_verification(monkeypatch, tmp_path):
    """A changed SMTP server in a later client getter defeats a successful setter."""
    mcp, _, engine = _registered(monkeypatch, tmp_path, drift=True)
    result = surface._call_enterprise_services(mcp, _configuration())
    assert result["refusal_code"] == ServiceEntryRefusal.NONE.value
    assert result["status"] != "verified"
    row = _client_checks(result)[PC_NAMES[1]]
    assert row["observation"] == "contradicted"
    assert row["status"] != "verified"
    _assert_no_transmission(engine)


def _client_checks(result):
    rows = {}
    for client in result["clients"]:
        outcome = client["results"]["service/hq/lab-mail"]
        [row] = outcome["checks"]
        assert row["kind"] == "email_client_state"
        rows[client["deployed_name"]] = row
    assert set(rows) == set(PC_NAMES)
    return rows


def test_mail_never_falls_back_from_a_foreign_bridge(monkeypatch, tmp_path):
    """A responsive mailbox cannot rescue the wrong authenticated HTTP identity."""
    mcp, bridge, engine = _registered(monkeypatch, tmp_path)
    monkeypatch.setattr(
        surface.tool_registry, "get_bridge_token", lambda: "foreign-test-only"
    )
    result = surface._call_enterprise_services(mcp, _configuration())
    assert not (bridge.send_payloads or bridge.dispatch_payloads or engine.scripts)
    assert result["refusal_code"] == "secret_transport_unavailable"
