"""Cumulative, protected consumption of an experimental Server-PT campaign.

The FASTLOOP charter grants 50,000 bridge operations and 21,600 seconds of
active lab time in total, and protects the last 1,000 operations and 600
seconds for final observation, cleanup and retirement. Those are ceilings for
the whole campaign, across processes and resumptions, so the ledger is a set
of write-once records from which every total is recomputed:

- an episode OPENING declares, before any contact, its question, the frozen
  source, the tests actually run, its attempts, targets, permitted effects, a
  finite operation and time allocation and its stop rule (zero operations
  declares a lifecycle-only episode, which admits no bridge phase);
- a phase ADMISSION records a phase grant against that allocation, before
  the phase binds a mailbox;
- a phase RESULT records the operations and seconds the phase really used;
- a CLOSING records when the episode ended and in what lab state.

Charging is conservative and never subtracts. A closed episode charges what
its phases used and its active seconds; a lifecycle-only episode, which has no
phase to charge, at least its whole time allocation. An open one charges at
least its whole allocation, and time keeps running while it is open. An
admitted phase without a result charges its grant maximum. Nothing here
resets on restart.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime

from ...domain.enterprise.models.server_pt_campaign import (
    CampaignAllowance,
)
from ...domain.enterprise.services import server_pt_campaign_ledger as rules
from ...domain.enterprise.services.server_pt_campaign_ledger import (
    LedgerTotals,
    episode_name,
    episode_phases,
    ledger_count,
    ledger_record_findings,
    ledger_seconds,
    ledger_time,
    phase_record_name,
    records_of_kind,
    unsettled_phases,
)
from ...measurements.sp2_capacity_campaign import SP2_ALLOWANCE
from . import sp2_capacity_successor as capacity_successor
from . import sp2_registered_acceptance as registered
from . import sp4_acceptance as live
from . import sp4_measurement as sp4

#: Rules now owned by the domain stay importable here.
__all__ = [
    "DHCP_AUTONOMY_ALLOWANCE",
    "DHCP_FASTLOOP_ALLOWANCE",
    "FASTLOOP_ALLOWANCE",
    "FINAL_ELIGIBLE_PHASES",
    "LEDGER_PHASES",
    "SP1_ROUTED_ALLOWANCE",
    "SP2_ALLOWANCE",
    "SP2_CAPACITY_SUCCESSOR_ALLOWANCE",
    "SP2_REGISTERED_ALLOWANCE",
    "CampaignAllowance",
    "LedgerTotals",
    "allowance_for",
    "closing_findings",
    "episode_allowance_left",
    "episode_attempts",
    "episode_name",
    "ledger_record_findings",
    "ledger_totals",
    "opening_findings",
    "phase_admission_findings",
    "phase_record_name",
    "qualification_admitted",
    "qualification_settled",
    "unsettled_phases",
]


_SHA40 = re.compile(r"[0-9a-f]{40}\Z")
_ATTEMPT = re.compile(r"[0-9a-f]{32}\Z")
#: Phases that may draw the protected reserve. Retirement costs no bridge
#: operation; its time is charged to the open episode like any other.
FINAL_ELIGIBLE_PHASES = frozenset({"cleanup"})
#: `qualification` is one governed Q-stage run (the DHCP campaign's Q3-FL
#: profiles). Its own finalization reserve is inside its grant, so it is an
#: ordinary phase and never draws the campaign's protected tail.
LEDGER_PHASES = frozenset(
    {"prequalification", "setup", "acceptance", "cleanup", "qualification"}
)


FASTLOOP_ALLOWANCE = CampaignAllowance(
    total_operations=50_000,
    total_seconds=6 * 60 * 60,
    protected_operations=1_000,
    protected_seconds=600,
)
#: The DHCP campaign's charter states the same ceilings in its own words:
#: 50,000 bridge operations and 21,600 s in total, 1,000 and 600 protected
#: for eligible finalization. It is a separate object so that one charter's
#: numbers can never silently become the other's.
DHCP_FASTLOOP_ALLOWANCE = CampaignAllowance(
    total_operations=50_000,
    total_seconds=21_600,
    protected_operations=1_000,
    protected_seconds=600,
)
DHCP_AUTONOMY_ALLOWANCE = CampaignAllowance(
    total_operations=10_000,
    total_seconds=14_400,
    protected_operations=1_000,
    protected_seconds=600,
)
#: SP-1 grants no numeric ceiling; it requires finite, protected
#: allocations chosen within operator and platform limits. This is that
#: campaign-wide planning ceiling, stated once and never enlarged in flight.
SP1_ROUTED_ALLOWANCE = CampaignAllowance(
    total_operations=40_000,
    total_seconds=36_000,
    protected_operations=1_000,
    protected_seconds=900,
)
SP2_CAPACITY_SUCCESSOR_ALLOWANCE = CampaignAllowance(
    total_operations=capacity_successor.STAGE_OPERATIONS + 1_000,
    total_seconds=capacity_successor.EPISODE_SECONDS + 600,
    protected_operations=1_000,
    protected_seconds=600,
)
SP2_REGISTERED_ALLOWANCE = CampaignAllowance(10_200, 17_400, 1_000, 600)
_ALLOWANCES = {
    live.ID: CampaignAllowance(
        total_operations=sum(
            p.operations + p.reserve_operations for p in live.EPISODES.values()
        ),
        total_seconds=sum(
            p.allocated_seconds + p.reserve_seconds for p in live.EPISODES.values()
        ),
        protected_operations=sum(p.reserve_operations for p in live.EPISODES.values()),
        protected_seconds=sum(p.reserve_seconds for p in live.EPISODES.values()),
    ),
    sp4.ID: CampaignAllowance(600, 1800, 60, 300),
    **dict.fromkeys(registered.CAMPAIGN_IDS, SP2_REGISTERED_ALLOWANCE),
    capacity_successor.SUCCESSOR_CAMPAIGN_ID: SP2_CAPACITY_SUCCESSOR_ALLOWANCE,
    capacity_successor.RECOVERY_CAMPAIGN_ID: SP2_CAPACITY_SUCCESSOR_ALLOWANCE,
    capacity_successor.CONTINUITY_CAMPAIGN_ID: SP2_CAPACITY_SUCCESSOR_ALLOWANCE,
    capacity_successor.ENABLE_CAMPAIGN_ID: SP2_CAPACITY_SUCCESSOR_ALLOWANCE,
    capacity_successor.CONSOLE_CAMPAIGN_ID: SP2_CAPACITY_SUCCESSOR_ALLOWANCE,
    capacity_successor.ENTRY_CAMPAIGN_ID: SP2_CAPACITY_SUCCESSOR_ALLOWANCE,
    "SERVER-PT-SP1-ROUTED-01": SP1_ROUTED_ALLOWANCE,
    "SERVER-PT-SP2-GENERALIZED-DHCP-RELAY-01": SP2_ALLOWANCE,
    "SERVER-PT-IOS-FASTLOOP-01": FASTLOOP_ALLOWANCE,
    "SERVER-PT-DHCP-FASTLOOP-01": DHCP_FASTLOOP_ALLOWANCE,
    "SERVER-PT-DHCP-AUTONOMOUS-02": DHCP_AUTONOMY_ALLOWANCE,
}

#: Campaigns whose charter charges an episode that did not complete in full.
_FULLY_CHARGED_CAMPAIGNS = frozenset({*registered.CAMPAIGN_IDS, live.ID})


def allowance_for(campaign_id: str) -> CampaignAllowance:
    """Return the ledger ceilings one experimental campaign's charter grants.

    A campaign without a ledger allowance has no experimental ledger at all,
    so asking for one is an error rather than a default.
    """
    try:
        return _ALLOWANCES[campaign_id]
    except KeyError:
        raise ValueError(f"campaign {campaign_id!r} has no ledger allowance") from None


def ledger_totals(
    records: Mapping[str, Mapping[str, object]],
    allowance: CampaignAllowance,
    now: datetime,
) -> LedgerTotals:
    """Recompute the committed totals from every write-once record."""
    return rules.ledger_totals(
        records,
        allowance,
        now,
        fully_charged_campaigns=_FULLY_CHARGED_CAMPAIGNS,
    )


def opening_findings(
    records: Mapping[str, Mapping[str, object]],
    opening: Mapping[str, object],
    allowance: CampaignAllowance,
    now: datetime,
) -> tuple[str, ...]:
    """Name what keeps one declared episode from opening now."""
    found: list[str] = []
    openings = records_of_kind(records, "episode_opening")
    try:
        episode = ledger_count(opening.get("episode"))
        operations = ledger_count(opening.get("allocated_operations"))
        seconds = ledger_seconds(opening.get("allocated_seconds"))
        ledger_time(opening.get("opened_at_utc"))
    except ValueError:
        return ("episode_opening_malformed",)
    if opening.get("kind") != "episode_opening":
        found.append("episode_opening_malformed")
    if episode != len(openings) + 1:
        found.append("episode_not_next_in_sequence")
    for field in ("question", "stop_rule"):
        value = opening.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > 4096:
            found.append(f"episode_{field}_missing")
    for field in ("source_sha", "source_tree"):
        if not _SHA40.fullmatch(str(opening.get(field) or "")):
            found.append(f"episode_{field}_unobserved")
    attempts = opening.get("attempt_ids")
    if (
        not isinstance(attempts, list)
        or not attempts
        or any(not _ATTEMPT.fullmatch(str(item)) for item in attempts)
    ):
        found.append("episode_attempts_invalid")
    for field in ("tests_run", "targets", "permitted_effects"):
        value = opening.get(field)
        if not isinstance(value, list) or not value:
            found.append(f"episode_{field}_missing")
    # Zero operations is a lifecycle-only episode: it admits no bridge phase
    # (`phase_admission_findings`), but its time is charged like any other.
    if seconds <= 0:
        found.append("episode_allocation_not_finite_positive")
    totals = ledger_totals(records, allowance, now)
    if totals.open_episode is not None:
        found.append("another_episode_is_open")
    if operations > totals.ordinary_operations_left:
        found.append("allocation_exceeds_ordinary_operations")
    if seconds > totals.ordinary_seconds_left:
        found.append("allocation_exceeds_ordinary_seconds")
    return tuple(found)


def phase_admission_findings(
    records: Mapping[str, Mapping[str, object]],
    *,
    episode: int,
    attempt_id: str,
    phase: str,
    granted_operations: int,
    granted_seconds: float,
    allowance: CampaignAllowance,
    now: datetime,
    source_sha: str,
    source_tree: str,
) -> tuple[tuple[str, ...], bool]:
    """Decide whether one phase grant fits its open episode, and how.

    Returns the findings and whether the phase draws the protected reserve.
    The phase must execute the exact checkpoint its episode declared: an
    episode opened for one commit never admits effects from another. An
    ordinary phase must fit what its episode has left. Only cleanup may
    exceed that, and only by as much as the whole campaign has left.
    """
    if phase not in LEDGER_PHASES:
        return ("ledger_phase_unknown",), False
    openings = {
        value.get("episode"): value
        for value in records_of_kind(records, "episode_opening").values()
    }
    opening = openings.get(episode)
    if opening is None:
        return ("episode_not_opened",), False
    if any(
        value.get("episode") == episode
        for value in records_of_kind(records, "episode_closing").values()
    ):
        return ("episode_already_closed",), False
    if attempt_id not in (opening.get("attempt_ids") or []):
        return ("attempt_not_declared_by_episode",), False
    if ledger_count(opening.get("allocated_operations")) == 0:
        # A lifecycle-only episode: not even cleanup draws the reserve.
        return ("episode_allocates_no_bridge_operation",), False
    if (
        not source_sha
        or not source_tree
        or (source_sha, source_tree)
        != (opening.get("source_sha"), opening.get("source_tree"))
    ):
        return ("phase_source_differs_from_episode",), False
    charge, phases = episode_phases(records, episode)
    if any(item[:2] == (attempt_id, phase) for item in phases):
        return ("phase_already_admitted",), False
    # A phase whose result never arrived (a hard stop between admission and
    # result) is charged at its grant maximum above. It must not block the
    # cleanup that the lost phase may have made necessary.
    elapsed = max(
        0.0, (now - ledger_time(opening.get("opened_at_utc"))).total_seconds()
    )
    ordinary_fit = charge + granted_operations <= ledger_count(
        opening.get("allocated_operations")
    ) and elapsed + granted_seconds <= ledger_seconds(opening.get("allocated_seconds"))
    if ordinary_fit:
        return (), False
    if phase not in FINAL_ELIGIBLE_PHASES:
        return ("phase_exceeds_episode_allocation",), False
    totals = ledger_totals(records, allowance, now)
    others_operations = totals.committed_operations - max(
        charge, ledger_count(opening.get("allocated_operations"))
    )
    others_seconds = totals.committed_seconds - max(
        ledger_seconds(opening.get("allocated_seconds")), elapsed
    )
    if (
        others_operations + charge + granted_operations > allowance.total_operations
        or others_seconds + elapsed + granted_seconds > allowance.total_seconds
    ):
        return ("campaign_allowance_exhausted",), False
    return (), True


def episode_allowance_left(
    records: Mapping[str, Mapping[str, object]],
    episode: int,
    now: datetime,
) -> tuple[int, float]:
    """Return what one opened episode still admits for an ordinary phase."""
    for opening in records_of_kind(records, "episode_opening").values():
        if opening.get("episode") != episode:
            continue
        charge, _ = episode_phases(records, episode)
        elapsed = max(
            0.0, (now - ledger_time(opening.get("opened_at_utc"))).total_seconds()
        )
        return (
            ledger_count(opening.get("allocated_operations")) - charge,
            ledger_seconds(opening.get("allocated_seconds")) - elapsed,
        )
    raise ValueError("episode is not opened")


def closing_findings(
    records: Mapping[str, Mapping[str, object]], episode: int, now: datetime
) -> tuple[str, ...]:
    """Require an episode that is open now; closing never forgives a charge.

    A closing earlier than its own opening is refused rather than charged as
    zero seconds.
    """
    openings = {
        value.get("episode"): value
        for value in records_of_kind(records, "episode_opening").values()
    }
    if episode not in openings:
        return ("episode_not_opened",)
    if any(
        value.get("episode") == episode
        for value in records_of_kind(records, "episode_closing").values()
    ):
        return ("episode_already_closed",)
    if now < ledger_time(openings[episode].get("opened_at_utc")):
        return ("episode_closing_precedes_opening",)
    return ()


def qualification_admitted(
    records: Mapping[str, Mapping[str, object]], attempt_id: str
) -> bool:
    """Whether any episode admitted a qualification phase for this attempt."""
    return any(
        value.get("kind") == "phase_admission"
        and value.get("phase") == "qualification"
        and value.get("attempt_id") == attempt_id
        for value in records.values()
    )


def qualification_settled(
    records: Mapping[str, Mapping[str, object]], attempt_id: str
) -> bool:
    """Whether any episode recorded a qualification result for this attempt."""
    return any(
        value.get("kind") == "phase_result"
        and value.get("phase") == "qualification"
        and value.get("attempt_id") == attempt_id
        for value in records.values()
    )


def episode_attempts(
    records: Mapping[str, Mapping[str, object]], episode: int
) -> Sequence[str]:
    """Return the attempts one opened episode declared."""
    for value in records_of_kind(records, "episode_opening").values():
        if value.get("episode") == episode:
            return tuple(str(item) for item in value.get("attempt_ids") or ())
    return ()
