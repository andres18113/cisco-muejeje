"""Read the sealed mixed E12 archive required by the SP-2 capacity successor."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from ...application.use_cases import sp2_capacity_successor as successor
from ...application.use_cases.server_pt_campaign import SP2_CAMPAIGN
from ...application.use_cases.server_pt_campaign_ledger import (
    SP2_ALLOWANCE,
    LedgerTotals,
    episode_name,
    ledger_record_findings,
    ledger_totals,
    phase_record_name,
    unsettled_phases,
)
from ...application.use_cases.server_pt_process_evidence import (
    empty_exit_census,
    empty_retirement_mailbox,
    exit_evidence_findings,
)
from ...domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
    ServiceStage,
)
from ...domain.enterprise.models.service_qualification import (
    SP2_MIXED_CLIENTS,
    QualificationRecord,
    QualificationStage,
    promotion_evidence_refusal,
    stage_definition,
)
from ...domain.enterprise.models.service_run_record import ServiceRunRecord
from ...shared.utils import resolve_within
from .sp2_capacity_history import (
    LOCAL_ARCHIVE,
    PUBLIC_HISTORY,
    CampaignSnapshot,
    SealedArchive,
    digest,
    load_historical_index,
)
from .sp2_capacity_product_evidence import verify_product_checks

PARENT_ARCHIVE = LOCAL_ARCHIVE / "e12"
_PARENT_STAGE = QualificationStage.SP2_MIXED_PRODUCT
_PARENT_NAME = episode_name(successor.PARENT_EPISODE)
_DIGEST = re.compile(r"[0-9a-f]{64}")
_ATTEMPT = re.compile(r"[0-9a-f]{32}")


def capacity_parent_refusal(governed_root: Path) -> str:
    """Validate the reviewed pin and evidence before composing successor authority."""
    pin = successor.PARENT_MANIFEST_SHA256
    if not isinstance(pin, str) or _DIGEST.fullmatch(pin) is None:
        return "capacity_successor_parent_unpinned"
    try:
        root = governed_root.resolve()
        paths = (PUBLIC_HISTORY, LOCAL_ARCHIVE / "e11", PARENT_ARCHIVE)
        resolved = tuple(resolve_within(root, path.as_posix()) for path in paths)
        if tuple(path.relative_to(root) for path in resolved) != paths:
            raise ValueError("A fixed parent archive path is redirected.")
        verify_parent_capture(*resolved, pin)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "capacity_successor_parent_unverified"
    return ""


def verify_parent_capture(
    public_history: Path, e11: Path, e12: Path, manifest_sha256: str
) -> LedgerTotals:
    """Verify already-captured evidence in place and return its settled totals."""
    history, inherited = load_historical_index(
        resolve_within(public_history, "e10"), e11
    )
    archive = CampaignSnapshot(SealedArchive(e12, manifest_sha256), history, inherited)
    archive.verify_source_map(public_history)
    ledger, totals = _parent_ledger(archive)
    opening = ledger[f"{_PARENT_NAME}-opening"]
    closing = ledger[f"{_PARENT_NAME}-closing"]
    attempts = opening["attempt_ids"]
    if not isinstance(attempts, list) or len(attempts) != 1:
        raise ValueError("Parent E12 must declare exactly one attempt.")
    attempt = attempts[0]
    identity = {key: opening[key] for key in ("source_sha", "source_tree")}
    if (
        not isinstance(attempt, str)
        or _ATTEMPT.fullmatch(attempt) is None
        or type(closing["qualification_exit"]) is not int
        or closing["qualification_exit"] != 0
        or closing["cleanup_state"] != "verified_clean"
        or closing["unsettled_phases"] != []
        or any(closing.get(key) != value for key, value in identity.items())
    ):
        raise ValueError("The parent E12 close is not a successful mixed attempt.")
    if any(
        name.startswith("store/")
        and name not in {"store/index.json", "store/current-status.json"}
        and not name.startswith((f"store/{attempt}/", f"store/ledger/{_PARENT_NAME}-"))
        for name in archive.archive.digests
    ):
        raise ValueError("E12 may only add store members of its own attempt.")
    expected_records = {
        f"{_PARENT_NAME}-opening",
        f"{_PARENT_NAME}-closing",
        *(
            phase_record_name(successor.PARENT_EPISODE, attempt, "qualification", kind)
            for kind in ("admission", "result")
        ),
    }
    if {
        name for name in ledger if name.startswith(f"{_PARENT_NAME}-")
    } != expected_records:
        raise ValueError("The parent E12 ledger does not describe one qualification.")
    record = _verify_parent_product(archive, ledger, attempt, opening, identity)
    _verify_parent_retirement(archive, attempt, closing, identity, record)
    return totals


def _parent_ledger(
    archive: CampaignSnapshot,
) -> tuple[dict[str, dict[str, Any]], LedgerTotals]:
    records = archive.ledger()
    for name, record in records.items():
        if ledger_record_findings(name, record, records):
            raise ValueError("The parent contains invalid ledger records.")
    episodes = set(range(1, successor.PARENT_EPISODE + 1))
    for kind in ("episode_opening", "episode_closing"):
        if {
            row["episode"] for row in records.values() if row["kind"] == kind
        } != episodes:
            raise ValueError("The parent is missing its closed episode history.")
    for row in records.values():
        if row["kind"] == "episode_opening" and (
            row["campaign_id"] != SP2_CAMPAIGN.campaign_id
            or row["charter_sha256"] != SP2_CAMPAIGN.charter_sha256
            or row["execution_purpose"] != SP2_CAMPAIGN.purpose.value
        ):
            raise ValueError("The parent ledger belongs to another campaign authority.")
    for episode in episodes:
        closing = records[episode_name(episode) + "-closing"]
        if closing.get("unsettled_phases") != list(unsettled_phases(records, episode)):
            raise ValueError("A historical close contradicts its settled results.")
    closed = datetime.fromisoformat(records[f"{_PARENT_NAME}-closing"]["closed_at_utc"])
    totals = ledger_totals(records, SP2_ALLOWANCE, closed)
    if totals.open_episode is not None or unsettled_phases(
        records, successor.PARENT_EPISODE
    ):
        raise ValueError("The parent E12 ledger has unsettled authority.")
    return records, totals


def _verify_parent_product(
    archive: CampaignSnapshot,
    ledger: dict[str, dict[str, Any]],
    attempt: str,
    opening: dict[str, Any],
    identity: dict[str, Any],
) -> QualificationRecord:
    phase = "qualification"
    stage = stage_definition(_PARENT_STAGE.value)
    if stage is None or stage.profile_version != "2":
        raise ValueError("The fixed parent mixed v2 profile is unavailable.")
    admission = ledger[
        phase_record_name(successor.PARENT_EPISODE, attempt, phase, "admission")
    ]
    result = ledger[
        phase_record_name(successor.PARENT_EPISODE, attempt, phase, "result")
    ]
    status_name = f"store/{attempt}/qualification-status.json"
    status = archive.mapping(status_name)
    seal = archive.mapping(f"store/{attempt}/qualification-archive-admission.json")
    if (
        seal
        != {
            "phase": phase,
            "attempt_id": attempt,
            "status_sha256": digest(archive.read(status_name)),
        }
        or any(admission.get(key) != value for key, value in identity.items())
        or admission["draws_protected"] is not False
        or (admission["granted_operations"], admission["granted_seconds"])
        != (stage.budget.max_operations, stage.budget.max_seconds)
        or result["outcome"] != "completed"
        or status["outcome"] != "completed"
        or status["ledger_result"] != "recorded"
        or status["campaign_id"] != SP2_CAMPAIGN.campaign_id
        or (status["attempt_id"], status["episode"], status["stage"])
        != (attempt, successor.PARENT_EPISODE, _PARENT_STAGE.value)
        or status["restoration_proven"] is not True
        or not 0
        < result["used_operations"]
        == status["operations_used"]
        <= stage.budget.max_operations
        or not 0
        < result["active_seconds"]
        == status["active_seconds"]
        <= stage.budget.max_seconds
    ):
        raise ValueError(
            "Parent qualification did not settle with the granted authority."
        )
    record = QualificationRecord.model_validate_json(
        archive.source(attempt, "qualification-record", "record", status["record_path"])
    )
    if (
        record.authorization.get("attempt_id") != attempt
        or not record.authorization.get("authorization_id")
        or record.authorization["authorization_id"]
        != opening.get("authorization_id", record.authorization["authorization_id"])
        or record.source.executed_tree != identity["source_tree"]
        or record.run_id != status["run_id"]
        or record.budget.used_operations != result["used_operations"]
        or record.completed_at is None
        or record.persist_error
        or promotion_evidence_refusal(
            record,
            stage=_PARENT_STAGE,
            executed_sha=identity["source_sha"],
            build=successor.BUILD,
            channel="file",
        )
    ):
        raise ValueError(
            "Parent qualification lacks successful mixed v2 native evidence."
        )
    measurement = next(
        item
        for item in record.measurements
        if item.experiment_id == "M-SP2-MIXED-PRODUCT"
    )
    product = ServiceRunRecord.model_validate_json(
        archive.source(
            attempt,
            "product-record",
            "product",
            measurement.facts["product_record_path"],
        )
    )
    if (
        not product.bound
        or product.status is not ServiceRunStatus.VERIFIED
        or product.refusal_code is not ServiceEntryRefusal.NONE
        or product.persisted_stage is not ServiceStage.COMPLETED
        or product.persist_error
        or product.e5_effect_uncertain
        or product.completed_at is None
        or product.source_tree.dirty is not False
        or (product.source_tree.sha, product.source_tree.tree)
        != (identity["source_sha"], identity["source_tree"])
        or (product.packet_tracer_version, product.transport)
        != (successor.BUILD, "file")
        or product.deployment_id != "qualification/" + record.run_id
        or measurement.facts.get("entry_surface") != "private_candidate"
        or len(product.clients) != len(SP2_MIXED_CLIENTS)
        or {client.deployed_name for client in product.clients}
        != set(SP2_MIXED_CLIENTS)
        or {client.client_device_id for client in product.clients}
        != set(product.selected_clients)
    ):
        raise ValueError(
            "The sealed product is not the complete verified mixed cohort."
        )
    verify_product_checks(product, measurement.facts)
    return record


def _verify_parent_retirement(
    archive: CampaignSnapshot,
    attempt: str,
    closing: dict[str, Any],
    identity: dict[str, Any],
    qualification: QualificationRecord,
) -> None:
    launch = archive.mapping(f"store/{attempt}/process-launch.json")
    exit_record = archive.mapping(f"store/{attempt}/process-exit.json")
    census_name = "lead/11-exit-census.json"
    census = archive.archive.mapping(census_name)
    exit_at = datetime.fromisoformat(exit_record["observed_at_utc"])
    closed_at = datetime.fromisoformat(closing["closed_at_utc"])
    if (
        type(closing["retirement_exit"]) is not int
        or closing["retirement_exit"] != 0
        or exit_record["disposition"] != "exited"
        or exit_record["ownership_basis"] != "owned_qualification_restored"
        or launch["created_by_campaign"] is not True
        or launch["observed_product_version"] != successor.BUILD
        or (
            qualification.authorization.get("process_id"),
            qualification.authorization.get("process_path"),
        )
        != (launch["pid"], launch["process_path"])
        or qualification.diagnostic_lifecycle.get("process_incarnation")
        != launch["process_incarnation"]
        or qualification.diagnostic_lifecycle_postflight.get("process_incarnation")
        != launch["process_incarnation"]
        or exit_evidence_findings(
            launch,
            exit_record,
            process_count=exit_record["process_count"],
            allow_forced=False,
        )
        or any(
            row.get(key) != value
            for row in (launch, exit_record)
            for key, value in (
                identity | {"campaign_id": SP2_CAMPAIGN.campaign_id}
            ).items()
        )
        or closing["exit_census_sha256"] != digest(archive.archive.read(census_name))
        or qualification.completed_at is None
        or not qualification.completed_at <= exit_at <= closed_at
        or not _exit_census_matches(
            census, closing, exit_record, attempt, exit_at, closed_at
        )
    ):
        raise ValueError("Parent owned retirement or final empty census is unverified.")


def _exit_census_matches(
    census: dict[str, Any],
    closing: dict[str, Any],
    exit_record: dict[str, Any],
    attempt: str,
    exit_at: datetime,
    closed_at: datetime,
) -> bool:
    if census["campaign_lock_present"] is not False or census["processes"] != []:
        return False
    if census.keys() == {"campaign_lock_present", "error", "pending", "processes"}:
        return (
            empty_exit_census(census)
            and (closing["attempt_id"], closing["stage"], closing["exit_disposition"])
            == (attempt, _PARENT_STAGE.value, exit_record["disposition"])
            and empty_retirement_mailbox(exit_record["mailbox_after_exit"])
        )
    return (
        (census["attempt_id"], census["episode"], census["stage"])
        == (attempt, successor.PARENT_EPISODE, _PARENT_STAGE.value)
        and census["process_error"] == ""
        and census["mailbox_files"] == []
        and exit_at <= datetime.fromisoformat(census["observed_at_utc"]) <= closed_at
    )
