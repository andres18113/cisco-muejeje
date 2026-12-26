"""Replay the POP3-off experiment. No credentials, live operations or catalog grants."""

import hashlib
import json
from pathlib import Path
from uuid import UUID

import pytest

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.application.use_cases.monitor_server_mail import (
    MailboxScope,
    monitor_server_mail,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    SendMailMessage,
    mail_message_text,
)
from packet_tracer_mcp.domain.enterprise.services.mail_census import (
    MailCensus,
    ServerMailCensus,
)

ARCHIVE = (
    Path(__file__).resolve().parents[1]
    / "docs/reference/server-pt/evidence/sp3b4/sp3b4-a1-01.json"
)
SEAL = "931c0b95ed0fdc3a09c3a45dcfb1fe225a84e5b8255991015a1be5903d32ecb0"
SOURCE = "b2a2bb3a42564af6698a0f20fad66ae467a4bacf"
TREE = "682e157fc52ddd228c2e25639b98a0bb21799db9"
KIT = "36db747a13c60427a4b30b858b9fe122ab9c2f4f887b8cf30338963a88be0d63"


B5_ARCHIVE = ARCHIVE.parents[1] / "sp3b5" / "sp3b5-a1-01.json"
B5_SEAL = "b35ed03f81687bdfbd7b40d4327d6d73e813787e49e295fb199a5d7ab01ea453"
B5_SOURCE = "050f6498b82219d173213ad2e0f6fb5e41ce6024"
B5_TREE = "5e713c45caf9a438c8175efba5f3da86726143a1"
B5_KIT = "0d620d770a628572dde497426c2ff8a193f8f6e3b4062d48d1a1a4b795321a48"


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _read(archive=ARCHIVE, seal=SEAL, source=SOURCE, tree=TREE, kit=KIT):
    data = archive.read_bytes()
    assert _digest(data) == seal
    bundle = json.loads(data)
    rows = bundle["native"]
    files = {
        name: digest for digest, name in (line.split() for line in bundle["manifest"])
    }
    assert len(files) == len(bundle["manifest"])
    for key, value in rows.items():
        raw = json.dumps(value, sort_keys=True, indent=2).replace("\n", "\r\n")
        assert _digest(raw.encode()) == files[key + ".json"], key
    if archive == B5_ARCHIVE:
        assert "verification.json" in files and "verification" not in rows
        proof = bundle["verification_projection"]
        assert "principal" not in proof
        assert rows["opening"]["review_sha256"] == proof["review_sha256"]
    else:
        proof = rows["verification"]
    assert (
        _digest(
            json.dumps(proof["files"], sort_keys=True, separators=(",", ":")).encode()
        )
        == kit
    )
    assert proof["scope"] == archive.stem.upper()
    for stage in ("opening", "closing"):
        assert rows[stage]["source_sha"] == proof["sha"] == source
        assert rows[stage]["source_tree"] == proof["tree"] == tree
        assert rows[stage]["attempt_id"] == _digest(proof["scope"].encode())[:32]
    return rows, files, bundle["product_projection"]


def _qualified(rows):
    closing = rows["closing"]
    assert closing["outcome"] == "VERIFIED" and closing["retired"] is True
    assert not closing["release_findings"] and not any(closing["exit_census"].values())
    assert 0 < closing["elapsed_seconds"] <= rows["opening"]["max_seconds"]
    assert rows["lab-result"]["restored"] is True
    for i in (1, 2):
        assert rows[f"restored-{i}"] == dict(realtime=True, baseline_matches=True)
    challenges = set()
    for key in ("disable", "before", "dispatch", "after"):
        flags = rows["flags-" + key]
        assert flags["status"] == "VERIFIED"
        obs = flags["observed"]
        assert obs["server"] == rows["order"]["server"]
        assert obs["domain"] == rows["observed-0"]["expected_domain"]
        assert obs["smtp"] is True and obs["pop"] is False
        challenges.add(obs["challenge"])
    assert len(challenges) == 4


@pytest.mark.parametrize(
    "fault", ["after", "dispatch", "retirement", "restore", "lock"]
)
def test_delivery_alone_cannot_qualify_listener_independence(fault):
    """A positive delivery record still needs the flag and retirement evidence."""
    rows, _, _ = _read()
    assert rows["delivery"]["status"] == "VERIFIED"
    if fault == "retirement":
        rows["closing"]["retired"] = False
    elif fault == "restore":
        rows["restored-2"]["baseline_matches"] = False
    elif fault == "lock":
        rows["closing"]["exit_census"]["campaign_lock_present"] = True
    else:
        rows["flags-" + fault]["observed"]["pop"] = True
    with pytest.raises(AssertionError):
        _qualified(rows)


def _sample(cls, row):
    return cls(
        **{**row, **{k: tuple(row[k]) for k in ("accounts", "matches", "counts")}}
    )


@pytest.mark.parametrize(
    ("archive", "seal", "source", "tree", "kit"),
    [
        (ARCHIVE, SEAL, SOURCE, TREE, KIT),
        (B5_ARCHIVE, B5_SEAL, B5_SOURCE, B5_TREE, B5_KIT),
    ],
    ids=["sp3b4", "sp3b5"],
)
def test_exact_copy_after_paired_setup_with_pop3_disabled(
    archive, seal, source, tree, kit
):
    """Verify setup, one reserved request, independent copy, flags and closure."""
    rows, files, public = _read(archive, seal, source, tree, kit)
    _qualified(rows)
    order = rows["order"]
    f = sp3a_fixture(1, "9.0.1.0858", archive.stem)
    assert order["scope"] == archive.stem.upper()
    assert order["source"] == source and order["tree"] == tree
    assert order["configuration_run_id"] == public["run_id"]
    assert order["deployment_id"] == public["deployment_id"] == f.manifest.deployment_id
    assert order["channel"] == public["transport"] == "http"
    assert order["build"] == public["packet_tracer_version"] == "9.0.1.0858"
    assert public["handler"] == "pt_apply_enterprise_services"
    assert public["template_sha256"] == _digest(f.intent_json.encode())
    assert public["record_sha256"] == rows["durable"]["record_sha256"]
    assert public["service_semantic_hash"] == f.service_plan.semantic_hash
    assert len(public["checks"]) == 4 and all(
        c["fresh_evidence"] and c["status"] == "verified" for c in public["checks"]
    )
    assert all(k in rows for k in order["depends_on"])
    for key in ("observed-0", "observed-1"):
        assert all(rows[key][k] is True for k in ("smtp", "pop", "all_empty", "domain"))
    assert rows["forwarding-50"]["forwarding"]["admitted"] is True
    clients = {
        a.host_device_name: a
        for a in f.service_plan.actions
        if isinstance(a, ConfigureEmailClient)
    }
    sender, recipient = (clients[n] for n in f.clients)
    action = SendMailMessage.model_validate(
        dict(**order["action"], secret_ref=sender.secret_ref)
    )
    assert (
        action.host_device_name == sender.host_device_name
        and order["recipient_pc"] == recipient.host_device_name
    )
    assert (
        action.sender_mail_id == sender.mail_id
        and action.recipient_mail_id == recipient.mail_id
    )
    assert action.smtp_server == sender.smtp_server
    assert (
        order["subject_sha256"]
        == order["body_sha256"]
        == _digest(mail_message_text(action.nonce).encode())
    )
    scope = MailboxScope(
        _digest(json.dumps(order, sort_keys=True).encode()),
        f.mail_host,
        (sender.username, recipient.username),
    )
    assert (
        order["server"] == scope.server_name
        and tuple(order["accounts"]) == scope.accounts
    )
    pc = _sample(MailCensus, rows["pc-baseline"])
    assert pc.empty and pc.binding == pc.operation_binding(action)
    digest = _digest(
        json.dumps(
            [order["build"], order["channel"], order["deployment_id"], pc.binding]
        ).encode()
    )
    reservation = _digest(json.dumps(dict(binding=digest)).encode())
    owner = _digest(action.host_device_name.casefold().encode())
    assert (
        files["message-" + action.nonce + ".json"]
        == files["sender-" + owner + ".json"]
        == reservation
    )
    dispatch = rows["dispatch"]
    assert (
        dispatch["requests"]
        == rows["lab-result"]["send_attempts"]
        == [
            dict(
                sender_pc=action.host_device_name,
                nonce=action.nonce,
                operation=action.id,
                message_ref=action.message_ref,
            )
        ]
    )
    receipt = dispatch["receipt"]
    assert receipt["status"] == "VERIFIED"
    assert all(
        receipt[k] is True
        for k in ("channel_accepted", "attempted", "correlated", "returned")
    )
    delivery = rows["delivery"]
    assert delivery["operation"] == action.id
    assert dispatch["scope_digest"] == delivery["scope_digest"] == scope.digest
    first, second = delivery["seconds_from_submission"]
    assert dispatch["seconds"] < first < second <= 40
    result = monitor_server_mail(
        action,
        lambda seq, _: _sample(ServerMailCensus, rows[f"server-{seq}"]),
        scope=scope,
        baseline=_sample(ServerMailCensus, rows["server-0"]),
        deadline=40,
        clock=lambda: 0,
        wait=lambda _: None,
        cancelled=lambda: False,
    )
    assert result.status == delivery["copy"] == "VERIFIED"
    assert result.reason == delivery["reason"] == "two_exact_samples"
    assert len(result.samples) == delivery["accepted_samples"] == 3
    assert all(s.counts == s.matches == (0, 1) for s in result.samples[1:])
    assert result.delivery(dispatch_verified=True) == delivery["status"] == "VERIFIED"
    assert result.delivery(dispatch_verified=False) == "UNKNOWN"
    assert (
        delivery["authentication"] == "UNKNOWN"
        and delivery["client_receipt"] == "UNOBSERVABLE"
    )


def _authorization(rows):
    auth, order = rows["authorization"], rows["order"]
    operation = order["operation_id"]
    assert str(UUID(operation, version=4)) == operation == auth["operation_id"]
    assert (
        auth["record_sha256"]
        == order["record_sha256"]
        == rows["durable"]["record_sha256"]
    )
    assert (
        auth["session_digest"]
        == order["session_digest"]
        == rows["started"]["session_digest"]
    )
    assert auth["foreign"] == auth["hidden"] == auth["changed"] == "BLOCKED"
    assert auth["additional_calls"] == 0
    assert (
        auth["settled"]
        == auth["replay"]
        == auth["status"]
        == {
            "dispatch": "VERIFIED",
            "copy": "VERIFIED",
            "delivery": "VERIFIED",
        }
    )


@pytest.mark.parametrize(
    "field",
    [
        "operation_id",
        "record_sha256",
        "session_digest",
        "foreign",
        "hidden",
        "changed",
        "additional_calls",
        "settled",
        "replay",
        "status",
    ],
)
def test_sp3b5_durable_replay_requires_original_grant_and_no_bridge_use(field):
    """Reject any drift in scope, refusal, settled results or bridge count."""
    rows, _, _ = _read(B5_ARCHIVE, B5_SEAL, B5_SOURCE, B5_TREE, B5_KIT)
    _authorization(rows)
    rows["authorization"][field] = 1
    with pytest.raises(AssertionError):
        _authorization(rows)
