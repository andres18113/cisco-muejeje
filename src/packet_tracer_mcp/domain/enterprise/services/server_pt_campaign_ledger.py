"""Validate write-once campaign ledger records and recompute what they charge.

These rules read records only. Which campaigns exist, what each may spend and
whether a new episode or phase is admitted stay with the application.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Set
from dataclasses import dataclass
from datetime import datetime

from ..models.server_pt_campaign import CampaignAllowance

_RECORD_NAME = re.compile(
    r"episode-(\d{4})-(?:(opening|closing)|([0-9a-f]{32})-"
    r"(prequalification|setup|acceptance|cleanup|qualification)-(admission|result))\Z"
)


_RECORD_KINDS = {
    "opening": "episode_opening",
    "closing": "episode_closing",
    "admission": "phase_admission",
    "result": "phase_result",
}


@dataclass(frozen=True)
class LedgerTotals:
    """What the campaign has committed, and what ordinary work may still use."""

    committed_operations: int
    committed_seconds: float
    ordinary_operations_left: int
    ordinary_seconds_left: float
    open_episode: int | None


def ledger_time(value: object) -> datetime:
    """Parse one zoned ledger timestamp or refuse it."""
    if not isinstance(value, str) or not value:
        raise ValueError("ledger time is missing")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("ledger time has no zone")
    return parsed


def ledger_count(value: object) -> int:
    """Return one non-negative ledger count or refuse it."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("ledger count is not a non-negative int")
    return value


def ledger_seconds(value: object) -> float:
    """Return one finite, non-negative ledger duration or refuse it."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("ledger seconds are not finite and non-negative")
    return float(value)


def episode_name(episode: int) -> str:
    """Return the zero-padded stem shared by one episode's records."""
    return f"episode-{episode:04d}"


def phase_record_name(episode: int, attempt_id: str, phase: str, kind: str) -> str:
    """Return the record name of one phase admission or result."""
    return f"{episode_name(episode)}-{attempt_id}-{phase}-{kind}"


def ledger_record_findings(
    name: str,
    record: Mapping[str, object],
    records: Mapping[str, Mapping[str, object]],
) -> tuple[str, ...]:
    """Name why one record is not a complete ledger record of this ledger.

    Used before a record a hard stop left unindexed may be adopted: its name
    must be a ledger name, its content must be the record that name implies,
    its numbers must parse, and it must hang from records already present.
    """
    match = _RECORD_NAME.fullmatch(name)
    if match is None:
        return ("ledger_record_name_unknown",)
    episode = int(match.group(1))
    suffix = match.group(2) or match.group(5)
    try:
        if (
            record.get("kind") != _RECORD_KINDS[suffix]
            or ledger_count(record.get("episode")) != episode
        ):
            return ("ledger_record_identity_mismatch",)
        if match.group(3) and (
            record.get("attempt_id") != match.group(3)
            or record.get("phase") != match.group(4)
        ):
            return ("ledger_record_identity_mismatch",)
        if suffix == "opening":
            ledger_count(record.get("allocated_operations"))
            ledger_seconds(record.get("allocated_seconds"))
            ledger_time(record.get("opened_at_utc"))
            return ()
        if f"{episode_name(episode)}-opening" not in records:
            return ("ledger_record_without_opening",)
        if suffix == "closing":
            ledger_time(record.get("closed_at_utc"))
        elif suffix == "admission":
            ledger_count(record.get("granted_operations"))
            ledger_seconds(record.get("granted_seconds"))
            ledger_time(record.get("admitted_at_utc"))
        else:
            ledger_count(record.get("used_operations"))
            ledger_seconds(record.get("active_seconds"))
            admission = phase_record_name(
                episode, match.group(3), match.group(4), "admission"
            )
            if admission not in records:
                return ("ledger_result_without_admission",)
    except ValueError:
        return ("ledger_record_malformed",)
    return ()


def records_of_kind(
    records: Mapping[str, Mapping[str, object]], kind: str
) -> dict[str, Mapping[str, object]]:
    """Return the records of one kind under their ledger names."""
    return {name: value for name, value in records.items() if value.get("kind") == kind}


def episode_phases(
    records: Mapping[str, Mapping[str, object]], episode: int
) -> tuple[int, list[tuple[str, str, int, bool]]]:
    """Return one episode's phase charge and its admitted phases."""
    admissions = [
        value
        for value in records_of_kind(records, "phase_admission").values()
        if value.get("episode") == episode
    ]
    results = {
        (value.get("attempt_id"), value.get("phase")): value
        for value in records_of_kind(records, "phase_result").values()
        if value.get("episode") == episode
    }
    charge = 0
    phases: list[tuple[str, str, int, bool]] = []
    for admission in admissions:
        key = (admission.get("attempt_id"), admission.get("phase"))
        result = results.get(key)
        used = (
            ledger_count(result.get("used_operations"))
            if result is not None
            else ledger_count(admission.get("granted_operations"))
        )
        charge += used
        phases.append((str(key[0]), str(key[1]), used, result is not None))
    return charge, phases


def ledger_totals(
    records: Mapping[str, Mapping[str, object]],
    allowance: CampaignAllowance,
    now: datetime,
    *,
    fully_charged_campaigns: Set[str],
) -> LedgerTotals:
    """Recompute the committed totals from every write-once record.

    An episode of a `fully_charged_campaigns` member that closed without
    completing is charged at least its whole allocation.
    """
    openings = records_of_kind(records, "episode_opening")
    closings = {
        value.get("episode"): value
        for value in records_of_kind(records, "episode_closing").values()
    }
    operations = 0
    seconds = 0.0
    open_episode = None
    for opening in openings.values():
        episode = ledger_count(opening.get("episode"))
        opened = ledger_time(opening.get("opened_at_utc"))
        charge, _ = episode_phases(records, episode)
        closing = closings.get(episode)
        if closing is not None:
            elapsed = max(
                0.0,
                (ledger_time(closing.get("closed_at_utc")) - opened).total_seconds(),
            )
            if (
                opening.get("campaign_id") in fully_charged_campaigns
                and closing.get("outcome") != "completed"
            ):
                charge = max(charge, ledger_count(opening.get("allocated_operations")))
                elapsed = max(elapsed, ledger_seconds(opening.get("allocated_seconds")))
            if ledger_count(opening.get("allocated_operations")) == 0:
                # No phase records its time, so a wall-clock step during the
                # episode must not shrink the charge below what it was given.
                elapsed = max(elapsed, ledger_seconds(opening.get("allocated_seconds")))
            operations += charge
            seconds += elapsed
            continue
        open_episode = episode
        operations += max(charge, ledger_count(opening.get("allocated_operations")))
        seconds += max(
            ledger_seconds(opening.get("allocated_seconds")),
            max(0.0, (now - opened).total_seconds()),
        )
    return LedgerTotals(
        committed_operations=operations,
        committed_seconds=seconds,
        ordinary_operations_left=(
            allowance.total_operations - allowance.protected_operations - operations
        ),
        ordinary_seconds_left=(
            allowance.total_seconds - allowance.protected_seconds - seconds
        ),
        open_episode=open_episode,
    )


def unsettled_phases(
    records: Mapping[str, Mapping[str, object]], episode: int
) -> tuple[str, ...]:
    """Name admitted phases without a result; each stays charged at its grant."""
    _, phases = episode_phases(records, episode)
    return tuple(
        f"{attempt}:{phase}" for attempt, phase, _used, settled in phases if not settled
    )
