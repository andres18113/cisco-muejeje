"""Order paired UI acknowledgements and reject mixed-version recovery."""

import hashlib
import json

import pytest
from test_sp3b6_store import IDENTITY
from test_sp3b6_store import roots as roots
from test_sp3c_a1_reply import ANSWER
from test_sp3c_a1_reply import flow as flow
from test_sp3c_receipt_store import GRANT

import packet_tracer_mcp.application.use_cases.record_mail_receipt as receipt
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
    MailReportStore,
)


@pytest.mark.parametrize("reply", [False, True])
@pytest.mark.parametrize("stage", ["saved", "closed"])
@pytest.mark.parametrize(
    "fault", ["missing", "duplicate", "early", "expired", "detached", "wrong_order"]
)
def test_acknowledgement_precedes_private_read(flow, reply, stage, fault):
    """Fail before calling IPC and keep a pending claim durable across restart."""
    if reply:
        flow.first()
    grant = ANSWER if reply else GRANT
    recorder = flow.open(grant)
    assert recorder.baseline(recorder.sample(0))
    assert flow.service(grant).execute(grant.request).delivery == "VERIFIED"
    assert recorder.reserve(recorder.sample(1))
    if stage == "saved" and fault == "early":
        assert not recorder.saved()
    else:
        assert recorder.allow_save(recorder.sample(2), recorder.sample(3))
        if stage == "closed":
            assert recorder.saved()
            assert recorder.allow_receive(
                recorder.sample(4), recorder.sample(5), saved=True
            )
            assert recorder.sample(6)
            if fault != "early":
                assert recorder.sample(7)
        if fault == "expired":
            flow.now += 5000
        if fault == "detached":
            flow.active = False
        if fault == "wrong_order":
            assert not (
                recorder.closed(True, True) if stage == "saved" else recorder.saved()
            )
        elif fault != "missing":

            def acknowledge():
                return (
                    recorder.saved()
                    if stage == "saved"
                    else recorder.closed(True, True)
                )

            if fault == "duplicate":
                assert acknowledge()
            assert not acknowledge()
    count = len(flow.reads)
    assert recorder.sample(4 if stage == "saved" else 8) is None
    assert not recorder.current() and count == len(flow.reads)
    flow.reopen()
    assert flow.store.has_unresolved()


@pytest.mark.parametrize(
    "returned,restored", [(False, True), (True, False), (1, True), (True, 1)]
)
def test_unconfirmed_close_forbids_post_close_sampling(flow, returned, restored):
    """A failed UI release cannot be repaired by later matching IPC samples."""
    recorder = flow.open(GRANT)
    assert recorder.baseline(recorder.sample(0))
    assert flow.service(GRANT).execute(GRANT.request).delivery == "VERIFIED"
    assert recorder.reserve(recorder.sample(1))
    assert recorder.allow_save(recorder.sample(2), recorder.sample(3))
    assert recorder.saved()
    assert recorder.allow_receive(recorder.sample(4), recorder.sample(5), saved=True)
    assert recorder.sample(6) and recorder.sample(7)
    assert not recorder.closed(returned, restored)
    assert recorder.sample(8) is None and len(flow.reads) == 8
    assert flow.store.has_unresolved()


@pytest.mark.parametrize("slot", [8, 9])
def test_change_while_closing_is_inconclusive(flow, slot):
    """A matching observation before closing never masks a later change."""

    def change(grant, index, seed):
        key, state = flow.read(grant, index, seed)
        return (key, "other" if index == slot else state)

    assert flow.perform(GRANT, flow.open(GRANT, reader=change))
    flow.reopen()
    assert json.loads(flow.status(GRANT))["client_receipt"]["status"] != "VERIFIED"
    assert not receipt.a1_reply_ready(flow.store, GRANT, ANSWER)


class _LegacyStore(MailReceiptStore):
    def _seal(self, conn):
        return hashlib.sha256(
            b"sp3c-receipt-v1:" + MailReportStore._seal(self, conn)
        ).digest()


@pytest.mark.parametrize("completed", [True, False])
def test_legacy_store_stops_at_the_first_paired_reservation(flow, completed):
    """Reject stale and new v1 handles before they interpret the paired history."""
    legacy = _LegacyStore.open_guarded(flow.root, IDENTITY, flow.witness)
    assert legacy.has_unresolved() is False
    if completed:
        flow.first()
    else:
        recorder = flow.open(GRANT)
        assert recorder.baseline(recorder.sample(0))
        assert flow.service(GRANT).execute(GRANT.request).delivery == "VERIFIED"
        assert recorder.reserve(recorder.sample(1))
    latest = flow.witness.current(IDENTITY)
    with pytest.raises(OSError):
        legacy.has_unresolved()
    with pytest.raises(OSError):
        _LegacyStore.open_guarded(flow.root, IDENTITY, flow.witness)
    flow.reopen()
    assert flow.store.has_unresolved() is not completed
    assert latest == flow.witness.current(IDENTITY)
