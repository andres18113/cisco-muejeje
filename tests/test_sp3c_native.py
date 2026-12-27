"""Check each sealed public summary without requiring access to private records."""

import hashlib
import json
from pathlib import Path

import pytest

_BASE = Path(__file__).resolve().parents[1] / "docs/reference/server-pt/evidence/sp3c"
_SUMMARIES = {
    "a1-28": "7006d4b9f27ed92b6756be220b8d99bdfacc432d2319007c5f42bfee79661d16",
    "a1-29": "90d637ff0cb4a20d4776c74c45bb3da55e062a9e6f3a246455e4a099b34d420b",
}


def _read(name):
    raw = (_BASE / f"{name}.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == _SUMMARIES[name]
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
