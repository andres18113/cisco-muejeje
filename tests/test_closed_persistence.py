"""Exercise fixed IOS persistence with typed synthetic IPC and no native access."""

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
    return subprocess.run(
        [node, "tests/closed_configuration.js", "--persistence"],
        cwd=ROOT,
        input=json.dumps(plan),
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout.strip()


def test_persistence_guards() -> None:
    """Reject uncertain outcomes, foreign targets and every reopen write."""
    assert _run() == "closed persistence checks passed"


@pytest.mark.parametrize(
    ("profile", "devices", "actions"),
    [("hardware", 0, 0), ("routing-core", 3, 21), ("full", 18, 749)],
)
def test_persistence_compiled(profile: str, devices: int, actions: int) -> None:
    """Save once after all steps and read each startup vector once in each role."""
    assert json.loads(_run(compile_plan(ROOT, profile))) == {
        "writes": devices,
        "reads": 2 * devices,
        "actions": 2 * actions,
    }
