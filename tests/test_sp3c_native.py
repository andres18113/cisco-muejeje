"""Check each sealed public summary without requiring access to private records."""

import hashlib
import json
from pathlib import Path

import pytest

_BASE = Path(__file__).resolve().parents[1] / "docs/reference/server-pt/evidence/sp3c"
_ROUTED = {
    "a2-30": "e54e96d0444832f8927ed081448add4b0bf9e77b9bbada7d893f21c0104344dc",
    "a2-32": "ae41584b99a162ca50673fc5d8245410a860d25ba5cd5ab264ce508f7babdadd",
}
_SUMMARIES = {
    "a1-28": "7006d4b9f27ed92b6756be220b8d99bdfacc432d2319007c5f42bfee79661d16",
    "a1-29": "90d637ff0cb4a20d4776c74c45bb3da55e062a9e6f3a246455e4a099b34d420b",
}


def _read(name):
    raw = (_BASE / f"{name}.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (_SUMMARIES | _ROUTED)[name]
    return json.loads(raw)


@pytest.mark.parametrize("name", _SUMMARIES)
def test_verified_delivery_and_private_receipt_have_separate_boundaries(name):
    """Only a fresh stored observation may change the later status claim."""
    data = _read(name)
    assert data["campaign"] == "SP3C-" + name.upper()
    assert data["environment"]["packet_tracer"] == "9.0.1.0858"
    assert data["configuration"]["public_outcome"] == "PARTIAL"
    request = data["request"]
    assert request["mode"] == "dispatch_and_observe"
    assert request["delivery"] == request["dispatch"] == "VERIFIED"
    assert request["authentication"] == "UNKNOWN"
    assert request["client_receipt"] == "UNOBSERVABLE"
    assert data["private_observation"]["client_states"] == ["empty"] * 4 + ["exact"] * 2
    assert data["private_observation"]["server_recipient_exact_counts"] == [
        0,
        1,
        1,
        1,
        1,
        0,
        0,
    ]
    status = data["status"]
    assert status["unchanged_witness"] and status["identical_bytes"]
    if name == "a1-28":
        assert "after_private_retrieval" not in status
    else:
        assert status["after_private_retrieval"] == "VERIFIED"
        assert status["after_evidence_sha256"] != request["evidence_sha256"]
        assert status["repeated_unchanged_read"] is True
        assert data["authorization"]["distinct_witness_heads"] == 5
        assert data["authorization"]["local_seal_matched"] is True
        assert {"pc-proof", "lookup-after", "status-after"} <= data[
            "private_record_sha256"
        ].keys()
    cleanup = data["cleanup"]
    assert cleanup["baseline_restored"] and cleanup["desktop_released"]
    assert cleanup["native_exit_code"] == 0
    assert not cleanup["pending"] and not cleanup["lock_present"]
    assert cleanup["retained_send_reservation"] is True


def test_cohorts_do_not_reuse_reservations():
    """Independent approvals must never reclassify a prior request or setup."""
    rows = [_read(name) for name in _SUMMARIES]
    for group, key in [
        ("configuration", "run_id"),
        ("authorization", "launch_reservation_sha256"),
        ("request", "operation_id"),
        ("request", "message_ref"),
    ]:
        assert len({e[group][key] for e in rows}) == len(rows)


@pytest.mark.parametrize("name", _ROUTED)
def test_recovery_releases_physical_custody_without_reclassifying_mail(name):
    """Separate confirmed lifecycle repair from each original unresolved action."""
    data = _read(name)
    assert data["campaign"] == "SP3C-" + name.upper()
    assert data["configuration"]["public_result"] == "PARTIAL"
    assert data["configuration"]["accounts"] == 6
    assert data["outcome"] == "FAILED"
    if name == "a2-30":
        assert data["original_files"] == 62
        assert data["icmp"] == "INCONCLUSIVE"
        assert data["dispatch"] == data["client_receipt"] == "NOT_ATTEMPTED"
    else:
        assert data["original_files"] == 87
        assert data["icmp"] == data["dispatch"] == data["delivery"] == "VERIFIED"
        assert data["ping_attempts"] == 2 and 0 <= data["network_age_seconds"] <= 60
        assert data["authentication"] == data["workspace"]["status"] == "UNKNOWN"
        assert data["client_receipt"] == "UNOBSERVABLE"
        assert data["status_identical"] and data["status_revoked"]
        assert data["witness_heads"] == 4 and data["receipt_reservation"] == "HELD"
    cleanup = data["recovery"]
    assert cleanup["review_job"] != data["review_job"]
    assert cleanup["outcome"] == "VERIFIED"
    assert cleanup["files"] == 34 and cleanup["restoration_samples"] == 2
    assert cleanup["removed"] == data["environment"]["planned_devices"] == 9
    assert cleanup["managed"] == cleanup["retained_managed"] == 1
    assert cleanup["native_exit_code"] == cleanup["web_helpers"] == 0
    assert cleanup["pending"] == [] and not cleanup["lock_present"]
    assert cleanup["desktop_released"] is True
    for previous in _SUMMARIES:
        prior = _read(previous)
        assert data["operation_id"] != prior["request"]["operation_id"]
        assert data["configuration"]["run_id"] != prior["configuration"]["run_id"]
    other = _read(next(x for x in _ROUTED if x != name))
    for field in ("operation_id", "attempt_id", "launch_reservation_sha256"):
        assert other[field] != data[field]


def _check_recovery(row):
    """Tie a status-only recovery to the existing client receipt and no other action."""
    original = _read("a1-29")
    expected = {
        "campaign": original["campaign"],
        "source_sha256": _SUMMARIES["a1-29"],
        "reader": "79f597b33eaea431e61f1801c37f8f99b1bac976",
        "tree": "2234b78ee3823285a7e18fcd990bcf6ecf1c8bad",
        "review_job": "d2222ecc-561b-46f3-8ff2-d9761ebe4a00",
        "date_utc": "2026-12-28",
        "platform": "WSL and Windows",
        "resource": "loopback HTTPS",
        "catalog": ["pt_mail_status"],
        "permission": "mail:status",
        "reads": 2,
        "identical_bytes": True,
        "verified_digest": original["status"]["after_evidence_sha256"],
        "observation_sha256": original["status"]["observation_sha256"],
        "delivery": "VERIFIED",
        "client_receipt": original["status"]["after_private_retrieval"],
        "authentication": "UNKNOWN",
        "witness_heads": original["authorization"]["distinct_witness_heads"],
        "witness_unchanged": True,
        "policy_revoked": True,
        "listener_absent": True,
        "packet_tracer_used": False,
        "sends": 0,
        "retrievals": 0,
        "exit_code": 0,
    }
    assert json.dumps(row, sort_keys=True) == json.dumps(expected, sort_keys=True)


def test_recovered_a1_receipt_is_only_a_lookup():
    """Refuse any widened scope, changed result, new operation or missing revocation."""
    row = json.loads((_BASE / "a1-29-status.json").read_bytes())
    _check_recovery(row)
    for field, value in row.items():
        changed = (
            not value
            if type(value) is bool
            else 1
            if type(value) is int
            else "different"
        )
        with pytest.raises(AssertionError):
            _check_recovery({**row, field: changed})
    with pytest.raises(AssertionError):
        _check_recovery({**row, "new_operation": True})
