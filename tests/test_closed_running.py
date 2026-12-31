"""Measure configured fields without any native Packet Tracer access."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.closed_plan import compile_plan

ROOT = Path(__file__).resolve().parents[1]


def _run(plan: dict | None = None) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for synthetic IPC")
    args = [node, "tests/closed_running.js"]
    if plan is not None:
        args.append("--compiled")
    return subprocess.run(
        args,
        cwd=ROOT,
        input=json.dumps(plan),
        text=True,
        capture_output=True,
        check=True,
        timeout=25,
    ).stdout.strip()


def test_configured_state() -> None:
    """Distinguish contradictory, incomplete and equivalent IOS representations."""
    assert _run() == "closed running checks passed"


@pytest.mark.parametrize(
    ("profile", "counts", "queries"),
    [
        ("hardware", {}, 0),
        ("routing-core", {"MATCH": 21}, 3),
        ("full", {"MATCH": 752, "UNOBSERVABLE": 3}, 18),
    ],
)
def test_compiled_running(profile: str, counts: dict[str, int], queries: int) -> None:
    """Check configured fields in synthetic sections, leaving CME files unresolved."""
    result = json.loads(_run(compile_plan(ROOT, profile)))
    assert result == {"counts": counts, "queries": queries}
