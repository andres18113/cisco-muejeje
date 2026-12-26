"""Exercise the P06 false-positive boundary against the production fallback."""

import html
import json
from base64 import b64encode
from urllib.parse import quote_plus

import pytest
import test_service_mail_script_harness as harness
from test_service_mail_integration import (
    DEPLOYMENT_ID,
    SECRETS,
    _candidate_catalog,
    _credential_forms,
    _mail_payload,
    _rows,
    _Run,
)

from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus as Status,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    decide_mutation,
)
from packet_tracer_mcp.domain.enterprise.models.execution import ResultFact
from packet_tracer_mcp.domain.enterprise.models.service_entry import ServiceRunStatus
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind as Kind,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import ObservationFact

_GATED = (Kind.SMTP_SEND, Kind.POP3_RETRIEVE, Kind.EMAIL_END_TO_END)


def _forms():
    forms = set(_credential_forms())
    for value in (*SECRETS.values(), *harness.SECRETS.values()):
        forms.update(
            (
                value,
                html.escape(value),
                quote_plus(value, safe=""),
                b64encode(value.encode()).decode(),
                value.encode().hex(),
                json.dumps(json.dumps(value))[1:-1],
            )
        )
    return forms


def _no_credentials(outputs):
    forms = _forms()
    if any(form in text for text in outputs if text for form in forms):
        pytest.fail("credential representation escaped the private dispatch")


def test_p06_success_response_without_recipient(monkeypatch):
    """A sender's success response alone establishes neither delivery nor rejection."""
    harness._needs_node()
    # Model P06 in the fake sender only. The production fallback observes
    # no callback and receives its ordinary, unchanged correlated reply.
    needle = "if (S.deliver) {"
    assert harness._STUB_JS.count(needle) == 1
    monkeypatch.setattr(
        harness,
        "_STUB_JS",
        harness._STUB_JS.replace(
            needle,
            "S.mailSent={dest:to, subject:subject, body:body, responseType:2};"
            + needle,
        ),
    )
    engine = harness._MailEngine()
    harness._seed_account(engine, "user1")
    runtime = harness._runtime(engine)
    send = harness._send()
    [receipt] = runtime.apply_actions([send])
    assert receipt.result is ResultFact.CORRELATED
    assert json.loads(engine.reports[0])["results"][0]["call_result"] is True
    [sent] = engine.state["sends"]
    assert sent["subject"] == sent["body"] == harness.mail_message_text(send.nonce)
    assert engine.state["mailSent"] == dict(
        dest=send.recipient_mail_id,
        subject=sent["subject"],
        body=sent["body"],
        responseType=2,
    )
    assert "user2" not in engine.server["accounts"]
    assert decide_mutation(receipt).sticky
    delivery = runtime.verify(harness._delivered())
    assert delivery.status is Status.UNOBSERVABLE
    assert delivery.observation is ObservationFact.SUBJECT_NOT_FOUND
    assert delivery.cause == "recipient_account_not_found"
    calls = len(engine.scripts)
    gated = [
        runtime.verify(harness._expectation(kind, expected={"nonce": send.nonce}))
        for kind in _GATED
    ]
    assert all(r.observation is ObservationFact.NOT_ATTEMPTED for r in gated)
    assert len(engine.scripts) == calls
    assert not engine.state["forbidden_calls"]
    _no_credentials(
        [*engine.reports, *(harness._text_of(r) for r in (receipt, delivery, *gated))]
    )


@pytest.mark.parametrize("field", ["subject", "content", "from", "rcpt"])
def test_p06_other_pair_cannot_supply_missing_field(field):
    """A stale subject or one field from another pair gives no matching message."""
    harness._needs_node()
    engine = harness._MailEngine()
    other = harness._mail(
        "stale", rcpt="user1@lab.example", **{"from": "user2@lab.example"}
    )
    partial = harness._mail("n0nce1", **{field: other[field]})
    harness._seed_account(engine, "user2", [other, partial])
    row = harness._runtime(engine).verify(harness._delivered())
    expected = (
        ObservationFact.INCONCLUSIVE
        if field == "subject"
        else ObservationFact.CONTRADICTED
    )
    assert row.observation is expected
    assert row.observed["matches"] == 0
    assert all("stale" not in text for text in engine.reports)
    _no_credentials([*engine.reports, harness._text_of(row)])


def test_p06_answer_loss_survives_mailbox_presence_and_persistence(tmp_path):
    """A lost send reply stays unresolved after the exact message appears."""
    harness._needs_node()
    run = _Run(tmp_path, _mail_payload())
    run.engine.lose_answers_for = "sendMail"
    result = run.run(capability_catalog=_candidate_catalog)
    record = run.record_store.load(DEPLOYMENT_ID, result.run_id)
    assert result.status is not ServiceRunStatus.VERIFIED
    assert len(run.engine.state["sends"]) == len(set(run.nonces)) == 2
    assert sum(".sendMail(" in js for js in run.engine.scripts) == 2
    assert not run.engine.state["forbidden_calls"]
    for product in (result.service_result, record.service_result):
        actions = [
            a
            for a in product.action_results
            if a.action_id.startswith("svc/email-send/")
        ]
        assert len(actions) == 2
        for action in actions:
            assert action.result is ResultFact.NOT_OBSERVED
            assert action.status is Status.APPLIED
            assert action.received_mutation is not None
            decision = decide_mutation(action.received_mutation)
            assert decision.sticky and not decision.frontier
        checks = [
            v
            for v in product.verification_results
            if v.expectation_id.startswith("svc/verify-smtp-delivered/")
        ]
        assert len(checks) == 2
        for check in checks:
            assert check.status is Status.PARTIAL
            assert check.observation is ObservationFact.OBSERVED
            assert check.observed["matches"] == 1
            assert "supporting_evidence_only" in check.limitations
            assert any(
                s.startswith("recovery_read_after_unresolved_action:")
                for s in check.limitations
            )
    for kind in _GATED:
        rows = _rows(result, kind)
        assert len(rows) == 2 and all(row.status is not Status.VERIFIED for row in rows)
    _no_credentials(
        [
            *run.engine.reports,
            result.model_dump_json(),
            record.model_dump_json(),
            *(f.read_text(encoding="utf-8") for f in tmp_path.rglob("*.json")),
        ]
    )


def test_p06_failure_diagnostic_drops_transformed_credentials():
    """Even an engine echo with transformed values produces only a closed category."""
    harness._needs_node()
    engine = harness._MailEngine(
        failing=["sendMail.before"], failure_detail=" ".join(sorted(_forms()))
    )
    [row] = harness._runtime(engine).apply_actions([harness._send()])
    assert row.call_error == "engine_error:Error"
    assert decide_mutation(row).sticky
    assert not engine.state["sends"]
    _no_credentials([*engine.reports, harness._text_of(row)])
