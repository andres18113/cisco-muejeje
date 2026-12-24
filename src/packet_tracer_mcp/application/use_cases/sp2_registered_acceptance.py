"""Exact work order and phase scope for registered SP-2 acceptance."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from ...domain.enterprise.models.service_qualification import (
    SP2_CAPACITY_CLIENTS,
    SP2_MIXED_CLIENTS,
    QualificationStage,
    RepositoryIdentity,
    StageDefinition,
    stage_definition,
)
from . import sp2_capacity_successor as capacity_successor

#: These campaigns spent their attempts: E19, E20, E21 with E22, and E23 ended in
#: a stop, E24 with E25 and E26 with E27 passed, and E28 ended in a stop. They stay
#: registered so that their records keep their accounting; no command line can open
#: them again.
STOPPED_CHARTERS: Mapping[str, str] = {
    "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-01": (
        "82ce5b9a498e0aaf0f246accee8ec221323e64e0461b50d2201025707ddedfe8"
    ),
    "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-02": (
        "530d5c1c384c7981acaed099894c53687730323d1ce5b6b70c5c866ca7d291db"
    ),
    "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-03": (
        "9b7796719c09de813959f1659ad88f76d80793d9003fb1916a8f3ddb3406dd2f"
    ),
    "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-04": (
        "dd286ac7659846d076f12615503ed269263456737a5728281c05ec0796e1d101"
    ),
    "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-05": (
        "bd70e1776f87804401b4dc983a2de80176c523ae2ada21f318d52bd7ebe67212"
    ),
    "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-06": (
        "3850c4ec28afef13442c29e239dfd615c256f2fd46003fd75f062246069eef78"
    ),
    "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-07": (
        "ec709b16a390b0f4f5b330e7d500e09b278dec188c813783a7fbd86886ce8985"
    ),
}
CAMPAIGN_ID = "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-08"
ALIAS = "sp2-registered-acceptance-08"
CHARTER_SHA256 = "1d2570930e128c3124386c79ebbc9f3dec31126a366a6a7251b9413ee2b7e985"
CAMPAIGN_IDS = frozenset({*STOPPED_CHARTERS, CAMPAIGN_ID})
BUILD = "9.0.1.0858"
CHANNEL = "file"
PROFILE_VERSION = "1"
LIFECYCLE_SECONDS_PER_SIDE = 600
E12_MANIFEST_SHA256 = "f96d7ac0d0a98de79d0f732d4109414a135204d8cf8269f9f66a594c837a80cc"
CAPACITY_MANIFEST_SHA256: str | None = (
    "4b4eea88964c5290604d54a6c46b3792cd70e8429d3566fa473487eca34ad697"
)
#: The local checks that must pass on the exact source before an episode opens.
REQUIRED_CHECKS = ("linux_affected", "windows_affected", "quality_gate")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_OBJECT_ID = re.compile(r"[0-9a-f]{40}")
_LIFECYCLE_LIMITS = {
    "before_seconds": LIFECYCLE_SECONDS_PER_SIDE,
    "after_seconds": LIFECYCLE_SECONDS_PER_SIDE,
}


@dataclass(frozen=True)
class PublicEpisode:
    """One maintained qualification profile and its exact allocation."""

    stage: QualificationStage
    clients: tuple[str, ...]
    operations: int
    seconds: int
    reserve_operations: int
    reserve_seconds: int

    @property
    def allocated_seconds(self) -> int:
        """Allow two distinct local lifecycle windows outside qualification."""
        return self.seconds + 2 * LIFECYCLE_SECONDS_PER_SIDE

    def matches(self, definition: StageDefinition) -> bool:
        """Refuse a changed stage, selected cohort or protected stage budget."""
        return (
            definition.stage is self.stage
            and definition == stage_definition(self.stage.value)
            and definition.profile_id == self.stage.value
            and definition.profile_version == PROFILE_VERSION
            and definition.selected_clients == self.clients
            and definition.allowed_channels == (CHANNEL,)
            and (
                definition.budget.max_operations,
                definition.budget.max_seconds,
                definition.reserve_operations,
                definition.budget.reserve_seconds,
            )
            == (
                self.operations,
                self.seconds,
                self.reserve_operations,
                self.reserve_seconds,
            )
        )


_EPISODES = {
    1: PublicEpisode(
        QualificationStage.SP2_PUBLIC_MIXED, SP2_MIXED_CLIENTS, 3200, 3600, 39, 420
    ),
    2: PublicEpisode(
        QualificationStage.SP2_PUBLIC_CAPACITY,
        SP2_CAPACITY_CLIENTS,
        6000,
        10800,
        131,
        5400,
    ),
}


def episode_for(number: int) -> PublicEpisode | None:
    """Return the work order's profile for episode one or two."""
    return _EPISODES.get(number) if type(number) is int else None


def pins() -> tuple[str, str] | None:
    """Expose both fixed archive pins only when the capacity pin exists and is valid."""
    capacity = CAPACITY_MANIFEST_SHA256
    if (
        not isinstance(capacity, str)
        or not _DIGEST.fullmatch(capacity)
        or capacity == E12_MANIFEST_SHA256
    ):
        return None
    return E12_MANIFEST_SHA256, capacity


def attempt_id_for(episode: int) -> str | None:
    """Derive one attempt per episode over the fixed work order and evidence."""
    parents = pins()
    if parents is None or episode_for(episode) is None:
        return None
    value = ":".join((CAMPAIGN_ID, CHARTER_SHA256, *parents, str(episode)))
    return hashlib.sha256(value.encode("ascii")).hexdigest()[:32]


def opening_scope_matches(opening: Mapping[str, object], episode: int) -> bool:
    """Check the exact targets, permission, attempt and episode envelope."""
    scope = episode_for(episode)
    attempt = attempt_id_for(episode)
    if scope is None or attempt is None:
        return False
    definition = stage_definition(scope.stage.value)
    return (
        definition is not None
        and scope.matches(definition)
        and opening.get("targets") == list(definition.fixture_names)
        and opening.get("attempt_ids") == [attempt]
        and opening.get("permitted_effects") == [f"qualification:{scope.stage.value}"]
        and opening.get("allocated_operations") == scope.operations
        and opening.get("allocated_seconds") == scope.allocated_seconds
    )


def verification_refusal(opening: Mapping[str, object]) -> str:
    """Name why the opening does not prove its source passed the local checks."""
    records = opening.get("tests_run")
    if not isinstance(records, list) or len(records) != 1:
        return "verification_not_one_record"
    record = records[0]
    if not isinstance(record, Mapping):
        return "verification_malformed"
    for field, source in (("sha", "source_sha"), ("tree", "source_tree")):
        value = record.get(field)
        if (
            not isinstance(value, str)
            or not _OBJECT_ID.fullmatch(value)
            or value != opening.get(source)
        ):
            return f"verification_{field}_mismatch"
    checks = record.get("local_checks")
    if not isinstance(checks, Mapping):
        return "verification_checks_malformed"
    for name in (*REQUIRED_CHECKS, *checks):
        check = checks.get(name)
        if not isinstance(check, Mapping):
            return f"verification_check_missing:{name}"
        if type(check.get("exit")) is not int or check["exit"] != 0:
            return f"verification_check_failed:{name}"
        digest = check.get("log_sha256")
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest.lower()):
            return f"verification_log_unidentified:{name}"
    return ""


def source_checkpoint_matches(
    source: RepositoryIdentity, opening: Mapping[str, object]
) -> bool:
    """Bind the clean published source and tree to this opening."""
    return (
        source.clean is True
        and not source.error
        and source.head == source.upstream_head == opening.get("source_sha")
        and source.tree == opening.get("source_tree")
    )


def bound_opening(
    records: Mapping[str, Mapping[str, object]],
    episode: int,
    attempt: str,
    *,
    historical: bool = False,
) -> Mapping[str, object] | None:
    """Resolve the pinned opening for an active or already closed episode."""
    scope = episode_for(episode)
    parents = pins()
    if scope is None or parents is None:
        return None
    stem = f"episode-{episode:04d}"
    opening = records.get(stem + "-opening")
    if (
        opening is None
        or (stem + "-closing" in records) != historical
        or not opening_scope_matches(opening, episode)
        or verification_refusal(opening)
        or opening.get("kind") != "episode_opening"
        or opening.get("episode") != episode
        or opening.get("attempt_ids") != [attempt]
        or opening.get("campaign_id") != CAMPAIGN_ID
        or opening.get("execution_purpose") != "experimental"
        or opening.get("charter_sha256") != CHARTER_SHA256
        or opening.get("parent_manifest_sha256s") != list(parents)
        or opening.get("profile_id") != scope.stage.value
        or opening.get("profile_version") != PROFILE_VERSION
        or (opening.get("build"), opening.get("channel")) != (BUILD, CHANNEL)
        or opening.get("lifecycle_limits") != _LIFECYCLE_LIMITS
        or type(opening.get("ci_run_id")) is not int
        or opening["ci_run_id"] != 0
        or opening.get("source_upstream_head") != opening.get("source_sha")
        or not _DIGEST.fullmatch(str(opening.get("launch_reservation_sha256") or ""))
    ):
        return None
    return opening


def grant_observation(
    records: Mapping[str, Mapping[str, object]],
    *,
    episode: int,
    attempt_id: str,
    phase: str,
    operations: int,
    seconds: float,
    now: datetime,
) -> tuple[str, float | None]:
    """Admit exactly one qualification grant within its preflight window."""
    scope = episode_for(episode)
    opening = bound_opening(records, episode, attempt_id)
    if (
        scope is None
        or opening is None
        or (phase, operations, seconds)
        != ("qualification", scope.operations, scope.seconds)
    ):
        return "sp2_public_grant_out_of_scope", None
    elapsed = capacity_successor.elapsed_lifecycle_seconds(
        opening.get("opened_at_utc"), now
    )
    if elapsed is None:
        return "sp2_public_pre_lifecycle_unobserved", None
    if elapsed > LIFECYCLE_SECONDS_PER_SIDE:
        return "sp2_public_pre_lifecycle_exceeded", elapsed
    return "", elapsed


def lifecycle_report(
    records: Mapping[str, Mapping[str, object]], episode: int, closed_at: datetime
) -> dict[str, object]:
    """Provide bounded preflight, qualification and postflight accounting to close."""
    scope = episode_for(episode)
    if scope is None:
        raise ValueError("Public SP-2 episode is outside the work order.")
    return capacity_successor.lifecycle_report(
        records,
        closed_at,
        episode=episode,
        operations_limit=scope.operations,
        seconds_limit=scope.seconds,
    )
