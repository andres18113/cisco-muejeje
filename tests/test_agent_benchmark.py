"""Exercise the real assembled JavaScript with a deterministic synthetic workload."""

import json
import shutil
import subprocess
import sys

import pytest


def test_benchmark_works_offline_and_covers_recovery():
    """Exercise replay and crash schedules without native state."""
    if not shutil.which("node"):
        pytest.skip("Node is required to run the assembled script")
    command = [
        sys.executable,
        "-m",
        "scripts.benchmark_agent",
        "--sequences",
        "256",
        "--samples",
        "20",
        "--seed",
        "42",
    ]

    def run():
        result = subprocess.run(
            command, check=True, capture_output=True, text=True, timeout=30
        )
        return json.loads(result.stdout)

    first = run()
    assert first["mode"] == "OFFLINE_NODE_VM"
    counts = first["cases"]
    assert sum(counts.values()) == 256
    assert counts == run()["cases"]
    assert all(counts[name] for name in ("restart", "cleanup", "lost", "expired"))
    assert 0 < first["effects"] < 256
    assert set(first["handler_ms"]) == {"0", "10", "41"}
    for item in first["handler_ms"].values():
        assert 0 <= item["p50"] <= item["p95"] <= item["p99"]


@pytest.mark.parametrize("args", [["--seed", "-1"], ["--samples", "0"]])
def test_invalid_workload_is_refused(args):
    """Reject oversized or invalid calibration runs."""
    result = subprocess.run(
        [sys.executable, "-m", "scripts.benchmark_agent", *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "out of range" in result.stderr
