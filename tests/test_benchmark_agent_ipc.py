"""Bound synthetic IPC work while preserving all five ownership checks."""

import shutil

import pytest

from tests.benchmark_agent_ipc import benchmark


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for synthetic IPC")
def test_assembled_registry_ipc_budget():
    """Check both orientations, one effect, complete readbacks and negative controls."""
    report = benchmark()
    assert report["offline"] and report["incomplete_fixture"]
    assert report["omissions"] and report["seeding"]
    ceilings = {
        # Devices and links -> create/connect in normal then reversed order.
        (4, 4): (1610, 1718, 1670, 1784),
        (32, 32): (11158, 11098, 11638, 11584),
        (132, 96): (36222, 35562, 37662, 37008),
        (314, 219): (83475, 81723, 86760, 85014),
    }
    seen = set()
    for trial in report["runs"]:
        size = trial["devices"], trial["links"]
        assert trial["subset"] is (size == (32, 32))
        action = trial["action"]
        assert action in ("lab.create", "lab.connect")
        connect = action == "lab.connect"
        index = 2 * trial["reversed"] + connect
        assert (size, index) not in seen
        seen.add((size, index))
        steps = trial["steps"]
        reads = ["lab.observe", "topology.observe"]
        assert [s["name"] for s in steps] == [*reads, action, *reads]
        assert trial["total"] == sum(s["total"] for s in steps) <= ceilings[size][index]
        assert [s["methods"].get("getSessionId", 0) for s in steps] == [1, 0, 3, 1, 0]
        for step in steps:
            methods = step["methods"]
            assert step["total"] == sum(methods.values()) > 0
            writes = {
                k: n
                for k, n in methods.items()
                if k
                in {"addDevice", "setName", "createLink", "removeDevice", "deleteLink"}
            }
            expected = {"createLink": 1} if connect else {"addDevice": 1, "setName": 1}
            assert writes == (expected if step["name"] == action else {})
        assert (
            trial["negative_control"]
            == (
                "duplicate-device-id",
                "duplicate-port-id",
                "serial",
                "duplicate-link-id",
            )[index]
        )
    assert len(seen) == 16
