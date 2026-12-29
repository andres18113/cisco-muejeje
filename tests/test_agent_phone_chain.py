"""Separate exact 7960 cabling from unobserved power and voice readiness."""

from collections import Counter

import pytest

from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    CPScaleCanonicalStage,
    project_cp_scale_canonical_stage,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import ConfigureAccessPort
from tests.test_agent_enterprise import _audit, _Engine, _fixture
from tests.test_agent_enterprise import bundle as bundle
from tests.test_agent_enterprise import canonical as canonical


@pytest.fixture(scope="module")
def plan(canonical):
    """Use the full synthetic delivery-backed projection including both chained PCs."""
    return project_cp_scale_canonical_stage(canonical, CPScaleCanonicalStage.REMAINING)


def test_phone_access_contract(plan):
    """Join every voice assignment to a PoE-required uplink and all downstream endpoints."""
    devices = {device.name: device for device in plan.topology.devices}
    phones = {name for name, d in devices.items() if d.model == "7960"}
    actions = {
        a.id: a
        for a in plan.configuration.actions
        if isinstance(a, ConfigureAccessPort) and a.voice_vlan_id is not None
    }
    assignments = plan.voice.phone_assignments
    assert len(assignments) == len(phones) == len(actions) == 69
    assert {a.physical_device_name for a in assignments} == phones
    assert {a.access_configuration_action_id for a in assignments} == set(actions)
    peers = {}
    for link in plan.topology.links:
        a, b = (link.device_a, link.port_a), (link.device_b, link.port_b)
        for end, peer in ((a, b), (b, a)):
            if end[0] in phones:
                assert end not in peers
                peers[end] = peer
    assert Counter(port for _, port in peers) == {"Switch": 69, "PC": 2}
    sources = Counter()
    for line in assignments:
        name = line.physical_device_name
        assert devices[name].requires_poe and devices[name].id == line.phone_id
        access = actions[line.access_configuration_action_id]
        assert (access.data_vlan_id, access.voice_vlan_id) == (10, 20)
        assert line.voice_vlan_id == 20 and line.addressing_interface == "Vlan20"
        assert peers[name, "Switch"] == (access.device_name, access.interface)
        sources[devices[access.device_name].model] += 1
        expected = {line.phone_id}
        if (name, "PC") in peers:
            pc, port = peers[name, "PC"]
            assert (access.device_name, devices[pc].model, port) == (
                "MLS3",
                "PC-PT",
                "FastEthernet0",
            )
            expected.add(devices[pc].id)
        assert set(access.endpoint_ids) == expected
    assert sources == {"3560-24PS": 57, "3650-24PS": 12}


@pytest.mark.parametrize("swap", [False, True])
def test_pc_downstream_of_phone(plan, bundle, swap):
    """Cross only the PC ends, leaving all phone uplinks and device counts intact."""
    data = _fixture(plan)
    phones = {name for name, d in data["devices"].items() if d["model"] == "7960"}
    chains = [link for link in data["links"] if link[2] in phones and link[3] == "PC"]
    first, second = chains
    if swap:
        first[0], second[0] = second[0], first[0]
    agent = _Engine(bundle, data)
    report = _audit(agent, plan)
    assert report["verified"] is False
    assert agent.requests[0].name == "topology.observe"
    if swap:
        assert (report["outcome"], report["code"]) == ("PARTIAL", "DRIFT")
        assert len(agent.requests) == 1
        assert Counter(row["cable"] for row in report["differences"]) == {
            "missing": 2,
            "unexpected": 2,
        }
        for row in report["differences"]:
            assert {port for _, port in row["ends"]} == {"PC", "FastEthernet0"}
        return

    # The synthetic device API has no PoE, voice VLAN or registration getters.
    assert report["code"] == "MATCH"
    assert [r.name for r in agent.requests] == [
        "topology.observe",
        "endpoint.batch",
        "endpoint.batch",
    ]
    targets = [t for r in agent.requests[1:] for t in r.args["targets"]]
    assert len(targets) == report["endpoints"] == 132
    assert phones.isdisjoint(t["name"] for t in targets)
    for pc, port, _, _ in chains:
        assert {"name": pc, "port": port} in targets
