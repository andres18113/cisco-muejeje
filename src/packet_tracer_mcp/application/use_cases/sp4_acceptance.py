"""Single-use, ordered SP-4 public acceptance allocations."""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from ...domain.enterprise.models.service_qualification import (
    QualificationStage,
    stage_definition,
)
from . import sp2_capacity_successor as lifecycle
from . import sp4_measurement as probe
from .sp2_registered_acceptance import verification_refusal

ID = CAMPAIGN_ID = "SERVER-PT-SP4-06"
STOPPED_ID = "SERVER-PT-SP4-05"
STOPPED_INDEX = "390d2e7dec08401b47ce21a1e7a680f6462040b8d3affd22ef9ece6312dd2c6f"
ALIAS = "sp4-live"
BRANCH = probe.BRANCH
BUILD = "9.0.1.0858"
CHANNEL = "file"
CHARTER = "dc3c5e81b7e065d8340831a919ab0a1c75e3e61bb01f58a371a7bce8f9b91373"
PRIOR_INDEX = "bd9d3af7260b7b38e6e676e25cdce404086ea9cac62e5711b8b9454fbbbd697c"
LIFECYCLE_SECONDS_PER_SIDE = 300
_DIGEST = re.compile("[0-9a-f]{64}")
Record = Mapping[str, object]


@dataclass(frozen=True)
class Episode:
    """One qualification grant and its separately protected cleanup allowance."""

    stage: QualificationStage
    operations: int
    seconds: int
    reserve_operations: int
    reserve_seconds: int

    @property
    def allocated_seconds(self) -> int:
        """Include process launch and retirement in the ordinary wall allowance."""
        return self.seconds + 2 * LIFECYCLE_SECONDS_PER_SIDE


EPISODES = {
    1: Episode(QualificationStage.SP4_E1, 3000, 2400, 200, 600),
    2: Episode(QualificationStage.SP4_E2, 4500, 3900, 300, 900),
}


def episode_for(number: int) -> Episode | None:
    """Resolve exactly one of the two authorized episodes."""
    return EPISODES.get(number) if type(number) is int else None


def attempt_id_for(episode: int) -> str | None:
    """Keep the charge stable across source changes and checkout roots."""
    if not (profile := episode_for(episode)):
        return None
    return hashlib.sha256(f"{ID}:{profile.stage.value}".encode()).hexdigest()[:32]


def scope(episode: int) -> dict[str, object]:
    """Require the registered file-only profile, grant size and fixture."""
    profile = episode_for(episode)
    definition = stage_definition(profile.stage.value) if profile else None
    if (
        profile is None
        or definition is None
        or definition.profile_id != profile.stage.value
        or definition.profile_version != "1"
        or definition.allowed_channels != (CHANNEL,)
        or (definition.budget.max_operations, definition.budget.max_seconds)
        != (profile.operations, profile.seconds)
    ):
        raise ValueError("Unknown or changed SP-4 acceptance profile.")
    return dict(
        stage=profile.stage.value,
        profile_id=definition.profile_id,
        profile_version=definition.profile_version,
        build=BUILD,
        channel=CHANNEL,
        allocated_operations=profile.operations,
        allocated_seconds=profile.allocated_seconds,
        attempt_ids=[attempt_id_for(episode)],
        targets=list(definition.fixture_names),
        permitted_effects=[f"qualification:{profile.stage.value}"],
    )


def _matches(record: Record, **fields: object) -> bool:
    return all(
        type(record.get(k)) is type(v) and record[k] == v for k, v in fields.items()
    )


def valid_opening(opening: Record, episode: int) -> bool:
    """Bind the reviewed launcher, published source, local checks and fixed scope."""
    if not episode_for(episode) or verification_refusal(opening):
        return False
    proof = opening["tests_run"][0]
    return (
        _matches(
            opening,
            **scope(episode),
            kind="episode_opening",
            episode=episode,
            campaign_id=ID,
            execution_purpose="experimental",
            charter_sha256=CHARTER,
            ci_run_id=0,
            source_upstream_head=opening["source_sha"],
            launcher_sha256=proof.get("launcher"),
            awake_wrapper_sha256=proof.get("wrapper"),
        )
        and _matches(proof, scope=ID, review_closed=True)
        and all(
            isinstance(proof.get(k), str) and _DIGEST.fullmatch(proof[k])
            for k in ("launcher", "wrapper", "review_sha256")
        )
        and isinstance(opening.get("instance_token"), str)
        and bool(re.fullmatch("[0-9a-f]{32}", opening["instance_token"]))
    )


def first_completed(records: Mapping[str, Record], sha: str, tree: str) -> bool:
    """Require E1 success on both exact Git objects before binding E2."""
    closing = records.get("episode-0001-closing", {})
    first = bound_opening(records, 1, attempt_id_for(1), historical=True)
    return (
        first is not None
        and _matches(first, source_sha=sha, source_tree=tree)
        and _matches(
            closing,
            kind="episode_closing",
            episode=1,
            attempt_id=attempt_id_for(1),
            stage="SP4-E1",
            source_sha=sha,
            source_tree=tree,
            cleanup_state="verified_clean",
            outcome="completed",
            qualification_outcome="completed",
            unsettled_phases=[],
            exit_disposition="exited",
            qualification_exit=0,
            retirement_exit=0,
        )
    )


def bound_opening(
    records: Mapping[str, Record],
    episode: int,
    attempt: str,
    *,
    historical: bool = False,
) -> Record | None:
    """Resolve only the issued reservation, never an already closed live attempt."""
    if not episode_for(episode) or attempt != attempt_id_for(episode):
        return None
    prefix = f"episode-{episode:04d}"
    opening = records.get(prefix + "-opening")
    if (
        not opening
        or not valid_opening(opening, episode)
        or not _DIGEST.fullmatch(str(opening.get("launch_reservation_sha256", "")))
        or (prefix + "-closing" in records) != historical
        or (
            episode == 2
            and not first_completed(
                records, opening["source_sha"], opening["source_tree"]
            )
        )
    ):
        return None
    return opening


def grant_observation(
    records: Mapping[str, Record],
    *,
    episode: int,
    attempt_id: str,
    phase: str,
    operations: int,
    seconds: float,
    now: datetime,
) -> tuple[str, float | None]:
    """Admit only qualification within the setup window, without reserve transfers."""
    profile = episode_for(episode)
    opening = bound_opening(records, episode, attempt_id)
    if (
        not profile
        or not opening
        or (phase, operations, seconds)
        != ("qualification", profile.operations, profile.seconds)
    ):
        return "sp4_grant_out_of_scope", None
    elapsed = lifecycle.elapsed_lifecycle_seconds(opening.get("opened_at_utc"), now)
    if elapsed is None or elapsed > LIFECYCLE_SECONDS_PER_SIDE:
        return "sp4_setup_time_unverified_or_exceeded", elapsed
    return "", elapsed


def lifecycle_report(
    records: Mapping[str, Record], episode: int, closed_at: datetime
) -> dict[str, object]:
    """Account for elapsed time on both sides and the exact qualification limits."""
    profile = episode_for(episode)
    if not profile:
        raise ValueError("Unknown SP-4 episode.")
    report = lifecycle.lifecycle_report(
        records,
        closed_at,
        episode=episode,
        operations_limit=profile.operations,
        seconds_limit=profile.seconds,
    )
    for side in ("before", "after"):
        report[f"{side}_limit_seconds"] = LIFECYCLE_SECONDS_PER_SIDE
        duration = report[f"{side}_qualification_seconds"]
        if duration is not None and duration > LIFECYCLE_SECONDS_PER_SIDE:
            report["findings"].append(f"sp4_{side}_limit_exceeded")
    return report
