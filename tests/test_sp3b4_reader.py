"""Read only the planned accounts and disclose only counts and comparisons."""

import json
from dataclasses import asdict

import pytest
import test_service_mail_script_harness as stub

from packet_tracer_mcp.infrastructure.execution.mail_census import (
    read_server_mail_census,
)

USERS = ("user1", "user2", "decoy")
SCOPE = "ab" * 32
NONCE = "f1" * 16


def _action(**changes):
    fields = dict(id="sp3b-" + NONCE, message_ref="msg/" + NONCE)
    fields.update(changes)
    return stub._send(nonce=NONCE).model_copy(update=fields)


def _read(send, seq=0, **changes):
    options = dict(
        action=_action(),
        server_name=stub.SERVER,
        accounts=USERS,
        sequence=seq,
        scope_digest=SCOPE,
        timeout=2.0,
    )
    options.update(changes)
    return read_server_mail_census(send, **options)


@pytest.fixture
def server():
    """Make PC and POP3 resources unavailable to a real Node evaluation."""
    stub._needs_node()
    engine = stub._MailEngine()
    device = engine.state["devices"][stub.SERVER]
    engine.state["devices"] = {stub.SERVER: device}
    device.pop("pop3")
    device["smtp"].update(enabled=True, domain=stub.DOMAIN)
    device["accounts"] = {name: dict(mails=[]) for name in USERS}
    return engine


def test_server_only_challenged_census(server):
    """Each snapshot covers all accounts in one read, independent of the PC."""

    def send(js, timeout):
        assert timeout == 2.0
        return server.evaluate(js)

    before = _read(send)
    assert before.empty and before.scope_digest == SCOPE
    boxes = server.state["devices"][stub.SERVER]["accounts"]
    boxes["user2"]["mails"].append(stub._mail(NONCE))
    after = _read(send, 1)
    assert after.exact and after.counts == after.matches == (0, 1, 0)
    assert after.challenge != before.challenge
    assert len(server.scripts) == 2 and not server.state["forbidden_calls"]
    assert not server.state["sends"]
    assert server.state["devices"][stub.SERVER]["accounts"] == boxes
    for js in server.scripts:
        for member in (
            "pop3",
            "emailclient",
            "getownerdevice",
            "sendmail",
            "getmailipc",
            "password",
            "getallemailacct",
            "delete",
            "addevent",
            "register",
            "setenable",
            stub.PC1,
            stub.PC2,
            _action().secret_ref,
        ):
            assert member.lower() not in js.lower()
    foreign = _read(lambda js, t: server.reports[1], 1, scope_digest="cd" * 32)
    assert not foreign.complete and foreign.reason == "correlation"


@pytest.mark.parametrize(
    "account, count, matches",
    [
        ("user1", 1, 0),
        ("user2", 2, 2),
        ("decoy", 1, 1),
        ("user2", 101, 0),
    ],
)
def test_anomaly_is_never_delivery(server, account, count, matches):
    """A sender-side unexplained item must remain private even on failure."""
    canary = "private-foreign-content"
    boxes = server.state["devices"][stub.SERVER]["accounts"]
    boxes[account]["mails"] = [stub._mail(NONCE if matches else canary)] * count
    sample = _read(lambda js, t: server.evaluate(js), 1)
    assert not sample.exact and not sample.empty
    if count <= 100:
        assert sample.complete
        assert sample.counts[USERS.index(account)] == count
        assert sample.matches[USERS.index(account)] == matches
    else:
        assert not sample.complete and sample.reason == "size"
    combined = json.dumps([server.reports, asdict(sample)])
    assert canary not in combined and NONCE not in combined
    assert len(server.scripts) == 1


@pytest.mark.parametrize(
    "invalid",
    [
        dict(scope_digest=""),
        dict(scope_digest=SCOPE.upper()),
        dict(scope_digest=SCOPE[:-1]),
        dict(scope_digest=None),
        dict(sequence=False),
        dict(sequence=-1),
        dict(timeout=float("nan")),
        dict(timeout=0),
        dict(timeout=True),
        dict(server_name=" "),
        dict(server_name=stub.PC1),
        dict(accounts=("user1", "user2", "USER1")),
        dict(accounts=USERS[:1]),
        dict(accounts=USERS[1:]),
        dict(accounts=(*USERS, "trick@name")),
        dict(accounts=USERS + tuple(str(n) for n in range(7))),
        dict(action=_action(sender_mail_id="user2@" + stub.DOMAIN)),
        dict(action=_action(sender_mail_id="user1@wrong.example")),
        dict(action=_action(recipient_mail_id="decoy@" + stub.DOMAIN)),
        dict(action=_action(smtp_server="")),
        dict(action=_action(nonce=NONCE.upper())),
        dict(action=_action(nonce="a" * 31)),
        dict(action=_action(id="replay")),
        dict(action=_action(message_ref="msg/other")),
        dict(action=_action(host_model="Server-PT")),
        dict(action=_action(operation="replay")),
        dict(action=_action(host_device_name=" " + stub.PC1)),
        dict(server_name="SX\nS"),
    ],
)
def test_invalid_server_read_never_reaches_ipc(invalid):
    """Reject altered order identities before reading any account."""
    sample = _read(lambda *a: pytest.fail("invalid scope escaped"), **invalid)
    assert not sample.complete and sample.reason == "invalid_scope"


def test_no_raw_malformed_evidence_or_transport_retry(server):
    """Reject extra fields and never report browser or transport text."""

    def issue(js, t):
        data = json.loads(server.evaluate(js))
        return json.dumps({**data, "credential": "sensitive-canary"})

    def interrupted(js, t):
        raise TimeoutError("sensitive-canary")

    for reader in (issue, interrupted):
        sample = _read(reader)
        assert not sample.complete and "sensitive-canary" not in json.dumps(
            asdict(sample)
        )
    assert len(server.scripts) == 1
