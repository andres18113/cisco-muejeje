"""Decide whether sealed records prove a settled stop of a capacity attempt.

The reader has already matched every member to its seal. These rules judge only
the bytes they are given: E13, which stopped without a managed exit, and the
later attempts that restored, retired and closed normally.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any

from ..models.service_qualification import QualificationStage

_STAGE = QualificationStage.SP2_CAPACITY_PRODUCT.value


def evidence_digest(raw: bytes) -> str:
    """Hash the original evidence bytes."""
    return hashlib.sha256(raw).hexdigest()


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate fields in E13 evidence.")
    return fields


def evidence_object(raw: bytes) -> dict[str, Any]:
    """Decode one JSON object, refusing duplicate fields."""
    obj = json.loads(raw, object_pairs_hook=_pairs)
    if not isinstance(obj, dict):
        raise ValueError("E13 evidence is not an object.")
    return obj


def require_fields(row: object, **expected: object) -> None:
    """Require exact values of the exact types the evidence declares."""
    if not isinstance(row, dict) or any(
        type(row.get(key)) is not type(value) or row[key] != value
        for key, value in expected.items()
    ):
        raise ValueError("E13 evidence disagrees with its stopped attempt.")


def utc_time(value: str) -> datetime:
    """Parse one timestamp recorded in UTC."""
    ts = datetime.fromisoformat(value)
    if ts.utcoffset() != timedelta(0):
        raise ValueError("E13 evidence time is not UTC.")
    return ts


def verify_restored_stop(members: dict[str, bytes], campaign: str) -> None:
    """Check a settled stop with proven restoration, exit and empty census."""
    store = f"data/commissioning/{campaign}"
    opening = evidence_object(members[f"{store}/ledger/episode-0001-opening.json"])
    (attempt,) = opening["attempt_ids"]
    source = {key: opening[key] for key in ("source_sha", "source_tree")}
    require_fields(opening, kind="episode_opening", campaign_id=campaign, episode=1)
    result = evidence_object(
        members[f"{store}/ledger/episode-0001-{attempt}-qualification-result.json"]
    )
    require_fields(result, attempt_id=attempt, phase="qualification", outcome="stopped")
    require_fields(
        evidence_object(members[f"{store}/{attempt}/qualification-status.json"]),
        attempt_id=attempt,
        stage=_STAGE,
        outcome="stopped",
        ledger_result="recorded",
        restoration_proven=True,
        operations_used=result["used_operations"],
    )
    exit_record = evidence_object(members[f"{store}/{attempt}/process-exit.json"])
    require_fields(exit_record, **source, disposition="exited")
    census_path = f"data/services/sp2-governed/{attempt}/exit-census.json"
    census = evidence_object(members[census_path])
    require_fields(
        census,
        attempt_id=attempt,
        source_sha=source["source_sha"],
        campaign_lock_present=False,
        error="",
        pending=[],
        processes=[],
    )
    closing = evidence_object(members[f"{store}/ledger/episode-0001-closing.json"])
    require_fields(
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
        exit_census_sha256=evidence_digest(members[census_path]),
    )
    times = [
        utc_time(result["recorded_at_utc"]),
        utc_time(exit_record["observed_at_utc"]),
        utc_time(census["observed_at_utc"]),
        utc_time(closing["closed_at_utc"]),
    ]
    if times != sorted(times):
        raise ValueError("The closing observations are out of order.")


def verify_stopped_attempt(
    manifest: dict[str, Any], members: dict[str, bytes], campaign: str
) -> None:
    """Check the E13 stop, its refused retirement and both operator censuses."""
    require_fields(
        manifest,
        schema_version=1,
        kind="sp2_capacity_stopped_attempt_archive",
        campaign_id=campaign,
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
    require_fields(
        evidence_object(members[opening]),
        **source,
        kind="episode_opening",
        campaign_id=campaign,
        episode=1,
        attempt_ids=[attempt],
    )
    result = evidence_object(members[result_name])
    require_fields(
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
        evidence_object(members["qualification.json"]), attempt, run, source, operations
    )
    _verify_refusal_and_absence(
        members,
        campaign,
        attempt,
        source["source_sha"],
        utc_time(result["recorded_at_utc"]),
    )


def _verify_qualification(
    record: dict[str, Any],
    attempt: str,
    run: str,
    source: dict[str, str],
    operations: int,
) -> None:
    require_fields(
        record,
        stage=_STAGE,
        run_id=run,
        execution_mode="live",
        outcome="stopped",
        restoration_proven=False,
    )
    require_fields(record["authorization"], attempt_id=attempt)
    require_fields(
        record["source"],
        executed_sha=source["source_sha"],
        executed_tree=source["source_tree"],
    )
    require_fields(record["budget"], used_operations=operations)
    measurements = record["measurements"]
    expected = {"M-SP2-CAPACITY-PRODUCT", "M-SP2-CAPACITY-FINAL"}
    if not isinstance(measurements, list) or len(measurements) != len(expected):
        raise ValueError("E13 must record both measurements as unrun.")
    for row in measurements:
        require_fields(row, status="not_run", conclusion="not_evaluated")
        expected.remove(row["experiment_id"])


def _verify_refusal_and_absence(
    members: dict[str, bytes],
    campaign: str,
    attempt: str,
    source_sha: str,
    settled: datetime,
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
    retirement = evidence_object(members[retirement_name])
    require_fields(
        retirement,
        campaign_id=campaign,
        requested=False,
        refusal=["process_command_line_changed"],
    )
    require_fields(retirement["retirement_claim"], attempt_id=attempt)
    if any(
        field in retirement
        for field in ("disposition", "actual_exit_observed", "forced_termination")
    ):
        raise ValueError("E13 refusal includes a managed exit claim.")
    require_fields(evidence_object(members["launcher/retire-exit.json"]), exit=2)
    require_fields(
        evidence_object(members["launcher/open-episode-hold.json"]),
        attempt=attempt,
        episode=1,
        ownership_resolved=False,
    )
    failed_census = evidence_object(members["launcher/exit-census.json"])
    require_fields(
        failed_census,
        attempt_id=attempt,
        source_sha=source_sha,
        error="process_census_unobservable:CalledProcessError",
    )
    last = utc_time(failed_census["observed_at_utc"])
    if not settled <= utc_time(retirement["observed_at_utc"]) <= last:
        raise ValueError("E13 refusal observations are out of order.")

    operator = evidence_object(members["operator-exit-census.json"])
    require_fields(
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
        require_fields(
            row,
            windows_process_count=0,
            wmi_process_count=0,
            pending_count=0,
            campaign_lock_present=False,
        )
        seen = utc_time(row["observed_at_utc"])
        if not last < seen:
            raise ValueError("E13 operator censuses must be later and distinct.")
        last = seen
