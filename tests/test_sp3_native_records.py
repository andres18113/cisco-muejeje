"""Replay the sealed native observation extracts without access to Packet Tracer."""

import hashlib
import json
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
    "c03": "8c565c0eb0e7ba2ec7a783db50dff1e60ae6bc8146c1acbfe37dfbff2a98d45d",
}


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _read(label):
    bundle = json.loads((_ROOT / f"{label}.json").read_bytes())
    lines = bundle["manifest"]
    assert _digest(("\n".join(lines) + "\n").encode()) == _SEALS[label]
    members = {}
    for line in lines:
        digest, path = line.split("  ", 1)
        assert path not in members
        members[path] = digest
    records = bundle["native"]
    for phase, payload in records.items():
        # Reconstruct the exact byte stream emitted by the Windows recorder.
        raw = json.dumps(payload, sort_keys=True, indent=2).replace("\n", "\r\n")
        assert _digest(raw.encode()) == members[f"native/{phase}.json"]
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
    assert closing["outcome"] == ("stopped" if label == "p06" else "completed")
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


def test_sealed_client_controls_before_and_after_http_shutdown():
    """HTTPS retrieved the marker while HTTP was off. A timeout stays inconclusive."""
    rows = _read("c03")
    summary = rows["web-summary"]
    assert summary["completed"] and not summary["verified"]
    assert rows["web-initial"]["http"] is True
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
            assert (
                result["observation"] == "inconclusive"
                and result["status"] == "unknown"
            )
            assert not any(t["marker_present"] for t in trace)
        else:
            assert result["fresh_evidence"] and result["status"] == "verified"
            assert obs["marker"] == case["marker"] == summary["marker"]
            assert trace[-1]["content_changed"] and trace[-1]["marker_present"]
