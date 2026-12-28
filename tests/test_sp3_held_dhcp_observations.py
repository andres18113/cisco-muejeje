"""Keep two public extracts distinct from successful or repeatable operations."""

import hashlib
import json
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1] / "docs/reference/server-pt/evidence"
_SEALS = {
    "sp3d/e29-35": "73ff1afd195fabc0d830aa39b119d0627776065c883afed00893412bc70e0ae0",
    "sp3c/e9-38": "bbb6fec67b1e451f36cad3bc5f4b70f7c6d13c2b7e867a75cb4ddb5bb56fb8d2",
}


def _read(name):
    raw = (_ROOT / f"{name}.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == _SEALS[name]
    return json.loads(raw)


def _check(name, row):
    """Test what the records can establish independently of their byte seals."""
    assert row["source"]["sha"] == "3bee25e41b8fed552491cce0b31563002ed422d1"
    assert row["source"]["tree"] == "2ddefda9e6c39e2974d9d91a8cb2b5393a3570e7"
    assert row["source"]["packet_tracer"] == "9.0.1.0858"
    original, later = row["orders"]
    assert original["scope"] == row["scope"] == name.replace("/", "-").upper()
    assert original["review_job"] != later["review_job"]
    assert original["inventory_sha256"] != later["inventory_sha256"]
    assert row["attempt"]["worker_exit_code"] == 1
    assert row["attempt"]["custody"] == "HELD"
    assert row["attempt"]["original_evidence_preserved"] is True
    assert row["service"] == "UNKNOWN"
    assert row["verification_credit"] is False
    assert row["operation_replayed"] is False
    assert row["mail_sent"] is False
    assert row["attempt_marker_retained"] is True
    assert row["launch_marker_retained"] is True
    assert row["transport"]["result"] == "not_observed"
    recovery = row["recovery"]
    assert recovery["temporary_exclusion_released"] is True
    if name == "sp3d/e29-35":
        assert later["scope"] == "SP3D-E29-35-RETIRE"
        assert row["source"]["transport"] == "FILE"
        assert row["public_call"]["sdk_calls"] == 1
        assert row["public_call"]["record_status"] == "UNKNOWN"
        assert row["public_call"]["dirty_state"] == "UNKNOWN"
        assert row["configuration"]["outcome"] == "FAILED"
        assert row["configuration"]["E5"] == "UNCERTAIN"
        assert row["configuration"]["E6_attributed"] is False
        assert row["configuration"]["DHCP_attributed"] is False
        assert row["transport"]["sequence"] == 129
        assert row["transport"]["dispatch"] == "acceptance_unknown"
        assert row["transport"]["subsequent_denials"] == 66
        assert row["original_cleanup"] == "UNKNOWN"
        assert recovery["kind"] == "retirement"
        assert sum(recovery["realtime_confirmations"].values()) == 63
        assert recovery["devices_removed"] == row["deployment"]["devices"] == 18
        assert recovery["empty_semantic_observations"] == 2
        assert recovery["worker_exit_code"] == 0
    else:
        assert later["scope"] == "SP3C-E9-38-ABSENCE"
        assert row["source"]["transport"] == "HTTP"
        assert row["transport"]["journal_index"] == 157
        assert row["transport"]["dispatch"] == "accepted"
        assert row["transport"]["released"] is False
        assert row["transport"]["outcome"] == "UNCERTAIN"
        assert row["transport"]["http_stop"] == "UNKNOWN"
        assert recovery["kind"] == "absence_only"
        assert recovery["packet_tracer_commands"] == 0
        assert recovery["normal_exit"] == "UNKNOWN"
        assert recovery["bridge_shutdown"] == "UNKNOWN"
        assert recovery["graph_restoration"] == "UNKNOWN"
        assert recovery["readings_under_lock"] == 3
        assert recovery["readings_after_release"] == 1


@pytest.mark.parametrize("name", _SEALS)
def test_each_original_stop_survives_its_separate_follow_up(name):
    """A later observation cannot alter the original result."""
    _check(name, _read(name))


@pytest.mark.parametrize("name", _SEALS)
@pytest.mark.parametrize(
    "field,altered",
    [
        ("service", "VERIFIED"),
        ("verification_credit", True),
        ("operation_replayed", True),
        ("attempt_marker_retained", False),
        ("launch_marker_retained", False),
        ("mail_sent", True),
    ],
)
def test_a_held_attempt_never_grants_credit_or_replay(name, field, altered):
    """Exercise semantic refusal after loading a valid sealed record."""
    row = _read(name)
    row[field] = altered
    with pytest.raises(AssertionError):
        _check(name, row)


@pytest.mark.parametrize(
    "field,altered",
    [
        ("graph_restoration", "VERIFIED"),
        ("normal_exit", "VERIFIED"),
        ("bridge_shutdown", "VERIFIED"),
        ("packet_tracer_commands", 1),
        ("kind", "retirement"),
    ],
)
def test_e9_absence_cannot_attest_restoration_or_another_command(field, altered):
    """The original process being absent proves none of its exit history."""
    name = "sp3c/e9-38"
    row = _read(name)
    row["recovery"][field] = altered
    with pytest.raises(AssertionError):
        _check(name, row)


@pytest.mark.parametrize(
    "section,field,altered",
    [
        ("public_call", "record_status", "VERIFIED"),
        ("public_call", "dirty_state", False),
        ("public_call", "sdk_calls", 2),
        ("configuration", "outcome", "VERIFIED"),
        ("configuration", "E6_attributed", True),
        ("configuration", "DHCP_attributed", True),
    ],
)
def test_e29_retirement_does_not_settle_or_repeat_the_product_call(
    section, field, altered
):
    """The physical observations leave the product call unresolved."""
    name = "sp3d/e29-35"
    row = _read(name)
    row[section][field] = altered
    with pytest.raises(AssertionError):
        _check(name, row)
