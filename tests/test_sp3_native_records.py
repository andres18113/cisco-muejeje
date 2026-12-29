"""Replay the sealed native observation extracts without access to Packet Tracer."""

import hashlib
import json
from datetime import datetime
from itertools import combinations
from pathlib import Path

import pytest

from packet_tracer_mcp.domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceObservation,
    physical_workspace_restoration_matches,
)
from packet_tracer_mcp.domain.enterprise.services.mail_qualification import (
    assess_mail_attempt,
)

_ROOT = (
    Path(__file__).resolve().parents[1]
    / "docs/reference/server-pt/evidence/sp3-controls"
)
_SEALS = {
    "p01": "533a96af148832e360efdf9a4e50c001c115426e097556ccc5db425ebcbf20ea",
    "p04": "20b96418441a60e81cb7853ad6d9ce97c31b5ba55f3afde1a5ab85285ae218aa",
    "p05": "d61ea7a2dc8e0b43713109d43fd722237fdf449f5e3faaf3050418c9fcb44a1b",
    "p06": "7847772da95cf7917686ef643ab7730baf0bb0970d0e19f0a7fa0d0be9a7e783",
    "p07": "0faddf9b41823801b7f85b387aa639a8a69a3ae4487be14490e11de06bf6401f",
    "c03": "8c565c0eb0e7ba2ec7a783db50dff1e60ae6bc8146c1acbfe37dfbff2a98d45d",
}


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _bundle(label):
    return json.loads((_ROOT / f"{label}.json").read_bytes())


def _read(label):
    return _verify(label, _bundle(label))


def _verify(label, bundle):
    lines = bundle["manifest"]
    assert _digest(("\n".join(lines) + "\n").encode()) == _SEALS[label]
    members = {}
    for line in lines:
        digest, path = line.split("  ", 1)
        assert path not in members
        members[path] = digest
    records = bundle["native"]

    def verify_payload(phase, payload):
        # Reconstruct the exact byte stream emitted by the Windows recorder.
        raw = json.dumps(payload, sort_keys=True, indent=2).replace("\n", "\r\n")
        assert _digest(raw.encode()) == members[f"native/{phase}.json"], phase

    for phase, payload in records.items():
        verify_payload(phase, payload)
    if label == "c03":
        for case in records["web-summary"]["cases"]:
            verify_payload(case["label"] + "-result", case["result"])
    opening, closing = records["opening"], records["closing"]
    mail = label != "c03"
    scope = ("SP3-MAIL-" if mail else "SP4-WEB-") + label.upper()
    target = "mail" if mail else "web"
    assert opening["target"] == target
    assert opening["authorization"] == f"{scope}/{target}/{opening['source_sha']}"
    assert (
        opening["attempt_id"] == closing["attempt_id"] == _digest(scope.encode())[:32]
    )
    assert opening["source_sha"] == closing["source_sha"]
    assert opening["source_tree"] == closing["source_tree"]
    assert records["environment"] == dict(
        build="9.0.1.0858", channel="http" if mail else "file", authenticated_poll=mail
    )
    assert records["finished"]["restored"] is True
    baseline = PhysicalWorkspaceObservation.model_validate(records["baseline"])
    assert baseline.observed and not baseline.semantic_devices and not baseline.links
    for phase in ("restored-1", "restored-2"):
        state = records[phase]
        workspace = PhysicalWorkspaceObservation.model_validate(state["workspace"])
        assert state["realtime"] is True
        assert physical_workspace_restoration_matches(baseline, workspace)
    assert closing["exit_census"] == dict(
        pending=[], processes=[], campaign_lock_present=False, error=""
    )
    completed = label not in {"p06", "p07"}
    assert closing["outcome"] == ("completed" if completed else "stopped")
    assert closing["release_findings"] == []
    assert records["finished"]["observed"] is completed
    assert records["lab-result"]["measurement"] is completed
    assert records["lab-result"]["cleanup"] is True
    return records


@pytest.mark.parametrize(
    "label,smtp,pop,delivered,retrieved,disposition",
    [
        ("p01", 2, None, True, True, "end_to_end_observed"),
        ("p04", 11, None, False, False, "explicit_non_success"),
        ("p05", 2, 9, True, False, "explicit_non_success"),
        ("p06", 2, None, False, False, "inconclusive"),
    ],
)
def test_sealed_mail_control(label, smtp, pop, delivered, retrieved, disposition):
    """Separate observed delivery and retrieval from SMTP and generic error codes."""
    records = _read(label)
    # The controller records the intended fault. Only native rows can prove
    # the resulting observations. Never retain or read back a password.
    modes = {
        "p04": "smtp_bad_password",
        "p05": "pop3_bad_password",
        "p06": "missing_recipient",
    }
    assert records["summary"].get("mode") == modes.get(label)
    assert records["summary"]["release_verified"] is False
    phases = {
        key: row
        for key, row in records.items()
        if key in {"setup", "observe", "send", "fetch", "release"}
        or key.startswith(("smtp-", "pop-"))
    }
    grade = assess_mail_attempt(phases)
    assert grade.configuration_observed
    assert grade.recipient_absent is (label == "p06")
    assert grade.smtp_code == smtp and grade.pop3_code == pop
    assert grade.smtp_acknowledged is (smtp == 2)
    assert grade.delivered is delivered and grade.retrieved is retrieved
    assert grade.disposition == disposition
    for row in phases.values():
        if "client" in row:
            assert row["client"] == dict(read=True, count=0, match=False)
    registrations, attempts = (3, 2) if "fetch" in records else (1, 1)
    assert records["observe"]["registered"] == registrations
    assert records["release"]["inert"] == registrations
    assert records["release"]["release_attempts"] == attempts
    if label == "p01":
        assert records["summary"]["client_match"] is False
        event = records["pop-00"]["events"][1]
        assert event["received"] is True and event["fields"]["dest"] is False
        assert records["fetch"]["server"]["match"] is True
        assert records["pop-00"]["server"]["count"] == 0
    elif label == "p05":
        assert records["pop-00"]["server"] == records["fetch"]["server"]
        assert records["pop-00"]["events"][1]["error"] is True
    else:
        assert "fetch" not in records and "pop-00" not in records
        if label == "p04":
            assert records["smtp-00"]["server"]["count"] == 0
        else:
            assert grade.cause == "recipient_absent"
            assert "server" not in records["smtp-00"]


def test_cross_attempt_splices_cannot_reach_the_private_grader():
    """Reject every nonempty subset of differing P01 rows inserted into P05."""
    source = _read("p01")
    target = _bundle("p05")
    different = [
        k
        for k in ("setup", "observe", "send", "smtp-00", "fetch", "pop-00", "release")
        if source[k] != target["native"][k]
    ]
    assert {"pop-00", "release"} <= set(different)
    for size in range(1, len(different) + 1):
        for subset in combinations(different, size):
            native = {**target["native"], **{k: source[k] for k in subset}}
            with pytest.raises(AssertionError, match="^(" + "|".join(subset) + r")\b"):
                _verify("p05", {**target, "native": native})


def test_sealed_listener_free_window_never_exposes_the_message_on_the_pc():
    """P07 measured server delivery followed by 16 empty independent PC reads."""
    r = _read("p07")
    assert r["opening"]["source_sha"] == "f2353d6d22608cd2174b1aa9fe9b885ecffed9bc"
    start = datetime.fromisoformat(r["opening"]["opened_at_utc"])
    end = datetime.fromisoformat(r["closing"]["closed_at_utc"])
    assert 0 < (end - start).total_seconds() <= r["opening"]["max_seconds"]
    assert r["summary"]["status"] == "UNOBSERVABLE"
    polls = [f"pop-{i:02d}" for i in range(16)]
    assert {k for k in r if k.startswith("pop-")} == set(polls)
    assert r[polls[-1]]["ms"] - r[polls[0]]["ms"] >= 30_000
    previous = -1
    for phase in ["setup", "send", "smtp-00", "fetch", *polls]:
        row = r[phase]
        assert type(row["ms"]) is int and row["ms"] > previous
        previous = row["ms"]
        assert all(
            row[k] is True
            for k in (
                "ok",
                "owner",
                "smtp",
                "pop",
                "domain",
                "a",
                "b",
                "sender",
                "recipient",
            )
        )
        assert row.get("attempted", False) is (phase in {"send", "fetch"})
        assert row["client"] == dict(read=True, count=0, match=False)
        if phase in {"smtp-00", "fetch"}:
            assert row["server"]["count"] == 1
            assert all(
                row["server"][k] is True
                for k in (
                    "read",
                    "match",
                    "from",
                    "rcpt",
                    "subject",
                    "body",
                    "contains",
                )
            )
        else:
            assert row["server"] == dict(read=True, count=0, match=False)


def test_sealed_client_controls_before_and_after_http_shutdown():
    """HTTPS retrieved the marker while HTTP was off. A timeout stays inconclusive."""
    rows = _read("c03")
    summary = rows["web-summary"]
    assert summary["completed"] and not summary["verified"]
    assert rows["web-initial"]["http"] is True
    assert rows["web-initial"]["https"] is True
    for label in ("web-http-off-state", "web-https-after-check", "web-http-off-check"):
        state = rows[label]
        assert state["http"] is False and state["https"] is True and state["ok"] is True
        assert state["addresses"][summary["server"]] == summary["address"]
    cases = summary["cases"]
    assert [case["label"] for case in cases] == [
        "web-http-before",
        "web-https-before",
        "web-https-after",
        "web-http-off",
    ]
    for case, mode in zip(cases, ("http", "https", "https", "http"), strict=True):
        result = case["result"]
        obs = result["observed"]
        assert case["enabled"] is (case["label"] != "web-http-off")
        assert obs["selected_url_is_input"] is True
        assert obs["client_mode"] == mode and obs["client_mode_type"] == "boolean"
        assert obs["selected_url"] == f"{mode}://{summary['address']}/"
        assert obs["owner_device"] == case["client"] and obs["owner_read"] is True
        assert obs["request_started"] is True and obs["released"] == "released"
        trace = result["trace"]
        assert len(trace) >= 2 and all(
            t["performed"]
            and t["dispatch"] == "accepted"
            and t["result"] == "correlated"
            for t in trace
        )
        if case["label"] == "web-http-off":
            assert result["cause"] == "no_response_within_deadline"
            assert (
                result["observation"] == "inconclusive"
                and result["status"] == "unknown"
            )
            assert not any(t["marker_present"] for t in trace)
        else:
            assert result["fresh_evidence"] and result["status"] == "verified"
            assert obs["marker"] == case["marker"] == summary["marker"]
            assert trace[-1]["content_changed"] and trace[-1]["marker_present"]


@pytest.mark.parametrize("channel", ["file", "http"])
def test_q0_inert_listener_was_invoked_without_recording_an_event(channel):
    """A historical HostPort control demonstrates why an empty event log is insufficient."""
    root = _ROOT.parent / "q-batch-0850de3"
    (path,) = (root / f"q0-{channel}").glob("*.json")
    raw = path.read_bytes()
    line = f"{_digest(raw)}  {path.relative_to(root).as_posix()}"
    assert line in (root / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
    results = {
        row["experiment_id"]: row["facts"] for row in json.loads(raw)["measurements"]
    }
    fired, silent = results["M-UNREG-1"], results["M-UNREG-2"]
    assert fired["event"] == silent["event"] == "ipChanged"
    assert fired["release_attempt"]["attempted"] is True
    assert fired["post_release"] == {
        "cb1_invocations_after_release": 0,
        "control_invocations_after_trigger": 1,
    }
    assert silent["cb2_registered"] is True
    assert silent["zero_event_precondition"] is True
    assert silent["unregister_attempted"] is False
    assert silent["post_release"] == {
        "cb2_invocations_after_inert": 1,
        "cb2_events_recorded_after_inert": 0,
        "control_invocations_after_trigger": 1,
    }
    assert silent["safe_zero_event_release_established"] is False
