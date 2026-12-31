"""Exercise the packaged CP-SCALE action sequencer with synthetic IPC only."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run(plan: dict | None = None) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for synthetic IPC")
    command = [node, "tests/closed_configuration.js"]
    if plan is not None:
        command.append("--compiled")
    return subprocess.run(
        command,
        cwd=ROOT,
        input=json.dumps(plan),
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout.strip()


@pytest.mark.parametrize(
    "probe",
    [
        "closed_settle",
        "closed_reopen_settle",
        "closed_voice_ports",
        "closed_late_cables",
        "closed_discovery:positive",
        "closed_discovery:ports",
        "closed_discovery:neighbors",
        "closed_discovery:dispatch",
        "closed_discovery:custody",
        "closed_discovery:order",
        "closed_clients",
        "closed_save_window",
    ],
)
def test_address_windows(probe: str) -> None:
    """Exercise the closed timing windows with synthetic receivers only."""
    from scripts.closed_plan import compile_plan

    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for synthetic IPC")
    script, *args = probe.split(":")
    subprocess.run(
        [node, f"tests/{script}.js", *args],
        cwd=ROOT,
        input=json.dumps(compile_plan(ROOT, "full")),
        text=True,
        check=True,
        timeout=30,
    )


def test_sequencer_without_native_access() -> None:
    """Stop changed commands and partial writes without automatic replay."""
    assert _run() == "closed configuration checks passed"


@pytest.mark.skipif(
    not (ROOT / "scripts" / "closed_plan.py").is_file(),
    reason="Requires the closed profile compiler in the integration tree",
)
def test_compiled_steps() -> None:
    """Count accepted calls separately from AP limits and implicit dialing."""
    from scripts.closed_plan import compile_plan

    for profile, counts in (
        ("hardware", (0, 0, 0)),
        ("routing-core", (21, 120, 21)),
        ("full", (890, 3888, 870)),
    ):
        data = compile_plan(ROOT, profile)
        result = json.loads(_run(data))
        assert (
            result["steps"],
            result["calls"],
            result["statuses"].get("ACCEPTED", 0),
        ) == counts
        if profile == "full":
            assert len(data["actions"]) == 821
            assert len(data["voice_signals"]) == 69
            assert result["statuses"] == {
                "ACCEPTED": 870,
                "AP_NO_ADDRESS_CHANNEL": 17,
                "LOCAL_DIAL_RULE": 3,
            }
