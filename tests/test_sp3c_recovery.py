"""Exercise independent witnessed sessions with no PT, transport or credentials."""

import asyncio
import multiprocessing
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event
from uuid import UUID

import pytest
from test_sp3b6_authorization import BLOCKED, SCOPES
from test_sp3b6b_trace import TRACE

from packet_tracer_mcp.application.use_cases.authorized_mail import (
    AuthorizedMail,
    MailIdentity,
    MailPolicy,
)
from packet_tracer_mcp.application.use_cases.mail_submission import MailReport
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    CampaignCoordinationError,
    FileCampaignCoordinator,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReportStore,
)

_STATUS = frozenset({"mail:status"})


def _digest(n):
    return f"{n:064x}"


def _domain(root, lab):
    """Pre-provision independent synthetic resources before any interrupted operation."""
    for folder in ("local", "witness"):
        (root / folder).mkdir(parents=True)
    MailReportStore.create_guarded(
        root / "local", _digest(lab), SQLiteMailWitness(root / "witness")
    )
    return FileCampaignCoordinator(root / "mailbox").claim(attempt_id=f"lab-{lab}")


def _unavailable(*_):
    pytest.fail("Recovery reached setup or submission")


@dataclass(frozen=True)
class _Operator:
    root: Path
    ledger: str
    grant: AccountGrant
    pin: str

    @property
    def keys(self):
        return self.grant.request.deployment_id, self.grant.request.operation_id

    @property
    def head(self):
        return SQLiteMailWitness(self.root / "witness").current(self.ledger)

    def reopen(self):
        return MailReportStore.open_guarded(
            self.root / "local", self.ledger, SQLiteMailWitness(self.root / "witness")
        )

    def service(self, *, perform=_unavailable, setup=_unavailable, scopes=SCOPES):
        grant = self.grant
        accounts = frozenset((grant.sender_account, grant.recipient_account))
        policy = MailPolicy(self.pin, grant.sender_account, accounts, accounts, True)
        return AuthorizedMail(
            self.reopen(),
            identify=lambda: MailIdentity(grant.owner, scopes),
            policy=lambda owner, deployment, operation: policy,
            recover=MailGrantStore(self.root / "local").load,
            current_setup=setup,
            perform=perform,
        )

    def submit(self, perform, setup=lambda _: True):
        return self.service(perform=perform, setup=setup).execute(self.grant.request)

    def status(self):
        return self.service(scopes=_STATUS).status(*self.keys)


def _operator(root, lab, person):
    """Use disjoint synthetic identities and pairs in the application port only."""
    number = 100 * lab + person
    request = MailRequest(
        f"qualification/lab-{lab}",
        f"setup-{lab}",
        str(UUID(int=number, version=4)),
        f"pc-{2 * person - 1}",
        f"pc-{2 * person}",
        "dispatch_and_observe",
    )
    grant = AccountGrant(
        request,
        _digest(number),
        _digest(1000 + lab),
        _digest(2000 + lab),
        _digest(3000 + lab),
        request.sender_device_id,
        f"msg/{number:032x}",
        _digest(2 * number),
        _digest(2 * number + 1),
    )
    return _Operator(
        root, _digest(lab), grant, MailGrantStore(root / "local").issue(grant)
    )


def _verified(_, current):
    assert current() is True
    return TRACE


@pytest.mark.parametrize(
    "fault",
    [
        "cancel_before",
        "cancel_after",
        "lost_reply",
        "lost_dispatch",
        "lost_read",
        "cancel_read",
    ],
)
def test_pending_owner_does_not_block_an_independently_owned_domain(tmp_path, fault):
    """Two preexisting, separately witnessed domains never borrow each other's history."""
    a, b = tmp_path / "a", tmp_path / "b"
    claim = _domain(a, 1)
    _domain(b, 2)
    first = _operator(a, 1, 1)
    neighbor = _operator(a, 1, 2)
    separate = _operator(b, 2, 2)
    attempts = []

    def interrupted(grant, current):
        assert current() is True
        if fault == "cancel_before":
            raise asyncio.CancelledError()
        attempts.append(grant.request.operation_id)
        if fault == "cancel_after":
            raise asyncio.CancelledError()
        if fault == "lost_reply":
            raise TimeoutError("synthetic interruption")
        if fault == "lost_dispatch":
            return replace(
                TRACE, dispatch="UNKNOWN", dispatch_reason="response_unavailable"
            )
        copy, reason = (
            ("UNOBSERVABLE", "read_interrupted")
            if fault == "lost_read"
            else ("INCONCLUSIVE", "cancelled_or_expired")
        )
        return replace(TRACE, samples=TRACE.samples[:1], copy=copy, copy_reason=reason)

    if fault in ("cancel_before", "cancel_after"):
        with pytest.raises(asyncio.CancelledError):
            first.submit(interrupted)
    else:
        first.submit(interrupted)
    assert first.reopen().has_unresolved()
    pending = first.status()
    assert isinstance(pending, MailReport)
    expected = {
        "lost_dispatch": ("UNKNOWN", "VERIFIED", "UNKNOWN"),
        "lost_read": ("VERIFIED", "UNOBSERVABLE", "UNOBSERVABLE"),
        "cancel_read": ("VERIFIED", "INCONCLUSIVE", "INCONCLUSIVE"),
    }
    assert (pending.dispatch, pending.copy, pending.delivery) == expected.get(
        fault, ("UNKNOWN",) * 3
    )
    assert (pending.trace is not None) is (fault in expected)
    head = first.head
    assert first.service().execute(first.grant.request) == pending
    assert first.service(scopes=_STATUS).execute(first.grant.request) == BLOCKED
    assert neighbor.service(scopes=_STATUS).status(*first.keys) == BLOCKED
    assert neighbor.submit(_unavailable) == BLOCKED
    assert neighbor.status() == BLOCKED
    coordinator = FileCampaignCoordinator(claim.scope)
    with pytest.raises(CampaignCoordinationError):
        coordinator.claim(attempt_id="second")
    assert (
        coordinator.recover(attempt_id=claim.attempt_id, holder=claim.holder) == claim
    )

    before = separate.head
    assert separate.service().execute(first.grant.request) == BLOCKED
    assert separate.service(scopes=_STATUS).status(*first.keys) == BLOCKED
    assert separate.head == before
    result = separate.submit(_verified)
    assert result.delivery == "VERIFIED" and separate.head != before
    assert separate.status() == result
    assert first.status() == pending and first.head == head
    assert attempts == ([] if fault == "cancel_before" else [first.keys[1]])


def test_status_during_execution_and_after_late_completion(tmp_path):
    """A delayed result permits local reads but holds every new sender until settled."""
    _domain(tmp_path, 1)
    first, other = (_operator(tmp_path, 1, n) for n in (1, 2))
    entered, release = Event(), Event()

    def delayed(grant, current):
        entered.set()
        if not release.wait(20):
            pytest.fail("Caller did not release the delayed observation")
        return _verified(grant, current)

    with ThreadPoolExecutor(max_workers=1) as executor:
        active = executor.submit(first.submit, delayed)
        try:
            assert entered.wait(20)
            pending = first.status()
            assert isinstance(pending, MailReport) and pending.trace is None
            assert first.service().execute(first.grant.request) == pending
            assert other.submit(_unavailable) == BLOCKED
        finally:
            release.set()
        finished = active.result(timeout=20)
    assert finished.delivery == "VERIFIED" and first.status() == finished
    assert first.service().execute(first.grant.request) == finished
    assert other.submit(_verified).delivery == "VERIFIED"
    assert first.status() == finished


@pytest.mark.parametrize("stage", ["reserve", "finish"])
def test_lost_reply_after_witnessed_commit(tmp_path, monkeypatch, stage):
    """A lost acknowledgment changes the immediate answer, never the committed record."""
    _domain(tmp_path, 1)
    first, other = (_operator(tmp_path, 1, n) for n in (1, 2))
    attempts = []
    original = getattr(MailReportStore, stage)

    def perform(grant, current):
        attempts.append(grant.request.operation_id)
        return _verified(grant, current)

    def lose(*args, **kwargs):
        if original(*args, **kwargs) is not True:
            pytest.fail("Expected a fresh committed operation")
        raise TimeoutError("synthetic reply loss")

    with monkeypatch.context() as patch:
        patch.setattr(MailReportStore, stage, lose)
        assert first.submit(perform).dispatch == (
            "BLOCKED" if stage == "reserve" else "UNKNOWN"
        )
    head = first.head
    saved = first.status()
    held = stage == "reserve"
    assert isinstance(saved, MailReport)
    assert saved.delivery == ("UNKNOWN" if held else "VERIFIED")
    assert first.reopen().has_unresolved() is held
    assert first.service().execute(first.grant.request) == saved
    assert first.head == head and attempts == ([] if held else [first.keys[1]])
    if held:
        assert other.submit(_unavailable) == BLOCKED
    else:
        assert other.submit(_verified).delivery == "VERIFIED"


def test_stalled_witness_and_lost_acknowledgment(tmp_path, monkeypatch):
    """A wedged writer cannot stall a separate domain or reopen damaged history."""
    a, b = tmp_path / "a", tmp_path / "b"
    _domain(a, 1)
    _domain(b, 2)
    first, separate = _operator(a, 1, 1), _operator(b, 2, 2)
    existing = first.service()
    entered, release = Event(), Event()
    advance = SQLiteMailWitness.advance

    def blocked(witness, identity, previous, head):
        if identity != first.ledger:
            return advance(witness, identity, previous, head)
        entered.set()
        if not release.wait(20):
            pytest.fail("Independent operation did not complete")
        if not advance(witness, identity, previous, head):
            pytest.fail("Witness did not advance")
        raise TimeoutError("synthetic witness loss")

    monkeypatch.setattr(SQLiteMailWitness, "advance", blocked)
    with ThreadPoolExecutor(max_workers=1) as executor:
        active = executor.submit(first.submit, _unavailable)
        try:
            assert entered.wait(20)
            result = separate.submit(_verified)
            assert result.delivery == "VERIFIED" and not active.done()
        finally:
            release.set()
        assert active.result(timeout=20) == BLOCKED
    assert existing.status(*first.keys) == BLOCKED
    assert existing.execute(first.grant.request) == BLOCKED
    with pytest.raises(OSError):
        first.reopen()
    assert separate.status() == result


def _racer(root, ledger, pin, barrier):
    """Recover approvals in a fresh interpreter and interrupt only the winner."""

    def crash(_, current):
        if not current():
            pytest.fail("Winner lost authority")
        os._exit(23)

    grant = MailGrantStore(root / "local").load(pin)
    actor = _Operator(root, ledger, grant, pin)
    service = actor.service(perform=crash, setup=lambda _: True)
    barrier.wait(timeout=30)
    assert service.execute(grant.request).dispatch in {"BLOCKED", "UNKNOWN"}


def test_competing_processes_and_winner_exit(tmp_path):
    """Two principals and duplicated operations compete for one protected session."""
    _domain(tmp_path, 1)
    operators = [_operator(tmp_path, 1, n) for n in (1, 2)]
    actors = operators * 2
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(len(actors))
    children = []
    try:
        for actor in actors:
            child = context.Process(
                target=_racer, args=(tmp_path, actor.ledger, actor.pin, barrier)
            )
            child.start()
            children.append(child)
        deadline = time.monotonic() + 45
        for child in children:
            child.join(max(0, deadline - time.monotonic()))
        codes = [child.exitcode for child in children]
        assert codes.count(23) == 1 and codes.count(0) == len(actors) - 1
    finally:
        for child in children:
            if child.is_alive():
                child.kill()
            child.join(timeout=5)
            child.close()
    winner = actors[codes.index(23)]
    assert winner.reopen().has_unresolved()
    head = winner.head
    for actor in operators:
        history = actor.status()
        if actor == winner:
            assert isinstance(history, MailReport) and history.trace is None
        else:
            assert history == BLOCKED
        assert actor.submit(_unavailable) == history
    assert winner.head == head
    assert winner.reopen().has_unresolved()
