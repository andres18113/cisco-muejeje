"""Verify the sealed stopped capacity attempts, E13 to E17."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from ...application.use_cases import sp2_capacity_successor as capacity_successor
from ...shared.utils import resolve_within, safe_name_component

_ARCHIVE = Path("data/services/sp2-evidence-archive/e13")
_MANIFEST = "manifest.json"
_MEMBER_COUNT = 45
_MANIFEST_LIMIT = 16 * 1024
_MEMBER_LIMIT = 256 * 1024
_CAMPAIGN = "SERVER-PT-SP2-CAPACITY-SUCCESSOR-01"
_STAGE = "SP2-CAPACITY-PRODUCT"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_RESTORED_MANIFEST = "MANIFEST.sha256"
_RESTORED_MEMBER_LIMIT = 4 * 1024 * 1024
#: Each campaign that follows a restored stop: its archive and the stopped
#: campaign whose ledger that archive must hold.
_RESTORED_STOPS = {
    capacity_successor.CONTINUITY_CAMPAIGN_ID: (
        Path("data/services/sp2-evidence-archive/e14-stopped"),
        capacity_successor.RECOVERY_CAMPAIGN_ID,
    ),
    capacity_successor.ENABLE_CAMPAIGN_ID: (
        Path("data/services/sp2-evidence-archive/e15-stopped"),
        capacity_successor.CONTINUITY_CAMPAIGN_ID,
    ),
    capacity_successor.CONSOLE_CAMPAIGN_ID: (
        Path("data/services/sp2-evidence-archive/e16-stopped"),
        capacity_successor.ENABLE_CAMPAIGN_ID,
    ),
    capacity_successor.ENTRY_CAMPAIGN_ID: (
        Path("data/services/sp2-evidence-archive/e17-stopped"),
        capacity_successor.CONSOLE_CAMPAIGN_ID,
    ),
}


def capacity_predecessor_refusal(governed_root: Path, campaign_id: str) -> str:
    """Verify the stopped attempt a capacity campaign declares as predecessor."""
    pin = capacity_successor.stopped_parent_pin(campaign_id)
    if pin is None:
        return ""
    if campaign_id in _RESTORED_STOPS:
        return restored_stopped_parent_refusal(governed_root, pin, campaign_id)
    return stopped_capacity_parent_refusal(governed_root, pin)


def restored_stopped_parent_refusal(
    governed_root: Path,
    expected_manifest_sha256: str,
    campaign_id: str = capacity_successor.CONTINUITY_CAMPAIGN_ID,
) -> str:
    """Return an empty string only for the sealed, cleanly closed predecessor."""
    if not isinstance(expected_manifest_sha256, str) or not _SHA256.fullmatch(
        expected_manifest_sha256
    ):
        return "capacity_restored_parent_unpinned"
    try:
        root = governed_root.resolve(strict=True)
        fixed_archive, stopped_campaign = _RESTORED_STOPS[campaign_id]
        archive = resolve_within(root, *fixed_archive.parts)
        if archive != root / fixed_archive:
            raise ValueError("The fixed stopped archive is redirected.")
        manifest = _read_regular(archive / _RESTORED_MANIFEST, _MANIFEST_LIMIT)
        if _sha(manifest) != expected_manifest_sha256:
            raise ValueError("The stopped manifest differs from its reviewed digest.")
        _verify_restored_stop(_read_seal(archive, manifest), stopped_campaign)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return "capacity_restored_parent_unverified"
    return ""


def _read_seal(archive: Path, manifest: bytes) -> dict[str, bytes]:
    """Read exactly the files a `sha256sum` manifest lists, and no others."""
    members: dict[str, bytes] = {}
    for line in manifest.decode("utf-8").splitlines():
        digest, separator, name = line.partition("  ")
        parts = PurePosixPath(name).parts
        if (
            not separator
            or not _SHA256.fullmatch(digest)
            or not parts
            or PurePosixPath(name).as_posix() != name
            or name in members
        ):
            raise ValueError("Invalid stopped manifest row.")
        path = resolve_within(archive, *parts)
        raw = _read_regular(archive.joinpath(*parts), _RESTORED_MEMBER_LIMIT)
        if path != archive.joinpath(*parts) or _sha(raw) != digest:
            raise ValueError("A stopped member differs from its manifest.")
        members[name] = raw
    present = {
        path.relative_to(archive).as_posix()
        for path in archive.rglob("*")
        if path.is_symlink() or not path.is_dir()
    }
    if present != {*members, _RESTORED_MANIFEST}:
        raise ValueError("The stopped archive holds files outside its manifest.")
    return members


def _verify_restored_stop(members: dict[str, bytes], campaign: str) -> None:
    """Check a settled stop with proven restoration, exit and empty census."""
    store = f"data/commissioning/{campaign}"
    opening = _object(members[f"{store}/ledger/episode-0001-opening.json"])
    (attempt,) = opening["attempt_ids"]
    source = {key: opening[key] for key in ("source_sha", "source_tree")}
    _require(opening, kind="episode_opening", campaign_id=campaign, episode=1)
    result = _object(
        members[f"{store}/ledger/episode-0001-{attempt}-qualification-result.json"]
    )
    _require(result, attempt_id=attempt, phase="qualification", outcome="stopped")
    _require(
        _object(members[f"{store}/{attempt}/qualification-status.json"]),
        attempt_id=attempt,
        stage=_STAGE,
        outcome="stopped",
        ledger_result="recorded",
        restoration_proven=True,
        operations_used=result["used_operations"],
    )
    exit_record = _object(members[f"{store}/{attempt}/process-exit.json"])
    _require(exit_record, **source, disposition="exited")
    census_path = f"data/services/sp2-governed/{attempt}/exit-census.json"
    census = _object(members[census_path])
    _require(
        census,
        attempt_id=attempt,
        source_sha=source["source_sha"],
        campaign_lock_present=False,
        error="",
        pending=[],
        processes=[],
    )
    closing = _object(members[f"{store}/ledger/episode-0001-closing.json"])
    _require(
        closing,
        **source,
        kind="episode_closing",
        attempt_id=attempt,
        outcome="stopped",
        qualification_outcome="stopped",
        cleanup_state="verified_clean",
        retirement_exit=0,
        unsettled_phases=[],
        exit_census_path=census_path,
        exit_census_sha256=_sha(members[census_path]),
    )
    times = [
        _utc(result["recorded_at_utc"]),
        _utc(exit_record["observed_at_utc"]),
        _utc(census["observed_at_utc"]),
        _utc(closing["closed_at_utc"]),
    ]
    if times != sorted(times):
        raise ValueError("The closing observations are out of order.")


def stopped_capacity_parent_refusal(
    governed_root: Path, expected_manifest_sha256: str
) -> str:
    """Return an empty string only for a verified stopped E13 capture."""
    if not isinstance(expected_manifest_sha256, str) or not _SHA256.fullmatch(
        expected_manifest_sha256
    ):
        return "capacity_stopped_parent_unpinned"
    try:
        root = governed_root.resolve(strict=True)
        archive = resolve_within(root, *_ARCHIVE.parts)
        if archive != root / _ARCHIVE:
            raise ValueError("The fixed E13 archive is redirected.")
        manifest_raw = _read_regular(archive / _MANIFEST, _MANIFEST_LIMIT)
        if _sha(manifest_raw) != expected_manifest_sha256:
            raise ValueError("E13 manifest differs from its reviewed digest.")
        manifest = _object(manifest_raw)
        members = _read_members(archive, manifest["files"])
        _verify_stopped(manifest, members)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return "capacity_stopped_parent_unverified"
    return ""


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate fields in E13 evidence.")
    return fields


def _object(raw: bytes) -> dict[str, Any]:
    obj = json.loads(raw, object_pairs_hook=_pairs)
    if not isinstance(obj, dict):
        raise ValueError("E13 evidence is not an object.")
    return obj


def _read_regular(path: Path, limit: int) -> bytes:
    metadata = path.lstat()
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_size > limit
        or path.resolve(strict=True) != path
    ):
        raise ValueError("E13 member is redirected, nonregular or oversized.")
    with path.open("rb") as file:
        raw = file.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("E13 member exceeds its read limit.")
    return raw


def _read_members(archive: Path, catalog: object) -> dict[str, bytes]:
    if not isinstance(catalog, dict) or len(catalog) != _MEMBER_COUNT:
        raise ValueError("Incorrect E13 manifest inventory size.")
    directories: dict[PurePosixPath, set[str]] = defaultdict(set)
    directories[PurePosixPath(".")].add(_MANIFEST)
    for name, digest in catalog.items():
        path = PurePosixPath(name)
        if (
            path.as_posix() != name
            or not 1 <= len(path.parts) <= 3
            or any(safe_name_component(part, "") != part for part in path.parts)
            or name == _MANIFEST
            or not isinstance(digest, str)
            or not _SHA256.fullmatch(digest)
        ):
            raise ValueError("Invalid E13 manifest member.")
        for child in (path, *path.parents[:-1]):
            directories[child.parent].add(child.name)
    if any(path.as_posix() in catalog for path in directories):
        raise ValueError("E13 member is also a catalog directory.")
    if directories[PurePosixPath(".")] != {
        _MANIFEST,
        "commissioning",
        "launcher",
        "operator-exit-census.json",
        "qualification.json",
        "wmi-native-probe.log",
    }:
        raise ValueError("E13 manifest differs from the capture layout.")
    for relative, children in directories.items():
        directory = archive.joinpath(*relative.parts)
        if directory.resolve(strict=True) != directory:
            raise ValueError("An E13 catalog directory is redirected.")
        with os.scandir(directory) as entries:
            remaining = children.copy()
            for entry in entries:
                if entry.name not in remaining:
                    raise ValueError("An E13 archive entry is outside the manifest.")
                remaining.remove(entry.name)
            if remaining:
                raise ValueError("An E13 manifest member is missing.")

    members = {}
    for name, digest in catalog.items():
        path = PurePosixPath(name)
        resolved = resolve_within(archive, *path.parts)
        if resolved != archive.joinpath(*path.parts):
            raise ValueError("An E13 catalog member is redirected.")
        raw = _read_regular(resolved, _MEMBER_LIMIT)
        if _sha(raw) != digest:
            raise ValueError("E13 member differs from its manifest digest.")
        members[name] = raw
    return members


def _require(row: object, **expected: object) -> None:
    if not isinstance(row, dict) or any(
        type(row.get(key)) is not type(value) or row[key] != value
        for key, value in expected.items()
    ):
        raise ValueError("E13 evidence disagrees with its stopped attempt.")


def _utc(value: str) -> datetime:
    ts = datetime.fromisoformat(value)
    if ts.utcoffset() != timedelta(0):
        raise ValueError("E13 evidence time is not UTC.")
    return ts


def _verify_stopped(manifest: dict[str, Any], members: dict[str, bytes]) -> None:
    _require(
        manifest,
        schema_version=1,
        kind="sp2_capacity_stopped_attempt_archive",
        campaign_id=_CAMPAIGN,
    )
    attempt, run = manifest["attempt_id"], manifest["run_id"]
    source = {key: manifest[key] for key in ("source_sha", "source_tree")}
    if (
        not re.fullmatch(r"[0-9a-f]{32}", attempt)
        or not all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in source.values())
        or not isinstance(run, str)
        or not run
    ):
        raise ValueError("Malformed E13 identities.")

    ledger = "commissioning/ledger/episode-0001"
    phase = f"{ledger}-{attempt}-qualification"
    opening = f"{ledger}-opening.json"
    admission = f"{phase}-admission.json"
    result_name = f"{phase}-result.json"
    if {name for name in members if name.startswith("commissioning/ledger/")} != {
        opening,
        admission,
        result_name,
    }:
        raise ValueError(
            "E13 must preserve its original ledger without a recorded close."
        )
    _require(
        _object(members[opening]),
        **source,
        kind="episode_opening",
        campaign_id=_CAMPAIGN,
        episode=1,
        attempt_ids=[attempt],
    )
    result = _object(members[result_name])
    _require(
        result,
        kind="phase_result",
        episode=1,
        attempt_id=attempt,
        phase="qualification",
        outcome="stopped",
    )
    operations = result["used_operations"]
    if type(operations) is not int or not 0 < operations <= 6000:
        raise ValueError("Invalid E13 operation charge.")
    _verify_qualification(
        _object(members["qualification.json"]), attempt, run, source, operations
    )
    _verify_refusal_and_absence(
        members, attempt, source["source_sha"], _utc(result["recorded_at_utc"])
    )


def _verify_qualification(
    record: dict[str, Any],
    attempt: str,
    run: str,
    source: dict[str, str],
    operations: int,
) -> None:
    _require(
        record,
        stage=_STAGE,
        run_id=run,
        execution_mode="live",
        outcome="stopped",
        restoration_proven=False,
    )
    _require(record["authorization"], attempt_id=attempt)
    _require(
        record["source"],
        executed_sha=source["source_sha"],
        executed_tree=source["source_tree"],
    )
    _require(record["budget"], used_operations=operations)
    measurements = record["measurements"]
    expected = {"M-SP2-CAPACITY-PRODUCT", "M-SP2-CAPACITY-FINAL"}
    if not isinstance(measurements, list) or len(measurements) != len(expected):
        raise ValueError("E13 must record both measurements as unrun.")
    for row in measurements:
        _require(row, status="not_run", conclusion="not_evaluated")
        expected.remove(row["experiment_id"])


def _verify_refusal_and_absence(
    members: dict[str, bytes], attempt: str, source_sha: str, settled: datetime
) -> None:
    directory = f"commissioning/{attempt}"
    if f"{directory}/process-exit.json" in members:
        raise ValueError("E13 must preserve the refused managed retirement.")
    (retirement_name,) = (
        name
        for name in members
        if re.fullmatch(
            rf"{directory}/retirement-attempt-[0-9]{{8}}T[0-9]{{6}}Z\.json", name
        )
    )
    retirement = _object(members[retirement_name])
    _require(
        retirement,
        campaign_id=_CAMPAIGN,
        requested=False,
        refusal=["process_command_line_changed"],
    )
    _require(retirement["retirement_claim"], attempt_id=attempt)
    if any(
        field in retirement
        for field in ("disposition", "actual_exit_observed", "forced_termination")
    ):
        raise ValueError("E13 refusal includes a managed exit claim.")
    _require(_object(members["launcher/retire-exit.json"]), exit=2)
    _require(
        _object(members["launcher/open-episode-hold.json"]),
        attempt=attempt,
        episode=1,
        ownership_resolved=False,
    )
    failed_census = _object(members["launcher/exit-census.json"])
    _require(
        failed_census,
        attempt_id=attempt,
        source_sha=source_sha,
        error="process_census_unobservable:CalledProcessError",
    )
    last = _utc(failed_census["observed_at_utc"])
    if not settled <= _utc(retirement["observed_at_utc"]) <= last:
        raise ValueError("E13 refusal observations are out of order.")

    operator = _object(members["operator-exit-census.json"])
    _require(
        operator,
        attempt_id=attempt,
        source_sha=source_sha,
        method="Get-Process and Get-WmiObject",
        operator_report="closed_disposable_document_without_saving",
    )
    observations = operator["records"]
    if not isinstance(observations, list) or len(observations) != 2:
        raise ValueError("E13 requires both operator censuses.")
    for row in observations:
        _require(
            row,
            windows_process_count=0,
            wmi_process_count=0,
            pending_count=0,
            campaign_lock_present=False,
        )
        seen = _utc(row["observed_at_utc"])
        if not last < seen:
            raise ValueError("E13 operator censuses must be later and distinct.")
        last = seen
