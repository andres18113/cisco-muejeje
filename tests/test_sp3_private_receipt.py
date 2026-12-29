"""Independent controls for the configured A1 lab. No Packet Tracer I/O."""

from itertools import product

import pytest

from packet_tracer_mcp.infrastructure.execution.mail_lab.qt import proof


def observations():
    """Fresh server copy before and after setup, gone after retrieval."""
    return {
        "save": (True, "empty"),
        "baseline": (True, "empty"),
        "fetched": (False, "exact"),
    }


def sample():
    """Build a synthetic client row with a separate direct mailbox reading."""
    return dict(
        Setup=dict(Stage="observed", Attempted=True, Returned=True, Released=True),
        Stage="complete",
        Empty=True,
        Clicked=True,
        Returned=True,
        Sender=True,
        Subject=True,
        Stable=True,
        Rows=1,
        Grids=1,
        Headers=0,
        Nodes=33,
        Buttons=7,
        Receive=1,
        Compose=1,
        Configure=1,
        Selections=1,
        Skipped=1,
        Columns=3,
        Labels=1,
        FromColumn=0,
        SubjectColumn=1,
        RowReads=4,
        Enabled=6,
        Save=0,
        SaveEnabled=0,
        ReceiveEnabled=1,
        SetupGroups=0,
        SetupButtons=0,
    )


def test_required_observations():
    """A missing field, extra private field or mistyped flag invalidates the record."""
    row = sample()
    assert proof.matches(row, observations())
    for key, value in row.items():
        assert not proof.matches(
            {k: v for k, v in row.items() if k != key}, observations()
        )
        assert not proof.matches(
            row | {key: 1 if type(value) is bool else False}, observations()
        )
    assert not proof.matches(row | {"raw": "private"}, observations())


@pytest.mark.parametrize(
    "field,value", [("Nodes", 381), ("Skipped", 26), ("Labels", 5), ("Buttons", 32)]
)
def test_ui_counters_fit_the_observed_tree(field, value):
    """Root, buttons, grid and skipped branches occupy different nodes."""
    assert proof.matches(sample() | {"Nodes": 380}, observations())
    assert not proof.matches(sample() | {field: value}, observations())


def test_each_endpoint_and_grid_check_is_required():
    """Missing, duplicate, stale and cross-account readings cannot establish receipt."""
    for key in ("Empty", "Clicked", "Returned", "Sender", "Subject", "Stable"):
        assert not proof.matches(sample() | {key: False}, observations())
    for key in ("Rows", "Grids", "Selections", "Receive", "ReceiveEnabled"):
        for value in (-1, 0, 2, 400):
            assert not proof.matches(sample() | {key: value}, observations())
    for key in ("Attempted", "Returned", "Released"):
        row = sample()
        row["Setup"][key] = False
        assert not proof.matches(row, observations())


@pytest.mark.parametrize("phase", ["save", "baseline", "fetched"])
def test_independent_mailbox_readings(phase):
    """A byte, a boolean and a missing measurement are distinct."""
    for present, state in product(
        (0, 1, True, False, None), ("unknown", "other", "exact", "empty")
    ):
        if phase == "fetched":
            expected = present is False and state == "exact"
        else:
            expected = present is True and state == "empty"
        assert (
            proof.matches(sample(), observations() | {phase: (present, state)})
            is expected
        )


def test_no_desktop_input_or_credential_access():
    """Keep the private mail reader out of the empty-PC worker and global desktop."""
    from pathlib import Path

    worker = Path(__file__).resolve().parents[1] / "scripts/sp3/private_qt/mail"
    files = ["MailSetup.cs", "MailProbe.cs"]
    source = "\n".join((worker / name).read_text() for name in files)
    entry = (worker.parent / "Workspace.ps1").read_text()
    for name in files:
        assert name not in entry
    for name in (
        "SetForegroundWindow",
        "SetCursorPos",
        "SwitchDesktop",
        "SendKeys",
        "SendInput",
        "PrintWindow",
        "FromPoint",
        "Clipboard",
        "GetWindowText",
        "getPassword",
        "SetValue",
    ):
        assert name not in source
    assert "IsPasswordProperty" in source
    assert "canProceed()" in source
    assert source.count(".Invoke();") == 2


def test_one_challenge_cannot_establish_delivery():
    """Require two independent copies on either side of UI cleanup."""
    import json

    from scripts.sp3.private_qt.mail.reader import decode_copy, exact_sequence

    key = "a" * 32
    good = dict(configured=True, count=1, binding=key, matched=True)
    assert decode_copy(json.dumps(good), key) == "exact"
    for fault in (
        dict(configured=False),
        dict(count=True),
        dict(count=2),
        dict(binding="b" * 32),
        dict(matched=False),
        dict(content="private"),
    ):
        assert decode_copy(json.dumps(good | fault), key) != "exact"
    assert decode_copy('{"count":1,' + json.dumps(good)[1:], key) == "unknown"
    for sequence in product(("empty", "exact", "unknown", "other"), repeat=6):
        samples = [(format(i, "032x"), state) for i, state in enumerate(sequence)]
        assert exact_sequence(samples) == (sequence == ("empty",) * 4 + ("exact",) * 2)
    valid = [
        (format(i, "032x"), state)
        for i, state in enumerate(["empty"] * 4 + ["exact"] * 2)
    ]
    assert not exact_sequence([*valid[:-1], valid[-2]])
    assert not exact_sequence([*valid, valid[-1]])


def test_only_expected_client_fields_leave_the_supervisor():
    """Serialize only public identities, the comparison marker and a challenge."""
    import json

    from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
    from packet_tracer_mcp.domain.enterprise.models.service_plan import (
        ConfigureEmailClient,
        SendMailMessage,
        ServicePhase,
        ServiceType,
        mail_message_text,
    )
    from scripts.sp3.private_qt.mail.reader import client_script

    lab = sp3a_fixture(1, "9.0.1.0858", "sp3-discovery-27")
    sender, recipient = (
        a for a in lab.service_plan.actions if isinstance(a, ConfigureEmailClient)
    )
    nonce = "f" * 32
    action = SendMailMessage(
        id="sp3b-" + nonce,
        nonce=nonce,
        message_ref="msg/" + nonce,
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
    args = (44, "e" * 32, lab.mail_host, lab.domain)
    script = client_script(*args, sender, recipient, action)
    config = json.loads(script.removeprefix("var c=").split(";", 1)[0])
    assert config["text"] == mail_message_text(nonce)
    assert [row["mail"] for row in config["rows"]] == [
        sender.mail_id,
        recipient.mail_id,
    ]
    assert all(
        set(row) == {"pc", "mail", "user", "display", "ip"} for row in config["rows"]
    )
    assert all(
        k not in script.lower()
        for k in ("password", "secret", "getmailipc", "registeripcevent")
    )
    with pytest.raises(ValueError):
        client_script(*args, recipient, sender, action)
    for field in (
        "id",
        "message_ref",
        "host_device_id",
        "service_id",
        "host_model",
        "secret_ref",
        "site_id",
        "phase",
        "service_type",
        "required_capability",
        "action_type",
        "operation",
    ):
        with pytest.raises(ValueError):
            client_script(
                *args, sender, recipient, action.model_copy(update={field: "foreign"})
            )


def test_observed_receipt_differs_from_the_ui_preview():
    """Anchor the two distinct criteria to their immutable native records."""
    import json
    from pathlib import Path

    folder = Path(__file__).parents[1] / "docs/reference/server-pt/evidence/sp3c"
    before = json.loads((folder / "discovery-26.json").read_text())
    after = json.loads((folder / "discovery-27.json").read_text())
    assert before["outcome"] == "INCONCLUSIVE" and before["ui"]["Body"] is False
    assert before["message_sha256"] != after["message_sha256"]
    assert after["client_message_receipt"] == after["outcome"] == "VERIFIED"
    assert after["client_observations"] == ["empty"] * 4 + ["exact"] * 2
    assert after["server_observations"] == ["empty"] + ["exact"] * 4 + ["empty"] * 2
    assert after["exact_client_fields"] == ["from", "rcpt", "subject", "content"]
    assert proof.matches(after["ui"], observations())
    assert all(
        after[k] == "VERIFIED"
        for k in ("native_exit", "lock_release", "desktop_cleanup", "local_restoration")
    )
