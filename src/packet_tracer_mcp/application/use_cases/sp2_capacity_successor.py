"""Fixed scope and lifecycle allowance for one SP-2 capacity successor."""

from __future__ import annotations

import hashlib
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
PARENT_EPISODE = 12
BUILD = "9.0.1.0858"
PROFILE_ID = QualificationStage.SP2_CAPACITY_PRODUCT.value
PROFILE_VERSION = "2"
CHANNEL = "file"
# Set only in reviewed source after the actual successful parent is archived.
PARENT_MANIFEST_SHA256: str | None = None
STAGE_OPERATIONS = 6_000
STAGE_SECONDS = 10_800
LIFECYCLE_SECONDS_PER_SIDE = 600
EPISODE_SECONDS = STAGE_SECONDS + 2 * LIFECYCLE_SECONDS_PER_SIDE
_DIGEST = re.compile(r"[0-9a-f]{64}")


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


def attempt_id_for(charter_sha256: str) -> str | None:
    """Derive a single attempt identity for the shared mailbox's reservation."""
    parent = PARENT_MANIFEST_SHA256
    if parent is None or not all(
        _DIGEST.fullmatch(item) for item in (charter_sha256, parent)
    ):
        return None
    identity = f"{SUCCESSOR_CAMPAIGN_ID}:{charter_sha256}:{parent}"
    return hashlib.sha256(identity.encode("ascii")).hexdigest()[:32]


def opening_scope_matches(opening: Mapping[str, object], charter_sha256: str) -> bool:
    """Check the exact allocation and single subject of a successor opening."""
    attempt = attempt_id_for(charter_sha256)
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
    records: Mapping[str, Mapping[str, object]], attempt_id: str, charter_sha256: str
) -> Mapping[str, object] | None:
    """Return the one active opening only for its source-pinned parent and attempt."""
    opening = records.get("episode-0001-opening")
    if (
        PARENT_MANIFEST_SHA256 is None
        or opening is None
        or "episode-0001-closing" in records
        or opening.get("campaign_id") != SUCCESSOR_CAMPAIGN_ID
        or opening.get("charter_sha256") != charter_sha256
        or opening.get("parent_manifest_sha256") != PARENT_MANIFEST_SHA256
        or (opening.get("profile_id"), opening.get("profile_version"))
        != (PROFILE_ID, PROFILE_VERSION)
        or not request_scope_matches(
            build=opening.get("build"), channel=opening.get("channel")
        )
        or opening.get("attempt_ids") != [attempt_id]
        or not opening_scope_matches(opening, charter_sha256)
    ):
        return None
    return opening


def grant_matches(
    records: Mapping[str, Mapping[str, object]],
    *,
    episode: int,
    attempt_id: str,
    phase: str,
    operations: int,
    seconds: float,
    now: datetime,
    charter_sha256: str,
) -> bool:
    """Admit only the fixed stage inside its independently bounded start window."""
    if (episode, phase, operations, seconds) != (
        1,
        "qualification",
        STAGE_OPERATIONS,
        STAGE_SECONDS,
    ):
        return False
    opening = bound_opening(records, attempt_id, charter_sha256)
    if opening is None:
        return False
    try:
        opened = datetime.fromisoformat(str(opening["opened_at_utc"]))
        return 0 <= (now - opened).total_seconds() <= LIFECYCLE_SECONDS_PER_SIDE
    except (KeyError, TypeError, ValueError):
        return False


def request_scope_matches(*, build: object, channel: object) -> bool:
    """Require the capacity profile's exact observed build and file channel."""
    return (build, channel) == (BUILD, CHANNEL)
