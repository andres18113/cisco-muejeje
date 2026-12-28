"""Exercise the retired single-receipt operator without Packet Tracer or a socket."""

import asyncio
import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from mcp import ClientSession
from test_sp3b6b_trace import TRACE

from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.adapters.mcp.mail_tools import _response
from packet_tracer_mcp.application.use_cases.mail_setup import private_mail_domain
from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailSubmission,
    mail_operation_keys,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import AccountGrant
from packet_tracer_mcp.domain.enterprise.models.mail_client_receipt import (
    SingleReceiptEvidence,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
)
from scripts.sp3_mail_operator import receipt_status as status
from scripts.sp3_mail_operator import receipt_status_parent as parent


def _sha(data):
    return hashlib.sha256(data).hexdigest()


SUBJECT = "a" * 64
SHA = "b" * 40


class _History:
    """Test setup alone populates the five history entries. The reader has no writer."""

    def __init__(self):
        self.heads = []
        self.tip = "f" * 40
        self.reads = 0

    def initialize(self, identity, head):
        assert identity == status.LEDGER and not self.heads
        self.heads.append(head)
        return True

    def advance(self, identity, previous, head):
        assert identity == status.LEDGER and previous == self.heads[0]
        self.heads.insert(0, head)
        return True

    def current(self, identity):
        assert identity == status.LEDGER
        return self.heads[0]

    def _read(self, identity):
        self.reads += 1
        assert identity == status.LEDGER
        return self.tip, list(self.heads)


def _grant(target):
    domain = private_mail_domain("sp3c-a1-29")
    return AccountGrant(
        target.request,
        mail_owner(
            "https://localhost/sp3/operator/",
            "https://127.0.0.1:44961/mcp",
            SUBJECT,
            "muejeje-mail",
        ),
        "1" * 64,
        "2" * 64,
        "3" * 64,
        "HQ-DEFAULT-PC-01",
        "msg/" + "4" * 32,
        _sha(f"user01@{domain}".encode()),
        _sha(f"user02@{domain}".encode()),
    )


def _settled(storage, history, grant):
    """Append synthetic facts directly. There is no mail sender or UI in this fixture."""
    store = MailReceiptStore.create_guarded(storage, status.LEDGER, history)
    keys = mail_operation_keys(grant)
    assert store.reserve(
        *keys,
        _sha(json.dumps(grant.sender_name.casefold()).encode()),
        _sha(json.dumps(grant.message_ref).encode()),
    )
    assert store.finish(*keys, "VERIFIED", "VERIFIED", "VERIFIED", trace=TRACE)
    evidence = SingleReceiptEvidence(
        binding="5" * 64,
        evidence_sha256="6" * 64,
        challenges=tuple(_sha(str(i).encode()) for i in range(10)),
        states=tuple(
            "empty empty exact empty exact empty empty exact empty exact".split()
        ),
        returned=True,
        restored=True,
        confirmed=True,
    )
    assert store.reserve_receipt(*keys, evidence.binding)
    assert store.finish_receipt(*keys, evidence)
    assert len(set(history.heads)) == len(history.heads) == 5

    def prohibited(*args):
        pytest.fail("No dispatch or setup during receipt recovery")

    service = MailSubmission(
        store,
        grant,
        authenticated_owner=lambda: grant.owner,
        current_setup=prohibited,
        perform=prohibited,
    )
    return _response(
        service.status(grant.request.deployment_id, grant.request.operation_id),
        "9.0.1.0858",
    )


@pytest.fixture
def recovered(tmp_path, monkeypatch):
    """Use true SDK framing, default admission, guarded SQLite and a local policy."""
    target = status.load_receipt()
    grant = _grant(target)
    storage = tmp_path / "storage"
    storage.mkdir(mode=0o700)
    policy = tmp_path / "policy"
    policy.mkdir(mode=0o700)
    history = _History()
    raw = _settled(storage, history, grant)
    original = json.dumps(asdict(grant), sort_keys=True, separators=(",", ":")).encode()
    pin = _sha(original)
    (storage / (pin + ".json")).write_bytes(original)
    projected = json.loads(raw)
    receipt = replace(
        target,
        reference=projected["message_ref"],
        record=grant.record,
        digest=projected["evidence_sha256"],
        observation="6" * 64,
        seal=_sha(history.heads[0]),
    )
    state = SimpleNamespace(
        storage=storage,
        policy=policy,
        history=history,
        pin=pin,
        grant=grant,
        receipt=receipt,
        raw=raw,
        actions=[],
        calls=[],
        tokens=[],
        access=[],
        fault=None,
    )
    monkeypatch.setattr(status, "load_receipt", lambda: state.receipt)

    def broker(branch):
        assert branch == "ops/mail-witness-" + _sha(b"cisco-muejeje/SP3C-A1-29")[:32]
        return SimpleNamespace(_read=history._read)

    monkeypatch.setattr(parent.broker, "GitHubHead", broker)
    state.operator = parent.Authority(policy, str(policy), SUBJECT, SHA)

    def ask(action, **data):
        state.actions.append(action)
        response = state.operator.handle(dict(action=action, **data))
        if "token" in response:
            state.tokens.append(response["token"])
            state.access.append(json.loads((policy / "mail-access.json").read_bytes()))
        return dict(ok=True, **response)

    monkeypatch.setattr(status.link, "ask", ask)

    @contextmanager
    def start(directory, host, port):
        assert port == 44961 and not Path(directory).is_relative_to(storage)
        yield host.streamable_http_app()

    original_invoke = status.endpoint.invoke
    original_call = ClientSession.call_tool

    def asgi(*, verify, **options):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=verify), **options)

    async def invoke(resource, app, token, task):
        assert resource == "https://127.0.0.1:44961/mcp"
        async with app.router.lifespan_context(app):
            return await original_invoke(resource, app, token, task)

    async def call(sdk, tool, arguments, **kwargs):
        assert tool == "pt_mail_status"
        state.calls.append((tool, arguments))
        response = await original_call(sdk, tool, arguments, **kwargs)
        if state.fault:
            state.fault(response)
        return response

    monkeypatch.setattr(ClientSession, "call_tool", call)
    monkeypatch.setattr(status.endpoint, "httpx", SimpleNamespace(AsyncClient=asgi))
    monkeypatch.setattr(status.endpoint, "endpoint", start)
    monkeypatch.setattr(status.endpoint, "invoke", invoke)
    state.run = lambda: status.read_status(SHA, SUBJECT, storage)
    return state


def test_public_row_is_pinned_to_the_closed_a1_receipt():
    """An earlier campaign or the original delivery result cannot authorize recovery."""
    row = status.load_receipt()
    data = json.loads(
        Path("docs/reference/server-pt/evidence/sp3c/a1-29.json").read_bytes()
    )
    assert row.request.deployment_id == "qualification/sp3c-a1-29"
    assert row.request.operation_id == data["request"]["operation_id"]
    assert row.request.configuration_run_id == data["configuration"]["run_id"]
    assert (row.request.sender_device_id, row.request.recipient_device_id) == (
        "endpoint/hq/default/user_pc/001",
        "endpoint/hq/default/user_pc/002",
    )
    assert row.reference == data["request"]["message_ref"]
    assert row.record == data["configuration"]["record_sha256"]
    assert row.observation == data["status"]["observation_sha256"]
    assert (
        row.digest
        == data["status"]["after_evidence_sha256"]
        != data["request"]["evidence_sha256"]
    )
    assert row.seal == data["authorization"]["last_seal_sha256"]


def test_historical_v1_seal_and_sdk_round_trip(recovered, caplog, capsys):
    """Stored facts remain readable after the old access and live setup disappear."""
    lab = recovered
    assert not tuple(lab.policy.iterdir())
    before = {
        p.name: (p.stat().st_ino, _sha(p.read_bytes())) for p in lab.storage.iterdir()
    }
    db = lab.storage / "mail-operations.sqlite3"
    pin = lab.storage / "mail-operations.pin"
    # The original A1-29 single receipt used the v1 tag over a file-bound ledger.
    digest = hashlib.sha256(status.LEDGER.encode())
    for path in (db, pin):
        info = path.stat()
        digest.update(f"/{info.st_dev}/{info.st_ino}".encode())
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        (row,) = conn.execute("SELECT * FROM operations").fetchall()
    digest.update(repr(row).encode())
    assert (
        hashlib.sha256(b"sp3c-receipt-v1:" + digest.digest()).digest()
        == pin.read_bytes()
    )
    assert lab.receipt.seal == _sha(pin.read_bytes()) != pin.read_bytes().hex()
    history = tuple(lab.history.heads)
    assert lab.run() == lab.receipt.digest
    assert before == {
        p.name: (p.stat().st_ino, _sha(p.read_bytes())) for p in lab.storage.iterdir()
    }
    assert tuple(lab.history.heads) == history
    assert lab.history.reads >= 5
    assert lab.operator.phase == "complete"
    request = lab.receipt.request
    assert (
        lab.calls
        == [
            (
                "pt_mail_status",
                {
                    "deployment_id": request.deployment_id,
                    "operation_id": request.operation_id,
                },
            )
        ]
        * 2
    )
    assert (
        lab.actions.count("status")
        == lab.actions.count("revoke")
        == lab.actions.count("complete")
        == 1
    )
    assert set(lab.actions) == {"hello", "current", "status", "revoke", "complete"}
    assert not tuple(lab.policy.iterdir())
    (ticket,) = lab.access
    assert ticket["scopes"] == ["mail:status"] and ticket["permissions"] == ["status"]
    assert ticket["grant"] == lab.pin and ticket["ledger"] == status.LEDGER
    assert ticket["token_sha256"] == _sha(lab.tokens[0].encode())
    out, err = capsys.readouterr()
    for private in (
        lab.tokens[0],
        lab.pin,
        lab.grant.message_ref,
        lab.grant.owner,
        lab.raw,
    ):
        assert private not in out + err + caplog.text


@pytest.mark.parametrize(
    "fault",
    ["wire", "digest", "authority", "cancelled", "changed", "revoked", "expired"],
)
def test_failure_never_repeats_or_leaves_a_ticket(recovered, fault):
    """Losing either response or the lease revokes the only permission."""
    lab = recovered

    def inject(result):
        if fault == "wire":
            result.content[0].text += " "
        elif fault == "digest":
            result.content[0].text = lab.raw.replace(lab.receipt.digest, "0" * 64)
        elif fault == "authority":
            lab.history.tip = "0" * 40
        elif fault == "cancelled":
            raise asyncio.CancelledError
        elif fault == "changed":
            if len(lab.calls) == 2:
                result.isError = True
        elif fault == "revoked":
            (lab.policy / "mail-access.json").unlink()
        elif fault == "expired":
            path = lab.policy / "mail-access.json"
            path.chmod(0o600)
            policy = json.loads(path.read_bytes())
            path.write_text(json.dumps(policy | {"expires_at": 1}))

    lab.fault = inject
    with pytest.raises(
        (ValueError, OSError, asyncio.CancelledError, BaseExceptionGroup)
    ):
        lab.run()
    assert 1 <= len(lab.calls) <= 2 and len(lab.tokens) == 1
    assert not tuple(lab.policy.iterdir())
    assert lab.operator.phase != "complete"
