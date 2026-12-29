"""Private configured fixtures have exactly one read-only address pair each."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    SendMailMessage,
    ServicePhase,
    ServiceType,
    mail_message_text,
)
from scripts.sp3.private_qt.mail.reader import client_script, decode_copy

PAIRS = {
    "A1": ("user01", "user02"),
    "A2": ("user04", "user01"),
    "A3": ("user07", "user01"),
}
BINDING = "e" * 32
NONCE = "f" * 32


def _fixture(profile):
    lab = sp3a_fixture(int(profile[1]), "9.0.1.0858", "sp3-discovery-27")
    clients = {
        a.username: a
        for a in lab.service_plan.actions
        if isinstance(a, ConfigureEmailClient)
    }
    sender, recipient = (clients[name] for name in PAIRS[profile])
    action = SendMailMessage(
        id="sp3b-" + NONCE,
        nonce=NONCE,
        message_ref="msg/" + NONCE,
        phase=ServicePhase.MESSAGE,
        service_type=ServiceType.SMTP,
        sender_mail_id=sender.mail_id,
        recipient_mail_id=recipient.mail_id,
        recipient_username=recipient.username,
        smtp_server=sender.smtp_server,
        **sender.model_dump(
            include={
                "service_id",
                "host_device_id",
                "host_device_name",
                "host_model",
                "site_id",
                "required_capability",
                "secret_ref",
            }
        ),
    )
    return 44, BINDING, lab.mail_host, lab.domain, sender, recipient, action


def test_default_reader_is_byte_identical_to_the_pre_profile_reader():
    """Keep the exact serialized A1 script produced by the prior entry."""
    args = _fixture("A1")
    old = client_script(*args)
    assert (
        hashlib.sha256(old.encode()).hexdigest()
        == "24ff6b1a2b784e8e42c401ce2b918e9b05519838c3f312e8b4be54aa2ad40539"
    )
    assert client_script(*args, profile="A1") == old


@pytest.mark.parametrize(
    "profile", ["a1", "A1\n", "", None, 1, True, ["A1"], "A4", "A2", "A3"]
)
def test_refuse_foreign_or_open_ended_profile(profile):
    """Reject alternate spellings, unknown types and cross-profile reuse."""
    with pytest.raises(ValueError):
        client_script(*_fixture("A1"), profile=profile)


@pytest.mark.parametrize("profile", PAIRS)
@pytest.mark.parametrize("which", [4, 5])
@pytest.mark.parametrize(
    "field", ["site_id", "host_device_id", "host_device_name", "username"]
)
def test_refuse_consistent_but_different_identities(profile, which, field):
    """Even mutually consistent account and message edits cannot move a host."""
    args = list(_fixture(profile))
    change = {field: getattr(args[which], field) + "x"}
    if field == "username":
        change["mail_id"] = change[field] + "@" + args[3]
        other = (
            {"sender_mail_id": change["mail_id"]}
            if which == 4
            else {
                "recipient_username": change[field],
                "recipient_mail_id": change["mail_id"],
            }
        )
    else:
        other = change if which == 4 else {}
    args[which] = args[which].model_copy(update=change)
    args[6] = args[6].model_copy(update=other)
    with pytest.raises(ValueError):
        client_script(*args, profile=profile)


@pytest.mark.skipif(
    not shutil.which("node"), reason="Node is needed to execute PT source"
)
@pytest.mark.parametrize("profile", PAIRS)
def test_read_only_client_under_synthetic_pt(profile):
    """Run the generated JavaScript against independent mailbox and ownership faults."""
    args = _fixture(profile)
    script = client_script(*args, profile=profile)
    pid, binding, server, domain, sender, recipient, _ = args
    expected = {
        "pid": pid,
        "binding": binding,
        "domain": domain,
        "server": server,
        "text": mail_message_text(NONCE),
        "clients": [
            [a.host_device_name, a.username, a.mail_id, a.display_name, a.smtp_server]
            for a in (sender, recipient)
        ],
    }
    assert all(a.secret_ref not in script for a in (sender, recipient))
    result = subprocess.run(
        [
            "node",
            str(Path(__file__).parent / "fixtures" / "sp3" / "configured_reader.js"),
        ],
        input=json.dumps([script, expected]),
        text=True,
        capture_output=True,
        timeout=10,
        check=True,
    )
    observed = json.loads(result.stdout)
    state = {"empty": "empty", "exact": "exact", "extra": "other", "stale": "other"}
    assert set(observed) == state.keys() | {
        "exception",
        "partial",
        "pid",
        "user",
        "pop",
        "smtp",
        "disabled",
    }
    for case, raw in observed.items():
        assert set(json.loads(raw)) == {"binding", "configured", "count", "matched"}
        assert decode_copy(raw, binding) == state.get(case, "unknown"), case
        assert decode_copy(raw, "0" * 32) == "unknown"
