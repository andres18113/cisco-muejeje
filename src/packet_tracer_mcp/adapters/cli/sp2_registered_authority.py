"""Read-only evidence gates for the prospective registered SP-2 campaign."""

from __future__ import annotations

import hashlib
import json
import re
import stat
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from ...application.use_cases import sp2_capacity_successor as capacity_successor
from ...application.use_cases import sp2_registered_acceptance as registered
from ...application.use_cases.server_pt_process_evidence import incarnation_ticks
from ...infrastructure.persistence.campaign_coordination import FileCampaignCoordinator
from ...infrastructure.persistence.sp2_capacity_parent import capacity_parent_refusal
from ...shared.utils import resolve_within
from .sp2_public_qualification import sp2_public_contract

_ATTEMPT = re.compile(r"[0-9a-f]{32}")


def e14_parent_refusal(_root: Path, _pin: str) -> str:
    """Refuse until the independent verifier for the actual E14 archive is integrated."""
    return "sp2_public_e14_verifier_unavailable"


def parent_refusal(root: Path) -> str:
    """Require both immutable parent pins and both independent archive verifiers."""
    parents = registered.pins()
    if parents is None:
        return "sp2_public_e14_parent_unpinned"
    e12, e14 = parents
    if e12 != capacity_successor.PARENT_MANIFEST_SHA256 or capacity_parent_refusal(
        root
    ):
        return "sp2_public_e12_parent_unverified"
    return e14_parent_refusal(root, e14)


def activation_refusal(root: Path) -> str:
    """Verify both sealed parents and their exact default-catalog projections."""
    if reason := parent_refusal(root):
        return reason
    parents = registered.pins()
    if parents is None:
        return "sp2_public_e14_parent_unpinned"
    for capacity, parent in zip((False, True), parents, strict=True):
        try:
            contract = sp2_public_contract(
                registered.BUILD, "registered-authority", capacity
            )
        except ValueError:
            return "sp2_public_parent_projection_unverified"
        if contract is None or contract.grant_seal != parent:
            return "sp2_public_parent_projection_unverified"
    return ""


def previous_episode_refusal(_root: Path, episode: int) -> str:
    """Keep the second launch closed until the first close can be revalidated."""
    return "sp2_public_close_verifier_unavailable" if episode == 2 else ""


def launch_reservation(
    coordinator: FileCampaignCoordinator, attempt: str
) -> tuple[str, str]:
    """Read the permanent launch marker and return its digest and timestamp."""
    if not _ATTEMPT.fullmatch(attempt):
        raise ValueError("Launch reservation has no exact attempt identity.")
    scope = coordinator.scope.resolve(strict=True)
    name = f"launch-{attempt}.json"
    path = resolve_within(scope, name)
    if path != scope / name or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Launch reservation path is redirected or not a file.")
    with path.open("rb") as handle:
        raw = handle.read(4097)
    if len(raw) > 4096:
        raise ValueError("Launch reservation exceeds its size bound.")
    entry = json.loads(raw)
    if (
        not isinstance(entry, dict)
        or entry.get("attempt_id") != attempt
        or not _ATTEMPT.fullmatch(str(entry.get("holder") or ""))
        or type(entry.get("pid")) is not int
        or entry["pid"] <= 0
        or incarnation_ticks(entry.get("reserved_at")) is None
    ):
        raise ValueError("Launch reservation is malformed.")
    return hashlib.sha256(raw).hexdigest(), entry["reserved_at"]


def launch_reservation_matches(
    coordinator: FileCampaignCoordinator,
    opening: Mapping[str, object],
    attempt: str,
    launch: Mapping[str, object],
) -> bool:
    """Bind the unmodified reservation and process birth to the episode opening."""
    digest, timestamp = launch_reservation(coordinator, attempt)
    opened = incarnation_ticks(opening.get("opened_at_utc"))
    reserved = incarnation_ticks(timestamp)
    born = incarnation_ticks(launch.get("process_incarnation"))
    now = incarnation_ticks(datetime.now(UTC).isoformat())
    return (
        digest == opening.get("launch_reservation_sha256")
        and digest == launch.get("launch_reservation_sha256")
        and all(tick is not None for tick in (opened, reserved, born, now))
        and opened <= reserved < born <= now
    )
