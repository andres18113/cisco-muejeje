"""Exercise CP-SCALE antenna ownership without changing the cable-only benchmark."""

import asyncio
import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from packet_tracer_mcp.application.agent_device import _inventory
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentRequest,
)
from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    CPScaleCanonicalStage,
    project_cp_scale_canonical_stage,
)
from scripts.build_agent import assemble
from tests.test_agent_enterprise import _audit, _Engine, _fixture
from tests.test_agent_enterprise import bundle as bundle
from tests.test_agent_parity import _observe
from tests.test_agent_parity import parity_plan as parity_plan

_IOT = {
    "Smoke Detector": 42,
    "Webcam": 26,
    "Motion Detector": 22,
    "Temperature Monitor": 3,
    "Humiture Monitor": 2,
}


@pytest.fixture
def radios(parity_plan):
    """Add only implicit signals and the related interfaces to a fresh fixture."""
    plan = project_cp_scale_canonical_stage(
        parity_plan, CPScaleCanonicalStage.REMAINING
    )
    data = _fixture(plan)
    assert len(data["links"]) == 219
    for name, row in data["devices"].items():
        if row["model"] == "AccessPoint-PT":
            assert row["ports"] == ["Port 0"]
            row["ports"].append("Port 1")
            data["links"].append([name, "Port 1"])
        elif row["model"] in _IOT:
            row["ports"].extend(["Wireless0", "Bluetooth"])
            if row["model"] == "Webcam":
                row["ports"].append("GigabitEthernet3")
            data["links"].append([name, "Wireless0"])
    return plan, data


def _check_radios(plan, value):
    devices, links = _inventory(value)
    expected = {
        d.name: "Wireless0" if d.wireless else "Port 1"
        for d in plan.topology.devices
        if d.wireless or d.model == "AccessPoint-PT"
    }
    assert Counter(devices[n]["model"] for n in expected) == {
        **_IOT,
        "AccessPoint-PT": 17,
    }
    assert len(devices) == 314 and len(links) == 331
    signals = [e for e in links if e["device_b"] is None]
    assert len(signals) == len({e["device_a"] for e in signals}) == 112
    assert all(e["port_b"] is None for e in signals)
    assert {e["device_a"]: e["port_a"] for e in signals} == expected
    for name, port in expected.items():
        assert devices[name]["ports"].count(port) == 1


def test_agent_radio_readback(bundle, radios):
    """Validate the raw one-ended links, including explicit null second ends."""
    plan, data = radios
    value = _Engine(bundle, data).dispatch(AgentRequest("topology.observe", {})).value
    _check_radios(plan, value)
    antenna = next(e for e in value["links"] if e["device_b"] is None)
    antenna.update(device_b="", port_b="")
    with pytest.raises(AgentError, match="INVALID_LINK"):
        _inventory(value)


def test_agent_radio_mailbox(tmp_path, radios):
    """A full receipt includes signals while plan reconciliation counts only cables."""
    plan, data = radios
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for synthetic IPC")
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    manifest = assemble(tmp_path)
    command = [
        node,
        Path(__file__).with_name("agent_bundle.js"),
        tmp_path / "main.js",
        "isolated",
        "enterprise",
    ]
    with (
        fixture.open("rb") as source,
        subprocess.Popen(
            command, cwd=tmp_path, stdin=source, stdout=subprocess.PIPE
        ) as engine,
    ):
        try:
            assert engine.stdout.readline().strip() == b"ready"
            (folder,) = (tmp_path / "packet-tracer-mcp" / "agent" / "v1").iterdir()
            result = asyncio.run(asyncio.wait_for(_observe(tmp_path, folder, plan), 25))
        finally:
            if engine.poll() is None:
                engine.terminate()
    assert result["code"] == "MATCH" and result["verified"] is False
    assert (result["devices"], result["links"], result["endpoints"]) == (314, 219, 132)
    receipts = [json.loads(p.read_bytes()) for p in (folder / "out").glob("*.json")]
    (receipt,) = (r for r in receipts if r["name"] == "topology.observe")
    assert receipt["op"] == result["evidence"][0]["op"]
    assert receipt["session"] == folder.name and receipt["build"] == manifest["build"]
    assert receipt["seq"] == 2 and receipt["started"] is True
    assert receipt["outcome"] == "COMPLETED" and receipt["code"] == "OK"
    _check_radios(plan, receipt["value"])


@pytest.mark.parametrize("fault", ["duplicate", "replace", "missing_port", "absent"])
def test_reconcile_one_ended_ports(bundle, radios, fault):
    """Signals are optional, but each observed end needs a distinct physical port."""
    plan, data = radios

    class Readback(_Engine):
        def dispatch(self, request):
            reply = super().dispatch(request)
            if request.name == "topology.observe" and fault == "missing_port":
                device = next(
                    d for d in reply.value["devices"] if d["model"] == "Webcam"
                )
                device["ports"].remove("Wireless0")
            return reply

    signals = [edge for edge in data["links"] if len(edge) == 2]
    assert len(signals) == 112
    if fault in {"absent", "replace"}:
        data["links"].remove(signals[1])
    if fault in {"duplicate", "replace"}:
        data["links"].append(signals[0].copy())
    agent = Readback(bundle, data)
    report = _audit(agent, plan)
    assert report["verified"] is False
    if fault == "absent":
        assert (report["outcome"], report["code"]) == ("COMPLETED", "MATCH")
        assert report["links"] == 219
    else:
        assert (report["outcome"], report["code"]) == (
            "UNKNOWN",
            "INVALID_PORT_BINDING",
        )
        assert report["scope"]["compared_actions"] == 0
        assert [request.name for request in agent.requests] == ["topology.observe"]
