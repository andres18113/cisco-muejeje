"""Check the historical and A1 MCP projections with the default mail catalog."""

import hashlib
import json
import time
from dataclasses import fields, replace
from pathlib import Path

import httpx
import pytest
import test_sp3b6b_tools as tools
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from test_sp3b6_identity import ISSUER, RESOURCE
from test_sp3b6_store import IDENTITY
from test_sp3b6_store import roots as roots
from test_sp3b6b_tools import REQUEST as SEND
from test_sp3b6b_tools import STATUS, _call
from test_sp3b6b_tools import anyio_backend as anyio_backend
from test_sp3b6b_tools import clients as clients
from test_sp3b6b_tools import execution_lab as execution_lab
from test_sp3b6b_tools import setup_record as setup_record
from test_sp3b6b_tools import synthetic_process as synthetic_process
from test_sp3b6b_trace import TRACE
from test_sp3c_receipt_store import BUILD, GRANT, REQUEST
from test_sp3c_receipt_store import lab as lab

from packet_tracer_mcp.adapters.mcp.mail_operator import ReceiptOperatorMail
from packet_tracer_mcp.adapters.mcp.mail_tools import _response
from packet_tracer_mcp.application.use_cases.mail_submission import MailReport
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import MailRequest
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
)


def test_legacy_status_matches_published_bytes():
    """Re-render the original status without a new observation or new permission."""
    source = Path("docs/reference/server-pt/evidence/sp3b6c/sp3b6c-a1-01.json")
    old = json.loads(source.read_bytes())["request"]
    request = MailRequest(**{f.name: old[f.name] for f in fields(MailRequest)})
    trace = replace(
        TRACE,
        samples=tuple(
            replace(s, elapsed_ms=raw["elapsed_ms"])
            for s, raw in zip(TRACE.samples, old["samples"], strict=True)
        ),
    )
    report = MailReport(
        trace.dispatch,
        trace.copy,
        trace.copy,
        request,
        old["message_ref"],
        old["baseline"]["provenance"]["record_sha256"],
        trace,
    )
    assert _response(report, BUILD) == json.dumps(
        old, sort_keys=True, separators=(",", ":")
    )


@pytest.mark.anyio
async def test_status_only_sdk_restart_and_lost_response(lab, tmp_path, caplog):
    """After a lost caller reply, expose the same bounded result with PT absent."""
    from test_sp3b6_identity import CANARY

    lab.receive()
    assert lab.finish()
    assert not lab.finish()
    assert not lab.store.has_unresolved()
    pin = MailGrantStore(lab.root).issue(GRANT)
    approval = tmp_path / "authority"
    approval.mkdir(mode=0o700)
    ticket = approval / "mail-access.json"
    token = "synthetic-test-only-token" * 2
    ticket.write_text(
        json.dumps(
            dict(
                owner=GRANT.owner,
                ledger=IDENTITY,
                grant=pin,
                token_sha256=hashlib.sha256(token.encode()).hexdigest(),
                expires_at=int(time.time()) + 300,
                scopes=["mail:status"],
                permissions=["status"],
            )
        )
    )
    ticket.chmod(0o600)
    before = lab.witness.current(IDENTITY)
    reader = ReceiptOperatorMail(
        issuer=ISSUER,
        resource=RESOURCE,
        subject="alice",
        client_id="client",
        storage=lab.root,
        authority=approval,
        ledger_id=IDENTITY,
        witness=lab.witness,
    )
    app = reader.host.streamable_http_app()
    url = "http://127.0.0.1:39000"
    args = {
        "deployment_id": REQUEST.deployment_id,
        "operation_id": REQUEST.operation_id,
    }
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=url,
            headers={"Authorization": "Bearer " + token},
        ) as http,
    ):
        async with streamable_http_client(url + "/mcp", http_client=http) as streams:
            async with ClientSession(*streams[:2]) as sdk:
                await sdk.initialize()
                assert [t.name for t in (await sdk.list_tools()).tools] == [STATUS]
                for _ in range(2):
                    result = await sdk.call_tool(STATUS, args)
                    assert not result.isError and result.content[0].text == _response(
                        lab.service().status(**args), BUILD
                    )
        assert (
            await _call(http, STATUS, args | {"deployment_id": "foreign"}, token)
            == "BLOCKED"
        )
    raw = result.content[0].text
    report = json.loads(raw)
    assert report["client_receipt"]["status"] == "VERIFIED"
    assert report["client_receipt"]["depends_on"] == ["delivery"]
    assert report["authentication"]["status"] == "UNKNOWN"
    assert report["cleanup"]["transport_unresolved"] is False
    digest = report.pop("evidence_sha256")
    assert (
        digest
        == hashlib.sha256(
            json.dumps(report, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )
    assert not any(
        k in raw + caplog.text
        for k in [pin, GRANT.message_ref, GRANT.owner, token, CANARY]
    )
    assert lab.sends == 1
    assert before == lab.witness.current(IDENTITY)


@pytest.mark.anyio
async def test_public_dispatch_is_unchanged_on_the_new_ledger(
    clients,
    roots,
    setup_record,
    execution_lab,
    monkeypatch,
):
    """A new storage format alone gives no PC access or change in replay semantics."""
    monkeypatch.setattr(tools, "MailReportStore", MailReceiptStore)
    harness = tools._Lab(
        clients, roots, setup_record, execution_lab, "dispatch_and_observe"
    )
    http = await harness.host()
    http.headers["Authorization"] = "Bearer alice"
    async with streamable_http_client(
        "http://127.0.0.1:39000/mcp", http_client=http
    ) as streams:
        async with ClientSession(*streams[:2]) as sdk:
            await sdk.initialize()
            listed = (await sdk.list_tools()).tools
            assert {t.name: set(t.inputSchema["properties"]) for t in listed} == {
                SEND: set(harness.args),
                STATUS: set(harness.status),
            }
            sent = await sdk.call_tool(SEND, harness.args)
            assert not sent.isError
            data = json.loads(sent.content[0].text)
            assert data["delivery"]["status"] == "VERIFIED"
            assert data["client_receipt"]["status"] == "UNOBSERVABLE"
            for name, args in ((SEND, harness.args), (STATUS, harness.status)):
                assert (await sdk.call_tool(name, args)).content == sent.content
    assert harness.lab.wire.events == ["profile", "server", "send", "server", "server"]
