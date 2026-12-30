"""Check the passive, simulator-only CP-SCALE telemetry contract."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run(plan: dict | None = None) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for synthetic IPC")
    args = [node, "tests/closed_telemetry.js"]
    if plan is not None:
        args.append("--compiled")
    return subprocess.run(
        args,
        cwd=ROOT,
        input=json.dumps(plan),
        capture_output=True,
        check=True,
        text=True,
        timeout=25,
    ).stdout.strip()


def test_fail_closed_registration_and_interface_reads() -> None:
    """Reject incomplete lines, ambiguous identities and duplicate readings."""
    assert _run() == "closed telemetry checks passed"


@pytest.mark.skipif(
    not (ROOT / "scripts" / "closed_plan.py").is_file(),
    reason="Requires the closed profile compiler in the integration tree",
)
def test_synthetic_telemetry_per_compiled_host() -> None:
    """Read each planned CME table once and keep the hardware sample passive."""
    from scripts.closed_plan import compile_plan

    for profile, counts, interfaces, queries in (
        ("hardware", [], 0, 0),
        ("routing-core", [0, 0, 0], 15, 3),
        ("full", [7, 20, 42], 15, 6),
    ):
        result = json.loads(_run(compile_plan(ROOT, profile)))
        assert result == {"counts": counts, "up": interfaces, "queries": queries}
