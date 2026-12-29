"""A1 supervised receipt over the real SDK and Script Engine doubles without sockets."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, replace
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import test_service_mail_script_harness as simulator
from test_sp3_private_diagnostics import _row
from test_sp3b5_authority import BUILD, write_setup
from test_sp3b6_identity import ISSUER, SCOPES
from test_sp3b6b_execution import install_mail_engine, make_execution_lab
from test_sp3b6b_tools import setup_record as setup_record
from test_sp3b6b_tools import synthetic_process as synthetic_process

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.adapters.mcp.mail_tools import MailSession
from packet_tracer_mcp.application.use_cases.record_mail_receipt import ReceiptApproval
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import MailRequest
from packet_tracer_mcp.domain.enterprise.models.service_plan import mail_message_text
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
from scripts.sp3.private_qt.mail import reader, worker
from scripts.sp3_mail_operator import endpoint
from scripts.sp3_mail_operator import receipt_session as session

SCOPE = "sp3c-a1-82"
RESOURCE = "https://127.0.0.1:44961/mcp"
PRIVATE = "PRIVATE_ERROR_SENTINEL"


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    """Obtain a durable paired setup with the public service writer."""
    return write_setup(
        tmp_path_factory, sp3a_fixture(1, BUILD, SCOPE, private_a1=True), SCOPE
    )


class _Authority:
    def __init__(self, case):
        self.case = case
        self.tokens = []
        self.calls = []
        self.file = case.binding.authority_dir / "mail-access.json"
        self.order = ReceiptApproval(
            case.grant,
            case.binding.ledger_id,
            case.binding.campaign,
            int(time.time()) + 300,
            True,
            True,
            True,
        )

    def approval(self):
        return self.order

    def client_approval(self, report, head):
        self.calls.append(("client", head))
        self.case.report = report
        if self.case.fault == "head":
            self.case.binding.witness.advance(self.order.ledger, head, b"_" * 32)
        if self.case.fault == "client":
            return replace(self.order, expires_at=self.order.expires_at + 1)
        return self.order

    def token(self, phase, evidence_sha256):
        self.calls.append((phase, evidence_sha256))
        if self.case.fault == "issue":
            raise ValueError(PRIVATE)
        ticket = secrets.token_hex(32)
        if self.case.fault == "replay" and self.tokens:
            ticket = self.tokens[0]
        self.tokens.append(ticket)
        writer = phase == "request"
        access = dict(
            owner=self.order.grant.owner,
            ledger=self.order.ledger,
            grant=self.case.binding.grant_pin,
            expires_at=int(time.time()) + 120,
            token_sha256=_digest(ticket),
            scopes=SCOPES if writer else ["mail:status"],
            permissions=["request", "status"] if writer else ["status"],
        )
        if self.case.fault == "wrong-grant":
            access["grant"] = "0" * 64
        if self.case.fault == "writer-reader" and not writer:
            access["permissions"] = ["status", "request"]
        with self.file.open("x") as stream:
            json.dump(access, stream)
        self.file.chmod(0o600)
        return ticket

    def revoke(self):
        self.calls.append(("revoke", None))
        if self.case.fault != "unrevoked":
            self.file.unlink(missing_ok=True)


def _install_client_mailbox(monkeypatch):
    """Add client owner and PC mailbox observers to the current SMTP simulator."""
    library = simulator._STUB_JS.replace(
        "getPop3Client: () => ({",
        "getPop3Client: () => ({getOwnerDevice: () => deviceApi(dev.name),",
    ).replace(
        "getName: () => { guard('client.getName');",
        "getMailBox:()=>({getMails:()=>e.copies||[]}),getName: () => { guard('client.getName');",
    )
    monkeypatch.setattr(simulator, "_STUB_JS", library)


def _simulate_lab(monkeypatch, case):
    install_mail_engine(monkeypatch)
    _install_client_mailbox(monkeypatch)
    library = simulator._STUB_JS.replace(
        "global.ipc = {network:",
        """
global.ipc = {appWindow:()=>({getProcessId:()=>44,getDialogManager:()=>({
  getDialog:n=>S.dialog&&n==='HQ-DEFAULT-PC-02'?{hasDesktop:()=>true}:null,
  getFocusedDialogName:()=>S.dialog?'HQ-DEFAULT-PC-02':''
})}), network:""",
    )
    monkeypatch.setattr(simulator, "_STUB_JS", library)

    @contextmanager
    def server(storage, host, port):
        assert storage == case.binding.storage and port == 44961
        app = host.streamable_http_app()
        case.hosts.append(app)
        yield app

    @asynccontextmanager
    async def client(*, verify, trust_env, headers, timeout):
        assert verify is case.hosts[-1] and trust_env is False
        async with (
            verify.router.lifespan_context(verify),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=verify),
                headers=headers,
                timeout=timeout,
            ) as sdk,
        ):
            yield sdk

    monkeypatch.setattr(endpoint, "endpoint", server)
    monkeypatch.setattr(endpoint, "httpx", SimpleNamespace(AsyncClient=client))
    monkeypatch.setattr(worker, "_environment", lambda target: {})
    monkeypatch.setattr(
        worker,
        "subprocess",
        SimpleNamespace(
            Popen=lambda *a, **k: object(),
            PIPE=-1,
            DEVNULL=-3,
            TimeoutExpired=TimeoutError,
        ),
    )

    def interact(child, trace, stop, cancel, **actions):
        raw = _row("A1")
        if case.fault == "release":
            raw["Released"] = False
        if case.fault == "shape":
            raw["Tab"]["Mail"]["Rows"] = 2
        if case.fault == "dialog":
            raw["Confirmed"] = False
        if case.fault == "extra":
            raw["unknown"] = PRIVATE
        lines = iter(
            [
                b"authorize:A1",
                b"observe",
                b"save",
                b"baseline",
                b"fetched",
                json.dumps(raw).encode(),
                None,
            ]
        )
        engine = case.backend.engine
        if case.fault == "out-of-order":
            lines = iter([b"authorize:A1", b"observe", b"baseline"])
        if case.fault == "repeat":
            lines = iter([b"authorize:A1", b"observe", b"save", b"save"])
        if case.fault == "partial":
            lines = iter([b"authorize:A1", b"observe", b"save", None])
        if case.fault == "missing":
            lines = iter([json.dumps(raw).encode(), None])

        def send(message):
            case.events.append((trace.phase, message))
            if trace.phase == "authorize":
                engine.state["dialog"] = True
            if message == "allow" and trace.phase == "baseline":
                if case.fault == "lost-receive":
                    raise RuntimeError(PRIVATE)
                accounts = engine.state["devices"][case.backend.f.mail_host]["accounts"]
                mailbox = accounts[case.backend.recv.username]["mails"]
                boxes = engine.state["devices"][case.backend.recv.host_device_name][
                    "email"
                ]
                boxes["copies"] = list(mailbox)
                if case.fault == "substitution":
                    boxes["copies"][0]["content"] = "other"
                mailbox.clear()
            if trace.phase == "save" and case.fault == "changed-permit":
                case.authority.order = replace(case.authority.order, read=False)

        try:
            raw_bytes, state = worker.exchange(
                receive=lambda: next(lines), send=send, trace=trace, **actions
            )
            engine.state["dialog"] = case.fault == "still-open"
            if case.fault == "after":
                engine.state["devices"][case.backend.recv.host_device_name]["email"][
                    "copies"
                ] = []
            return raw_bytes, state, 0
        finally:
            trace.exited = True

    monkeypatch.setattr(worker, "_interact", interact)


@pytest.fixture
def case(tmp_path, pair, monkeypatch):
    """Supply only separately owned inputs and a fresh isolated deployment."""
    records, fixture, manifest, source = pair
    state = SimpleNamespace(fault="", report="", hosts=[], events=[])
    _simulate_lab(monkeypatch, state)
    data, authority, remote = (tmp_path / n for n in ("store", "authority", "witness"))
    for folder in (data, authority, remote, data / "reservations"):
        folder.mkdir(mode=0o700)
    identity = _digest("fresh receipt ledger")
    witness = SQLiteMailWitness(remote)
    store = MailReceiptStore.create_guarded(data, identity, witness)
    claim = FileCampaignCoordinator(tmp_path / "claim").claim(
        attempt_id=_digest(SCOPE.upper())[:32]
    )
    state.backend = backend = make_execution_lab(tmp_path, fixture)
    backend.engine.state["devices"][fixture.mail_host]["pop3"]["enabled"] = True
    setup = MailSession(records, manifest, lambda: _digest("guarded lab"))
    execution = replace(
        backend.execute,
        reservations=data / "reservations",
        cutoff=time.monotonic() + 300,
        clock=time.monotonic,
        wait=time.sleep,
    )
    request = MailRequest(
        manifest.deployment_id,
        source["run_id"],
        str(uuid4()),
        backend.send.host_device_id,
        backend.recv.host_device_id,
        "dispatch_and_observe",
    )
    grant = setup.prepare(
        request,
        execution,
        owner=mail_owner(ISSUER, RESOURCE, "alice", "client"),
        record_sha256=source["record_sha256"],
    )
    binding = session.ReceiptBinding(
        issuer=ISSUER,
        resource=RESOURCE,
        subject="alice",
        client_id="client",
        authority_dir=authority,
        storage=data,
        ledger_id=identity,
        witness=witness,
        grant_pin=MailGrantStore(data).issue(grant),
        operation_id=request.operation_id,
        campaign=_digest("one campaign"),
    )
    target = worker.Target(
        "A1",
        44,
        555,
        66,
        77,
        tmp_path / "CANCEL",
        backend.send.mail_id,
        mail_message_text(grant.message_ref[4:]),
    )
    state.binding = binding
    state.lab = session.ReceiptLab(setup, execution, claim, target)
    state.grant = grant
    state.store = store
    state.authority = _Authority(state)
    state.run = lambda: session.run_a1_receipt(
        state.binding, state.lab, state.authority
    )
    return state


def _private_journal(case):
    journal = case.lab.execution.reservations / "receipt"
    markers = {mark.stem: mark.read_bytes() for mark in journal.iterdir()}
    for value in (
        PRIVATE,
        "synthetic-only-secret",
        case.grant.message_ref[4:],
        case.lab.target.sender,
        *case.authority.tokens,
    ):
        assert all(value.encode() not in raw for raw in markers.values())
    return markers


def _held(case):
    claim = case.lab.claim
    assert FileCampaignCoordinator(claim.scope).verify(claim) == ()
    assert len(case.backend.engine.state["sends"]) <= 1
    assert sum(item == ("baseline", "allow") for item in case.events) <= 1


def test_receipt_is_appended_after_one_authorized_real_sdk_message(case):
    """A single message, one private observation and status-only recovery are distinct."""
    before = case.binding.witness.current(case.binding.ledger_id)
    raw = case.run()
    expected = json.loads(case.report)
    report = json.loads(raw)
    assert report["client_receipt"]["status"] == "VERIFIED"
    assert report["authentication"]["status"] == "UNKNOWN"
    assert report["client_receipt"]["depends_on"] == ["delivery"]
    assert expected["client_receipt"]["status"] == "UNOBSERVABLE"
    assert all(
        report[k] == v
        for k, v in expected.items()
        if k not in ("client_receipt", "evidence_sha256")
    )
    assert asdict(case.grant.request).items() <= report.items()
    assert case.backend.resolved == [case.backend.send.secret_ref]
    assert case.backend.wire.events.count("send") == 1
    assert case.events == [
        ("authorize", "allow"),
        ("observe", "recipient"),
        ("save", "allow"),
        ("baseline", "allow"),
        ("fetched", "allow"),
    ]
    assert len(case.hosts) == 3 and len(set(case.hosts)) == 3
    head = case.authority.calls[4][1]
    assert (
        len({before, head, case.binding.witness.current(case.binding.ledger_id)}) == 3
    )
    seal = expected["evidence_sha256"]
    assert case.authority.calls == [
        ("request", ""),
        ("revoke", None),
        ("before", seal),
        ("revoke", None),
        ("client", head),
        ("after", seal),
        ("revoke", None),
    ]
    assert case.store.has_unresolved() is False and not case.authority.file.exists()
    assert len(set(case.authority.tokens)) == 3
    marks = _private_journal(case)
    assert set(marks) == {
        "attempt",
        "smtp",
        "delivery",
        "worker",
        "save",
        "receive",
        "worker_result",
        "observation",
        "final",
    }
    reading = json.loads(marks["observation"])
    assert (
        report["client_receipt"]["provenance"]["observation_sha256"]
        == hashlib.sha256(marks["observation"]).hexdigest()
    )
    assert (
        reading["worker_sha256"] == hashlib.sha256(marks["worker_result"]).hexdigest()
    )
    result = json.loads(marks["worker_result"])
    assert result["Protocol"]["complete"] is True and result["Restored"] is True
    assert len({key for key, _ in reading["readings"]}) == 10
    assert [value for _, value in reading["readings"]] == [
        "empty",
        "empty",
        "exact",
        "empty",
        "exact",
        "empty",
        "empty",
        "exact",
        "empty",
        "exact",
    ]
    assert json.loads(marks["delivery"]) == {
        "head": head.hex(),
        "evidence_sha256": seal,
    }
    assert json.loads(marks["final"]) == {
        "head": case.binding.witness.current(case.binding.ledger_id).hex(),
        "evidence_sha256": report["evidence_sha256"],
    }
    assert (
        len(
            {
                json.loads(marks[name])["head"]
                for name in ("attempt", "smtp", "delivery", "worker", "final")
            }
        )
        == 5
    )
    _held(case)
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert case.backend.wire.events.count("send") == 1
    _held(case)


@pytest.mark.parametrize(
    "fault",
    [
        "issuer",
        "client_id",
        "operation_id",
        "grant_pin",
        "ledger_id",
        "campaign",
        "request",
        "profile",
        "message",
        "sender",
        "grant",
        "transport",
        "claim",
        "release",
        "cancel",
        "session",
        "stale",
        "mode",
        "approval",
        "read",
        "save",
        "receive",
        "expired",
        "fallback",
        "scope",
        "reservations",
        "timeout",
    ],
)
def test_refuse_malformed_or_unapproved_inputs_before_message_and_credentials(
    case, fault
):
    """The setup record, actor, reader and deployment cannot stand in for one another."""
    b, a = case.binding, case.authority
    lab = case.lab
    if fault in {
        "issuer",
        "client_id",
        "operation_id",
        "grant_pin",
        "ledger_id",
        "campaign",
    }:
        case.binding = replace(b, **{fault: "f" * 64})
    if fault == "scope":
        case.binding = replace(b, resource="https://example.test/mcp")
    if fault == "profile":
        case.lab = replace(lab, target=replace(lab.target, profile="A1-reply"))
    if fault == "message":
        case.lab = replace(
            lab, target=replace(lab.target, subject=mail_message_text("a" * 32))
        )
    if fault == "sender":
        case.lab = replace(
            lab, target=replace(lab.target, sender="user01@elsewhere.test")
        )
    if fault == "claim":
        case.lab = replace(lab, claim=replace(lab.claim, holder="other"))
    if fault == "release":
        FileCampaignCoordinator(lab.claim.scope).release(lab.claim)
    if fault == "cancel":
        lab.target.cancel.touch()
    if fault == "transport":
        lab.execution.transport._owner = None
    if fault == "session":
        case.lab = replace(
            lab, session=replace(lab.session, observe_session=lambda: "0" * 64)
        )
    if fault == "request":
        a.order = replace(a.order, grant=replace(case.grant, owner="0" * 64))
    if fault == "grant":
        (b.storage / (b.grant_pin + ".json")).write_text("{}")
    if fault == "mode":
        a.order = replace(
            a.order,
            grant=replace(
                case.grant, request=replace(case.grant.request, mode="dispatch_only")
            ),
        )
    if fault == "expired":
        a.order = replace(a.order, expires_at=1)
    if fault == "stale":
        a.order = replace(a.order, campaign="0" * 64)
    if fault == "approval":
        a.order = None
    if fault in ("read", "save", "receive"):
        a.order = replace(a.order, **{fault: 1})
    if fault == "fallback":
        case.lab = replace(
            lab, execution=replace(lab.execution, handoff=lambda grant: None)
        )
    if fault == "reservations":
        case.lab = replace(
            lab, execution=replace(lab.execution, reservations=b.storage)
        )
    if fault == "timeout":
        case.lab = replace(
            lab, execution=replace(lab.execution, cutoff=time.monotonic() - 1)
        )
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert not case.backend.resolved and not case.backend.wire.events and not case.hosts


@pytest.mark.parametrize(
    "fault",
    [
        "issue",
        "wrong-grant",
        "unrevoked",
        "replay",
        "writer-reader",
        "head",
        "client",
        "release",
        "out-of-order",
        "repeat",
        "partial",
        "missing",
        "shape",
        "dialog",
        "extra",
        "lost-receive",
        "substitution",
        "changed-permit",
        "still-open",
        "after",
    ],
)
def test_interrupted_or_misattributed_effect_keeps_custody_and_cannot_be_replayed(
    case, fault
):
    """One failed flight is consumed even without any conclusive result."""
    case.fault = fault
    with pytest.raises(session.ReceiptSessionError) as caught:
        case.run()
    assert PRIVATE not in str(caught.value)
    assert caught.value.__cause__ is None
    count = len(case.hosts)
    incident = json.loads(_private_journal(case)["incident"])
    assert incident["stage"] == str(caught.value)
    assert "final" not in _private_journal(case)
    if fault in {"issue", "wrong-grant"}:
        assert not case.backend.resolved
    if fault in {
        "issue",
        "wrong-grant",
        "unrevoked",
        "replay",
        "writer-reader",
        "head",
        "client",
    }:
        assert not case.events
    if case.events:
        result = json.loads(_private_journal(case)["worker_result"])
        assert result["Protocol"]["exited"] is True
    if fault == "changed-permit":
        assert ("baseline", "allow") not in case.events
    if fault in {
        "release",
        "shape",
        "lost-receive",
        "substitution",
        "changed-permit",
        "still-open",
        "after",
    }:
        assert case.store.has_unresolved()
    _held(case)
    case.fault = ""
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert len(case.hosts) == count
    _held(case)


@pytest.mark.parametrize(
    "fault", ["approval", "claim", "journal", "cancel", "bridge", "witness"]
)
def test_queued_smtp_rechecks_the_supervisor_before_http_delivery(
    case, monkeypatch, fault
):
    """Simulate losing one independent guard after staging, before the HTTP dequeue."""
    wire = case.backend.wire
    dispatch = wire.dispatch_and_wait
    queued = []

    def delay(script, timeout, **options):
        queued.append(True)
        if fault == "approval":
            case.authority.order = replace(case.authority.order, save=False)
        elif fault == "claim":
            case.lab.claim.attempt_path.unlink()
        elif fault == "cancel":
            case.lab.target.cancel.touch()
        elif fault == "bridge":
            wire._owner = None
        elif fault == "witness":
            b = case.binding
            b.witness.advance(b.ledger_id, b.witness.current(b.ledger_id), b"-" * 32)
        elif fault == "journal":
            (case.lab.execution.reservations / "receipt" / "attempt.json").write_bytes(
                b""
            )
        return dispatch(script, timeout, **options)

    monkeypatch.setattr(wire, "dispatch_and_wait", delay)
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert queued == [True] and "send" not in wire.events
    assert not case.events and not case.authority.file.exists()
    assert case.lab.claim.lock_path.exists()
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert queued == [True]


@pytest.mark.parametrize(
    "fault,call",
    [
        ("timeout", 1),
        ("timeout", 4),
        ("text", 1),
        ("text", 2),
        ("text", 4),
        ("structured", 1),
        ("metadata", 2),
        ("content", 3),
        ("error", 4),
    ],
)
def test_sdk_loss_or_divergent_response_is_not_retried(case, monkeypatch, fault, call):
    """The public report must be the sole canonical answer on all four SDK calls."""
    invoke = session.ClientSession.call_tool
    log = []

    async def reply(sdk, tool, arguments, *args, **kwargs):
        log.append(tool)
        answer = await invoke(sdk, tool, arguments, *args, **kwargs)
        if len(log) == call:
            if fault == "timeout":
                raise TimeoutError(PRIVATE)
            if fault == "text":
                assert answer.content[0].type == "text"
                answer.content[0].text += " "
            if fault == "structured":
                answer.structuredContent = {"dispatch": PRIVATE}
            if fault == "metadata":
                answer.content[0].meta = {"body": PRIVATE}
            if fault == "content":
                answer.content.append(answer.content[0])
            if fault == "error":
                answer.isError = True
        return answer

    monkeypatch.setattr(session.ClientSession, "call_tool", reply)
    with pytest.raises(session.ReceiptSessionError) as caught:
        case.run()
    assert caught.value.__context__ is None and PRIVATE not in str(caught.value)
    if fault == "timeout":
        assert json.loads(_private_journal(case)["incident"])["kind"] == "timeout"
    assert log == ["pt_request_mail"] + ["pt_mail_status"] * (call - 1)
    assert case.backend.wire.events.count("send") == 1
    assert bool(case.events) == (call >= 3)
    assert not case.authority.file.exists()
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert len(log) == call
    _held(case)


@pytest.mark.parametrize("fault", ["absent", "duplicate", "cursor", "denied"])
def test_sdk_discovery_precedes_any_sender_secret(case, monkeypatch, fault):
    """A partial, ambiguous or inaccessible catalog cannot enter the sender path."""
    discover = session.ClientSession.list_tools

    async def listing(sdk, *args, **kwargs):
        result = await discover(sdk, *args, **kwargs)
        if fault == "absent":
            result.tools.clear()
        if fault == "duplicate":
            result.tools.append(result.tools[0])
        if fault == "cursor":
            result.nextCursor = PRIVATE
        if fault == "denied":
            raise ValueError(PRIVATE)
        return result

    monkeypatch.setattr(session.ClientSession, "list_tools", listing)
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert len(case.hosts) == 1 and not case.backend.resolved and not case.events
    assert not case.authority.file.exists()
    _held(case)


@pytest.mark.parametrize("fault", ["replace", "extra", "hardlink"])
def test_journal_is_exclusive_and_stays_under_the_original_owner(case, fault):
    """Even a byte-identical replacement is no proof that custody survived."""
    approve = case.authority.client_approval
    root = case.lab.execution.reservations / "receipt"

    def change(report, head):
        decision = approve(report, head)
        if fault == "replace":
            prior = root.with_name("old")
            root.rename(prior)
            root.mkdir(mode=0o700)
            for mark in prior.iterdir():
                (root / mark.name).write_bytes(mark.read_bytes())
        if fault == "extra":
            (root / "unrecognized").touch()
        if fault == "hardlink":
            (root.parent / "other").hardlink_to(root / "attempt.json")
        return decision

    case.authority.client_approval = change
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert not case.events and not case.authority.file.exists()
    _held(case)


def test_restored_access_after_client_approval_stops_before_the_worker(case):
    """Issuance cannot resume during private retrieval or overwrite a foreign file."""
    approve = case.authority.client_approval

    def stale(report, head):
        decision = approve(report, head)
        case.authority.file.write_text(PRIVATE)
        return decision

    case.authority.client_approval = stale
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert not case.events and not case.store.has_unresolved()
    assert case.authority.file.read_text() == PRIVATE
    _held(case)


@pytest.mark.parametrize("slot", range(10))
def test_no_reading_can_reuse_another_challenge(case, monkeypatch, slot):
    """Substitute a stale challenge in each of the ten real reader positions."""
    read = reader.read_a1
    calls = []

    def replace_one(grant, index, seed, **kwargs):
        key, value = read(grant, index, seed, **kwargs)
        calls.append(key)
        if slot == index:
            return (calls[0] if index else grant.message_ref[4:]), value
        return key, value

    monkeypatch.setattr(reader, "read_a1", replace_one)
    with pytest.raises(session.ReceiptSessionError):
        case.run()
    assert len(calls) == slot + 1
    assert case.backend.wire.events.count("send") == int(slot >= 1)
    assert (("save", "allow") in case.events) == (slot >= 4)
    assert (("baseline", "allow") in case.events) == (slot >= 6)
    assert case.store.has_unresolved() == (slot >= 2)
    assert "final" not in _private_journal(case)
    _held(case)
