"""Single-order A1 authority with synthetic OS, IPC and remote witness only."""

import hashlib
import json
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_sp3c_operator_session import case as case
from test_sp3c_operator_session import pair as pair
from test_sp3c_operator_session import synthetic_process as synthetic_process

from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.application.use_cases.record_mail_receipt import ReceiptApproval
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
)
from scripts.sp3_mail_operator import broker, link
from scripts.sp3_mail_operator import receipt_authority as auth
from scripts.sp3_mail_operator import receipt_status as reader
from scripts.sp3_mail_operator.receipt_session import ReceiptSessionError


def digest(text):
    """Encode a synthetic private identifier."""
    return hashlib.sha256(text.encode()).hexdigest()


class History:
    """Represent a single independent root and observable append attempts."""

    def __init__(self, identity):
        """Keep the synthetic history separate from the native ledger."""
        self.identity = identity
        self.heads = []
        self.attempts = 0
        self.lost = False

    def initialize(self, identity, head):
        """Create only the initial head in the fixture."""
        assert identity == self.identity and not self.heads
        self.heads.append(head)
        return True

    def _read(self, identity):
        return digest(self.current(identity).hex())[:40], list(self.heads)

    def current(self, identity):
        """Return the exact current deployment head."""
        assert identity == self.identity
        return self.heads[0]

    def advance(self, identity, previous, head):
        """Record every append even when its reply is lost."""
        self.attempts += 1
        assert self.current(identity) == previous and head not in self.heads
        self.heads.insert(0, head)
        return not self.lost


@pytest.fixture
def trial(case, tmp_path, monkeypatch):
    """Keep the real grant store, witness-backed transactions, SDK and setup."""
    root = tmp_path / "native"
    root.mkdir(mode=0o700)
    (root / "reservations").mkdir(mode=0o700)
    subject = digest("synthetic operator")
    scope = case.grant.request.deployment_id.split("/")[1].upper()
    identity = digest("cisco-muejeje/" + scope)
    history = History(identity)
    MailReceiptStore.create_guarded(root, identity, history)
    grant = replace(
        case.grant,
        owner=mail_owner(reader.ISSUER, reader.RESOURCE, subject, reader.CLIENT),
    )
    pin = MailGrantStore(root).issue(grant)
    order = auth.ReceiptOrder(
        ReceiptApproval(
            grant,
            identity,
            case.binding.campaign,
            int(time.time()) + 300,
            True,
            True,
            True,
        ),
        "1" * 40,
        "2" * 40,
        subject,
        history.current(identity),
    )
    case.lab = replace(
        case.lab,
        execution=replace(case.lab.execution, reservations=root / "reservations"),
    )
    case.binding = replace(case.binding, storage=root)
    directory = case.binding.authority_dir
    active = directory / "mail-access.json"
    calls, reads, tickets = [], [], []
    state = SimpleNamespace(
        case=case,
        order=order,
        history=history,
        directory=directory,
        storage=root,
        file=active,
        calls=calls,
        reads=reads,
        tickets=tickets,
        pin=pin,
        fault="",
    )

    def native(expected, head, observation):
        assert not active.exists() and expected == order and head == history.heads[0]
        value = auth.read_native(root, expected, head, observation)
        reads.append(value)
        if state.fault == "native-head":
            history.heads[0] = b"?" * 32
        return value

    def provider(branch):
        assert branch == "ops/mail-witness-" + identity[:32]
        return history

    monkeypatch.setattr(broker, "GitHubHead", provider)
    monkeypatch.setattr(auth, "_source", lambda expected: None)
    monkeypatch.setattr(auth, "_native_subject", lambda: subject)
    state.build = lambda given: auth.Authority(given, directory, str(directory), native)
    state.parent = state.build(order)

    def ask(action, **data):
        calls.append(action)
        if action == "client" and state.fault == "report":
            facts = json.loads(data["report"])
            facts.pop("evidence_sha256")
            facts["samples"] = []
            facts["evidence_sha256"] = digest(
                json.dumps(facts, sort_keys=True, separators=(",", ":"))
            )
            data["report"] = json.dumps(facts, sort_keys=True, separators=(",", ":"))
        answer = state.parent.handle(dict(action=action, **data))
        if "token" in answer:
            raw = active.read_text()
            assert answer["token"] not in raw
            tickets.append(json.loads(raw))
            if state.fault == "lost":
                raise OSError("private text")
        return dict(ok=True, **answer)

    monkeypatch.setattr(link, "ask", ask)
    state.run = lambda: auth.run_authorized_receipt(order, root, case.lab)
    return state


def test_supervised_sdk_and_native_witness_agree(trial):
    """One writer, two status-only hosts and a native observation of delivery."""
    raw = trial.run()
    assert trial.parent.phase == "complete" and not trial.file.exists()
    assert trial.history.attempts == 4 and len(trial.history.heads) == 5
    assert trial.calls.count("revoke") == 3 and trial.calls.count("client") == 1
    assert trial.case.backend.wire.events.count("send") == 1
    assert (
        len(trial.tickets) == len({row["token_sha256"] for row in trial.tickets}) == 3
    )
    writer, before, after = trial.tickets
    assert writer["permissions"] == ["request"]
    assert set(writer["scopes"]) == {"mail:dispatch", "mail:baseline", "mail:observe"}
    assert all(
        row["permissions"] == ["status"] and row["scopes"] == ["mail:status"]
        for row in (before, after)
    )
    assert all(row["grant"] == trial.pin for row in trial.tickets)
    assert trial.reads[-1] == raw and len(trial.reads) >= 2
    assert json.loads(raw)["client_receipt"]["status"] == "VERIFIED"
    with pytest.raises(ValueError):
        trial.parent.handle(
            dict(action="hello", principal=trial.order.subject, sha=trial.order.sha)
        )
    assert not trial.file.exists()


@pytest.mark.parametrize("fault", ["report", "native-head", "lost"])
def test_no_client_authority_or_replacement_on_unconfirmed_evidence(trial, fault):
    """An authentic head alone or a resealed report cannot authorize retrieval."""
    trial.fault = fault
    with pytest.raises(ReceiptSessionError) as error:
        trial.run()
    assert "private text" not in str(error.value)
    assert not trial.case.events and not trial.file.exists()
    assert trial.history.attempts == (0 if fault == "lost" else 2)
    assert len(trial.tickets) == (1 if fault in ("lost", "native-head") else 2)
    assert trial.parent.phase == "blocked"


@pytest.mark.parametrize(
    "fault",
    [
        "sender",
        "recipient",
        "mode",
        "owner",
        "scope",
        "account",
        "expires",
        "permission",
        "identity",
        "tree",
        "sha",
        "subject",
        "root",
    ],
)
def test_order_rejects_substitution_before_a_ticket(trial, fault):
    """Recompute otherwise valid grants to exercise real pairing checks."""
    o = trial.order
    a = o.approval
    g = a.grant
    r = g.request
    if fault in {"sender", "recipient", "mode", "scope"}:
        field, value = {
            "sender": ("sender_device_id", r.recipient_device_id),
            "recipient": ("recipient_device_id", "other"),
            "mode": ("mode", "dispatch_only"),
            "scope": ("deployment_id", "qualification/sp3c-a2-82"),
        }[fault]
        g = replace(g, request=replace(r, **{field: value}))
    if fault == "owner":
        g = replace(g, owner=digest("other"))
    if fault == "account":
        g = replace(g, recipient_account=digest("other"))
    a = replace(a, grant=g)
    if fault == "expires":
        a = replace(a, expires_at=int(time.time()))
    if fault == "permission":
        a = replace(a, receive=1)
    if fault == "identity":
        a = replace(a, ledger=digest("other"))
    if fault == "tree":
        o = replace(o, tree="unknown")
    if fault == "sha":
        o = replace(o, sha="0" * 39)
    if fault == "subject":
        o = replace(o, subject=digest("unknown"))
    if fault == "root":
        o = replace(o, head=b"-" * 32)
    with pytest.raises(ValueError):
        trial.build(replace(o, approval=a))
    assert not trial.file.exists() and trial.history.attempts == 0


def _bind(t):
    o = t.order
    t.parent.handle(dict(action="hello", principal=o.subject, sha=o.sha))
    return dict(identity=o.approval.ledger)


@pytest.mark.parametrize(
    "action",
    [
        "initialize",
        "advance",
        "client",
        "complete",
        "issue",
        "wrong",
        "hello",
        "revoke",
    ],
)
def test_closed_protocol_spends_rejected_transitions(trial, action):
    """No malformed or late action can be repaired into a new order."""
    data = _bind(trial)
    with pytest.raises(ValueError):
        trial.parent.handle(dict(action=action, **data))
    assert trial.parent.phase == "blocked" and not trial.file.exists()
    with pytest.raises(ValueError):
        trial.parent.handle(dict(action="current", **data))
    assert not trial.history.attempts
