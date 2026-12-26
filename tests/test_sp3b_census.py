"""SP-3B mailbox evidence using the production send generator and Node IPC double."""

import json
from dataclasses import asdict, replace

import pytest
import test_service_mail_script_harness as stub

from packet_tracer_mcp.domain.enterprise.services.mail_census import assess_delivery
from packet_tracer_mcp.infrastructure.execution.mail_census import read_mail_census

USERS = ("user1", "user2", "decoy")


@pytest.fixture
def lab(monkeypatch):
    """Extend the shared IPC double with the owner identity observed by P07."""
    stub._needs_node()
    monkeypatch.setattr(
        stub,
        "_STUB_JS",
        stub._STUB_JS.replace(
            "getSmtpClient: () => ({",
            "getSmtpClient: () => ({getOwnerDevice: () => deviceApi(S.owner),",
        ),
    )
    engine = stub._MailEngine(owner=stub.PC1)
    devices = engine.state["devices"]
    devices[stub.SERVER]["accounts"] = {u: dict(mails=[]) for u in USERS}
    devices[stub.SERVER]["smtp"].update(enabled=True, domain=stub.DOMAIN)
    devices[stub.PC1]["email"].update(
        name="user1",
        user="user1",
        mailId="user1@" + stub.DOMAIN,
        smtp=stub.SERVER_IP,
        pop3=stub.SERVER_IP,
    )
    return engine


def _read(engine, action, seq, **kwargs):
    return read_mail_census(
        lambda js, t: engine.evaluate(js),
        action,
        stub.SERVER,
        USERS,
        sequence=seq,
        **kwargs,
    )


def _boxes(engine):
    return engine.state["devices"][stub.SERVER]["accounts"]


def test_one_native_send_and_two_complete_server_samples(lab):
    """The client issues one distinct message and every account is sampled."""
    action = stub._send()
    before = _read(lab, action, 0)
    assert before.complete and before.empty
    [row] = stub._runtime(lab).apply_actions([action])
    assert row.attempted and len(lab.state["sends"]) == 1
    first = _read(lab, action, 1)
    second = _read(lab, action, 2)
    assert first.exact and first.matches == first.counts == (0, 1, 0)
    assert not lab.state["forbidden_calls"]

    def status(*sequence, dispatch=True):
        return assess_delivery(action, sequence, dispatch_verified=dispatch)

    assert status(before, first, second) == "VERIFIED"
    assert status(before, first, second, dispatch=False) == "UNKNOWN"
    assert status(before, first, second, dispatch=1) != "VERIFIED"
    assert status(before, first) != "VERIFIED"
    assert status(before, second, first) != "VERIFIED"
    assert status(before, first, first) != "VERIFIED"
    for field, value in dict(
        challenge=first.challenge,
        sequence=True,
        counts=(0, True, 0),
        matches=(0, 1),
        smtp_enabled=1,
        accounts=USERS[::-1],
        server_name="other",
        missing="user2",
        configured_sender="decoy",
        configured_server="10.0.0.1",
    ).items():
        assert status(before, first, replace(second, **{field: value})) != "VERIFIED"
    assert (
        assess_delivery(
            stub._send(nonce="other"), (before, first, second), dispatch_verified=True
        )
        != "VERIFIED"
    )


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "isolation",
        "stale",
        "extra",
        "oversize",
        "from",
        "rcpt",
        "content",
        "subject",
        "identity",
        "owner",
        "smtp",
        "wrong_pc",
        "if_missing",
    ],
)
def test_mailbox_faults_cannot_pass_or_exfiltrate(lab, fault):
    """A wrong owner, account, value, envelope count or scan must never pass."""
    secret = "not-for-transport"
    action = stub._send()
    boxes = _boxes(lab)
    msg = stub._mail(action.nonce)
    boxes["user2"]["mails"] = [msg]
    if fault in ("from", "rcpt", "content", "subject"):
        msg[fault] += secret
    elif fault == "isolation":
        boxes["decoy"]["mails"] = [msg]
    elif fault == "extra":
        boxes["user1"]["mails"] = [stub._mail(secret)]
    elif fault in ("duplicate", "oversize"):
        boxes["user2"]["mails"] = [msg] * (2 if fault == "duplicate" else 101)
    elif fault == "identity":
        lab.state["account_identity"]["decoy"] = "user2"
    elif fault == "owner":
        lab.state["owner"] = stub.PC2
    elif fault == "smtp":
        lab.state["devices"][stub.SERVER]["smtp"]["enabled"] = False
    elif fault == "wrong_pc":
        lab.state["devices"][stub.PC1]["email"]["user"] = "decoy"
    elif fault == "if_missing":
        del boxes["user1"]
    sample = _read(lab, action, 0)
    assert not sample.empty
    if fault == "stale":
        assert sample.exact
        assert (
            assess_delivery(
                action,
                [sample, _read(lab, action, 1), _read(lab, action, 2)],
                dispatch_verified=True,
            )
            == "BLOCKED"
        )
    else:
        assert not sample.exact
    assert secret not in json.dumps(asdict(sample)) and secret not in lab.reports[-1]


@pytest.mark.parametrize("fault", ["sender", "recipient", "disabled", "unreachable"])
def test_negative_envelope_conditions(lab, fault):
    """An intentional negative input still requires positive identity readings."""
    action = stub._send()
    kwargs = {}
    if fault in ("sender", "recipient"):
        kwargs["missing"] = "absent"
        if fault == "sender":
            action = action.model_copy(
                update={"sender_mail_id": "absent@" + stub.DOMAIN}
            )
            kwargs["configured_sender"] = "user1"
        else:
            action = stub._send(recipient="absent")
    elif fault == "disabled":
        lab.state["devices"][stub.SERVER]["smtp"]["enabled"] = False
        kwargs["smtp_enabled"] = False
    else:
        action = action.model_copy(update={"smtp_server": "192.0.2.44"})
        kwargs["configured_server"] = stub.SERVER_IP
    sample = _read(lab, action, 0, **kwargs)
    assert sample.empty and sample.complete and not sample.exact
    if kwargs.get("missing"):
        _boxes(lab)["absent"] = dict(mails=[])
        assert not _read(lab, action, 1, **kwargs).complete


def test_stale_response_and_malformed_data(lab):
    """The old response, incomplete observations and foreign fields have no authority."""
    action = stub._send()
    assert _read(lab, action, 0).empty
    for raw in (lab.reports[-1], None, "{", "foreign", "{}", "[]"):
        sample = read_mail_census(
            lambda s, t, raw=raw: raw, action, stub.SERVER, USERS, sequence=0
        )
        assert not sample.complete and not sample.empty and sample.reason

    def corrupt(script, timeout):
        value = json.loads(lab.evaluate(script))
        value["counts"][0] = False
        return json.dumps(value)

    assert not read_mail_census(
        corrupt, action, stub.SERVER, USERS, sequence=0
    ).complete


@pytest.mark.parametrize(
    "fault",
    [
        "normal",
        "vanished",
        "late_duplicate",
        "uncorrelated",
        "wrong_operation",
        "malformed",
    ],
)
def test_complete_interval_controls_delivery(lab, fault):
    """Transient empty polls can precede delivery. Contradictory readings cannot."""
    action = stub._send()
    before = _read(lab, action, 0)
    pending = _read(lab, action, 1)
    _boxes(lab)["user2"]["mails"] = [stub._mail(action.nonce)]
    first = _read(lab, action, 2)
    second = _read(lab, action, 3)
    assert first.exact and second.exact
    if fault == "vanished":
        _boxes(lab)["user2"]["mails"] = []
    elif fault == "late_duplicate":
        _boxes(lab)["user2"]["mails"] *= 2
    last = _read(lab, action, 4)
    if fault == "uncorrelated":
        pending = replace(pending, challenge=first.challenge)
    elif fault == "wrong_operation":
        last = _read(lab, action.model_copy(update={"message_ref": "foreign"}), 4)
    elif fault == "malformed":
        first = replace(first, counts=(0, 1))
    result = assess_delivery(
        action, [before, pending, first, second, last], dispatch_verified=True
    )
    if fault == "normal":
        assert result == "VERIFIED"
    else:
        assert result != "VERIFIED"


@pytest.mark.parametrize(
    "fault",
    [
        "undefined",
        "throw",
        "null_reply",
        "extra_key",
        "duplicate_key",
        "late_reply",
        "non_string",
        "malformed_count",
    ],
)
def test_nonobservations_never_prove_absence(monkeypatch, lab, fault):
    """P06 observed strict null. Undefined and unrelated replies never establish absence."""
    action = stub._send(recipient="absent")
    if fault == "undefined":
        monkeypatch.setattr(
            stub,
            "_STUB_JS",
            stub._STUB_JS.replace(
                "if (!account) { return null; }", "if (!account) { return undefined; }"
            ),
        )
    if fault == "non_string":
        _boxes(lab)["decoy"]["mails"] = [dict(subject=["secret-canary"])]

    def reply(js, t):
        if fault == "throw":
            raise RuntimeError("secret-canary")
        raw = lab.evaluate(js)
        if fault == "duplicate_key":
            return '{"reason":"unexpected",' + raw[1:]
        data = json.loads(raw)
        if fault == "extra_key":
            data["other"] = "secret-canary"
        if fault == "late_reply":
            data["binding"] = "0" * 64
        if fault == "malformed_count":
            data["matches"][0] = 1
        return None if fault == "null_reply" else json.dumps(data)

    sample = read_mail_census(
        reply, action, stub.SERVER, USERS, sequence=0, missing="absent"
    )
    assert not sample.complete and not sample.empty
    assert "secret-canary" not in json.dumps(asdict(sample))


@pytest.mark.parametrize(
    "delta",
    [
        {"sequence": False},
        {"sequence": -1},
        {"timeout": -1},
        {"accounts": ("user1", "user2", "USER1")},
        {"configured_sender": "decoy"},
        {"missing": "user1"},
        {"smtp_enabled": 0},
    ],
)
def test_invalid_scope_refuses_before_getter(delta):
    """Malformed census scope must never reach the transport."""
    opts = {"sequence": 0, "accounts": USERS, **delta}
    sample = read_mail_census(
        lambda js, t: pytest.fail("unadmitted read"), stub._send(), stub.SERVER, **opts
    )
    assert sample.reason == "invalid_scope"
