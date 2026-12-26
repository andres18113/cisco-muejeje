"""The sealed, cleanly closed capacity stop, checked with synthetic captures."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from packet_tracer_mcp.infrastructure.persistence.sp2_capacity_stopped_parent import (
    capacity_predecessor_refusal,
    restored_stopped_parent_refusal,
)

ARCHIVE = Path("data/services/sp2-evidence-archive/e14-stopped")
STORE = "data/commissioning/SERVER-PT-SP2-CAPACITY-RECOVERY-01"
ATTEMPT = "a" * 32
SOURCE = {"source_sha": "b" * 40, "source_tree": "c" * 40}
OPENING = f"{STORE}/ledger/episode-0001-opening.json"
RESULT = f"{STORE}/ledger/episode-0001-{ATTEMPT}-qualification-result.json"
CLOSING = f"{STORE}/ledger/episode-0001-closing.json"
STATUS = f"{STORE}/{ATTEMPT}/qualification-status.json"
EXIT = f"{STORE}/{ATTEMPT}/process-exit.json"
CENSUS = f"data/services/sp2-governed/{ATTEMPT}/exit-census.json"
UNVERIFIED = "capacity_restored_parent_unverified"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _records() -> dict[str, dict]:
    """Return one consistent E14-shaped stop."""
    return {
        OPENING: {
            "kind": "episode_opening",
            "campaign_id": "SERVER-PT-SP2-CAPACITY-RECOVERY-01",
            "episode": 1,
            "attempt_ids": [ATTEMPT],
            **SOURCE,
        },
        RESULT: {
            "attempt_id": ATTEMPT,
            "phase": "qualification",
            "outcome": "stopped",
            "used_operations": 763,
            "recorded_at_utc": "2026-12-21T17:52:54+00:00",
        },
        STATUS: {
            "attempt_id": ATTEMPT,
            "stage": "SP2-CAPACITY-PRODUCT",
            "outcome": "stopped",
            "ledger_result": "recorded",
            "restoration_proven": True,
            "operations_used": 763,
        },
        EXIT: {
            **SOURCE,
            "disposition": "exited",
            "observed_at_utc": "2026-12-21T17:53:20+00:00",
        },
        CENSUS: {
            "attempt_id": ATTEMPT,
            "source_sha": SOURCE["source_sha"],
            "campaign_lock_present": False,
            "error": "",
            "pending": [],
            "processes": [],
            "observed_at_utc": "2026-12-21T17:53:45+00:00",
        },
        CLOSING: {
            **SOURCE,
            "kind": "episode_closing",
            "attempt_id": ATTEMPT,
            "outcome": "stopped",
            "qualification_outcome": "stopped",
            "cleanup_state": "verified_clean",
            "retirement_exit": 0,
            "unsettled_phases": [],
            "exit_census_path": CENSUS,
            "closed_at_utc": "2026-12-21T17:53:46+00:00",
        },
    }


def _seal(root: Path, records: dict[str, dict]) -> str:
    """Write the archive with a consistent manifest and return its digest."""
    archive = root / ARCHIVE
    closing = records.get(CLOSING)
    if closing is not None and CENSUS in records:
        closing.setdefault(
            "exit_census_sha256", _sha(json.dumps(records[CENSUS]).encode())
        )
    rows = []
    for name in sorted(records):
        raw = json.dumps(records[name]).encode()
        path = archive / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        rows.append(f"{_sha(raw)}  {name}\n")
    manifest = "".join(rows).encode()
    (archive / "MANIFEST.sha256").write_bytes(manifest)
    return _sha(manifest)


def test_a_complete_restored_stop_is_a_predecessor(tmp_path):
    """The positive control: settled, restored, retired, absent and closed."""
    assert restored_stopped_parent_refusal(tmp_path, _seal(tmp_path, _records())) == ""


@pytest.mark.parametrize(
    ("name", "change"),
    [
        (RESULT, {"outcome": "completed"}),
        (RESULT, {"used_operations": 764}),
        (STATUS, {"restoration_proven": False}),
        (EXIT, {"disposition": "still_running"}),
        (EXIT, {"source_sha": "f" * 40}),
        (EXIT, {"observed_at_utc": "2026-12-21T17:00:00+00:00"}),
        (CENSUS, {"processes": [{"pid": 1}]}),
        (CENSUS, {"campaign_lock_present": True}),
        (CLOSING, {"outcome": "completed"}),
        (CLOSING, {"cleanup_state": "unverified"}),
        (CLOSING, {"unsettled_phases": ["qualification"]}),
        (CLOSING, {"exit_census_sha256": "0" * 64}),
    ],
)
def test_a_resealed_contradiction_refuses(tmp_path, name, change):
    """A matching new manifest does not make a contradicted stop acceptable."""
    records = _records()
    records[name] |= change
    assert restored_stopped_parent_refusal(tmp_path, _seal(tmp_path, records)) == (
        UNVERIFIED
    )


def _check_redirect(tmp_path, status, original, pin):
    """Keep identical bytes behind a real filesystem redirect."""
    copy = tmp_path / "copy.json"
    copy.write_bytes(original)
    try:
        status.symlink_to(copy)
    except OSError as exc:
        if os.name != "nt" or exc.winerror != 1314:
            raise
        # Windows may deny file symlinks to a non-elevated process. Redirect
        # the member's directory instead, preserving every sealed member.
        import _winapi

        status.write_bytes(original)
        moved = tmp_path / "redirected"
        status.parent.rename(moved)
        _winapi.CreateJunction(str(moved), str(status.parent))
        try:
            assert status.resolve(strict=True) == moved / status.name
            assert status.read_bytes() == original
            assert restored_stopped_parent_refusal(tmp_path, pin) == UNVERIFIED
        finally:
            status.parent.rmdir()
            moved.rename(status.parent)
    else:
        assert status.read_bytes() == original
        assert restored_stopped_parent_refusal(tmp_path, pin) == UNVERIFIED
        status.unlink()
        status.write_bytes(original)


def test_changed_missing_added_and_redirected_files_refuse(tmp_path):
    """The archive is exactly the sealed set of regular files."""
    pin = _seal(tmp_path, _records())
    archive = tmp_path / ARCHIVE
    status = archive / STATUS
    original = status.read_bytes()

    status.write_bytes(original + b" ")
    assert restored_stopped_parent_refusal(tmp_path, pin) == UNVERIFIED
    status.unlink()
    assert restored_stopped_parent_refusal(tmp_path, pin) == UNVERIFIED
    _check_redirect(tmp_path, status, original, pin)
    assert restored_stopped_parent_refusal(tmp_path, pin) == ""
    (archive / "extra.json").write_bytes(b"{}")
    assert restored_stopped_parent_refusal(tmp_path, pin) == UNVERIFIED


def test_the_seal_is_the_one_the_campaign_pins(tmp_path):
    """A valid synthetic archive is not the reviewed E14 capture."""
    _seal(tmp_path, _records())
    assert restored_stopped_parent_refusal(tmp_path, "") == (
        "capacity_restored_parent_unpinned"
    )
    assert (
        capacity_predecessor_refusal(tmp_path, "SERVER-PT-SP2-CAPACITY-RECOVERY-02")
        == UNVERIFIED
    )
    assert (
        capacity_predecessor_refusal(tmp_path, "SERVER-PT-SP2-CAPACITY-SUCCESSOR-01")
        == ""
    )


@pytest.mark.parametrize(
    ("stopped", "archive", "next_campaign"),
    [
        ("02", "e15-stopped", "03"),
        ("03", "e16-stopped", "04"),
        ("04", "e17-stopped", "05"),
    ],
)
def test_a_later_recovery_reads_only_its_own_predecessor(
    tmp_path, stopped, archive, next_campaign
):
    """Each recovery accepts its own stop and never an earlier one in its place."""
    prefix = "SERVER-PT-SP2-CAPACITY-RECOVERY-"
    following = prefix + next_campaign
    second = prefix + stopped
    e14 = _seal(tmp_path, _records())
    assert restored_stopped_parent_refusal(tmp_path, e14, following) == UNVERIFIED

    own_root = tmp_path / ARCHIVE.parent / archive
    (tmp_path / ARCHIVE).rename(own_root)
    assert restored_stopped_parent_refusal(tmp_path, e14, following) == UNVERIFIED

    first = "SERVER-PT-SP2-CAPACITY-RECOVERY-01"
    records = {name.replace(first, second): value for name, value in _records().items()}
    records[OPENING.replace(first, second)]["campaign_id"] = second
    records[CLOSING.replace(first, second)]["exit_census_sha256"] = _sha(
        json.dumps(records[CENSUS]).encode()
    )
    other = tmp_path / "own"
    pin = _seal(other, records)
    (other / ARCHIVE).rename(other / ARCHIVE.parent / archive)
    assert restored_stopped_parent_refusal(other, pin, following) == ""
    assert restored_stopped_parent_refusal(other, pin) == UNVERIFIED
    assert capacity_predecessor_refusal(other, following) == UNVERIFIED
