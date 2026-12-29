"""Decide whether sealed E12 records establish the capacity campaigns' parent.

The reader has already matched every record to its seal and to the cumulative
index. These rules take the decoded records and raise on the first one that
does not describe a single, successful and cleanly retired mixed attempt.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..models.server_pt_campaign import CampaignAllowance, ServerPtCampaign
from ..models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
    ServiceStage,
)
from ..models.service_qualification import (
    SP2_MIXED_CLIENTS,
    QualificationRecord,
    QualificationStage,
    promotion_evidence_refusal,
    stage_definition,
)
from ..models.service_run_record import ServiceRunRecord
from .process_windows import BuildWindowSignature
from .server_pt_campaign_ledger import (
    LedgerTotals,
    episode_name,
    ledger_record_findings,
    ledger_totals,
    phase_record_name,
    unsettled_phases,
)
from .server_pt_process_exit import (
    empty_exit_census,
    empty_retirement_mailbox,
    exit_evidence_findings,
)

_PHASE = "qualification"
_PARENT_STAGE = QualificationStage.SP2_MIXED_PRODUCT
_ATTEMPT = re.compile(r"[0-9a-f]{32}")


@dataclass(frozen=True)
class ParentRequirement:
    """The campaign, closing episode and build a parent archive must show."""

    campaign: ServerPtCampaign
    allowance: CampaignAllowance
    episode: int
    build: str


@dataclass(frozen=True)
class ParentAttempt:
    """The one attempt E12 opened, with the ledger records that settle it."""

    required: ParentRequirement
    attempt_id: str
    #: The executed commit and tree that every other record must repeat.
    source: Mapping[str, Any]
    opening: Mapping[str, Any]
    closing: Mapping[str, Any]
    admission: Mapping[str, Any]
    result: Mapping[str, Any]


def settled_parent_totals(
    records: Mapping[str, Mapping[str, Any]], required: ParentRequirement
) -> LedgerTotals:
    """Require every closed episode of the parent campaign and total them."""
    campaign = required.campaign
    last = episode_name(required.episode)
    for name, record in records.items():
        if ledger_record_findings(name, record, records):
            raise ValueError("The parent contains invalid ledger records.")
    episodes = set(range(1, required.episode + 1))
    for kind in ("episode_opening", "episode_closing"):
        if {
            row["episode"] for row in records.values() if row["kind"] == kind
        } != episodes:
            raise ValueError("The parent is missing its closed episode history.")
    for row in records.values():
        if row["kind"] == "episode_opening" and (
            row["campaign_id"] != campaign.campaign_id
            or row["charter_sha256"] != campaign.charter_sha256
            or row["execution_purpose"] != campaign.purpose.value
        ):
            raise ValueError("The parent ledger belongs to another campaign authority.")
    for episode in episodes:
        closing = records[episode_name(episode) + "-closing"]
        if closing.get("unsettled_phases") != list(unsettled_phases(records, episode)):
            raise ValueError("A historical close contradicts its settled results.")
    closed = datetime.fromisoformat(records[f"{last}-closing"]["closed_at_utc"])
    # Every opening above is the parent's, which charges a stop what it used.
    totals = ledger_totals(
        records, required.allowance, closed, fully_charged_campaigns=frozenset()
    )
    if totals.open_episode is not None or unsettled_phases(records, required.episode):
        raise ValueError("The parent E12 ledger has unsettled authority.")
    return totals


def successful_parent_attempt(
    ledger: Mapping[str, Mapping[str, Any]],
    member_names: Iterable[str],
    required: ParentRequirement,
) -> ParentAttempt:
    """Return E12's only attempt after its close and archive scope are checked."""
    last = episode_name(required.episode)
    opening = ledger[f"{last}-opening"]
    closing = ledger[f"{last}-closing"]
    attempts = opening["attempt_ids"]
    if not isinstance(attempts, list) or len(attempts) != 1:
        raise ValueError("Parent E12 must declare exactly one attempt.")
    attempt = attempts[0]
    source = {key: opening[key] for key in ("source_sha", "source_tree")}
    if (
        not isinstance(attempt, str)
        or _ATTEMPT.fullmatch(attempt) is None
        or type(closing["qualification_exit"]) is not int
        or closing["qualification_exit"] != 0
        or closing["cleanup_state"] != "verified_clean"
        or closing["unsettled_phases"] != []
        or any(closing.get(key) != value for key, value in source.items())
    ):
        raise ValueError("The parent E12 close is not a successful mixed attempt.")
    if any(
        name.startswith("store/")
        and name not in {"store/index.json", "store/current-status.json"}
        and not name.startswith((f"store/{attempt}/", f"store/ledger/{last}-"))
        for name in member_names
    ):
        raise ValueError("E12 may only add store members of its own attempt.")
    admission, result = (
        phase_record_name(required.episode, attempt, _PHASE, kind)
        for kind in ("admission", "result")
    )
    if {name for name in ledger if name.startswith(f"{last}-")} != {
        f"{last}-opening",
        f"{last}-closing",
        admission,
        result,
    }:
        raise ValueError("The parent E12 ledger does not describe one qualification.")
    return ParentAttempt(
        required=required,
        attempt_id=attempt,
        source=source,
        opening=opening,
        closing=closing,
        admission=ledger[admission],
        result=ledger[result],
    )


def verify_parent_settlement(
    parent: ParentAttempt,
    status: Mapping[str, Any],
    status_sha256: str,
    seal: Mapping[str, Any],
) -> None:
    """Bind the archived status to its admission, grant, result and restoration."""
    stage = stage_definition(_PARENT_STAGE.value)
    if stage is None or stage.profile_version != "2":
        raise ValueError("The fixed parent mixed v2 profile is unavailable.")
    admission, result = parent.admission, parent.result
    if (
        seal
        != {
            "phase": _PHASE,
            "attempt_id": parent.attempt_id,
            "status_sha256": status_sha256,
        }
        or any(admission.get(key) != value for key, value in parent.source.items())
        or admission["draws_protected"] is not False
        or (admission["granted_operations"], admission["granted_seconds"])
        != (stage.budget.max_operations, stage.budget.max_seconds)
        or result["outcome"] != "completed"
        or status["outcome"] != "completed"
        or status["ledger_result"] != "recorded"
        or status["campaign_id"] != parent.required.campaign.campaign_id
        or (status["attempt_id"], status["episode"], status["stage"])
        != (parent.attempt_id, parent.required.episode, _PARENT_STAGE.value)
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


def parent_product_facts(
    parent: ParentAttempt, status: Mapping[str, Any], record: QualificationRecord
) -> dict[str, Any]:
    """Return the mixed product measurement of a promotable parent record."""
    if (
        record.authorization.get("attempt_id") != parent.attempt_id
        or not record.authorization.get("authorization_id")
        or record.authorization["authorization_id"]
        != parent.opening.get(
            "authorization_id", record.authorization["authorization_id"]
        )
        or record.source.executed_tree != parent.source["source_tree"]
        or record.run_id != status["run_id"]
        or record.budget.used_operations != parent.result["used_operations"]
        or record.completed_at is None
        or record.persist_error
        or promotion_evidence_refusal(
            record,
            stage=_PARENT_STAGE,
            executed_sha=parent.source["source_sha"],
            build=parent.required.build,
            channel="file",
        )
    ):
        raise ValueError(
            "Parent qualification lacks successful mixed v2 native evidence."
        )
    return next(
        item
        for item in record.measurements
        if item.experiment_id == "M-SP2-MIXED-PRODUCT"
    ).facts


def verify_parent_product(
    parent: ParentAttempt,
    run_id: str,
    facts: Mapping[str, Any],
    product: ServiceRunRecord,
) -> None:
    """Require the completed, verified product of the complete mixed cohort."""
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
        != (parent.source["source_sha"], parent.source["source_tree"])
        or (product.packet_tracer_version, product.transport)
        != (parent.required.build, "file")
        or product.deployment_id != "qualification/" + run_id
        or facts.get("entry_surface") != "private_candidate"
        or len(product.clients) != len(SP2_MIXED_CLIENTS)
        or {client.deployed_name for client in product.clients}
        != set(SP2_MIXED_CLIENTS)
        or {client.client_device_id for client in product.clients}
        != set(product.selected_clients)
    ):
        raise ValueError(
            "The sealed product is not the complete verified mixed cohort."
        )


def verify_parent_retirement(
    parent: ParentAttempt,
    qualification: QualificationRecord,
    *,
    launch: Mapping[str, Any],
    exit_record: Mapping[str, Any],
    census: Mapping[str, Any],
    census_sha256: str,
    signatures: Mapping[str, BuildWindowSignature],
) -> None:
    """Require the graceful exit of the owned process and an empty final census."""
    closing = parent.closing
    exit_at = datetime.fromisoformat(exit_record["observed_at_utc"])
    closed_at = datetime.fromisoformat(closing["closed_at_utc"])
    expected = {**parent.source, "campaign_id": parent.required.campaign.campaign_id}
    if (
        type(closing["retirement_exit"]) is not int
        or closing["retirement_exit"] != 0
        or exit_record["disposition"] != "exited"
        or exit_record["ownership_basis"] != "owned_qualification_restored"
        or launch["created_by_campaign"] is not True
        or launch["observed_product_version"] != parent.required.build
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
            signatures=signatures,
            allow_forced=False,
        )
        or any(
            row.get(key) != value
            for row in (launch, exit_record)
            for key, value in expected.items()
        )
        or closing["exit_census_sha256"] != census_sha256
        or qualification.completed_at is None
        or not qualification.completed_at <= exit_at <= closed_at
        or not _exit_census_matches(parent, census, exit_record, exit_at, closed_at)
    ):
        raise ValueError("Parent owned retirement or final empty census is unverified.")


def _exit_census_matches(
    parent: ParentAttempt,
    census: Mapping[str, Any],
    exit_record: Mapping[str, Any],
    exit_at: datetime,
    closed_at: datetime,
) -> bool:
    closing, attempt = parent.closing, parent.attempt_id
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
        == (attempt, parent.required.episode, _PARENT_STAGE.value)
        and census["process_error"] == ""
        and census["mailbox_files"] == []
        and exit_at <= datetime.fromisoformat(census["observed_at_utc"]) <= closed_at
    )
