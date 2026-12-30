"""Exercise the MCP reconciler at full CP-SCALE size with isolated observations."""

from copy import deepcopy

import pytest

from packet_tracer_mcp.domain.enterprise.services.configuration_compiler import (
    configuration_plan_semantic_hash,
)
from packet_tracer_mcp.domain.enterprise.services.topology_identity import (
    stamp_topology_hashes,
)
from tests.test_agent_enterprise import _audit, _Engine, _fixture
from tests.test_agent_enterprise import bundle as bundle
from tests.test_agent_enterprise import canonical as canonical


class _Observation(_Engine):
    """Alter one field after transport to check the Python receipt boundary."""

    def dispatch(self, request):
        reply = super().dispatch(request)
        if request.name != "topology.observe":
            return reply
        first = reply.value["links"][0]
        device = next(
            d for d in reply.value["devices"] if d["name"] == first["device_a"]
        )
        if self.fault == "invalid_suffix":
            device["ports"][0] += "=not-an-address"
        elif self.fault == "conflicting_signal":
            reply.value["links"].append(dict(first, device_b=None, port_b=None))
        elif self.fault in {"other_signal", "missing_signal_port"}:
            row = next(d for d in reply.value["devices"] if d["model"] == "Webcam")
            if self.fault == "other_signal":
                row["ports"].append("Wireless0")
            reply.value["links"].append(
                dict(
                    device_a=row["name"], port_a="Wireless0", device_b=None, port_b=None
                )
            )
        elif self.fault == "unrecognized_cable":
            first["cable"] = "wrong"
        return reply


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("invalid_suffix", "INVALID_PORT_BINDING"),
        ("conflicting_signal", "INVALID_PORT_BINDING"),
        ("other_signal", "MATCH"),
        ("missing_signal_port", "INVALID_PORT_BINDING"),
        ("unrecognized_cable", "INVALID_LINK"),
        ("switch_type", "DRIFT"),
        ("pc_type", "DRIFT"),
        ("partial_model", "DRIFT"),
        ("missing_device", "DRIFT"),
        ("extra_link", "DRIFT"),
        ("wrong_peer", "DRIFT"),
    ],
)
def test_reconcile_observed_scope(canonical, bundle, fault, code):
    """Stop on the first inconsistent physical read before requesting endpoints."""
    data = _fixture(canonical)
    devices = data["devices"]
    assert len(data["links"]) == 219 and len(devices) == 314
    if fault == "switch_type":
        assert devices["MLS3"]["type"] == 16
        devices["MLS3"]["type"] = 1
    elif fault == "pc_type":
        pc = next(d for d in devices.values() if d["model"] == "PC-PT")
        pc["type"] = 9
    elif fault == "partial_model":
        devices["MLS3"]["model"] = "3650-24"
    elif fault == "missing_device":
        del devices[next(n for n, d in devices.items() if d["model"] == "Webcam")]
    elif fault == "extra_link":
        devices["MLS3"]["ports"].append("unused-A")
        devices["MLS4"]["ports"].append("unused-B")
        data["links"].append(["MLS3", "unused-A", "MLS4", "unused-B"])
    elif fault == "wrong_peer":
        a, b = [e for e in data["links"] if e[1].startswith("Serial")][:2]
        a[:2], b[:2] = b[:2], a[:2]
    agent = _Observation(bundle, data, fault)
    report = _audit(agent, canonical)
    assert report["code"] == code
    if fault == "switch_type":
        assert report["differences"] == [
            dict(device="MLS3", expected_type=16, observed_type=1)
        ]
    if fault == "pc_type":
        assert report["differences"] == [
            dict(device=pc["name"], expected_type=8, observed_type=9)
        ]
    assert report["verified"] is False
    assert len(agent.requests) == (3 if code == "MATCH" else 1)


def test_invalid_serial_medium_is_rejected_before_reading(canonical, bundle):
    """A valid physical digest cannot turn serial ports into copper interfaces."""
    plan = deepcopy(canonical)
    cable = next(e for e in plan.topology.links if e.cable == "serial")
    cable.cable = "straight"
    stamp_topology_hashes(plan.topology)
    plan.configuration.source_topology_hash = plan.topology.physical_topology_hash
    plan.configuration.semantic_hash = configuration_plan_semantic_hash(
        plan.configuration
    )
    agent = _Engine(bundle, _fixture(plan))
    report = _audit(agent, plan)
    assert report["code"] == "INCOMPATIBLE_CABLE" and not agent.requests


def test_missing_leases_are_not_duplicate_addresses(canonical, bundle):
    """Report each unassigned client once, without inventing an address conflict."""
    data = _fixture(canonical)
    clients = [
        d["endpoint"]
        for d in data["devices"].values()
        if d["model"] == "PC-PT" and "endpoint" in d
    ]
    unassigned, conflicting = clients[:2], clients[2:4]
    assert len({e["gateway"] for e in clients[:4]}) == 1
    for endpoint in unassigned:
        endpoint["address"] = "0.0.0.0"
    conflicting[1]["address"] = conflicting[0]["address"]
    report = _audit(_Engine(bundle, data), canonical)
    assert report["code"] == "DRIFT"
    assert [row["fields"] for row in report["differences"]] == [
        ["address"],
        ["address"],
        ["duplicate_address"],
        ["duplicate_address"],
    ]
