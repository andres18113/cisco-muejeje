"""Only the closed three-site plan can commission the six remote routes."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.closed_dial import remote_peers
from scripts.closed_plan import compile_plan

ROOT = Path(__file__).resolve().parents[1]


def test_fixed_intersite_routes() -> None:
    """Use the existing sequencer for exactly 30 privileged IOS submissions."""
    plan = compile_plan(ROOT, "full")
    existing = [a for a in plan["actions"] if a["kind"] == "remote_dial_peer"]
    if existing:
        assert plan["actions"][-6:] == existing
        del plan["actions"][-6:]
    peers = remote_peers(plan)
    assert len(peers) == 6 and (not existing or peers == existing)
    plan["actions"].extend(peers)
    with pytest.raises(ValueError):
        remote_peers(plan)
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for synthetic IPC")
    result = subprocess.run(
        [node, "tests/closed_configuration.js", "--compiled"],
        cwd=ROOT,
        input=json.dumps(plan),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert json.loads(result.stdout)["calls"] == 3888


def test_foreign_or_inconsistent_voice_map() -> None:
    """Reject mismatched gateways, extension substitutions and wrong models."""
    plan = compile_plan(ROOT, "full")
    plan["actions"] = [a for a in plan["actions"] if a["kind"] != "remote_dial_peer"]
    for section, field, value in [
        (plan["verification"]["extensions"], "extension", "3001"),
        (plan["verification"]["l3"], "address", "192.0.2.1"),
        (plan["devices"], "model", "2911"),
        (plan["actions"], "commands", ["telephony-service", "exit"]),
    ]:
        for row in section:
            if row["name"] not in {"Router0", "Router3", "Router4"}:
                continue
            if field == "address" and row["port"] != "FastEthernet0/0.20":
                continue
            if field == "commands" and row["kind"] != "configure_call_control_source":
                continue
            original = row[field]
            row[field] = value if original != value else "3999"
            with pytest.raises(ValueError):
                remote_peers(plan)
            row[field] = original
    with pytest.raises(ValueError):
        remote_peers(dict(plan, profile="routing-core"))
