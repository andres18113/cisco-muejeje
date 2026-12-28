"""Connect the routed SDK request, witnessed client receipt and offline lookup."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from types import SimpleNamespace

import httpx
import pytest
import test_service_mail_script_harness as simulator
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from test_sp3b6_identity import ISSUER, RESOURCE
from test_sp3b6b_tools import REQUEST, STATUS
from test_sp3b6b_tools import anyio_backend as anyio_backend
from test_sp3b6b_tools import synthetic_process as synthetic_process
from test_sp3c_operator_session import _Authority, _install_client_mailbox
from test_sp3c_routed_pair import _observation
from test_sp3c_routed_pair import routed as routed
from test_sp3c_routed_pair import routed_operation as routed_operation

from packet_tracer_mcp.adapters.cli.mail_execution import _plan
from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.adapters.mcp.mail_operator import ReceiptOperatorMail
from packet_tracer_mcp.adapters.mcp.mail_tools import MailSession
from packet_tracer_mcp.application.use_cases.mail_submission import mail_operation_keys
from packet_tracer_mcp.application.use_cases.record_mail_receipt import (
    RoutedReceiptApproval,
    RoutedReceiptRecorder,
)
from packet_tracer_mcp.infrastructure.execution.mail_census import read_mail_census
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    FileCampaignCoordinator,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
)
from scripts.sp3.private_qt.mail.reader import client_script, decode_copy
from scripts.sp3_mail_operator.receipt_session import canonical_report


@pytest.fixture
def setup_record(routed):
    """Feed the existing isolated-process fixture the actual routed setup pins."""
    return routed.store, routed.fixture, routed.manifest, routed.pins


@asynccontextmanager
async def _sdk(host, authority, phase):
    """Give a single SDK connection a fresh, explicitly revoked operator ticket."""
    token = authority.token(phase, "")
    app = host.host.streamable_http_app()
    url = "http://127.0.0.1:39000"
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url=url,
                headers={"Authorization": "Bearer " + token},
            ) as http,
            streamable_http_client(url + "/mcp", http_client=http) as streams,
            ClientSession(*streams[:2]) as sdk,
        ):
            await sdk.initialize()
            names = {t.name for t in (await sdk.list_tools()).tools}
            assert names == ({STATUS, REQUEST} if phase == "request" else {STATUS})
            yield sdk
    finally:
        authority.revoke()
        assert await host.verify_token(token) is None


async def _call(sdk, tool, args):
    response = await sdk.call_tool(tool, args)
    assert not response.isError and len(response.content) == 1
    return response.content[0].text


def _receipt_port(monkeypatch, lab, grant, profile):
    """Run both production observation scripts on the configured synthetic PCs."""
    _install_client_mailbox(monkeypatch)
    monkeypatch.setattr(
        simulator,
        "_STUB_JS",
        simulator._STUB_JS.replace(
            "global.ipc = {network:",
            "global.ipc = {appWindow:()=>({getProcessId:()=>44}),network:",
        ),
    )
    fixture = lab.execute.fixture
    action, boxes = _plan(fixture, grant)
    sender, recipient = (lab.clients[user] for user in boxes.accounts)

    def pc(*, foreign=False):
        key = secrets.token_hex(16)
        script = client_script(
            44,
            key,
            fixture.mail_host,
            fixture.domain,
            sender,
            recipient,
            action,
            profile=profile,
        )
        answer = lab.wire.send_and_wait(script, 5)
        if foreign:
            wrong = json.loads(answer)
            assert wrong["binding"] == key
            wrong["binding"] = secrets.token_hex(16)
            answer = json.dumps(wrong)
        return key, decode_copy(answer, key)

    def pair(slot, *, foreign=False):
        key = secrets.token_hex(16)
        row = read_mail_census(
            lab.wire.send_and_wait,
            action,
            boxes.server_name,
            boxes.accounts,
            sequence=slot,
            challenge=key,
        )
        assert row.complete and row.challenge == key and row.sequence == slot
        assert row.accounts == boxes.accounts and row.binding == row.operation_binding(
            action
        )
        assert row.exact or row.empty
        return (key, "exact" if row.exact else "empty"), pc(foreign=foreign)

    def receive():
        devices = lab.engine.state["devices"]
        copies = devices[recipient.host_device_name]["email"]
        mailbox = devices[fixture.mail_host]["accounts"][recipient.username]["mails"]

        assert not copies.get("copies") and len(mailbox) == 1
        copies["copies"] = [mailbox.pop()]

    return pc, pair, receive


@pytest.mark.anyio
@pytest.mark.parametrize(
    "fault", ["", "permission", "reading", "foreign", "reused", "sender"]
)
async def test_routed_sdk_receipt_after_revocation_and_restart(
    tmp_path,
    monkeypatch,
    routed,
    routed_operation,
    fault,
):
    """Observe one actual SDK send and reopen only its witnessed routed status."""
    lab = routed_operation
    sender, recipient = routed.fixture.private_routed_pair
    expected = {"": "VERIFIED", "sender": "INCONCLUSIVE"}.get(fault, "UNKNOWN")
    complete = expected != "UNKNOWN"
    storage, access, remote = (
        tmp_path / name for name in ("ledger", "authority", "witness")
    )
    for folder in (storage, access, remote, storage / "reservations"):
        folder.mkdir(mode=0o700)
    ledger = secrets.token_hex(32)
    witness = SQLiteMailWitness(remote)
    store = MailReceiptStore.create_guarded(storage, ledger, witness)
    claim = FileCampaignCoordinator(tmp_path / "campaign").claim(
        attempt_id=secrets.token_hex(16)
    )
    setup = MailSession(routed.store, routed.manifest, lambda: routed.grant.session)
    execution = replace(
        lab.execute, reservations=storage / "reservations", routed_readback=_observation
    )
    grant = setup.prepare(
        routed.grant.request,
        execution,
        owner=mail_owner(ISSUER, RESOURCE, "alice", "client"),
        record_sha256=routed.pins["record_sha256"],
    )
    binding = SimpleNamespace(
        authority_dir=access,
        ledger_id=ledger,
        campaign=secrets.token_hex(32),
        grant_pin=MailGrantStore(storage).issue(grant),
    )
    authority = _Authority(SimpleNamespace(binding=binding, grant=grant, fault=""))
    approval = RoutedReceiptApproval(
        grant,
        ledger,
        binding.campaign,
        int(time.time()) + 300,
        True,
        True,
        True,
        routed.fixture.private_routed_pair,
    )
    authority.order = approval
    recorder = RoutedReceiptRecorder(
        store,
        grant,
        binding.campaign,
        authorize=lambda: approval,
        current=lambda: setup.current(grant, execution),
    )
    pc, pair, receive = _receipt_port(monkeypatch, lab, grant, f"A{routed.episode}")
    options = dict(
        issuer=ISSUER,
        resource=RESOURCE,
        subject="alice",
        client_id="client",
        authority=access,
        storage=storage,
        ledger_id=ledger,
    )
    writer = ReceiptOperatorMail(
        **options, witness=witness, session=setup, execution=execution, claim=claim
    )
    assert recorder.current()
    baseline = pc()
    assert recorder.baseline(baseline)
    request = asdict(grant.request)
    async with _sdk(writer, authority, "request") as sdk:
        delivered = await _call(sdk, REQUEST, request)
        assert delivered == canonical_report(store, grant)
        assert json.loads(delivered)["client_receipt"]["status"] == "UNOBSERVABLE"
        assert await _call(sdk, REQUEST, request) == delivered
    delivery = pc()
    assert recorder.reserve(delivery)
    before_save = pair(2)
    assert recorder.allow_save(*before_save)
    ready = pair(4)
    if fault == "permission":
        approval = None
        assert not recorder.allow_receive(*ready, saved=True)
    else:
        assert recorder.allow_receive(*ready, saved=True)
        receive()
        fetched = pair(6)
        if fault == "sender":
            # Preserve the marker, recipient and count in the same PC mailbox.
            device = lab.clients[recipient].host_device_name
            copies = lab.engine.state["devices"][device]["email"]["copies"]
            [message] = copies
            other = lab.clients["user02"].mail_id
            assert message["from"] == lab.clients[sender].mail_id != other
            copies[0] = message | {"from": other}
        closed = pair(8, foreign=fault == "foreign")
        if fault == "sender":
            assert fetched[0][1] == closed[0][1] == "empty"
            assert fetched[1][1] == "exact"
            assert closed[1][1] == "other"
        if fault == "reading":
            closed = (closed[0], None)
        if fault == "reused":
            closed = (closed[0], fetched[1])
        if fault == "foreign":
            assert closed[1][1] == "unknown"
        history = (baseline, delivery, *before_save, *ready, *fetched, *closed)
        if complete:
            assert len({key for key, _ in history}) == len(history) == 10
        evidence = hashlib.sha256(
            json.dumps([request, history], sort_keys=True).encode()
        ).hexdigest()
        recorded = recorder.finish(
            fetched=fetched,
            closed=closed,
            returned=True,
            restored=True,
            confirmed=True,
            evidence_sha256=evidence,
        )
        assert recorded is complete
    assert store.has_unresolved() is bool(fault)
    assert lab.wire.events.count("send") == len(lab.engine.state["sends"]) == 1
    assert lab.resolved == [lab.clients[sender].secret_ref]
    calls = tuple(lab.wire.events)
    head = witness.current(ledger)
    lookup = {k: request[k] for k in ("deployment_id", "operation_id")}
    readings = []
    for _ in range(2):
        reader = ReceiptOperatorMail(**options, witness=SQLiteMailWitness(remote))
        assert await reader.verify_token(authority.tokens[0]) is None
        async with _sdk(reader, authority, "after") as sdk:
            readings.append(await _call(sdk, STATUS, lookup))
        assert witness.current(ledger) == head
    assert readings[0] == readings[1]
    report = json.loads(readings[1])
    assert report["client_receipt"]["status"] == expected
    assert report["cleanup"]["transport_unresolved"] is bool(fault)
    assert report["authentication"]["status"] == "UNKNOWN"
    assert len(set(authority.tokens)) == 3
    stored = store.lookup(*mail_operation_keys(grant)[:2])
    receipt = stored[5]
    assert receipt.state.value == report["client_receipt"]["status"]
    if complete:
        # A routed receipt is a single observation, without A1 paired authority.
        assert receipt.digest == evidence
        assert report["delivery"]["status"] == "VERIFIED"
        assert report["client_receipt"]["provenance"]["observation_sha256"] == evidence
        original = json.loads(delivered)
        if fault == "sender":
            assert report["client_receipt"]["reason"] == "receipt_not_confirmed"
            original["cleanup"].update(reader="UNKNOWN", transport_unresolved=True)
        final = report.copy()
        for key in ("client_receipt", "evidence_sha256"):
            original.pop(key)
            final.pop(key)
        assert original == final
    digest = report.pop("evidence_sha256")
    assert (
        digest
        == hashlib.sha256(
            json.dumps(report, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )
    assert tuple(lab.wire.events) == calls and len(lab.resolved) == 1
    accounts = lab.engine.state["devices"][routed.fixture.mail_host]["accounts"]
    assert accounts["user02"]["mails"] == [{"subject": "unrelated"}]
    assert "user02" not in lab.engine.state["accounts_read"]
    assert not authority.file.exists()
    assert len(lab.engine.state["sends"]) == 1
