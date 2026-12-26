"""A retired A1 deployment can issue only a narrowly bound lookup."""

import hashlib
import json
import os
from dataclasses import asdict
from uuid import uuid4

import pytest

from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)


@pytest.mark.skipif(os.name != "posix", reason="WSL issuer only")
def test_recovery_permissions(tmp_path, monkeypatch):
    """Reject changed private state, rotation into send rights and witness writes."""
    from scripts.sp3_mail_operator import issuer

    subject = "a" * 64
    resource = "https://127.0.0.1:44961/mcp"
    monkeypatch.setattr(issuer, "principal", lambda: subject)
    op = issuer.Operator(tmp_path, "status", "f" * 40)
    monkeypatch.setattr(issuer.subprocess, "check_output", lambda *a, **kw: "local")
    op.handle(dict(action="hello", principal=subject, sha=op.sha))
    request = MailRequest(
        "qualification/sp3b6c-a1-01",
        "setup",
        str(uuid4()),
        "endpoint/hq/default/user_pc/001",
        "endpoint/hq/default/user_pc/002",
        "dispatch_and_observe",
    )
    grant = AccountGrant(
        request,
        mail_owner(issuer.ISSUER, resource, subject, issuer.CLIENT),
        "1" * 64,
        "2" * 64,
        "3" * 64,
        "HQ-DEFAULT-PC-01",
        "msg/" + "4" * 32,
        "5" * 64,
        "6" * 64,
    )
    fields = asdict(grant)

    def issue(**changes):
        record = fields | changes
        pin = hashlib.sha256(
            json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return op.handle(
            dict(
                action="issue",
                identity=issuer.IDENTITY,
                resource=resource,
                grant=record,
                pin=pin,
            )
        )

    with pytest.raises(ValueError):
        issue()
    op.operation = request.operation_id
    binding = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    op.reference = hashlib.sha256(
        json.dumps(["mail-reference", binding]).encode()
    ).hexdigest()
    for field in (
        "session",
        "record",
        "manifest",
        "recipient_account",
        "sender_account",
    ):
        with pytest.raises(ValueError):
            issue(**{field: "b" * 64})
        assert not op.file.exists()
    token = issue()["token"]
    access = json.loads(op.file.read_bytes())
    assert access["permissions"] == ["status"]
    assert access["scopes"] == ["mail:status"]
    assert token not in op.file.read_text()
    for action in ("advance", "initialize"):
        with pytest.raises(ValueError):
            op.handle(dict(action=action, identity=issuer.IDENTITY))
    op.handle(dict(action="revoke", identity=issuer.IDENTITY))
    assert not op.file.exists()
    with pytest.raises(ValueError):
        issue()
