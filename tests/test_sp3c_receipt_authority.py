"""Single-order A1 authority with synthetic OS, IPC and remote witness only."""

import hashlib
import json
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_sp3c_operator_session import case as case
from test_sp3c_operator_session import pair as pair
from test_sp3c_operator_session import setup_record as setup_record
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
    calls: list[str] = []
    reads: list[str] = []
    tickets: list[dict] = []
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
    state.build = lambda given: auth._Authority(
        given, directory, str(directory), native
    )
    state.native = native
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
        request = json.dumps(dict(action=action, **data)).encode("ascii")
        answer = json.loads(state.parent.reply(b"@mail:" + request + b"\n"))
        if "token" in answer:
            raw = active.read_text()
            assert answer["token"] not in raw
            tickets.append(json.loads(raw))
            if state.fault == "lost":
                raise OSError("private text")
        return answer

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


def _issue(trial):
    data = _bind(trial)
    policy = dict(**data, order=trial.order.seal)
    trial.parent.handle(dict(**policy, action="issue", phase="request", evidence=""))
    return policy


@pytest.mark.parametrize(
    "fault", ["duplicate", "unknown", "truncated", "oversize", "invalid", "array"]
)
def test_pipe_refusal_revokes_an_active_ticket(trial, fault):
    """A malformed or lost message must never leave reusable authority."""
    _issue(trial)
    line = {
        "duplicate": b'@mail:{"action":"hello","action":"approval"}\n',
        "unknown": b"other\n",
        "truncated": b"@mail:{}",
        "oversize": b"@mail:" + b" " * 17000 + b"{}\n",
        "invalid": b"@mail:{broken}\n",
        "array": b"@mail:[]\n",
    }[fault]
    with pytest.raises(ValueError):
        trial.parent.reply(line)
    assert trial.parent.phase == "blocked" and not trial.file.exists()


@pytest.mark.parametrize(
    "fault", ["lost", "replayed", "stale", "malformed", "source", "expired"]
)
def test_no_replay_after_lost_or_revoked_advance(monkeypatch, trial, fault):
    """No fabricated root, read-side advance or ambiguous append can proceed."""
    _issue(trial)
    order = trial.order
    previous = order.head.hex()
    head = digest("next")
    if fault == "lost":
        trial.history.lost = True
    if fault == "replayed":
        head = previous
    if fault == "stale":
        previous = digest("wrong")
    if fault == "malformed":
        head = head.upper()
    if fault == "source":

        def changed(_):
            raise OSError("private source failure")

        monkeypatch.setattr(auth, "_source", changed)
    if fault == "expired":

        def expire(_):
            trial.parent._deadline = 0

        monkeypatch.setattr(auth, "_source", expire)
    with pytest.raises(ValueError, match="Independent A1"):
        trial.parent.handle(
            dict(
                action="advance",
                identity=order.approval.ledger,
                head=head,
                previous=previous,
            )
        )
    assert trial.parent.phase == "blocked" and not trial.file.exists()
    assert trial.history.attempts == int(fault == "lost")


@pytest.mark.parametrize("fault", ["closed", "policy", "foreign", "ticket", "revoked"])
def test_active_approval_never_survives_permission_drift(trial, fault):
    """Stop on lost policy or authority. Preserve foreign files when already replaced."""
    policy = _issue(trial)
    if fault == "closed":
        trial.parent.close()
    if fault == "policy":
        trial.file.chmod(0o600)
        trial.file.write_text("{}")
    if fault == "foreign":
        trial.file.rename(trial.file.with_suffix(".held"))
        trial.file.write_text("foreign")
    if fault == "ticket":
        if auth.os.name != "posix":
            pytest.skip("The external issuer owns POSIX modes")
        trial.file.chmod(0o644)
    if fault == "revoked":
        trial.file.unlink()
    with pytest.raises(ValueError):
        trial.parent.handle(dict(**policy, action="approval"))
    assert trial.parent.phase == "blocked"
    if fault == "foreign":
        assert trial.file.read_text() == "foreign"
    else:
        assert not trial.file.exists()


def test_os_role_and_source_are_required_before_session(trial, monkeypatch):
    """An unverified host cannot enter a private session or its supervisor."""
    monkeypatch.setattr(auth, "_native_subject", lambda: digest("stranger"))
    with pytest.raises(ValueError):
        trial.run()
    assert not trial.calls and not trial.file.exists()
    monkeypatch.setattr(auth, "sys", SimpleNamespace(platform="other"))
    with pytest.raises(ValueError), auth.supervise(trial.order, lambda *_: ""):
        pytest.fail("entered non-Linux supervisor")


def test_native_projection_requires_original_principal_files_and_closed_ledger(
    trial, monkeypatch, tmp_path
):
    """Never trust a copied, hot, repinned or foreign native database."""
    import shutil

    raw = trial.run()
    observation = json.loads(raw)["client_receipt"]["provenance"]["observation_sha256"]
    head = trial.history.heads[0]
    storage = trial.storage

    def read(root=storage):
        return auth.read_native(root, trial.order, head, observation)

    before = {p: p.read_bytes() for p in storage.iterdir() if p.is_file()}
    assert read() == raw
    copied = tmp_path / "copy"
    shutil.copytree(storage, copied)
    with pytest.raises((ValueError, OSError)):
        read(copied)
    for suffix in (".sqlite3-journal", ".sqlite3-wal", ".sqlite3-shm"):
        sidecar = (storage / "mail-operations.sqlite3").with_suffix(suffix)
        sidecar.write_bytes(b"pending")
        with pytest.raises((ValueError, OSError)):
            read()
        assert sidecar.read_bytes() == b"pending"
        sidecar.unlink()
    assert before == {p: p.read_bytes() for p in storage.iterdir() if p.is_file()}
    monkeypatch.setattr(auth, "_native_subject", lambda: digest("wrong"))
    with pytest.raises(ValueError):
        read()


@pytest.mark.parametrize("bad", ["deadline", "digest", "phase", "replay"])
def test_request_never_accepts_drifted_ticket_or_replacement(trial, bad):
    """No additional bearer follows an unauthorized phase or bad evidence."""
    b = _bind(trial)
    envelope = dict(action="issue", order=trial.order.seal, **b)
    if bad == "deadline":
        trial.parent._deadline = 0
    if bad == "replay":
        trial.parent.handle(dict(**envelope, phase="request", evidence=""))
    with pytest.raises(ValueError):
        trial.parent.handle(
            dict(
                **envelope,
                phase="after" if bad == "phase" else "request",
                evidence=digest("other") if bad == "digest" else "",
            )
        )
    assert trial.parent.phase == "blocked" and not trial.file.exists()


@pytest.mark.skipif(auth.sys.platform != "linux", reason="WSL supervisor requires pwd")
@pytest.mark.parametrize("fault", ["success", "eof", "uid", "sid"])
def test_supervisor_authenticates_before_binding_and_revokes_on_eof(
    trial, monkeypatch, fault
):
    """Run the actual supervisor with synthetic OS observations and no external host."""
    import pwd
    from contextlib import nullcontext

    uid = 1400
    real_os = auth.os
    monkeypatch.setattr(
        auth,
        "os",
        SimpleNamespace(
            getuid=lambda: uid,
            geteuid=lambda: uid + int(fault == "uid"),
            path=real_os.path,
            name=real_os.name,
            fstat=real_os.fstat,
            fsync=real_os.fsync,
        ),
    )
    monkeypatch.setattr(
        pwd, "getpwuid", lambda _: SimpleNamespace(pw_name="andres18123")
    )
    monkeypatch.setattr(
        reader, "ROOT", SimpleNamespace(stat=lambda: SimpleNamespace(st_uid=uid))
    )
    monkeypatch.setattr(
        reader,
        "principal",
        lambda _: digest("other") if fault == "sid" else trial.order.subject,
    )
    monkeypatch.setattr(
        auth,
        "tempfile",
        SimpleNamespace(
            TemporaryDirectory=lambda **_: nullcontext(str(trial.directory))
        ),
    )
    monkeypatch.setattr(
        auth,
        "subprocess",
        SimpleNamespace(check_output=lambda *a, **kw: str(trial.directory)),
    )
    if fault in ("uid", "sid"):
        with pytest.raises(ValueError), auth.supervise(trial.order, trial.native):
            pytest.fail("unexpected admission")
        assert not trial.calls
        return
    if fault == "eof":
        with (
            pytest.raises(EOFError),
            auth.supervise(trial.order, trial.native) as parent,
        ):
            trial.parent = parent
            _issue(trial)
            assert trial.file.exists()
            raise EOFError()
        assert trial.parent.phase == "blocked" and not trial.file.exists()
        return
    monkeypatch.setattr(auth.receipt_native, "_invoke", trial.native)
    with auth.supervise(trial.order) as parent:
        trial.parent = parent
        raw = trial.run()
        assert trial.reads[-1] == raw
    assert parent.phase == "complete" and not trial.file.exists()
