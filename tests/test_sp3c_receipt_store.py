"""Exercise A1 retrieval custody and read-only MCP recovery without PT."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from test_sp3b6_identity import ISSUER, RESOURCE
from test_sp3b6_store import IDENTITY
from test_sp3b6_store import roots as roots
from test_sp3b6b_trace import TRACE

from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.adapters.mcp.mail_tools import _response
from packet_tracer_mcp.application.use_cases.mail_setup import private_mail_domain
from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailSubmission,
)
from packet_tracer_mcp.application.use_cases.record_mail_receipt import (
    A1ReceiptRecorder,
    ReceiptApproval,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.mail_client_receipt import (
    ReceiptState,
    SingleReceiptEvidence,
)
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
    MailReportStore,
)

BUILD = "9.0.1.0858"
CAMPAIGN = "b" * 64
REQUEST = MailRequest(
    "qualification/sp3c-a1-28",
    "setup-run",
    "87a23e3b-b9ad-4e12-a392-caaafbe689f4",
    "endpoint/hq/default/user_pc/001",
    "endpoint/hq/default/user_pc/002",
    "dispatch_and_observe",
)
DOMAIN = private_mail_domain(REQUEST.deployment_id.removeprefix("qualification/"))
GRANT = AccountGrant(
    REQUEST,
    mail_owner(ISSUER, RESOURCE, "alice", "client"),
    "1" * 64,
    "2" * 64,
    "3" * 64,
    "HQ-DEFAULT-PC-01",
    "msg/" + "4" * 32,
    hashlib.sha256(f"user01@{DOMAIN}".encode()).hexdigest(),
    hashlib.sha256(f"user02@{DOMAIN}".encode()).hexdigest(),
)
APPROVAL = ReceiptApproval(GRANT, IDENTITY, CAMPAIGN, 120, True, True, True)
# The private supervisor challenges the PC twice around SMTP. Each subsequent
# phase reads both server and PC without exporting message fields.
SAMPLES = tuple(
    (f"{i:032x}", state)
    for i, state in enumerate(
        "empty empty exact empty exact empty empty exact empty exact".split()
    )
)


class _Lab:
    """A fresh ledger, independent head, synthetic admission and delivery."""

    def __init__(self, roots):
        self.root, independent = roots
        self.witness = SQLiteMailWitness(independent)
        self.store = MailReceiptStore.create_guarded(self.root, IDENTITY, self.witness)
        self.approval = APPROVAL
        self.active = True
        self.now = 100
        self.trace = TRACE
        self.sends = 0
        self.recorder = self.open()

    def open(self, grant=GRANT):
        return A1ReceiptRecorder(
            self.store,
            grant,
            CAMPAIGN,
            authorize=lambda: self.approval,
            current=lambda: self.active,
            clock=lambda: self.now,
        )

    def service(self):
        def send(check):
            assert check()
            self.sends += 1
            return self.trace

        return MailSubmission(
            self.store,
            GRANT,
            authenticated_owner=lambda: GRANT.owner,
            current_setup=lambda: True,
            perform=send,
        )

    def settled(self):
        assert self.recorder.current()
        assert self.recorder.baseline(SAMPLES[0])
        return _response(self.service().execute(REQUEST), BUILD)

    def status(self):
        result = self.service().status(REQUEST.deployment_id, REQUEST.operation_id)
        return json.loads(_response(result, BUILD))

    def reserve(self):
        self.settled()
        assert self.recorder.reserve(SAMPLES[1])

    def receive(self):
        self.reserve()
        assert self.recorder.allow_save(*SAMPLES[2:4])
        assert self.recorder.allow_receive(*SAMPLES[4:6], saved=True)

    def finish(self, **changes):
        facts = dict(
            fetched=SAMPLES[6:8],
            closed=SAMPLES[8:10],
            returned=True,
            restored=True,
            confirmed=True,
            evidence_sha256="d" * 64,
        )
        return self.recorder.finish(**(facts | changes))


@pytest.fixture
def lab(roots):
    """Provision a new isolated receipt campaign."""
    return _Lab(roots)


def test_distinct_formats_cannot_replace_each_other(lab, tmp_path):
    """Neither opening path migrates, recreates or adopts foreign history."""
    old = tmp_path / "old"
    old.mkdir()
    other = "7" * 64
    original = tmp_path / "original-witness"
    original.mkdir()
    witness = SQLiteMailWitness(original)
    MailReportStore.create_guarded(old, other, witness)
    with pytest.raises(OSError):
        MailReportStore.open_guarded(lab.root, IDENTITY, lab.witness)
    with pytest.raises(OSError):
        MailReceiptStore.open_guarded(old, other, witness)
    assert not MailReportStore.open_guarded(old, other, witness).has_unresolved()


def test_explicit_private_authority_is_mandatory(lab):
    """Request and server-observation authority grant no PC access."""
    for bad in (
        None,
        True,
        replace(APPROVAL, campaign="9" * 64),
        replace(APPROVAL, ledger="9" * 64),
        replace(APPROVAL, grant=replace(GRANT, session="9" * 64)),
        replace(APPROVAL, expires_at=100),
        replace(APPROVAL, expires_at=True),
        replace(APPROVAL, read=False),
        replace(APPROVAL, save=1),
        replace(APPROVAL, receive=False),
    ):
        lab.approval = bad
        assert not lab.open().current()
    for request in (
        replace(REQUEST, deployment_id="qualification/sp3b6c-a1-01"),
        replace(REQUEST, mode="dispatch_only"),
        replace(REQUEST, recipient_device_id="other"),
    ):
        lab.approval = replace(APPROVAL, grant=replace(GRANT, request=request))
        assert not lab.open(lab.approval.grant).current()
    lab.approval = APPROVAL
    lab.active = 1
    assert not lab.open().current()


@pytest.mark.parametrize("phase", ["reserve", "save", "receive", "finish"])
@pytest.mark.parametrize("fault", ["expired", "rotated", "withdrawn", "ownership"])
def test_recheck_before_every_handoff_and_never_resume(lab, phase, fault):
    """A single failure ends the handoff even if authority is restored later."""
    lab.settled()
    actions = {
        "reserve": lambda: lab.recorder.reserve(SAMPLES[1]),
        "save": lambda: lab.recorder.allow_save(*SAMPLES[2:4]),
        "receive": lambda: lab.recorder.allow_receive(*SAMPLES[4:6], saved=True),
        "finish": lab.finish,
    }
    for name, act in actions.items():
        if name != phase:
            assert act()
            continue
        if fault == "expired":
            lab.now = 120
        elif fault == "rotated":
            lab.approval = replace(APPROVAL, expires_at=121)
        elif fault == "withdrawn":
            lab.approval = None
        else:
            lab.active = False
        assert not act()
        lab.active, lab.now, lab.approval = True, 100, APPROVAL
        assert not act()
        assert lab.store.has_unresolved() is (phase != "reserve")
        break


@pytest.mark.parametrize("fault", ["absent", "unknown", "missing", "lost_read"])
def test_observation_never_settles_an_unknown_or_missed_send(lab, fault):
    """An exact mailbox alone cannot justify a destructive retrieval."""
    if fault == "unknown":
        lab.trace = replace(
            TRACE, dispatch="UNKNOWN", dispatch_reason="response_unavailable"
        )
    if fault == "lost_read":
        lab.trace = replace(
            TRACE,
            samples=TRACE.samples[:1],
            copy="UNOBSERVABLE",
            copy_reason="read_interrupted",
        )
    if fault == "missing":
        lab.trace = None
    if fault == "absent":
        assert lab.recorder.baseline(SAMPLES[0])
    else:
        lab.settled()
    assert not lab.recorder.reserve(SAMPLES[1])
    assert not lab.recorder.allow_save(*SAMPLES[2:4])


def test_only_one_concurrent_reservation_and_no_replay(lab):
    """Competing supervisors may inspect a baseline but only one can win."""
    other = lab.open()
    assert other.baseline(SAMPLES[0])
    original = lab.settled()
    with ThreadPoolExecutor(2) as pool:
        decisions = list(
            pool.map(lambda x: x.reserve(SAMPLES[1]), [lab.recorder, other])
        )
    assert sorted(decisions) == [False, True]
    assert lab.store.has_unresolved()
    pending = lab.status()
    assert pending["client_receipt"]["status"] == "UNKNOWN"
    assert pending["cleanup"]["transport_unresolved"] is True
    assert json.loads(original)["client_receipt"]["status"] == "UNOBSERVABLE"
    lab.store = MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)
    assert not lab.open().baseline(SAMPLES[0])
    assert not lab.open().reserve(SAMPLES[1])
    assert json.loads(_response(lab.service().execute(REQUEST), BUILD)) == pending
    assert lab.sends == 1


def test_no_duplicate_or_unknown_ui_handoff(lab):
    """A repeated Save request or lost Save reply cannot authorize Receive."""
    lab.reserve()
    assert lab.recorder.allow_save(*SAMPLES[2:4])
    assert not lab.recorder.allow_save(*SAMPLES[2:4])
    assert not lab.recorder.allow_receive(*SAMPLES[4:6], saved=True)
    assert lab.store.has_unresolved()


@pytest.mark.parametrize("saved", [None, False, 1])
def test_save_must_be_confirmed_before_receive(lab, saved):
    """The reservation survives ambiguous Save."""
    lab.reserve()
    assert lab.recorder.allow_save(*SAMPLES[2:4])
    assert not lab.recorder.allow_receive(*SAMPLES[4:6], saved=saved)
    assert not lab.recorder.allow_receive(*SAMPLES[4:6], saved=True)
    assert lab.store.has_unresolved()


@pytest.mark.parametrize("slot", range(10))
def test_reused_challenge_or_missing_observation_never_qualifies(lab, slot):
    """Every observation must carry a fresh, well-formed challenge."""
    samples = list(SAMPLES)
    key = "bad" if slot == 0 else samples[slot - 1][0]
    samples[slot] = (key, samples[slot][1])
    rec = lab.recorder
    if rec.baseline(samples[0]):
        lab.service().execute(REQUEST)
        if (
            rec.reserve(samples[1])
            and rec.allow_save(*samples[2:4])
            and rec.allow_receive(*samples[4:6], saved=True)
        ):
            assert not lab.finish(
                fetched=tuple(samples[6:8]), closed=tuple(samples[8:])
            )
    assert lab.store.has_unresolved() is (slot >= 2)


@pytest.mark.parametrize(
    "change",
    [
        dict(returned=False),
        dict(restored=1),
        dict(confirmed="true"),
        dict(evidence_sha256="private-canary"),
        dict(fetched=()),
        dict(closed=(SAMPLES[8], (SAMPLES[9][0], "unknown"))),
    ],
)
def test_ambiguous_receive_or_lost_release_keeps_custody(lab, change):
    """A later positive claim cannot settle an unknown handoff."""
    lab.receive()
    assert not lab.finish(**change)
    assert not lab.finish()
    assert not lab.recorder.allow_receive(*SAMPLES[4:6], saved=True)
    assert lab.store.has_unresolved()
    assert lab.status()["client_receipt"]["status"] == "UNKNOWN"


@pytest.mark.parametrize("slot", [6, 7, 8, 9, None])
def test_complete_negative_proof_cannot_claim_exact_receipt(lab, slot):
    """Known contradictions remain distinct from a missing acknowledgment."""
    lab.receive()
    samples = list(SAMPLES)
    if slot is not None:
        samples[slot] = (samples[slot][0], "other")
    assert lab.finish(
        fetched=tuple(samples[6:8]),
        closed=tuple(samples[8:]),
        confirmed=slot is not None,
    )
    assert lab.status()["client_receipt"]["status"] == "INCONCLUSIVE"
    lab.store = MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)
    assert lab.store.has_unresolved()
    assert lab.status()["cleanup"]["transport_unresolved"] is True
    assert not lab.store.reserve(*[c * 64 for c in "12345"])
    assert not lab.finish()


def test_witness_rejects_rollback_of_receipt(lab):
    """Restoring both files cannot reopen the reservation or invalidate recovery."""
    lab.receive()
    before = {p: p.read_bytes() for p in lab.root.iterdir()}
    assert lab.finish()
    for path, raw in before.items():
        path.write_bytes(raw)
    with pytest.raises(OSError):
        MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)
    assert (
        _response(
            lab.service().status(REQUEST.deployment_id, REQUEST.operation_id), BUILD
        )
        == "BLOCKED"
    )


@pytest.mark.parametrize("lost", ["reserved", "finished"])
def test_lost_witness_reply_stops_progress(lab, monkeypatch, lost):
    """A witness ahead of SQLite permits neither a retry nor a stale status."""
    if lost == "reserved":
        lab.settled()
    else:
        lab.receive()
    advance = lab.witness.advance

    def lose(*args):
        assert advance(*args)
        raise TimeoutError("private-canary")

    monkeypatch.setattr(lab.witness, "advance", lose)
    if lost == "reserved":
        assert not lab.recorder.reserve(SAMPLES[1])
        assert not lab.recorder.allow_save(*SAMPLES[2:4])
    else:
        assert not lab.finish()
        assert not lab.finish()
    with pytest.raises(OSError):
        MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)


@pytest.mark.parametrize("now", [120, False, float("inf"), float("nan")])
def test_expired_approval_precedes_live_session_access(lab, now):
    """An invalid clock or expired permission must not touch the live observer."""
    reads = []
    recorder = A1ReceiptRecorder(
        lab.store,
        GRANT,
        CAMPAIGN,
        authorize=lambda: APPROVAL,
        current=lambda: reads.append("session") or True,
        clock=lambda: now,
    )
    assert not recorder.current()
    assert not reads


def test_malformed_replacement_cannot_pass_recheck_by_numeric_equality(lab):
    """A changed approval needs strict validation even when dataclasses compare equal."""
    valid = iter((APPROVAL, replace(APPROVAL, receive=1)))
    recorder = A1ReceiptRecorder(
        lab.store,
        GRANT,
        CAMPAIGN,
        authorize=lambda: next(valid),
        current=lambda: True,
        clock=lambda: 100,
    )
    assert not recorder.current()


@pytest.mark.parametrize("phase", ["reserve", "finish"])
def test_local_commit_survives_lost_caller_reply(lab, monkeypatch, phase):
    """Read sealed outcomes on restart without repeating the lost transition."""
    method = phase + "_receipt"
    original = getattr(lab.store, method)
    calls = []

    def lose(*args):
        calls.append(1)
        assert original(*args)
        raise TimeoutError("private-canary")

    if phase == "reserve":
        lab.settled()
    else:
        lab.receive()
    monkeypatch.setattr(lab.store, method, lose)
    for _ in range(2):
        if phase == "reserve":
            assert not lab.recorder.reserve(SAMPLES[1])
        else:
            assert not lab.finish()
    assert calls == [1]
    lab.store = MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)
    assert lab.store.has_unresolved() is (phase == "reserve")
    assert lab.status()["client_receipt"]["status"] == (
        "UNKNOWN" if phase == "reserve" else "VERIFIED"
    )
    assert not lab.open().baseline(SAMPLES[0])


def test_missing_live_reservation_keeps_the_hold(lab, monkeypatch):
    """A previously confirmed reservation must still be current before Save."""
    lab.reserve()
    monkeypatch.setattr(lab.store, "holds_receipt", lambda *_: False)
    assert not lab.recorder.allow_save(*SAMPLES[2:4])
    assert lab.store.has_unresolved()


def test_late_fetch_remains_possible_after_a_negative_read(lab):
    """The server still has the copy, so a later fetch may change both boxes."""
    lab.receive()
    assert lab.finish(
        fetched=((SAMPLES[6][0], "exact"), (SAMPLES[7][0], "empty")),
        closed=((SAMPLES[8][0], "exact"), (SAMPLES[9][0], "empty")),
        confirmed=False,
    )
    assert lab.store.has_unresolved()
    assert lab.status()["cleanup"]["reader"] == "UNKNOWN"
    assert not lab.store.reserve(*[c * 64 for c in "12345"])
    assert not lab.finish()


def test_only_the_pc_fact_carries_the_private_observation_digest(lab):
    """Bind status to the sealed observation without disclosing the private grant."""
    lab.receive()
    assert lab.finish()
    response = lab.status()
    assert response["client_receipt"]["provenance"]["observation_sha256"] == "d" * 64
    assert "observation_sha256" not in response["dispatch"]["provenance"]
    assert not lab.store.has_unresolved()


@pytest.mark.parametrize("drift", ["sender", "recipient", "reverse", "scope"])
def test_account_profile_cannot_drift_with_the_approval(lab, drift):
    """Reject noncanonical account digests before live identity access."""
    grant = replace(
        GRANT,
        **{
            "sender": dict(sender_account="5" * 64),
            "recipient": dict(recipient_account="6" * 64),
            "reverse": dict(
                sender_account=GRANT.recipient_account,
                recipient_account=GRANT.sender_account,
            ),
            "scope": dict(
                request=replace(REQUEST, deployment_id="qualification/sp3c-a1-29")
            ),
        }[drift],
    )
    assert grant.valid()
    lab.approval = replace(APPROVAL, grant=grant)
    visited = []
    guard = A1ReceiptRecorder(
        lab.store,
        grant,
        CAMPAIGN,
        authorize=lambda: lab.approval,
        current=lambda: visited.append(True) or True,
        clock=lambda: 100,
    )
    assert not guard.current() and not visited


def _another_claim(lab, slot):
    lab.receive()
    assert lab.finish()
    keys = ("1" * 64, "2" * 64, "3" * 64)
    assert lab.store.reserve(*keys, "4" * 64, "5" * 64)
    assert lab.store.finish(*keys, "VERIFIED", "VERIFIED", "VERIFIED", trace=TRACE)
    claim = "6" * 64
    assert lab.store.reserve_receipt(*keys, claim)
    challenges = [
        hashlib.sha256(f"{100 + i:032x}".encode()).hexdigest() for i in range(10)
    ]
    if slot < 10:
        challenges[slot] = hashlib.sha256(
            SAMPLES[(slot + 3) % 10][0].encode()
        ).hexdigest()
    facts = SingleReceiptEvidence(
        claim,
        "d" * 64 if slot == 10 else "e" * 64,
        tuple(challenges),
        tuple(state for _, state in SAMPLES),
        True,
        True,
        True,
    )
    assert facts.assessment() is ReceiptState.EXACT
    return keys, facts


@pytest.mark.parametrize("slot", range(11))
def test_repeated_challenge_or_transcript_retains_the_witnessed_hold(lab, slot):
    """Refuse one reused challenge at any position, including a different old slot."""
    keys, facts = _another_claim(lab, slot)
    previous = lab.status()
    head = lab.witness.current(IDENTITY)
    assert not lab.store.finish_receipt(*keys, facts)
    reopened = MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)
    assert reopened.has_unresolved() and reopened.holds_receipt(*keys, facts.binding)
    assert reopened.lookup(*keys[:2])[-1].state is ReceiptState.PENDING
    assert lab.status() == previous and head == lab.witness.current(IDENTITY)


@pytest.mark.parametrize("slot", range(11))
def test_recovery_refuses_cross_claim_collisions_even_when_witnessed(lab, slot):
    """Model a ledger committed by the prior writer without a uniqueness check."""
    keys, facts = _another_claim(lab, slot)
    with lab.store._transaction() as conn:
        assert (
            conn.execute(
                "UPDATE operations SET receipt=? WHERE retrieval=?",
                (lab.store._receipt_text(facts), facts.binding),
            ).rowcount
            == 1
        )
    head = lab.witness.current(IDENTITY)
    reopened = MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)
    with pytest.raises(OSError):
        reopened.lookup(*keys[:2])
    with pytest.raises(OSError):
        reopened.has_unresolved()
    assert head == lab.witness.current(IDENTITY)


def test_disjoint_historical_pc_receipts_remain_readable(lab):
    """Preserve distinct complete historical receipts and their original projections."""
    keys, facts = _another_claim(lab, 11)
    previous = lab.status()
    assert lab.store.finish_receipt(*keys, facts)
    reopened = MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)
    assert not reopened.has_unresolved() and lab.status() == previous
    assert reopened.lookup(*keys[:2])[-1].digest == facts.evidence_sha256


@pytest.mark.parametrize("damage", ["whitespace", "claim", "duplicate", "truncated"])
def test_witnessed_invalid_receipt_cannot_reopen_for_retrieval(lab, damage):
    """A current witness does not authorize noncanonical or misbound historical data."""
    keys, facts = _another_claim(lab, 11)
    raw = json.dumps(
        dict(
            binding=facts.binding,
            challenges=facts.challenges,
            confirmed=True,
            evidence_sha256="e" * 64,
            restored=True,
            returned=True,
            states=facts.states,
        ),
        separators=(",", ":"),
    )
    assert lab.store._receipt_text(facts) == raw
    malformed = {
        "whitespace": raw + "\n",
        "claim": raw.replace(facts.binding, "7" * 64),
        "duplicate": '{"confirmed":true,' + raw[1:],
        "truncated": raw[:-1],
    }[damage]
    with lab.store._transaction() as conn:
        assert (
            conn.execute(
                "UPDATE operations SET receipt=? WHERE retrieval=?",
                (malformed, facts.binding),
            ).rowcount
            == 1
        )
    head = lab.witness.current(IDENTITY)
    reopened = MailReceiptStore.open_guarded(lab.root, IDENTITY, lab.witness)
    with pytest.raises(OSError, match="Mail reservation history is unavailable"):
        reopened.lookup(*keys[:2])
    with pytest.raises(OSError, match="Mail reservation history is unavailable"):
        reopened.has_unresolved()
    assert head == lab.witness.current(IDENTITY)
    assert not reopened.holds_receipt(*keys, facts.binding)
