"""Verify reported addresses of routed ports, subinterfaces and VLAN interfaces."""

from copy import deepcopy

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationPhase,
    ConfigureSvi,
)
from packet_tracer_mcp.domain.enterprise.services.configuration_compiler import (
    configuration_plan_semantic_hash,
)
from tests.test_agent_enterprise import _audit, _Engine, _fixture
from tests.test_agent_enterprise import bundle as bundle
from tests.test_agent_enterprise import canonical as canonical


@pytest.mark.parametrize("fault", ["valid", "missing", "reversed", "all_wrong"])
def test_cp_scale_gateway_scope(canonical, bundle, fault):
    """Compare the nine gateway observations by exact router and VLAN suffix."""
    data = _fixture(canonical)
    networks = {"Router4": 16, "Router0": 18, "Router3": 17}
    for router, octet in networks.items():
        ports = data["devices"][router]["ports"]
        for vlan in (10, 20, 30):
            label = f"FastEthernet0/0.{vlan}"
            address = f"172.{octet}.{vlan}.1"
            if fault == "missing":
                ports.append(label)
                continue
            if fault == "reversed" and router == "Router4" and vlan != 30:
                address = f"172.16.{30 - vlan}.1"
            if fault == "all_wrong":
                address = "192.0.2.1"
            ports.append(f"{label}={address}/255.255.255.0")
    agent = _Engine(bundle, data)
    report = _audit(agent, canonical)
    bad = {"reversed": 2, "all_wrong": 9}.get(fault, 0)
    assert report["code"] == ("DRIFT" if bad else "MATCH")
    assert len(report["differences"]) == bad
    if bad:
        assert all(d["fields"] == ["address"] for d in report["differences"])
        assert [r.name for r in agent.requests] == ["topology.observe"]
    if fault == "reversed":
        assert {(d["name"], d["port"]) for d in report["differences"]} == {
            ("Router4", "FastEthernet0/0.10"),
            ("Router4", "FastEthernet0/0.20"),
        }
    assert report["verified"] is False
    scope = report["scope"]
    assert scope["eligible_actions"] == 147
    assert scope["compared_actions"] == (
        9 if bad else 132 if fault == "missing" else 141
    )
    assert scope["uncompared_actions"] == 445 - scope["compared_actions"]


@pytest.mark.parametrize(
    ("port", "expected"),
    [("Vlan30", ["mask"]), ("Vlan3", []), ("FastEthernet0/0.30", [])],
)
def test_svi_readback_binds_the_exact_device_and_label(
    canonical, bundle, port, expected
):
    """A similarly named port or another device cannot supply a missing SVI."""
    plan = deepcopy(canonical)
    switch = next(d for d in plan.topology.devices if d.name == "MLS3")
    action = ConfigureSvi(
        id="svi-check",
        phase=ConfigurationPhase.L3_INTERFACES,
        device_id=switch.id,
        device_name=switch.name,
        site_id="test",
        segment_id="test-vlan",
        vlan_id=30,
        ipv4="192.0.2.1",
        prefix=24,
        netmask="255.255.255.0",
    )
    plan.configuration.actions = [action]
    plan.configuration.semantic_hash = configuration_plan_semantic_hash(
        plan.configuration
    )
    data = _fixture(plan)
    data["devices"]["MLS3"]["ports"].append(port)
    data["devices"]["MLS3"]["endpoint"] = dict(
        port=port, address=action.ipv4, mask="255.255.255.128"
    )
    data["devices"]["MLS4"]["ports"].append("Vlan30=192.0.2.1/255.255.255.0")
    report = _audit(_Engine(bundle, data), plan)
    assert (report["code"], report["verified"]) == (
        "DRIFT" if expected else "MATCH",
        False,
    )
    assert report["scope"]["eligible_actions"] == 1
    assert report["scope"]["compared_actions"] == int(bool(expected))
    if expected:
        assert report["differences"] == [
            dict(id=action.id, name="MLS3", port="Vlan30", fields=expected)
        ]
