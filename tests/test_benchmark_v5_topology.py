"""Verify CP-SCALE topology parity and the offline V5 workload boundary."""

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests.benchmark_v5_topology import _require_match, benchmark


@pytest.mark.parametrize("count", [True, -1, 0, 21, 1.5])
def test_bound_before_launch(count):
    """Bound both independently timed bursts before composing the fixture."""
    with pytest.raises(ValueError, match="measured calls"):
        benchmark(count)


@pytest.mark.parametrize(
    "field,change",
    [
        ("DEVICES:1", "DEVICES:0"),
        ("LINKS:0", "LINKS:2"),
        ("PC1", "Other"),
        ("PC-PT", "Server-PT"),
        ("192.0.2.2", "192.0.2.3"),
        ("\n", "\r\n"),
    ],
)
def test_drift_invalidates_timings(field, change):
    """Counts, labels, port details and even line endings are observable."""
    text = (
        "DEVICES:1|LINKS:0\n\n  PC1                  [PC-PT]"
        "  (FastEthernet0=192.0.2.2/255.255.255.0)"
    )
    with pytest.raises(RuntimeError, match="differs"):
        _require_match(text.replace(field, change), text.encode())


@pytest.mark.skipif(not shutil.which("node"), reason="Requires Node")
def test_only_fixed_query_can_reach_v5(tmp_path):
    """A foreign payload ends the benchmark before V5 produces any reply."""
    runner = Path(__file__).with_name("benchmark_v5_topology.js")
    fixture = tmp_path / "empty.json"
    fixture.write_text(json.dumps({"devices": {}, "links": []}))
    mailbox = tmp_path / "synthetic-v5"
    with (
        fixture.open("rb") as source,
        subprocess.Popen(["node", runner], cwd=tmp_path, stdin=source) as child,
    ):
        try:
            deadline = time.monotonic() + 5
            while not (mailbox / "alive.txt").exists():
                assert child.poll() is None and time.monotonic() < deadline
                time.sleep(0.01)
            (mailbox / "req_1_00000000_000001.js").write_bytes(b"")
            assert child.wait(timeout=5) == 86
            assert not list(mailbox.glob("res_*"))
        finally:
            if child.poll() is None:
                child.terminate()


@pytest.mark.skipif(not shutil.which("node"), reason="Requires Node")
def test_paired_readback():
    """Check both full transports without imposing a CPU-dependent time target."""
    report = benchmark(1)
    assert report["offline"] and report["all_results_match"]
    assert report["operation"] == "pt_query_topology"
    assert report["devices"] == 314 and report["links"] == 219
    assert report["order"] == ["v5", "agent", "agent", "v5"]
    assert report["response_bytes"] > 0
    for name in ("agent", "v5"):
        result = report[name]
        assert len(result["samples"]) == report["samples_per_backend"] == 2
        for field in ("transport_ms", "end_to_end_ms"):
            values = sorted(row[field] for row in result["samples"])
            assert result[field] == {
                "p50": round(values[0], 3),
                "p95": round(values[1], 3),
            }
        for sample in result["samples"]:
            assert sample["end_to_end_ms"] >= sample["transport_ms"] > 0
