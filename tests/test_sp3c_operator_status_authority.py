"""Generate independent authority, witness and original-volume faults."""

from dataclasses import asdict, replace

import pytest
from test_sp3c_operator_status import SHA, SUBJECT
from test_sp3c_operator_status import recovered as recovered

from scripts.sp3_mail_operator import receipt_status as status


@pytest.mark.parametrize(
    "field",
    [
        "owner",
        "record",
        "session",
        "manifest",
        "message_ref",
        "sender_account",
        "recipient_account",
        "sender_name",
        "deployment_id",
        "configuration_run_id",
        "operation_id",
        "mode",
        "sender_device_id",
        "recipient_device_id",
        "resource",
        "pin",
    ],
)
def test_authority_rechecks_every_identity(recovered, field):
    """Malformed or replaced local bindings cannot request even a status ticket."""
    lab = recovered
    action = lab.operator.handle
    action(dict(action="hello", principal=SUBJECT, sha=SHA))
    action(dict(action="current", identity=status.LEDGER))
    data = dict(
        action="status",
        identity=status.LEDGER,
        resource=status.RESOURCE,
        grant=asdict(lab.grant),
        pin=lab.pin,
    )
    if field in data["grant"]:
        data["grant"][field] = "e" * 64
    elif field in data["grant"]["request"]:
        data["grant"]["request"][field] = "other"
    else:
        data[field] = "f" * 64
    with pytest.raises(ValueError):
        action(data)
    assert not tuple(lab.policy.iterdir())


@pytest.mark.parametrize(
    "action",
    [
        "initialize",
        "advance",
        "issue",
        "request",
        "approve",
        "save",
        "receive",
        "lookup",
        "complete",
    ],
)
def test_only_the_read_protocol_is_reachable(recovered, action):
    """There is no provisioning or legacy issuer dispatch through this parent."""
    op = recovered.operator
    op.handle(dict(action="hello", principal=SUBJECT, sha=SHA))
    seen = tuple(recovered.history.heads)
    with pytest.raises(ValueError):
        op.handle(dict(action=action, identity=status.LEDGER))
    assert seen == tuple(recovered.history.heads)
    assert not tuple(recovered.policy.iterdir())


@pytest.mark.parametrize(
    "change",
    ["lost", "duplicate", "size", "terminal", "hex", "identity", "history", "tip"],
)
def test_immutable_independent_history(recovered, change):
    """The old tip and all five different 32-byte heads are required."""
    lab = recovered
    heads = lab.history.heads
    if change == "lost":
        heads.pop()
    elif change == "duplicate":
        heads[-1] = heads[-2]
    elif change == "size":
        heads[-1] = heads[-1][:-1]
    elif change == "terminal":
        heads[0] = bytes(32)
    elif change == "hex":
        lab.receipt = replace(lab.receipt, seal=heads[0].hex())
    elif change == "identity":
        lab.history.tip = ""
    else:

        def change_history(_):
            if change == "history":
                heads[-1] = bytes(32)
            else:
                lab.history.tip = "1" * 40

        lab.fault = change_history
    with pytest.raises((ValueError, OSError, ExceptionGroup)):
        lab.run()
    assert not tuple(lab.policy.iterdir())
    assert lab.operator.phase != "complete"


@pytest.mark.parametrize(
    "field", ["seal", "observation", "digest", "reference", "record"]
)
def test_public_pins_survive_even_a_well_formed_sdk_response(recovered, field):
    """A fresh host must still reject a different campaign or receipt."""
    lab = recovered
    lab.receipt = replace(lab.receipt, **{field: "7" * 64})
    with pytest.raises((ValueError, OSError, ExceptionGroup)):
        lab.run()
    assert not tuple(lab.policy.iterdir()) and lab.operator.phase != "complete"


@pytest.mark.parametrize(
    "name", ["mail-operations.sqlite3", "mail-operations.pin", "grant"]
)
@pytest.mark.parametrize("fault", ["absent", "copy", "alias", "changed"])
def test_no_replacement_or_reinitialization(recovered, name, fault):
    """A copied volume, unsupported links or changed bytes are never repaired."""
    lab = recovered
    file = lab.storage / (name if name != "grant" else lab.pin + ".json")
    if fault == "changed":
        file.write_bytes(file.read_bytes() + b"x")
    else:
        original = file.replace(lab.storage.parent / "original")
        if fault == "copy":
            if name == "grant":
                # The grant identity is its exact digest. Multiple possible grants
                # must nevertheless be refused before selecting a file.
                (lab.storage / ("f" * 64 + ".json")).write_bytes(original.read_bytes())
            file.write_bytes(original.read_bytes())
        elif fault == "alias":
            file.hardlink_to(original)
    with pytest.raises((ValueError, OSError)):
        lab.run()
    assert not lab.tokens and not tuple(lab.policy.iterdir())
    if fault == "absent":
        assert not file.exists()


@pytest.mark.parametrize("field", ["sha", "principal", "extra"])
def test_no_ticket_for_a_foreign_operator_or_revision(recovered, field):
    """The private pipe starts with an exact checkout and original login."""
    op = recovered.operator
    request = dict(action="hello", principal=SUBJECT, sha=SHA)
    with pytest.raises(ValueError):
        op.handle(request | {field: "c" * 64})
    assert not tuple(recovered.policy.iterdir())


def _status(lab):
    return dict(
        action="status",
        identity=status.LEDGER,
        resource=status.RESOURCE,
        grant=asdict(lab.grant),
        pin=lab.pin,
    )


def _bind(lab):
    op = lab.operator
    op.handle(dict(action="hello", principal=SUBJECT, sha=SHA))
    op.handle(dict(action="current", identity=status.LEDGER))
    return op


@pytest.mark.parametrize(
    "action", ["status", "initialize", "advance", "issue", "request", "approve"]
)
def test_read_access_cannot_rotate_or_widen(recovered, action):
    """A repeated or foreign request consumes and revokes the transient access."""
    op = _bind(recovered)
    grant = _status(recovered)
    op.handle(grant)
    with pytest.raises(ValueError):
        op.handle(grant | dict(action=action))
    assert op.phase == "blocked" and not tuple(recovered.policy.iterdir())
    with pytest.raises(ValueError):
        op.handle(grant)


@pytest.mark.parametrize("count,final", [(0, True), (1, True), (2, False)])
def test_no_completed_parent_without_witnessed_reads(recovered, count, final):
    """Knowing the public digest alone cannot complete an abandoned worker."""
    op = _bind(recovered)
    op.handle(_status(recovered))
    for _ in range(count):
        op.handle(dict(action="current", identity=status.LEDGER))
    op.handle(dict(action="revoke", identity=status.LEDGER))
    if final:
        op.handle(dict(action="current", identity=status.LEDGER))
    with pytest.raises(ValueError):
        op.handle(
            dict(
                action="complete",
                identity=status.LEDGER,
                digest=recovered.receipt.digest,
            )
        )
    assert not tuple(recovered.policy.iterdir())


def test_worker_witness_refuses_writes_before_contact(recovered):
    """Even an erroneous store transition cannot reach a remote writer."""
    witness = status._ReadHead(recovered.receipt)
    with pytest.raises(ValueError):
        witness.initialize(status.LEDGER, bytes(32))
    with pytest.raises(ValueError):
        witness.advance(status.LEDGER, bytes(32), bytes(32))
    assert not recovered.actions


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_hot_or_unfinished_storage_is_never_recovered_implicitly(recovered, suffix):
    """A sidecar is a retention signal and must survive untouched."""
    extra = recovered.storage / ("mail-operations.sqlite3" + suffix)
    extra.write_bytes(b"pending")
    with pytest.raises(ValueError):
        recovered.run()
    assert extra.read_bytes() == b"pending"
    assert not recovered.tokens


@pytest.mark.parametrize("selector", ["sha", "root", "source", "dirty"])
def test_wrong_source_does_not_start_a_process(monkeypatch, selector, tmp_path):
    """Only the current local interpreter and the selected clean SHA may continue."""
    import sys

    monkeypatch.setattr(
        status.subprocess,
        "check_output",
        lambda args, **kw: (
            ("0" * 40 if selector == "sha" else SHA)
            if "rev-parse" in args
            else (b"changed" if selector == "dirty" else b"")
        ),
    )
    if selector == "root":
        monkeypatch.chdir(tmp_path)
    elif selector == "source":
        monkeypatch.setattr(sys, "executable", str(tmp_path / "foreign"))
    with pytest.raises(ValueError):
        status.check_source(SHA)


def test_sid_binding_requires_one_windows_principal(monkeypatch, tmp_path):
    """Bind the checked Windows identity in the same namespace as the retired host."""
    from hashlib import sha256

    line = b'"synthetic","S-1-5-21-100"'
    whoami = tmp_path / "whoami.exe"

    def reply(args, **kwargs):
        assert args == [str(whoami), "/user", "/fo", "csv", "/nh"]
        return line

    monkeypatch.setattr(status.subprocess, "check_output", reply)
    assert (
        status.principal(whoami) == sha256(b"SP3B6C-operator/S-1-5-21-100").hexdigest()
    )
    for malformed in (b"", line + b"\n" + line, b'"operator","S-1-5--100"'):
        line = malformed
        with pytest.raises(ValueError):
            status.principal(whoami)


@pytest.mark.parametrize("fault", ["none", "duplicate", "lost", "cancelled", "exit"])
def test_private_child_protocol_drains_and_revokes(recovered, monkeypatch, fault):
    """A missing pipe response, ambiguous field or child failure cannot retain access."""
    import asyncio
    import json
    from types import SimpleNamespace

    from scripts.sp3_mail_operator import receipt_status_parent as parent

    lab = recovered
    current = dict(action="current", identity=status.LEDGER)
    messages = [
        dict(action="hello", principal=SUBJECT, sha=SHA),
        current,
        _status(lab),
        current,
        current,
        dict(action="revoke", identity=status.LEDGER),
        current,
        dict(action="complete", identity=status.LEDGER, digest=lab.receipt.digest),
    ]
    responses = []
    closed = []

    async def readline():
        if len(responses) == 3:
            assert (lab.policy / "mail-access.json").is_file()
            if fault == "lost":
                return b""
            if fault == "cancelled":
                raise asyncio.CancelledError
            if fault == "duplicate":
                return b'@mail:{"action":"current","action":"current"}\n'
        if not messages:
            return b""
        return b"@mail:" + json.dumps(messages.pop(0)).encode() + b"\n"

    async def wait():
        return int(fault == "exit")

    async def launch(*args, **kwargs):
        command = args[-1]
        assert "scripts.sp3_mail_operator.receipt_status " + SHA in command
        assert "PacketTracer" not in command and "Get-Process" not in command
        assert kwargs["stdin"] == kwargs["stdout"] == asyncio.subprocess.PIPE
        assert kwargs["stderr"] == asyncio.subprocess.DEVNULL
        return SimpleNamespace(
            stdin=SimpleNamespace(
                write=responses.append,
                close=lambda: closed.append(True),
                drain=lambda: asyncio.sleep(0),
            ),
            stdout=SimpleNamespace(readline=readline),
            returncode=None,
            wait=wait,
        )

    monkeypatch.setattr(parent.asyncio, "create_subprocess_exec", launch)
    if fault == "none":
        asyncio.run(parent._supervise(SHA, lab.operator))
        assert lab.operator.phase == "complete" and not messages
    else:
        with pytest.raises((ValueError, asyncio.CancelledError)):
            asyncio.run(parent._supervise(SHA, lab.operator))
    assert closed == [True] and not tuple(lab.policy.iterdir())
    assert sum("token" in json.loads(line) for line in responses) == 1


def test_parent_rejects_a_non_linux_controller(monkeypatch):
    """Windows hosts run only the reader and cannot become their own issuer."""
    from types import SimpleNamespace

    from scripts.sp3_mail_operator import receipt_status_parent as parent

    monkeypatch.setattr(parent, "sys", SimpleNamespace(platform="win32"))
    with pytest.raises(ValueError, match="WSL"):
        parent.main()


@pytest.mark.parametrize("changed", ["accounts", "name", "reverse", "owner", "setup"])
def test_recomputed_grant_pins_do_not_establish_a_new_pair(recovered, changed):
    """Check sender, recipient and operator independently of the grant digests."""
    import hashlib
    import json

    from packet_tracer_mcp.application.use_cases.mail_submission import (
        mail_operation_keys,
    )

    original = recovered.grant
    choices = {
        "accounts": replace(
            original,
            sender_account=original.recipient_account,
            recipient_account=original.sender_account,
        ),
        "name": replace(original, sender_name="HQ-DEFAULT-PC-02"),
        "reverse": replace(
            original,
            request=replace(
                original.request,
                sender_device_id=original.request.recipient_device_id,
                recipient_device_id=original.request.sender_device_id,
            ),
        ),
        "owner": replace(original, owner="a" * 64),
        "setup": replace(original, record="0" * 64),
    }
    grant = choices[changed]
    assert grant.valid()
    raw = json.dumps(asdict(grant), sort_keys=True, separators=(",", ":")).encode()
    pin = hashlib.sha256(raw).hexdigest()
    message = json.dumps(["mail-reference", mail_operation_keys(grant)[2]]).encode()
    altered = replace(recovered.receipt, reference=hashlib.sha256(message).hexdigest())
    with pytest.raises(ValueError):
        altered.check_grant(grant, pin, SUBJECT)


@pytest.mark.parametrize("fault", ["scope", "right", "expiry", "grant"])
def test_worker_denies_a_broader_or_replaced_ticket(recovered, monkeypatch, fault):
    """Do not start the HTTPS service under any unexpected approval."""
    import json
    import time

    lab = recovered
    handle = lab.operator.handle

    def change_ticket(message):
        reply = handle(message)
        if message["action"] == "status":
            path = lab.policy / "mail-access.json"
            original = json.loads(path.read_text())
            changed = {
                "scope": dict(scopes=["mail:status", "mail:observe"]),
                "right": dict(permissions=["status", "request"]),
                "expiry": dict(expires_at=int(time.time()) + 3600),
                "grant": dict(grant="c" * 64),
            }[fault]
            path.chmod(0o600)
            path.write_text(json.dumps(original | changed))
        return reply

    monkeypatch.setattr(lab.operator, "handle", change_ticket)
    with pytest.raises(ValueError):
        lab.run()
    assert not lab.calls and not tuple(lab.policy.iterdir())
    assert lab.operator.phase == "revoked"


def test_modified_public_summary_never_selects_another_operation(monkeypatch, tmp_path):
    """A public proof is bound to its exact reviewed bytes before parsing."""
    substitute = tmp_path / "changed.json"
    substitute.write_bytes(status._SUMMARY.read_bytes() + b" ")
    monkeypatch.setattr(status, "_SUMMARY", substitute)
    with pytest.raises(ValueError):
        status.load_receipt()
