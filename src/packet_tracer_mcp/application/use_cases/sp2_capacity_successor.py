"""Fixed scope and lifecycle allowance for one SP-2 capacity successor."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping
from datetime import datetime

from ...domain.enterprise.models.service_qualification import (
    SP2_CAPACITY_CLIENTS,
    QualificationStage,
    StageDefinition,
    stage_definition,
)

SUCCESSOR_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-SUCCESSOR-01"
SUCCESSOR_ALIAS = "sp2-capacity-successor"
RECOVERY_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-01"
RECOVERY_ALIAS = "sp2-capacity-recovery"
CONTINUITY_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-02"
CONTINUITY_ALIAS = "sp2-capacity-recovery-02"
ENABLE_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-03"
ENABLE_ALIAS = "sp2-capacity-recovery-03"
CONSOLE_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-04"
CONSOLE_ALIAS = "sp2-capacity-recovery-04"
ENTRY_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-05"
ENTRY_ALIAS = "sp2-capacity-recovery-05"
CAPACITY_CAMPAIGN_IDS = frozenset(
    {
        SUCCESSOR_CAMPAIGN_ID,
        RECOVERY_CAMPAIGN_ID,
        CONTINUITY_CAMPAIGN_ID,
        ENABLE_CAMPAIGN_ID,
        CONSOLE_CAMPAIGN_ID,
        ENTRY_CAMPAIGN_ID,
    }
)
PARENT_EPISODE = 12
BUILD = "9.0.1.0858"
PROFILE_ID = QualificationStage.SP2_CAPACITY_PRODUCT.value
PROFILE_VERSION = "2"
CHANNEL = "file"
# Seal of the successful private mixed run retained in the operator's archive.
PARENT_MANIFEST_SHA256: str | None = (
    "f96d7ac0d0a98de79d0f732d4109414a135204d8cf8269f9f66a594c837a80cc"
)
# E13 stopped before DHCP. Its settled failure and operator exit precede recovery.
STOPPED_PARENT_MANIFEST_SHA256 = (
    "a92ad4be999248fd4d6cf26247663c45c35145c43bfeff527b0df1a49737567e"
)
# E14 stopped before DHCP on an unfinished continuity round, then restored,
# retired and closed normally. It precedes the second recovery.
E14_STOPPED_MANIFEST_SHA256 = (
    "6d387eca0d719ed0cc6d9bf4c34b35177162cf58c1397428b070787867e1c0a1"
)
# E15 stopped before DHCP on a relay readback its router never received, then
# restored, retired and closed normally. It precedes the third recovery.
E15_STOPPED_MANIFEST_SHA256 = (
    "baa5ccec592e178900fc34bf471ffe4403a0fa0899a1df78d8af679192d01473"
)
# E16 stopped on the same readback before its console opened, then restored,
# retired and closed normally. It precedes the fourth recovery.
E16_STOPPED_MANIFEST_SHA256 = (
    "b804302be8f509370385c2ce39d06b002ad80508fbefd90373a18b5862d132e8"
)
# E17 stopped on the same readback after a dropped `show`, then restored,
# retired and closed normally. It precedes the fifth recovery.
E17_STOPPED_MANIFEST_SHA256 = (
    "1d72b45992ff0524a8ee952bc37a9934b2a3998296fbff922898b524af73611a"
)
STAGE_OPERATIONS = 6_000
STAGE_SECONDS = 10_800
LIFECYCLE_SECONDS_PER_SIDE = 600
EPISODE_SECONDS = STAGE_SECONDS + 2 * LIFECYCLE_SECONDS_PER_SIDE
_DIGEST = re.compile(r"[0-9a-f]{64}")


def stopped_parent_pin(campaign_id: str) -> str | None:
    """Return the sealed stopped attempt one capacity campaign follows, if any."""
    return {
        RECOVERY_CAMPAIGN_ID: STOPPED_PARENT_MANIFEST_SHA256,
        CONTINUITY_CAMPAIGN_ID: E14_STOPPED_MANIFEST_SHA256,
        ENABLE_CAMPAIGN_ID: E15_STOPPED_MANIFEST_SHA256,
        CONSOLE_CAMPAIGN_ID: E16_STOPPED_MANIFEST_SHA256,
        ENTRY_CAMPAIGN_ID: E17_STOPPED_MANIFEST_SHA256,
    }.get(campaign_id)


def is_capacity_profile(definition: StageDefinition) -> bool:
    """Bind the maintained private fixture and v2 budget to this campaign."""
    return (
        definition.stage is QualificationStage.SP2_CAPACITY_PRODUCT
        and (definition.profile_id, definition.profile_version)
        == (PROFILE_ID, PROFILE_VERSION)
        and definition.allowed_channels == (CHANNEL,)
        and definition.selected_clients == SP2_CAPACITY_CLIENTS
        and (
            definition.budget.max_operations,
            definition.budget.max_seconds,
            definition.reserve_operations,
            definition.budget.reserve_seconds,
        )
        == (STAGE_OPERATIONS, STAGE_SECONDS, 131, 5_400)
    )


def attempt_id_for(
    charter_sha256: str, *, campaign_id: str = SUCCESSOR_CAMPAIGN_ID
) -> str | None:
    """Derive a single attempt identity for the shared mailbox's reservation."""
    parent = PARENT_MANIFEST_SHA256
    if (
        campaign_id not in CAPACITY_CAMPAIGN_IDS
        or parent is None
        or not all(_DIGEST.fullmatch(item) for item in (charter_sha256, parent))
    ):
        return None
    identity = f"{campaign_id}:{charter_sha256}:{parent}"
    if stopped_parent := stopped_parent_pin(campaign_id):
        identity += f":{stopped_parent}"
    return hashlib.sha256(identity.encode("ascii")).hexdigest()[:32]


def opening_scope_matches(
    opening: Mapping[str, object],
    charter_sha256: str,
    *,
    campaign_id: str = SUCCESSOR_CAMPAIGN_ID,
) -> bool:
    """Check the exact allocation and single subject of a successor opening."""
    attempt = attempt_id_for(charter_sha256, campaign_id=campaign_id)
    definition = stage_definition(PROFILE_ID)
    return (
        attempt is not None
        and definition is not None
        and is_capacity_profile(definition)
        and opening.get("targets") == list(definition.fixture_names)
        and opening.get("attempt_ids") == [attempt]
        and opening.get("allocated_operations") == STAGE_OPERATIONS
        and opening.get("allocated_seconds") == EPISODE_SECONDS
    )


def bound_opening(
    records: Mapping[str, Mapping[str, object]],
    attempt_id: str,
    charter_sha256: str,
    *,
    campaign_id: str = SUCCESSOR_CAMPAIGN_ID,
) -> Mapping[str, object] | None:
    """Return the one active opening only for its source-pinned parent and attempt."""
    opening = records.get("episode-0001-opening")
    if (
        PARENT_MANIFEST_SHA256 is None
        or opening is None
        or "episode-0001-closing" in records
        or opening.get("campaign_id") != campaign_id
        or opening.get("charter_sha256") != charter_sha256
        or opening.get("parent_manifest_sha256") != PARENT_MANIFEST_SHA256
        or opening.get("stopped_parent_manifest_sha256")
        != stopped_parent_pin(campaign_id)
        or (opening.get("profile_id"), opening.get("profile_version"))
        != (PROFILE_ID, PROFILE_VERSION)
        or not request_scope_matches(
            build=opening.get("build"), channel=opening.get("channel")
        )
        or opening.get("attempt_ids") != [attempt_id]
        or not opening_scope_matches(opening, charter_sha256, campaign_id=campaign_id)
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
    charter_sha256: str,
    campaign_id: str = SUCCESSOR_CAMPAIGN_ID,
) -> tuple[str, float | None]:
    """Return any pre-grant refusal and the observed elapsed lifecycle time."""
    if (episode, phase, operations, seconds) != (
        1,
        "qualification",
        STAGE_OPERATIONS,
        STAGE_SECONDS,
    ):
        return "capacity_successor_grant_out_of_scope", None
    opening = bound_opening(
        records, attempt_id, charter_sha256, campaign_id=campaign_id
    )
    if opening is None:
        return "capacity_successor_grant_out_of_scope", None
    elapsed = elapsed_lifecycle_seconds(opening.get("opened_at_utc"), now)
    if elapsed is None:
        return "capacity_successor_pre_lifecycle_unobserved", None
    if elapsed > LIFECYCLE_SECONDS_PER_SIDE:
        return "capacity_successor_pre_lifecycle_exceeded", elapsed
    return "", elapsed


def elapsed_lifecycle_seconds(start: object, end: object) -> float | None:
    """Measure two ordered, timezone-aware ledger observations."""
    try:
        before = datetime.fromisoformat(str(start))
        after = datetime.fromisoformat(str(end))
        if (
            before.utcoffset() is not None
            and after.utcoffset() is not None
            and after >= before
        ):
            return (after - before).total_seconds()
    except (TypeError, ValueError):
        pass
    return None


def lifecycle_report(
    records: Mapping[str, Mapping[str, object]],
    closed_at: datetime,
    *,
    episode: int = 1,
    operations_limit: int = STAGE_OPERATIONS,
    seconds_limit: int = STAGE_SECONDS,
) -> dict[str, object]:
    """Derive an observed closing verdict without reducing the ledger's charge."""
    stem = f"episode-{episode:04d}"
    opening = records[stem + "-opening"]
    attempt = opening["attempt_ids"][0]
    phase = f"{stem}-{attempt}-qualification"
    admission = records.get(phase + "-admission", {})
    result = records.get(phase + "-result", {})
    admitted_at = admission.get("admitted_at_utc")
    settled_at = result.get("recorded_at_utc")
    before = elapsed_lifecycle_seconds(opening.get("opened_at_utc"), admitted_at)
    stage = elapsed_lifecycle_seconds(admitted_at, settled_at)
    after = elapsed_lifecycle_seconds(settled_at, closed_at)
    elapsed = elapsed_lifecycle_seconds(opening.get("opened_at_utc"), closed_at)
    findings = []
    waiting = elapsed if not admission else None
    for name, duration in (
        ("pre", before if admission else waiting),
        ("post", after),
    ):
        if duration is None:
            findings.append(f"{name}_lifecycle_unobserved")
        elif duration > LIFECYCLE_SECONDS_PER_SIDE:
            findings.append(f"{name}_lifecycle_exceeded")
    active = result.get("active_seconds")
    if (
        stage is None
        or not isinstance(active, (int, float))
        or isinstance(active, bool)
        or not math.isfinite(active)
        or active < 0
    ):
        findings.append("qualification_duration_unobserved")
    elif max(stage, active) > seconds_limit:
        findings.append("qualification_time_exceeded")
    operations = result.get("used_operations")
    if type(operations) is not int or operations <= 0:
        findings.append("qualification_operations_unobserved")
    elif operations > operations_limit:
        findings.append("qualification_operations_exceeded")
    if result.get("outcome") != "completed":
        findings.append("qualification_not_completed")
    return {
        "before_qualification_seconds": before,
        "waiting_without_admission_seconds": waiting,
        "qualification_outcome": result.get("outcome") or "unobserved",
        "qualification_operations": operations,
        "qualification_wall_seconds": stage,
        "after_qualification_seconds": after,
        "episode_elapsed_seconds": elapsed,
        "before_limit_seconds": LIFECYCLE_SECONDS_PER_SIDE,
        "after_limit_seconds": LIFECYCLE_SECONDS_PER_SIDE,
        "findings": findings,
    }


def request_scope_matches(*, build: object, channel: object) -> bool:
    """Require the capacity profile's exact observed build and file channel."""
    return (build, channel) == (BUILD, CHANNEL)
