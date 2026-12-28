"""Keep the public extracts distinct from successful or repeatable operations."""

import hashlib
import json
from itertools import pairwise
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


def _window(row):
    """Transport completion does not establish fresh output or eligible clients."""
    transport = row["transport"]
    access = row["access"]
    attempt = row["attempt"]
    times = access["sample_elapsed_ms"]
    assert len(times) == access["complete_lis"] + access["complete_lrn"] + 1 == 21
    assert access["complete_lis"] == 11
    assert all(a < b for a, b in pairwise(times))
    assert times[-2:] == [access["last_complete_ms"], access["last_sample_ms"]]
    assert times[-1] < access["window_ms"] <= access["elapsed_ms"]
    assert (
        access["first_sample_calls"] + (len(times) - 1) * access["later_sample_calls"]
        == access["channel_calls"]
        == 88
    )
    assert (
        transport["calls"]
        == transport["census"] + transport["accepted_and_correlated"]
        == 97
    )
    assert transport["journal_157_released"] is True
    assert transport["http_stop_confirmed"] is True
    assert access["last_sample_fresh"] is access["last_sample_complete"] is False
    assert access["forwarding_observed"] is access["extension_authorized"] is False
    assert access["simulation_time"] == "not_sampled_deadline"
    assert access["stop"] == "episode_window_ended_without_admissible_sample"
    assert attempt["admitted_dhcp_clients"] == 0
    assert attempt["custody"] == "HELD" and attempt["worker_exit_code"] == 1
    assert attempt["native_handle_released"] is True
    assert attempt["graph_restored"] is False
    assert attempt["packet_tracer_exit"] == "UNVERIFIED"
    assert row["service"] == "UNKNOWN"
    assert (
        row["verification_credit"]
        is row["mail_sent"]
        is row["operation_replayed"]
        is False
    )


def _e9_window():
    raw = (_ROOT / "sp3c" / "e9-43.json").read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "a49ea97b7506e6c6f849f0c96a89ccb4977728781983bba57b2a38add1b82091"
    )
    return json.loads(raw)


def test_original_access_deadline_after_all_http_replies():
    """Pin the second observation independently of E9-38 and any later retirement."""
    row = _e9_window()
    assert row["scope"] == "SP3C-E9-43"
    assert row["source"]["sha"] == "9e5932ac501eee82f9cdc868914b9819e28ca4e0"
    assert row["source"]["transport"] == "HTTP"
    assert row["order"]["entries"] == 352
    assert row["topology"]["clients"] == 2
    _window(row)


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("access", "last_sample_fresh", True),
        ("access", "complete_lis", 12),
        ("access", "last_sample_ms", 27006),
        ("access", "elapsed_ms", 28343),
        ("access", "later_sample_calls", 3),
        ("access", "extension_authorized", True),
        ("access", "forwarding_observed", True),
        ("transport", "journal_157_released", False),
        ("transport", "accepted_and_correlated", 95),
        ("attempt", "admitted_dhcp_clients", 1),
        ("attempt", "graph_restored", True),
        ("attempt", "packet_tracer_exit", "VERIFIED"),
        ("attempt", "custody", "released"),
    ],
)
def test_no_credit_from_an_incomplete_stp_sample(section, field, value):
    """Challenge the original interpretation independently of its byte seal."""
    row = _e9_window()
    row[section][field] = value
    with pytest.raises(AssertionError):
        _window(row)
