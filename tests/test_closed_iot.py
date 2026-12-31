"""Exercise the pinned full-profile IoT workflow without Packet Tracer."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.build_closed_agent import render
from scripts.closed_plan import compile_plan


def test_closed_iot(tmp_path: Path) -> None:
    """Check all 95 responses, guarded failure boundaries and router evidence."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the IoT receiver harness")
    root = Path(__file__).resolve().parents[1]
    source = tmp_path / "main.js"
    source.write_bytes(render("full", "a" * 32, integrated=True)["main.js"])
    subprocess.run(
        [node, "tests/closed_iot.js", str(source)],
        cwd=root,
        input=json.dumps(compile_plan(root, "full")),
        text=True,
        check=True,
        timeout=60,
    )
