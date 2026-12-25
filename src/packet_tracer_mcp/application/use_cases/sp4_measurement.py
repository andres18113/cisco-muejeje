"""The single pre-acceptance SP-4 measurement, independent of SP-2 authority."""

import hashlib
import re
from collections.abc import Mapping

from ...domain.enterprise.models.service_qualification import stage_definition
from .sp2_registered_acceptance import verification_refusal

PRIOR_ID = "SERVER-PT-SP4-01"
PRIOR_INDEX = "98574699a18d3b51ebf2aa74f117f4fc7a7be2b33e5b426f4241e099a53ec13d"
ID = "SERVER-PT-SP4-02"
BRANCH = "feature/server-pt-sp4-https-dns"
CHARTER = "a8e55697cd39793d57d88e8eb7c97c6897d28d787ee60214be0225a8356c3d0e"
ATTEMPT = hashlib.sha256(f"{ID}:P:1".encode()).hexdigest()[:32]


def scope() -> dict[str, object]:
    """Return the fixed episode allocation, including lifecycle time."""
    definition = stage_definition("SP4-P")
    if definition is None:
        raise ValueError("SP-4 probe is not registered.")
    return {
        "stage": "SP4-P",
        "profile_id": "SP4-P",
        "profile_version": "1",
        "build": "9.0.1.0858",
        "channel": "file",
        "allocated_operations": 540,
        "allocated_seconds": 1500,
        "attempt_ids": [ATTEMPT],
        "targets": list(definition.fixture_names),
        "permitted_effects": ["qualification:SP4-P"],
    }


def valid_opening(opening: Mapping[str, object]) -> bool:
    """Bind the probe and its local check evidence before charging the launch."""
    expected = dict(
        scope(),
        kind="episode_opening",
        episode=1,
        campaign_id=ID,
        execution_purpose="experimental",
        charter_sha256=CHARTER,
        ci_run_id=0,
    )
    token = opening.get("instance_token")
    return (
        all(
            type(opening.get(k)) is type(v) and opening[k] == v
            for k, v in expected.items()
        )
        and opening.get("source_upstream_head") == opening.get("source_sha")
        and isinstance(token, str)
        and bool(re.fullmatch("[0-9a-f]{32}", token))
        and not verification_refusal(opening)
    )


def bound_opening(
    records: Mapping[str, Mapping[str, object]], episode: int, attempt: str
) -> Mapping[str, object] | None:
    """Resolve only the still-open, reserved probe attempt."""
    opening = records.get("episode-0001-opening")
    if (
        type(episode) is not int
        or episode != 1
        or attempt != ATTEMPT
        or not opening
        or "episode-0001-closing" in records
        or not valid_opening(opening)
        or not re.fullmatch(
            "[0-9a-f]{64}", str(opening.get("launch_reservation_sha256", ""))
        )
    ):
        return None
    return opening
