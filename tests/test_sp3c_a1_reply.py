"""Guard an A1 reply with two fresh PCs on one unchanged witnessed ledger."""

import json
from dataclasses import replace

import pytest
from test_sp3b6_store import IDENTITY
from test_sp3b6_store import roots as roots
from test_sp3b6b_trace import TRACE
from test_sp3c_receipt_store import APPROVAL, BUILD, GRANT, SAMPLES

import packet_tracer_mcp.application.use_cases.record_mail_receipt as receipt
import packet_tracer_mcp.domain.enterprise.models.mail_client_receipt as model
from packet_tracer_mcp.adapters.mcp.mail_tools import _response
from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailSubmission,
    mail_operation_keys,
)
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
)

ANSWER = replace(
    GRANT,
    request=replace(
        GRANT.request,
        operation_id="2bddbe8c-b465-40f8-bd8e-35e797a7d19a",
        sender_device_id=GRANT.request.recipient_device_id,
        recipient_device_id=GRANT.request.sender_device_id,
    ),
    sender_name="HQ-DEFAULT-PC-02",
    sender_account=GRANT.recipient_account,
    recipient_account=GRANT.sender_account,
    message_ref="msg/" + "8" * 32,
)
OLD = "d" * 64
NEW = "e" * 64


class _Flow:
    def __init__(self, roots):
        self.root, remote = roots
        self.witness = SQLiteMailWitness(remote)
        self.store = MailReceiptStore.create_guarded(self.root, IDENTITY, self.witness)
        self.active = True
        self.sent = []
        self.reads = []
        self.now = 100
        self.approval = replace(APPROVAL, grant=ANSWER, campaign="a" * 64)

    def service(self, grant):
        def perform(current):
            assert current()
            self.sent.append(grant.request.operation_id)
            return TRACE

        return MailSubmission(
            self.store,
            grant,
            authenticated_owner=lambda: grant.owner,
            current_setup=lambda: self.active,
            perform=perform,
        )

    def status(self, grant):
        return _response(
            self.service(grant).status(
                grant.request.deployment_id, grant.request.operation_id
            ),
            BUILD,
        )

    def read(self, grant, slot, seed):
        # Match the production derivation from the reader's actual operation.
        key = model.receipt_challenge(seed, mail_operation_keys(grant)[2], slot)
        row = (key, SAMPLES[slot][1])
        self.reads.append(row)
        return row

    def open(self, grant=ANSWER, *, after=GRANT, reader=True):
        first = grant == GRANT
        return receipt.A1ReceiptRecorder(
            self.store,
            grant,
            APPROVAL.campaign if first else "a" * 64,
            authorize=lambda: APPROVAL if first else self.approval,
            after=None if first else after,
            reader=self.read if reader is True else reader,
            clock=lambda: self.now,
            current=lambda: self.active,
        )

    def perform(self, grant, recorder, *, digest=OLD, confirmed=True):
        if not recorder.baseline(recorder.sample(0)):
            return False
        assert self.service(grant).execute(grant.request).delivery == "VERIFIED"
        if not (
            recorder.reserve(recorder.sample(1))
            and recorder.allow_save(recorder.sample(2), recorder.sample(3))
            and recorder.saved()
            and recorder.allow_receive(
                recorder.sample(4), recorder.sample(5), saved=True
            )
        ):
            return False
        fetched = recorder.sample(6), recorder.sample(7)
        return recorder.closed(True, True) and recorder.finish(
            fetched=fetched,
            closed=(recorder.sample(8), recorder.sample(9)),
            returned=True,
            restored=True,
            confirmed=confirmed,
            evidence_sha256=digest,
        )

    def first(self, confirmed=True):
        assert self.perform(GRANT, self.open(GRANT), confirmed=confirmed)
        return self.status(GRANT)

    def reopen(self):
        self.store = MailReceiptStore.open_guarded(self.root, IDENTITY, self.witness)


@pytest.fixture
def flow(roots):
    """Keep all operation identities and recovery evidence under the same witness."""
    return _Flow(roots)


def test_explicit_second_pc_and_restart(flow):
    """Bind both authorized handoffs and preserve both exact status responses."""
    assert not receipt.a1_reply_ready(flow.store, GRANT, ANSWER)
    previous = flow.first()
    flow.reopen()
    assert receipt.a1_reply_ready(flow.store, GRANT, ANSWER)
    assert not flow.open(after=None).current()
    assert not flow.open(reader=None).current()
    recorder = flow.open()
    assert recorder.current() and flow.perform(ANSWER, recorder, digest=NEW)
    answer = flow.status(ANSWER)
    seen = flow.witness.current(IDENTITY)
    flow.reopen()
    flow.active = False
    assert flow.status(ANSWER) == answer and flow.status(GRANT) == previous
    for item, digest in [(answer, NEW), (previous, OLD)]:
        state = json.loads(item)
        assert state["client_receipt"]["status"] == "VERIFIED"
        assert state["client_receipt"]["provenance"]["observation_sha256"] == digest
        assert state["authentication"]["status"] == "UNKNOWN"
    assert flow.witness.current(IDENTITY) == seen
    assert len(set(k for k, _ in flow.reads)) == 20
    assert not flow.store.has_unresolved() and not receipt.a1_reply_ready(
        flow.store, GRANT, ANSWER
    )
    assert flow.sent == [GRANT.request.operation_id, ANSWER.request.operation_id]


@pytest.mark.parametrize("slot", range(11))
def test_old_reading_blocks_the_exact_handoff(flow, slot):
    """Refuse each replay even if its state would fit this new slot."""
    previous = flow.first()

    def stale(grant, index, seed):
        if index == slot:
            return flow.reads[index]
        return flow.read(grant, index, seed)

    recorder = flow.open(reader=stale)
    assert not flow.perform(ANSWER, recorder, digest=OLD if slot == 10 else NEW)
    assert not recorder.current() and flow.status(GRANT) == previous
    flow.reopen()
    assert flow.store.has_unresolved() is (slot > 1)
    if slot > 1:
        assert json.loads(flow.status(ANSWER))["client_receipt"]["status"] == "UNKNOWN"
        assert not flow.open().current()


@pytest.mark.parametrize("slot", range(10))
def test_reopen_revalidates_each_stored_source(flow, slot):
    """Even separately witnessed malformed source data cannot establish exact receipt."""
    flow.first()
    with flow.store._transaction() as conn:
        raw = json.loads(conn.execute("SELECT receipt FROM operations").fetchone()[0])
        raw["challenges"][slot] = "1" * 64
        conn.execute(
            "UPDATE operations SET receipt=?",
            (json.dumps(raw, sort_keys=True, separators=(",", ":")),),
        )
    flow.reopen()
    with pytest.raises(OSError):
        flow.store.lookup(*mail_operation_keys(GRANT)[:2])
    assert not receipt.a1_reply_ready(flow.store, GRANT, ANSWER)
    assert not flow.open().current()


@pytest.mark.parametrize(
    "fault", ["slot", "phase", "grant", "ledger", "source", "seed", "late", "changed"]
)
def test_fresh_echo_from_another_operation_or_origin_never_permits_save(flow, fault):
    """A valid state and an unused fresh challenge cannot substitute for this source."""
    flow.first()

    def foreign(grant, index, seed):
        if index != 2:
            return flow.read(grant, index, seed)
        if fault == "late":
            flow.now = 120
        if fault == "changed":
            flow.active = False
        if fault == "seed":
            return (seed, "exact")
        probe = {"slot": 4, "phase": 8, "source": 3}.get(fault, index)
        key, _ = flow.read(
            GRANT if fault == "grant" else grant,
            probe,
            "b" * 64 if fault == "ledger" else seed,
        )
        return key, "exact"

    recorder = flow.open(reader=foreign)
    assert not flow.perform(ANSWER, recorder, digest=NEW)
    assert len(flow.reads) <= 13 and not recorder.current()
    assert flow.store.has_unresolved()


@pytest.mark.parametrize(
    "field",
    [
        "owner",
        "session",
        "manifest",
        "record",
        "sender_name",
        "sender_account",
        "recipient_account",
        "message_ref",
        "operation_id",
        "sender_device_id",
        "recipient_device_id",
        "deployment_id",
        "configuration_run_id",
        "mode",
    ],
)
def test_matching_permission_still_cannot_change_the_pair(flow, field):
    """Deny even an internally consistent change to the approved setup or reply."""
    flow.first()
    wrong = {
        "message_ref": GRANT.message_ref,
        "operation_id": GRANT.request.operation_id,
        "mode": "dispatch_only",
        "deployment_id": "qualification/sp3c-a1-26",
    }.get(field, "7" * 64)
    grant = (
        replace(ANSWER, **{field: wrong})
        if hasattr(ANSWER, field)
        else replace(ANSWER, request=replace(ANSWER.request, **{field: wrong}))
    )
    flow.approval = replace(flow.approval, grant=grant)
    assert not receipt.a1_reply_ready(flow.store, GRANT, grant)
    assert not flow.open(grant).current() and len(flow.reads) == 10


@pytest.mark.parametrize(
    "fault", ["pending", "wrong", "denied", "late", "different_first", "unconfirmed"]
)
def test_approval_and_current_history_both_precede_ipc(flow, fault):
    """An issuer and a recorder each need the appropriate current evidence."""
    flow.first(confirmed=fault != "unconfirmed")
    prior = GRANT
    if fault == "pending":
        assert flow.store.reserve(*[str(i) * 64 for i in range(1, 6)])
    elif fault == "different_first":
        prior = replace(GRANT, message_ref="msg/" + "6" * 32)
    elif fault == "wrong":
        flow.approval = APPROVAL
    elif fault == "denied":
        flow.approval = replace(flow.approval, receive=False)
    elif fault == "late":
        flow.now = 120
    assert flow.open(after=prior).sample(0) is None and len(flow.reads) == 10
    if fault in ("pending", "different_first", "unconfirmed"):
        assert not receipt.a1_reply_ready(flow.store, prior, ANSWER)


@pytest.mark.parametrize(
    "order", ["declared", "lost", "early", "duplicate", "reordered", "late"]
)
def test_no_reconstruction_or_prefetch(flow, order):
    """Require the recorded sample and the prior handoff at each observation."""
    flow.first()
    recorder = flow.open()
    if order == "declared":
        assert not recorder.baseline(SAMPLES[0])
    elif order == "early":
        assert recorder.sample(1) is None
    else:
        first = recorder.sample(0)
        assert first is not None
        if order == "lost":
            assert not flow.open().baseline(first)
            return
        if order == "duplicate":
            assert recorder.sample(0) is None
        elif order == "reordered":
            assert recorder.sample(1) is None
        else:
            assert recorder.baseline(first)
            assert recorder.sample(1) is None
    assert not recorder.current()


def test_legacy_verified_receipt_stays_readable_without_admitting_an_inverse(flow):
    """Keep historical proof and exclude it from paired authorization."""
    first = flow.open(GRANT, reader=None)
    assert first.baseline(SAMPLES[0])
    flow.service(GRANT).execute(GRANT.request)
    assert first.reserve(SAMPLES[1]) and first.allow_save(*SAMPLES[2:4])
    assert first.allow_receive(*SAMPLES[4:6], saved=True)
    assert first.finish(
        fetched=SAMPLES[6:8],
        closed=SAMPLES[8:],
        returned=True,
        restored=True,
        confirmed=True,
        evidence_sha256=OLD,
    )
    original = flow.status(GRANT)
    flow.reopen()
    assert not receipt.a1_reply_ready(flow.store, GRANT, ANSWER)
    assert flow.open().sample(0) is None and flow.status(GRANT) == original


@pytest.mark.parametrize("stage", ["reserve_receipt", "finish_receipt"])
def test_recover_only_by_status_after_lost_local_acknowledgment(
    flow, monkeypatch, stage
):
    """A committed reply or lost reservation remains terminal for the same PC."""
    before = flow.first()
    original = getattr(flow.store, stage)

    def lost(*args):
        assert original(*args)
        raise TimeoutError("after witnessed commit")

    monkeypatch.setattr(flow.store, stage, lost)
    assert not flow.perform(ANSWER, flow.open(), digest=NEW)
    flow.reopen()
    pending = stage == "reserve_receipt"
    assert flow.store.has_unresolved() is pending
    assert json.loads(flow.status(ANSWER))["client_receipt"]["status"] == (
        "UNKNOWN" if pending else "VERIFIED"
    )
    assert not flow.open().current() and flow.status(GRANT) == before
    assert len(flow.sent) == 2


@pytest.mark.parametrize("slot", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
def test_cancellation_closes_sampler_and_preserves_durable_reservation(flow, slot):
    """Cancellation never restarts a read or consumes a second permission."""
    import asyncio

    flow.first()

    def cancel(grant, index, seed):
        if slot == index:
            raise asyncio.CancelledError
        return flow.read(grant, index, seed)

    recorder = flow.open(reader=cancel)
    with pytest.raises(asyncio.CancelledError):
        flow.perform(ANSWER, recorder, digest=NEW)
    assert not recorder.current() and len(flow.reads) == 10 + slot
    flow.reopen()
    assert flow.store.has_unresolved() is (slot >= 2)


@pytest.mark.parametrize("fault", ["campaign", "grant", "reader"])
def test_equal_looking_external_input_requires_strict_authority(flow, fault):
    """Refuse malformed permission fields even when their values compare equal."""

    class Opaque(str):
        pass

    flow.first()
    if fault == "campaign":
        flow.approval = replace(flow.approval, campaign=Opaque(flow.approval.campaign))
    if fault == "grant":
        flow.approval = replace(
            flow.approval, grant=replace(ANSWER, owner=Opaque(ANSWER.owner))
        )
    recorder = flow.open(reader=0) if fault == "reader" else flow.open()
    assert not recorder.current()


@pytest.mark.parametrize("fault", ["before_commit", "on_restart"])
def test_paired_hold_cannot_downgrade_to_an_unbound_transcript(
    flow, monkeypatch, fault
):
    """Bind the source requirement before Save and retain it through recovery."""
    if fault == "before_commit":
        original = flow.store.finish_receipt

        def downgraded(owner, operation, binding, facts):
            plain = model.SingleReceiptEvidence(
                facts.binding.removeprefix("a1-pair-v1/"),
                OLD,
                facts.challenges,
                facts.states,
                True,
                True,
                True,
            )
            return original(owner, operation, binding, plain)

        monkeypatch.setattr(flow.store, "finish_receipt", downgraded)
        assert not flow.perform(GRANT, flow.open(GRANT))
        flow.reopen()
        assert flow.store.has_unresolved() and not flow.open().current()
    else:
        flow.first()
        with flow.store._transaction() as conn:
            raw = json.loads(
                conn.execute("SELECT receipt FROM operations").fetchone()[0]
            )
            raw.pop("paired", None)
            raw["binding"] = raw["binding"].removeprefix("a1-pair-v1/")
            raw["challenges"][3] = "8" * 64
            conn.execute(
                "UPDATE operations SET receipt=?",
                (json.dumps(raw, sort_keys=True, separators=(",", ":")),),
            )
        flow.reopen()
        with pytest.raises(OSError):
            flow.store.lookup(*mail_operation_keys(GRANT)[:2])


def test_foreign_settled_operation_after_order_prevents_ui_reservation(flow):
    """Recheck the exact campaign atomically after issuance and delivery."""
    flow.first()
    recorder = flow.open()
    assert recorder.baseline(recorder.sample(0))
    flow.service(ANSWER).execute(ANSWER.request)
    baseline = recorder.sample(1)
    assert baseline is not None
    keys = ("1" * 64, "2" * 64, "3" * 64)
    assert flow.store.reserve(*keys, "4" * 64, "5" * 64)
    assert flow.store.finish(*keys, "VERIFIED", "VERIFIED", "VERIFIED", trace=TRACE)
    assert not recorder.reserve(baseline)
    assert not recorder.current() and not flow.open().current()


def test_legacy_claim_cannot_take_the_paired_reply(flow):
    """An old writer cannot enter the UI for the new pair."""
    flow.first()
    flow.service(ANSWER).execute(ANSWER.request)
    assert not flow.store.reserve_receipt(*mail_operation_keys(ANSWER), "6" * 64)
