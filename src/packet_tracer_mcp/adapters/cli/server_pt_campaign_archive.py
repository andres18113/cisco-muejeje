"""Campaign archive and ledger writes shared by the Server-PT campaign CLIs.

The commissioning CLI and the qualification CLI both record experimental
phases in one campaign store: a ledger admission before contact, a result
after it, and an indexed, hash-verified status. They share these helpers
rather than importing each other, which would make the two adapters one
import cycle.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from ...application.use_cases import sp2_capacity_successor as capacity_successor
from ...application.use_cases import sp2_registered_acceptance as registered
from ...application.use_cases import sp4_acceptance as live
from ...application.use_cases import sp4_measurement as probe
from ...application.use_cases.server_pt_campaign import ServerPtCampaign
from ...application.use_cases.server_pt_campaign_ledger import (
    allowance_for,
    phase_admission_findings,
    phase_record_name,
)
from ...application.use_cases.server_pt_process_evidence import empty_retirement_mailbox
from ...domain.enterprise.models.service_qualification import RepositoryIdentity
from ...infrastructure.persistence.server_pt_commissioning_store import (
    ServerPtCommissioningStore,
)
from .sp2_capacity_close import CloseQualification, qualification_close_evidence


def sp4_close_evidence(store, records, closing, episode, now, *, historical=False):
    """Verify the indexed qualification, product record, owned exit and census."""
    profile = live.episode_for(episode)
    opening = live.bound_opening(
        records, episode, live.attempt_id_for(episode), historical=historical
    )
    if not opening or not profile:
        return {}, ["sp4_opening_unverified"]
    scope = CloseQualification(
        episode,
        profile.stage.value,
        profile.operations,
        profile.seconds,
        live.LIFECYCLE_SECONDS_PER_SIDE,
        PurePosixPath("data/services/sp4-governed"),
    )
    return qualification_close_evidence(
        store, records, closing, opening, scope, now, historical=historical
    )


def sp4_live_predecessor_verified(
    root: Path, episode: int, sha: str, tree: str
) -> bool:
    """Rehash the sealed successful probe, plus the same-source passing E1 for E2."""
    try:
        stopped = ServerPtCommissioningStore(root, live.STOPPED_ID)
        if (
            not stopped.index_exists()
            or hashlib.sha256(stopped.index_bytes()).hexdigest() != live.STOPPED_INDEX
            or stopped.verify_index()
        ):
            return False
        prior = ServerPtCommissioningStore(root, probe.ID)
        if (
            not prior.index_exists()
            or hashlib.sha256(prior.index_bytes()).hexdigest() != live.PRIOR_INDEX
            or prior.verify_index()
        ):
            return False
        records = prior.ledger_records()
        closing = records["episode-0001-closing"]
        if (
            closing.get("attempt_id") != probe.ATTEMPT
            or closing.get("stage") != "SP4-P"
            or closing.get("cleanup_state") != "verified_clean"
            or closing.get("exit_disposition") != "exited"
            or closing.get("qualification_exit") != 0
            or closing.get("retirement_exit") != 0
            or closing.get("unsettled_phases") != []
            or records[phase_record_name(1, probe.ATTEMPT, "qualification", "result")][
                "outcome"
            ]
            != "completed"
        ):
            return False
        if type(episode) is not int or episode not in (1, 2):
            return False
        if episode == 1:
            return True
        store = ServerPtCommissioningStore(root, live.ID)
        if store.verify_index():
            return False
        records = store.ledger_records()
        if not live.first_completed(records, sha, tree):
            return False
        closing = records["episode-0001-closing"]
        closed = datetime.fromisoformat(closing["closed_at_utc"])
        lifecycle = live.lifecycle_report(records, 1, closed)
        proof, findings = sp4_close_evidence(
            store, records, closing, 1, closed, historical=True
        )
        return (
            not findings
            and not lifecycle["findings"]
            and lifecycle == closing.get("lifecycle")
            and empty_retirement_mailbox(closing["mailbox_at_close"])
            and all(closing.get(k) == v for k, v in proof.items())
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def refresh_archive(
    store: ServerPtCommissioningStore, status: Mapping[str, object]
) -> tuple[str, ...]:
    """Update one current projection and verify the single hash index."""
    try:
        store.update_current_status(status)
        store.refresh_index()
        return store.verify_index()
    except (OSError, ValueError) as exc:
        return (f"archive_index_unavailable:{type(exc).__name__}",)


def archive_or_stop(
    store: ServerPtCommissioningStore, status: dict[str, object]
) -> None:
    """Never report phase success when its source-byte index is unverified."""
    findings = refresh_archive(store, status)
    if not findings:
        try:
            store.save_archive_admission(
                str(status["attempt_id"]), str(status["phase"])
            )
            store.refresh_index()
            findings = store.verify_index()
        except (OSError, ValueError, KeyError) as exc:
            findings = (f"archive_admission_unavailable:{type(exc).__name__}",)
        if not findings:
            return
    status["outcome"] = "stopped"
    status["archive_findings"] = list(findings)
    try:
        store.update_current_status(status)
        store.refresh_index()
    except (OSError, ValueError):
        pass


def ledger_admit(
    store: ServerPtCommissioningStore,
    campaign: ServerPtCampaign,
    episode: int,
    attempt_id: str,
    phase: str,
    operations: int,
    seconds: float,
    *,
    source: RepositoryIdentity,
) -> tuple[str, ...]:
    """Write one phase admission before contact, or name why there is none.

    `source` is the checkout this phase will execute, observed by its own
    preflight; it must be the checkpoint the episode declared when it opened.
    The ceilings are the campaign's own charter, never another campaign's.
    """
    if not campaign.experimental:
        if campaign.campaign_id in capacity_successor.CAPACITY_CAMPAIGN_IDS:
            return ("capacity_successor_grant_out_of_scope",)
        return ()
    try:
        now = datetime.now(UTC)
        records = store.ledger_records()
        lifecycle = {}
        if campaign.campaign_id in {registered.CAMPAIGN_ID, live.ID}:
            policy = live if campaign.campaign_id == live.ID else registered
            if policy is live and not sp4_live_predecessor_verified(
                store.root, episode, source.head, source.tree
            ):
                return ("sp4_predecessor_unverified",)
            reason, before = policy.grant_observation(
                records,
                episode=episode,
                attempt_id=attempt_id,
                phase=phase,
                operations=operations,
                seconds=seconds,
                now=now,
            )
            if reason:
                return (reason,)
            lifecycle = {
                "before_qualification_seconds": before,
                "before_limit_seconds": policy.LIFECYCLE_SECONDS_PER_SIDE,
            }
        elif campaign.campaign_id in capacity_successor.CAPACITY_CAMPAIGN_IDS:
            reason, before = capacity_successor.grant_observation(
                records,
                episode=episode,
                attempt_id=attempt_id,
                phase=phase,
                operations=operations,
                seconds=seconds,
                now=now,
                charter_sha256=campaign.charter_sha256,
                campaign_id=campaign.campaign_id,
            )
            if reason:
                return (reason,)
            lifecycle = {
                "before_qualification_seconds": before,
                "before_limit_seconds": capacity_successor.LIFECYCLE_SECONDS_PER_SIDE,
            }
        findings, protected = phase_admission_findings(
            records,
            episode=episode,
            attempt_id=attempt_id,
            phase=phase,
            granted_operations=int(operations),
            granted_seconds=float(seconds),
            allowance=allowance_for(campaign.campaign_id),
            now=now,
            source_sha=source.head,
            source_tree=source.tree,
        )
        if findings:
            return findings
        store.save_ledger_record(
            phase_record_name(episode, attempt_id, phase, "admission"),
            {
                "kind": "phase_admission",
                "episode": episode,
                "attempt_id": attempt_id,
                "phase": phase,
                "granted_operations": int(operations),
                "granted_seconds": float(seconds),
                "draws_protected": protected,
                "source_sha": source.head,
                "source_tree": source.tree,
                "admitted_at_utc": now.isoformat(),
                **lifecycle,
            },
        )
        store.refresh_index()
        return store.verify_index()
    except (OSError, ValueError) as exc:
        return (f"ledger_admission_unavailable:{type(exc).__name__}",)


def ledger_result(
    store: ServerPtCommissioningStore,
    campaign: ServerPtCampaign,
    episode: int,
    attempt_id: str,
    phase: str,
    used_operations: int,
    active_seconds: float,
    outcome: str,
) -> str:
    """Record what one admitted phase used; a failure is returned, not raised."""
    if not campaign.experimental:
        return ""
    try:
        store.save_ledger_record(
            phase_record_name(episode, attempt_id, phase, "result"),
            {
                "kind": "phase_result",
                "episode": episode,
                "attempt_id": attempt_id,
                "phase": phase,
                "used_operations": int(used_operations),
                "active_seconds": round(max(0.0, active_seconds), 3),
                "outcome": outcome,
                "recorded_at_utc": datetime.now(UTC).isoformat(),
            },
        )
    except (OSError, ValueError) as exc:
        return f"ledger_result_unrecorded:{type(exc).__name__}"
    return ""
