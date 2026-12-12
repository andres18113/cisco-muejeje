"""Exercise the stopped capacity archive without including private evidence."""

import hashlib
import json
from pathlib import Path

import pytest

from packet_tracer_mcp.infrastructure.persistence.sp2_capacity_stopped_parent import (
    stopped_capacity_parent_refusal,
)

_ARCHIVE = Path("data/services/sp2-evidence-archive/e13")
_CAMPAIGN = "SERVER-PT-SP2-CAPACITY-SUCCESSOR-01"
_ATTEMPT = "a" * 32
_SOURCE = "b" * 40
_TREE = "c" * 40
_RUN = "synthetic-stopped"
_STAGE = "SP2-CAPACITY-PRODUCT"
_START = "2026-12-12T19:06:00+00:00"
_SETTLED = "2026-12-12T19:09:00+00:00"
_REFUSED = "2026-12-12T19:09:01+00:00"
_ATTEMPT_DIR = f"commissioning/{_ATTEMPT}"
_RETIREMENT = f"{_ATTEMPT_DIR}/retirement-attempt-20261212T190901Z.json"
_OPERATOR = "operator-exit-census.json"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(raw):
    return json.dumps(raw, sort_keys=True).encode()


def _sealed(root, files):
    manifest = _json(
        {
            "schema_version": 1,
            "kind": "sp2_capacity_stopped_attempt_archive",
            "campaign_id": _CAMPAIGN,
            "attempt_id": _ATTEMPT,
            "source_sha": _SOURCE,
            "source_tree": _TREE,
            "run_id": _RUN,
            "files": {name: _sha(raw) for name, raw in files.items()},
        }
    )
    (root / "manifest.json").write_bytes(manifest)
    return _sha(manifest)


@pytest.fixture
def capture(tmp_path):
    """Build a sealed synthetic capture with the original layout."""
    archive = tmp_path / _ARCHIVE
    source = {"source_sha": _SOURCE, "source_tree": _TREE}
    absent = {
        "campaign_lock_present": False,
        "windows_process_count": 0,
        "wmi_process_count": 0,
        "pending_count": 0,
    }
    ledger = "commissioning/ledger/episode-0001"
    phase = f"{ledger}-{_ATTEMPT}-qualification"
    docs = {
        f"{ledger}-opening.json": {
            **source,
            "campaign_id": _CAMPAIGN,
            "episode": 1,
            "kind": "episode_opening",
            "attempt_ids": [_ATTEMPT],
        },
        f"{phase}-admission.json": {"kind": "phase_admission"},
        f"{phase}-result.json": {
            "attempt_id": _ATTEMPT,
            "phase": "qualification",
            "episode": 1,
            "kind": "phase_result",
            "outcome": "stopped",
            "used_operations": 80,
            "recorded_at_utc": _SETTLED,
        },
        "qualification.json": {
            "stage": _STAGE,
            "run_id": _RUN,
            "execution_mode": "live",
            "outcome": "stopped",
            "source": {"executed_sha": _SOURCE, "executed_tree": _TREE},
            "authorization": {"attempt_id": _ATTEMPT},
            "budget": {"used_operations": 80},
            "restoration_proven": False,
            "measurements": [
                {
                    "experiment_id": f"M-SP2-CAPACITY-{kind}",
                    "status": "not_run",
                    "conclusion": "not_evaluated",
                }
                for kind in ("PRODUCT", "FINAL")
            ],
        },
        _RETIREMENT: {
            "campaign_id": _CAMPAIGN,
            "observed_at_utc": _REFUSED,
            "requested": False,
            "refusal": ["process_command_line_changed"],
            "retirement_claim": {"attempt_id": _ATTEMPT},
        },
        "launcher/open-episode-hold.json": {
            "attempt": _ATTEMPT,
            "episode": 1,
            "ownership_resolved": False,
        },
        "launcher/retire-exit.json": {"exit": 2},
        "launcher/exit-census.json": {
            "attempt_id": _ATTEMPT,
            "source_sha": _SOURCE,
            "observed_at_utc": _REFUSED,
            "error": "process_census_unobservable:CalledProcessError",
        },
        _OPERATOR: {
            "attempt_id": _ATTEMPT,
            "source_sha": _SOURCE,
            "method": "Get-Process and Get-WmiObject",
            "operator_report": "closed_disposable_document_without_saving",
            "records": [
                {**absent, "observed_at_utc": f"2026-12-12T19:16:0{second}+00:00"}
                for second in (4, 5)
            ],
        },
    }
    files = {name: _json(doc) for name, doc in docs.items()}
    files["wmi-native-probe.log"] = b"synthetic read-only probe"
    files |= {f"launcher/capture-{i}.log": b"synthetic" for i in range(45 - len(files))}
    for name, raw in files.items():
        path = archive / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return archive, files, _sealed(archive, files)


def test_a_complete_failed_capture_verifies(tmp_path, capture):
    """Accept the stopped capture under its reviewed digest."""
    _, _, expected = capture
    assert stopped_capacity_parent_refusal(tmp_path, expected) == ""
    assert stopped_capacity_parent_refusal(tmp_path, "0" * 64)


@pytest.mark.parametrize(
    "damage",
    [
        "changed",
        "missing",
        "extra",
        "oversized",
        "symlink",
        "archive-link",
        "malformed-catalog",
    ],
)
def test_archive_inventory_hashes_sizes_and_containment(tmp_path, capture, damage):
    """Refuse missing, unsealed, oversized or redirected evidence."""
    archive, files, expected = capture
    member = archive / "qualification.json"
    if damage == "changed":
        member.write_bytes(b"{}")
    elif damage == "missing":
        member.unlink()
    elif damage == "extra":
        (archive / "extra.json").write_bytes(b"{}")
    elif damage == "oversized":
        files["qualification.json"] = b" " * (1024 * 1024)
        member.write_bytes(files["qualification.json"])
        expected = _sealed(archive, files)
    elif damage == "malformed-catalog":
        files["launcher/../outside.json"] = files.pop("launcher/capture-0.log")
        expected = _sealed(archive, files)
    else:
        if damage == "archive-link":
            member = archive
            elsewhere = member.with_name("redirected")
            member.rename(elsewhere)
        else:
            member = archive / "launcher/capture-0.log"
            elsewhere = archive / "launcher/capture-1.log"
            assert member.read_bytes() == elsewhere.read_bytes()
            member.unlink()
        try:
            member.symlink_to(elsewhere, target_is_directory=elsewhere.is_dir())
        except OSError:
            pytest.skip("this account cannot create symlinks")
    assert stopped_capacity_parent_refusal(tmp_path, expected)


@pytest.mark.parametrize(
    "change",
    [
        "one-census",
        "same-time",
        "positive",
        "boolean-zero",
        "locked",
        "foreign",
        "early",
        "managed-close",
        "hold-cleared",
        "successful-qualification",
        "dhcp-executed",
    ],
)
def test_resealed_evidence_must_still_establish_a_stopped_attempt(
    tmp_path, capture, change
):
    """Require a real refusal, stopped qualification and two later zero censuses."""
    archive, files, _ = capture
    name = {
        "managed-close": _RETIREMENT,
        "hold-cleared": "launcher/open-episode-hold.json",
        "successful-qualification": "qualification.json",
        "dhcp-executed": "qualification.json",
    }.get(change, _OPERATOR)
    doc = json.loads(files[name])
    if change == "managed-close":
        doc["requested"] = True
    elif change == "hold-cleared":
        doc["ownership_resolved"] = True
    elif change == "successful-qualification":
        doc["outcome"] = "completed"
    elif change == "dhcp-executed":
        doc["measurements"][0]["status"] = "ran"
    elif change == "one-census":
        doc["records"].pop()
    elif change == "same-time":
        doc["records"][1] = doc["records"][0]
    elif change == "foreign":
        doc["attempt_id"] = "f" * 32
    else:
        field, value = {
            "positive": ("wmi_process_count", 1),
            "boolean-zero": ("pending_count", False),
            "locked": ("campaign_lock_present", True),
            "early": ("observed_at_utc", _START),
        }[change]
        doc["records"][0][field] = value
    files[name] = _json(doc)
    (archive / name).write_bytes(files[name])
    assert stopped_capacity_parent_refusal(tmp_path, _sealed(archive, files))


def test_a_resealed_claim_of_an_episode_close_is_refused(tmp_path, capture):
    """Keep the preserved ledger open even after the operator reports absence."""
    archive, files, _ = capture
    name = "commissioning/ledger/episode-0001-closing.json"
    files[name] = _json({"kind": "episode_closing", "outcome": "stopped"})
    extra = "launcher/capture-0.log"
    files.pop(extra)
    (archive / extra).unlink()
    (archive / name).write_bytes(files[name])
    assert stopped_capacity_parent_refusal(tmp_path, _sealed(archive, files))
