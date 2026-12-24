"""A registered episode needs passing checks of its exact source (S13)."""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from packet_tracer_mcp.application.use_cases import (
    sp2_registered_acceptance as policy,
)

SHA, TREE = "a" * 40, "b" * 40
ARCHIVE = Path(__file__).parents[1] / "data/services/sp2-evidence-archive"


def verification(sha: str = SHA, tree: str = TREE) -> dict:
    """Return the record that the governed launcher writes for one source."""
    return {
        "sha": sha,
        "tree": tree,
        "local_checks": {
            name: {"exit": 0, "log_sha256": digit * 64}
            for name, digit in (
                ("linux_affected", "1"),
                ("windows_affected", "2"),
                ("quality_gate", "3"),
            )
        },
    }


def _opening(records) -> dict:
    return {"source_sha": SHA, "source_tree": TREE, "tests_run": records}


def test_passing_checks_of_the_exact_source_are_accepted():
    """Extra descriptive fields and extra passing checks do not matter."""
    assert policy.verification_refusal(_opening([verification()])) == ""
    described = verification()
    described["parent_pins"] = ["x"]
    described["local_checks"]["quality_gate"]["result"] = "clean"
    described["local_checks"]["linux_affected"]["log_sha256"] = "AB" * 32
    described["local_checks"]["docs"] = {"exit": 0, "log_sha256": "4" * 64}
    assert policy.verification_refusal(_opening([described])) == ""


def _set(path, value):
    def apply(record):
        node = record
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


GATE = ("local_checks", "quality_gate")
REFUSED = {
    "another source": _set(("sha",), "c" * 40),
    "source not named": lambda record: record.pop("sha"),
    "another tree": _set(("tree",), "c" * 40),
    "tree not named": lambda record: record.pop("tree"),
    "no checks": lambda record: record.pop("local_checks"),
    "checks not named": _set(("local_checks",), ["quality_gate"]),
    "linux missing": lambda record: record["local_checks"].pop("linux_affected"),
    "windows missing": lambda record: record["local_checks"].pop("windows_affected"),
    "gate missing": lambda record: record["local_checks"].pop("quality_gate"),
    "windows failed": _set(("local_checks", "windows_affected", "exit"), 1),
    "exit is a boolean": _set((*GATE, "exit"), False),
    "exit is text": _set((*GATE, "exit"), "0"),
    "exit unknown": lambda record: record["local_checks"]["quality_gate"].pop("exit"),
    "digest unknown": _set((*GATE, "log_sha256"), None),
    "digest is a number": _set((*GATE, "log_sha256"), 10**63),
    "digest malformed": _set((*GATE, "log_sha256"), "3" * 63),
    "digest followed by a newline": _set((*GATE, "log_sha256"), "3" * 64 + "\n"),
    "extra check failed": _set(
        ("local_checks", "docs"), {"exit": 1, "log_sha256": "4" * 64}
    ),
    "check is not a record": _set(GATE, 0),
}


@pytest.mark.parametrize("case", REFUSED)
def test_incomplete_failed_or_foreign_checks_are_refused(case):
    """Each required check needs its own proof for this source."""
    record = verification()
    REFUSED[case](record)
    assert policy.verification_refusal(_opening([record]))


@pytest.mark.parametrize("value", ["x", True, "A" * 40, "a" * 41, 10**39])
@pytest.mark.parametrize("field", ["sha", "tree"])
def test_a_malformed_source_identity_is_refused_even_when_it_agrees(field, value):
    """Two equal values prove nothing when neither identifies a commit."""
    record = verification()
    record[field] = value
    opening = {**_opening([record]), f"source_{field}": value}
    assert policy.verification_refusal(opening)


@pytest.mark.parametrize(
    "records",
    [None, [], ["offline"], verification(), [verification(), verification()]],
    ids=["absent", "empty", "names", "not a list", "two records"],
)
def test_anything_but_one_record_is_refused(records):
    """One opening has one source, so it has one record."""
    assert policy.verification_refusal(_opening(records))


def test_the_grant_needs_the_same_evidence_as_the_opening(monkeypatch):
    """An opening without its evidence cannot receive the qualification grant."""
    monkeypatch.setattr(policy, "opening_scope_matches", lambda *_args: True)
    now = datetime.now(UTC)
    scope = policy.episode_for(1)
    attempt = policy.attempt_id_for(1)
    opening = {
        **_opening([verification()]),
        "kind": "episode_opening",
        "episode": 1,
        "attempt_ids": [attempt],
        "campaign_id": policy.CAMPAIGN_ID,
        "execution_purpose": "experimental",
        "charter_sha256": policy.CHARTER_SHA256,
        "parent_manifest_sha256s": list(policy.pins()),
        "profile_id": scope.stage.value,
        "profile_version": policy.PROFILE_VERSION,
        "build": policy.BUILD,
        "channel": policy.CHANNEL,
        "lifecycle_limits": {"before_seconds": 600, "after_seconds": 600},
        "ci_run_id": 0,
        "source_upstream_head": SHA,
        "launch_reservation_sha256": "5" * 64,
        "opened_at_utc": now.isoformat(),
    }

    def grant(value):
        return policy.grant_observation(
            {"episode-0001-opening": value},
            episode=1,
            attempt_id=attempt,
            phase="qualification",
            operations=scope.operations,
            seconds=scope.seconds,
            now=now,
        )[0]

    assert grant(opening) == ""
    failed = copy.deepcopy(opening)
    failed["tests_run"][0]["local_checks"]["windows_affected"]["exit"] = 1
    assert grant(failed) == "sp2_public_grant_out_of_scope"


@pytest.mark.parametrize("episode", range(19, 28))
def test_every_sealed_registered_opening_is_still_accepted(episode):
    """Replay one local opening of E19 to E27; the archive is not in Git."""
    paths = [
        path
        for path in ARCHIVE.glob(
            f"e{episode}*/data/commissioning/*REGISTERED*/ledger/*.json"
        )
        if path.name.endswith("-opening.json")
    ]
    if not paths:
        pytest.skip("this computer does not hold the sealed episode")
    for path in paths:
        opening = json.loads(path.read_text(encoding="utf-8"))
        assert policy.verification_refusal(opening) == "", path
