"""Verify a governed SP-2 qualification and owned Windows exit."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from ...application.use_cases import sp2_capacity_successor as successor
from ...application.use_cases.server_pt_campaign_ledger import (
    episode_name,
    ledger_record_findings,
    phase_record_name,
)
from ...application.use_cases.server_pt_process_evidence import (
    empty_exit_census,
    empty_retirement_mailbox,
    exit_evidence_findings,
)
from ...infrastructure.persistence.server_pt_commissioning_store import (
    ServerPtCommissioningStore,
)
from ...shared.utils import resolve_within

_CENSUS_LIMIT = 16 * 1024
_CENSUS_ROOT = PurePosixPath("data/services/sp2-governed")


@dataclass(frozen=True)
class CloseQualification:
    """Exact stage and resource scope selected by the campaign authority."""

    episode: int
    stage: str
    operations: int
    seconds: int
    before_limit_seconds: int
    census_root: PurePosixPath = _CENSUS_ROOT


def capacity_close_evidence(
    store: ServerPtCommissioningStore,
    records: Mapping[str, Mapping[str, Any]],
    closing: Mapping[str, Any],
    charter_sha256: str,
    check_started_at: datetime,
) -> tuple[dict[str, object], list[str]]:
    """Check the original single private capacity episode's indexed evidence."""
    recorded = records["episode-0001-opening"]
    attempt = recorded["attempt_ids"][0]
    opening = successor.bound_opening(
        records, attempt, charter_sha256, campaign_id=store.campaign_id
    )
    if opening is None or any(not name.startswith("episode-0001-") for name in records):
        return {}, [
            "qualification_archive_unverified",
            "retirement_unverified",
            "exit_census_unverified",
        ]
    scope = CloseQualification(
        1,
        successor.PROFILE_ID,
        successor.STAGE_OPERATIONS,
        successor.STAGE_SECONDS,
        successor.LIFECYCLE_SECONDS_PER_SIDE,
    )
    return qualification_close_evidence(
        store, records, closing, opening, scope, check_started_at
    )


def qualification_close_evidence(
    store: ServerPtCommissioningStore,
    records: Mapping[str, Mapping[str, Any]],
    closing: Mapping[str, Any],
    opening: Mapping[str, Any],
    scope: CloseQualification,
    check_started_at: datetime,
    *,
    historical: bool = False,
) -> tuple[dict[str, object], list[str]]:
    """Check qualification, retirement and census against an admitted opening."""
    findings = []
    proof: dict[str, object] = {}
    attempt = opening["attempt_ids"][0]
    identity = {key: opening.get(key) for key in ("source_sha", "source_tree")}
    if any(
        closing.get(key) != value
        for key, value in {
            **identity,
            "attempt_id": attempt,
            "stage": scope.stage,
        }.items()
    ):
        findings.append("closing_identity_unverified")
    if (
        type(closing.get("qualification_exit")) is not int
        or closing["qualification_exit"] != 0
    ):
        findings.append("qualification_exit_unverified")

    try:
        result = _qualification(store, records, opening, scope, attempt, historical)
    except (OSError, ValueError, KeyError, TypeError):
        result = None
        findings.append("qualification_archive_unverified")
    try:
        if result is None:
            raise ValueError("The normal exit has no verified qualification result.")
        exit_proof, exit_at = _retirement(
            store, closing, opening, attempt, result, check_started_at, historical
        )
        proof.update(exit_proof)
    except (OSError, ValueError, KeyError, TypeError):
        exit_at = None
        findings.append("retirement_unverified")
    try:
        if exit_at is None:
            raise ValueError("The census has no verified preceding exit observation.")
        proof["exit_census_raw"] = _exit_census(
            store.root,
            closing,
            attempt,
            opening["source_sha"],
            exit_at,
            check_started_at,
            scope.census_root,
        )
    except (OSError, ValueError, KeyError, TypeError):
        findings.append("exit_census_unverified")
    return proof, findings


def _qualification(
    store: ServerPtCommissioningStore,
    records: Mapping[str, Mapping[str, Any]],
    opening: Mapping[str, Any],
    scope: CloseQualification,
    attempt: str,
    historical: bool,
) -> Mapping[str, Any]:
    prefix = episode_name(scope.episode)
    admission_name = phase_record_name(
        scope.episode, attempt, "qualification", "admission"
    )
    result_name = phase_record_name(scope.episode, attempt, "qualification", "result")
    expected_records = {prefix + "-opening", admission_name, result_name}
    if historical:
        expected_records.add(prefix + "-closing")
    if (
        records.get(prefix + "-opening") != opening
        or {name for name in records if name.startswith(prefix + "-")}
        != expected_records
        or any(
            ledger_record_findings(name, row, records) for name, row in records.items()
        )
    ):
        raise ValueError(
            "The close does not describe a completed authorized qualification."
        )

    admission, result = records[admission_name], records[result_name]
    admitted_at = datetime.fromisoformat(admission["admitted_at_utc"])
    before = (
        admitted_at - datetime.fromisoformat(str(opening["opened_at_utc"]))
    ).total_seconds()
    if (
        any(admission.get(key) != opening[key] for key in ("source_sha", "source_tree"))
        or admission["draws_protected"] is not False
        or (admission["granted_operations"], admission["granted_seconds"])
        != (scope.operations, scope.seconds)
        or (
            admission["before_qualification_seconds"],
            admission["before_limit_seconds"],
        )
        != (before, scope.before_limit_seconds)
        or result["outcome"] != "completed"
    ):
        raise ValueError("The qualification grant or result is incoherent.")

    status = store.require_immutable_phase(attempt, "qualification", "completed")
    qualification = store.load_external_source_reference(
        attempt, "qualification-record"
    )
    product = store.load_external_source_reference(attempt, "product-record")
    if (
        (
            status["phase"],
            status["attempt_id"],
            status["episode"],
            status["campaign_id"],
            status["stage"],
        )
        != ("qualification", attempt, scope.episode, store.campaign_id, scope.stage)
        or status["ledger_result"] != "recorded"
        or status["restoration_proven"] is not True
        or status["workspace_baseline_observed"] is not True
        or status["workspace_baseline_empty"] is not True
        or status["effects_dispatched"] is not True
        or status.get("primary_failure", "")
        or status.get("refusals", [])
        or status.get("archive_findings", [])
        or not isinstance(status["run_id"], str)
        or not status["run_id"]
        or type(status["operations_used"]) is not int
        or type(status["active_seconds"]) not in (int, float)
        or (status["operations_used"], status["active_seconds"])
        != (result["used_operations"], result["active_seconds"])
        or not isinstance(status["record_path"], str)
        or not status["record_path"]
        or qualification["path"]
        != store.relative_path(store.root / Path(status["record_path"]))
        or qualification["path"] == product["path"]
    ):
        raise ValueError(
            "The sealed qualification status contradicts its ledger or citations."
        )
    return result


def _retirement(
    store: ServerPtCommissioningStore,
    closing: Mapping[str, Any],
    opening: Mapping[str, Any],
    attempt: str,
    result: Mapping[str, Any],
    check_started_at: datetime,
    historical: bool,
) -> tuple[dict[str, object], datetime]:
    launch = store.load_process_launch(attempt)
    exit_record = store.load_process_exit(attempt)
    path = store.record_path_for(attempt, "process-exit")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    status = closing if historical else store.load_current_status()
    expected_status = (
        {"process_exit_path": store.relative_path(path), "process_exit_sha256": sha}
        if historical
        else {
            "phase": "retirement",
            "outcome": "exited",
            "attempt_id": attempt,
            "process_id": exit_record["pid"],
            "ownership_basis": exit_record["ownership_basis"],
            "exit_sha256": sha,
        }
    )
    identity = {
        key: opening[key]
        for key in (
            "campaign_id",
            "charter_sha256",
            "execution_purpose",
            "source_sha",
            "source_tree",
        )
    }
    claim = exit_record["retirement_claim"]
    release = store.load_retirement_claim_release(attempt, claim["holder"])
    exit_at = datetime.fromisoformat(exit_record["observed_at_utc"])
    if (
        closing.get("cleanup_state") != "verified_clean"
        or type(closing.get("retirement_exit")) is not int
        or closing["retirement_exit"] != 0
        or closing["exit_disposition"] != "exited"
        or exit_record["disposition"] != "exited"
        or exit_record["ownership_basis"] != "owned_qualification_restored"
        or any(
            row.get(key) != value
            for row in (launch, exit_record)
            for key, value in identity.items()
        )
        or launch["created_by_campaign"] is not True
        or launch["observed_product_version"] != opening["build"]
        or not exit_record.get("process_census_readings")
        or not empty_retirement_mailbox(exit_record["mailbox_after_exit"])
        or exit_evidence_findings(
            launch, exit_record, process_count=exit_record["process_count"]
        )
        or (
            claim["attempt_id"],
            release["attempt_id"],
            release["claim_holder"],
            release["campaign_id"],
        )
        != (attempt, attempt, claim["holder"], store.campaign_id)
        or release["released"] is not True
        or release["release_findings"] != []
        or type(release["retirement_result_before_release"]) is not int
        or release["retirement_result_before_release"] != 0
        or not datetime.fromisoformat(result["recorded_at_utc"])
        <= exit_at
        <= datetime.fromisoformat(release["observed_at_utc"])
        <= check_started_at
        or any(status.get(key) != value for key, value in expected_status.items())
    ):
        raise ValueError(
            "The indexed retirement does not establish a clean owned exit."
        )
    return {
        "process_exit_path": store.relative_path(path),
        "process_exit_sha256": sha,
    }, exit_at


def _exit_census(
    root: Path,
    closing: Mapping[str, Any],
    attempt: str,
    source_sha: str,
    exit_at: datetime,
    check_started_at: datetime,
    census_root: PurePosixPath = _CENSUS_ROOT,
) -> str:
    relative = closing["exit_census_path"]
    expected = census_root / attempt / "exit-census.json"
    if relative != expected.as_posix():
        raise ValueError(
            "The exit census path does not belong to the admitted attempt."
        )
    path = resolve_within(root, *expected.parts)
    if path.relative_to(root).as_posix() != relative or not path.is_file():
        raise ValueError("The exit census path does not name its original file.")
    with path.open("rb") as source:
        raw = source.read(_CENSUS_LIMIT + 1)
    if (
        len(raw) > _CENSUS_LIMIT
        or hashlib.sha256(raw).hexdigest() != closing["exit_census_sha256"]
    ):
        raise ValueError("The exit census is missing its exact digest.")
    contents = raw.decode("utf-8")
    census = json.loads(contents)
    if not isinstance(census, dict):
        raise ValueError("The exit census is not an object.")
    observed_at = datetime.fromisoformat(census.pop("observed_at_utc"))
    if (
        census.pop("attempt_id") != attempt
        or census.pop("source_sha") != source_sha
        or observed_at.utcoffset() != timedelta(0)
        or not exit_at <= observed_at <= check_started_at
        or not empty_exit_census(census)
    ):
        raise ValueError(
            "The exit census does not prove absence for this attempt and source."
        )
    return contents
