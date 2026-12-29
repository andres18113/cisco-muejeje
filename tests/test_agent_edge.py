"""Exercise a mixed DHCP and static edge with the assembled first-party reader."""

from types import SimpleNamespace

import pytest

from packet_tracer_mcp.agent_server import create_server
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationPhase,
    ConfigurationPlan,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.services.configuration_compiler import (
    configuration_plan_semantic_hash,
)
from packet_tracer_mcp.domain.enterprise.services.topology_identity import (
    compute_topology_hashes,
)
from packet_tracer_mcp.domain.models.plans import DevicePlan, LinkPlan, TopologyPlan
from tests.test_agent_enterprise import _audit, _call, _Engine, _fixture
from tests.test_agent_enterprise import bundle as bundle

_PORT = "FastEthernet0"
_PC = {"name": "PC1", "port": _PORT}
_SERVER = {"name": "Server1", "port": _PORT}


@pytest.fixture
def edge():
    """Bind two endpoint actions to different 2960 ports on one subnet."""
    devices = [
        DevicePlan(id=name, name=name, model=model, category=category)
        for name, model, category in (
            ("SW1", "2960-24TT", "switch"),
            ("PC1", "PC-PT", "pc"),
            ("Server1", "Server-PT", "server"),
        )
    ]
    links = [
        LinkPlan(
            id=f"edge-{i}",
            device_a="SW1",
            device_a_id="SW1",
            port_a=f"FastEthernet0/{i}",
            device_b=name,
            device_b_id=name,
            port_b=_PORT,
        )
        for i, name in enumerate(("PC1", "Server1"), 1)
    ]
    topology = TopologyPlan(
        id="edge", hash_schema_version="2", devices=devices, links=links
    )
    topology.physical_topology_hash = compute_topology_hashes(
        topology
    ).physical_topology_hash
    common = dict(
        phase=ConfigurationPhase.ENDPOINT_ADDRESSING,
        site_id="branch",
        segment_id="lan",
        interface=_PORT,
        netmask="255.255.255.0",
        gateway="192.0.2.1",
        dns_server="192.0.2.10",
    )
    configuration = ConfigurationPlan(
        id="addresses",
        source_topology_id=topology.id,
        source_topology_hash=topology.physical_topology_hash,
        source_topology_hash_schema="physical-topology-v2",
        actions=[
            SetEndpointDhcp(
                id="lease",
                device_id="PC1",
                device_name="PC1",
                network="192.0.2.0",
                prefix=24,
                **common,
            ),
            SetEndpointStaticAddress(
                id="static",
                device_id="Server1",
                device_name="Server1",
                ipv4="192.0.2.10",
                **common,
            ),
        ],
    )
    configuration.semantic_hash = configuration_plan_semantic_hash(configuration)
    return SimpleNamespace(topology=topology, configuration=configuration)


@pytest.mark.parametrize("crossed", [False, True])
def test_switch_socket_identity(bundle, edge, crossed):
    """Accept reversed enumeration but stop before address reads on a port swap."""
    data = _fixture(edge)
    pc, server = data["links"]
    if crossed:
        pc[3], server[3] = server[3], pc[3]
    data["links"].reverse()
    agent = _Engine(bundle, data)
    report = _audit(agent, edge)
    assert report["verified"] is False
    assert agent.requests[0].name == "topology.observe"
    if crossed:
        assert (report["outcome"], report["code"]) == ("PARTIAL", "DRIFT")
        assert len(agent.requests) == 1
        assert len(report["differences"]) == 4
        assert {
            (row["cable"], tuple(map(tuple, row["ends"])))
            for row in report["differences"]
        } == {
            (kind, tuple(sorted(((host, _PORT), ("SW1", f"FastEthernet0/{index}")))))
            for kind, hosts in (
                ("missing", ("PC1", "Server1")),
                ("unexpected", ("Server1", "PC1")),
            )
            for index, host in enumerate(hosts, 1)
        }
    else:
        assert (report["outcome"], report["code"]) == ("COMPLETED", "MATCH")
        assert not report["differences"]
        assert [r.name for r in agent.requests] == [
            "topology.observe",
            "endpoint.batch",
        ]
        assert agent.requests[1].args == {"targets": [_PC, _SERVER]}


@pytest.mark.parametrize("field", ["address", "mask", "gateway", "dns", "dhcp"])
@pytest.mark.parametrize("missing", [_SERVER, _PC], ids=["server", "pc"])
def test_unreadable_field_preserves_sibling(bundle, edge, missing, field):
    """Avoid defaults and preserve exact per-host evidence in a mixed page."""
    data = _fixture(edge)
    del data["devices"][missing["name"]]["endpoint"][field]
    agent = _Engine(bundle, data)
    server = create_server(agent, operations=True)
    targets = [_SERVER, _PC]
    result = _call(server, "pt_agent_endpoints", {"targets": targets})
    assert [r.name for r in agent.requests] == ["endpoint.batch"]
    assert agent.requests[0].args == {"targets": targets}
    assert result["outcome"] == "PARTIAL" and result["verified"] is False
    assert result["code"] == "ENDPOINT_UNOBSERVABLE"
    assert result["results"] == [
        dict(target, error="UNOBSERVABLE")
        if target == missing
        else dict(
            target,
            dhcp=target == _PC,
            address="192.0.2.16" if target == _PC else "192.0.2.10",
            mask="255.255.255.0",
            gateway="192.0.2.1",
            dns="192.0.2.10",
        )
        for target in targets
    ]


def test_lease_collides_with_static_server(bundle, edge):
    """An in-subnet DHCP address can still duplicate the static DNS server."""
    data = _fixture(edge)
    data["devices"]["PC1"]["endpoint"]["address"] = "192.0.2.10"
    agent = _Engine(bundle, data)
    report = _audit(agent, edge)
    assert [r.name for r in agent.requests] == ["topology.observe", "endpoint.batch"]
    assert (report["outcome"], report["code"]) == ("COMPLETED", "DRIFT")
    assert report["verified"] is False
    assert report["differences"] == [
        dict(_PC, id="lease", fields=["duplicate_address"]),
        dict(_SERVER, id="static", fields=["duplicate_address"]),
    ]
