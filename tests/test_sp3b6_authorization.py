"""Recover an operator-approved mail action under current host policy only."""

import hashlib
from dataclasses import asdict, replace
from uuid import uuid4

import pytest

from packet_tracer_mcp.application.use_cases.authorized_mail import (
    AuthorizedMail,
    MailIdentity,
    MailPolicy,
)
from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailRequest,
    MailResult,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import AccountGrant
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore

OWNER = "a" * 64
SENDER = "b" * 64
TARGET = "c" * 64
BOTH = frozenset([SENDER, TARGET])
SCOPES = frozenset(["mail:dispatch", "mail:baseline", "mail:observe", "mail:status"])
BLOCKED = MailResult("BLOCKED", "UNKNOWN", "UNKNOWN")
VERIFIED = MailResult("VERIFIED", "VERIFIED", "VERIFIED")
CANARY = "never-persist-this-credential"


def _grant(mode="dispatch_and_observe"):
    req = MailRequest("qualification/a1", "run-1", str(uuid4()), "pc1", "pc2", mode)
    return AccountGrant(
        req,
        OWNER,
        "1" * 64,
        "2" * 64,
        "3" * 64,
        "PC1",
        "msg/" + "4" * 32,
        SENDER,
        TARGET,
    )


class _Harness:
    def __init__(self, root, mode="dispatch_and_observe"):
        self.grant = _grant(mode)
        self.request = self.grant.request
        self.keys = self.request.deployment_id, self.request.operation_id
        self.root = root
        self.pin = MailGrantStore(root).issue(self.grant)
        self.identity = MailIdentity(OWNER, SCOPES)
        self.policy = MailPolicy(self.pin, SENDER, BOTH, BOTH, True)
        self.steps = []
        self.mode = mode

    def perform(self, grant, current):
        assert current() and grant == self.grant
        self.steps.append("submit")
        return "VERIFIED", "VERIFIED"

    def setup(self, grant):
        self.steps.append("setup")
        return grant == self.grant

    def open(self, ledger):
        return AuthorizedMail(
            ledger,
            identify=lambda: self.identity,
            policy=lambda owner, deployment, operation: self.policy,
            recover=MailGrantStore(self.root).load,
            current_setup=self.setup,
            perform=self.perform,
        )


class _Ledger:
    guarded = True
    row = None

    def has_unresolved(self):
        return self.row is not None and self.row[1] == "UNKNOWN"

    def lookup(self, owner, operation):
        return self.row

    def reserve(self, owner, operation, binding, sender, message):
        assert not self.row
        self.row = (binding, "UNKNOWN", "UNKNOWN", "UNKNOWN")
        return True

    def finish(self, owner, operation, binding, *outcomes):
        self.row = (binding, *outcomes)
        return True


@pytest.mark.parametrize(
    "fault",
    [
        "owner",
        "untrusted",
        "revoked",
        "wrong_pin",
        "sender",
        "baseline_sender",
        "baseline_target",
        "read_sender",
        "read_target",
        "unguarded",
        "record",
        "operation",
        "mode",
        "identity_error",
        "setup",
        "setup_error",
        "policy_error",
        *sorted(SCOPES - {"mail:status"}),
    ],
)
def test_denial_precedes_submission_and_does_not_echo_secrets(tmp_path, fault):
    """Change one required identity, permission, or evidence source at a time."""
    h = _Harness(tmp_path)
    ledger = _Ledger()
    req = h.request

    def fail(*args):
        raise RuntimeError(CANARY)

    if fault.startswith("mail:"):
        h.identity = MailIdentity(OWNER, SCOPES - {fault})
    elif fault == "owner":
        h.identity = MailIdentity("f" * 64, SCOPES)
    elif fault == "untrusted":
        h.identity = None
    elif fault == "revoked":
        h.policy = None
    elif fault == "wrong_pin":
        h.policy = replace(h.policy, pin="e" * 64)
    elif fault == "sender":
        h.policy = replace(h.policy, dispatch=TARGET)
    elif fault.startswith("baseline"):
        h.policy = replace(
            h.policy, baseline=BOTH - {SENDER if fault.endswith("sender") else TARGET}
        )
    elif fault.startswith("read"):
        h.policy = replace(
            h.policy, observe=BOTH - {SENDER if fault.endswith("sender") else TARGET}
        )
    elif fault == "unguarded":
        ledger.guarded = False
    elif fault == "record":
        next(tmp_path.iterdir()).write_text(CANARY)
    elif fault == "operation":
        req = replace(req, operation_id=str(uuid4()))
    elif fault == "mode":
        req = replace(req, mode="dispatch_only")
    elif fault == "setup":
        h.setup = lambda grant: False
    elif fault == "setup_error":
        h.setup = fail
    service = h.open(ledger)
    if fault == "identity_error":
        service._identify = fail
    if fault == "policy_error":
        service._policy = fail
    assert service.execute(req) == BLOCKED
    assert ledger.row is None and "submit" not in h.steps


@pytest.mark.parametrize("mode", ["dispatch_only", "dispatch_and_observe"])
def test_recovered_status_is_independent_of_execution(tmp_path, mode):
    """Status has its own privilege and no setup or submission dependencies."""
    h = _Harness(tmp_path, mode)
    ledger = _Ledger()
    if mode == "dispatch_only":
        h.policy = replace(h.policy, observe=frozenset())
        h.identity = MailIdentity(OWNER, SCOPES - {"mail:observe"})
    expected = (
        VERIFIED
        if mode != "dispatch_only"
        else MailResult("VERIFIED", "UNKNOWN", "UNKNOWN")
    )
    assert h.open(ledger).execute(h.request) == expected
    assert h.steps.count("submit") == 1
    h.steps.clear()
    assert h.open(ledger).execute(h.request) == expected
    h.identity = MailIdentity(OWNER, frozenset(["mail:status"]))
    assert h.open(ledger).status(*h.keys) == expected
    assert h.open(ledger).execute(h.request) == BLOCKED
    assert h.open(ledger).status(h.keys[0], str(uuid4())) == BLOCKED
    h.policy = replace(h.policy, status=False)
    assert h.open(ledger).status(*h.keys) == BLOCKED
    h.policy = replace(h.policy, status=True)
    h.identity = MailIdentity(OWNER, SCOPES - {"mail:status"})
    assert h.open(ledger).status(*h.keys) == BLOCKED
    assert h.steps == []


def test_changed_grant_never_inherits_existing_result(tmp_path):
    """Even an independently reapproved mapping cannot inherit old evidence."""
    h = _Harness(tmp_path)
    ledger = _Ledger()
    assert h.open(ledger).execute(h.request) == VERIFIED
    h.grant = replace(h.grant, recipient_account="e" * 64)
    h.policy = replace(h.policy, pin=MailGrantStore(tmp_path).issue(h.grant))
    assert h.open(ledger).status(*h.keys) == BLOCKED


def test_operator_record_is_strict_bounded_and_pinned(tmp_path):
    """Untrusted record bytes and references must never act as permissions."""
    store = MailGrantStore(tmp_path)
    grant = _grant()
    pin = store.issue(grant)
    path = next(tmp_path.iterdir())
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == pin
    assert store.load(pin) == grant
    assert all(word not in raw for word in [b"token", b"password", b"secret_ref"])
    with pytest.raises(FileExistsError):
        store.issue(grant)
    for invalid in ["", None, True, "../" + pin, pin.upper(), " " + pin]:
        assert store.load(invalid) is None
    for data in [b"", raw + b" ", b"x" * 16000, raw.replace(b"PC1", b"PC2")]:
        path.write_bytes(data)
        assert store.load(pin) is None
    for invalid in [
        replace(grant, recipient_account=SENDER),
        replace(grant, sender_account=CANARY),
    ]:
        with pytest.raises(ValueError):
            store.issue(invalid)


def test_lost_authority_after_reservation_does_not_return_stale_results(tmp_path):
    """Recheck policy after irreversible consumption and before each effect."""
    h = _Harness(tmp_path)
    ledger = _Ledger()

    def revoke(grant, current):
        assert current()
        h.policy = None
        assert not current()
        raise RuntimeError(CANARY)

    h.perform = revoke
    result = h.open(ledger).execute(h.request)
    assert result == BLOCKED
    assert ledger.row[1:] == ("UNKNOWN",) * 3
    assert CANARY not in str(asdict(result))
    assert h.open(ledger).status(*h.keys) == BLOCKED


@pytest.mark.parametrize("removed", ["scope", "host", "both"])
def test_repeating_dispatch_cannot_bypass_status_revocation(tmp_path, removed):
    """Submission permissions cannot disclose a stored outcome after revocation."""
    h = _Harness(tmp_path)
    ledger = _Ledger()
    if removed in ("scope", "both"):
        h.identity = MailIdentity(OWNER, SCOPES - {"mail:status"})
    if removed in ("host", "both"):
        h.policy = replace(h.policy, status=False)
    assert h.open(ledger).execute(h.request) == VERIFIED
    assert h.open(ledger).status(*h.keys) == BLOCKED
    assert h.open(ledger).execute(h.request) == BLOCKED
    assert h.steps.count("submit") == 1


def test_race_loser_cannot_recover_result_without_status_right(tmp_path):
    """A reservation lost to another process follows the same replay rule."""
    h = _Harness(tmp_path)
    h.policy = replace(h.policy, status=False)

    class LostRace(_Ledger):
        def reserve(self, owner, operation, binding, sender, message):
            self.row = (binding, "VERIFIED", "VERIFIED", "VERIFIED")
            return False

    assert h.open(LostRace()).execute(h.request) == BLOCKED
    assert "submit" not in h.steps
