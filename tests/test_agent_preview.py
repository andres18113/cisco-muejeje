"""MCP preview is a summary. Only wired reconciliation compares the endpoint pairs."""

import asyncio
import json
from unittest.mock import Mock

import pytest
from mcp.types import TextContent

from packet_tracer_mcp.agent_server import create_server
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentIdentity,
    AgentRequest,
    DispatchResult,
    RequestKey,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import ConfigurationPlan
from packet_tracer_mcp.domain.enterprise.services.configuration_compiler import (
    configuration_plan_semantic_hash,
)
from packet_tracer_mcp.domain.enterprise.services.topology_identity import (
    compute_topology_hashes,
)
from packet_tracer_mcp.domain.models.plans import TopologyPlan


def graph():
    """Build four synthetic devices with two independent cables."""
    return {
        "devices": [
            dict(name=k, model="PC-PT", type=8, x=50 * i, y=10, ports=["FastEthernet0"])
            for i, k in enumerate("ABCD")
        ],
        "links": [
            dict(device_a=a, device_b=b, port_a="FastEthernet0", port_b="FastEthernet0")
            for a, b in ("AB", "CD")
        ],
    }


def plan():
    """Bind the physical plan and configuration for the same small graph."""
    base = graph()
    physical = TopologyPlan.model_validate(
        dict(
            id="e4",
            hash_schema_version="2",
            devices=[
                dict(name=d["name"], id=d["name"], model=d["model"], category="pc")
                for d in base["devices"]
            ],
            links=[
                dict(e, device_a_id=e["device_a"], device_b_id=e["device_b"])
                for e in base["links"]
            ],
        )
    )
    physical.physical_topology_hash = compute_topology_hashes(
        physical
    ).physical_topology_hash
    config = ConfigurationPlan(
        id="e5",
        source_topology_id=physical.id,
        source_topology_hash=physical.physical_topology_hash,
        source_topology_hash_schema="physical-topology-v2",
    )
    config.semantic_hash = configuration_plan_semantic_hash(config)
    return dict(
        topology=physical.model_dump(mode="json"),
        configuration=config.model_dump(mode="json"),
    )


def invoke(data, audit=False, version="1.1.0"):
    """Query or reconcile a single completed read through the MCP boundary."""
    ident = AgentIdentity(
        "e" * 64,
        "9.0.1.0858",
        "a" * 32,
        frozenset({"topology.observe"}),
        "org.ciscomuejeje.agent",
        version,
    )
    agent = Mock()
    agent.identity.return_value = ident
    agent.dispatch.return_value = DispatchResult(
        RequestKey(ident.session, 2, "b" * 32), "COMPLETED", True, "OK", data, ident
    )
    host = create_server(agent, operations=audit)
    name = "pt_agent_reconcile_plan" if audit else "pt_query_topology"
    reply = asyncio.run(host.call_tool(name, plan() if audit else {}))
    agent.dispatch.assert_called_once_with(AgentRequest("topology.observe", {}))
    if isinstance(reply, tuple):
        if audit:
            return reply[1]
        reply = reply[0]
    assert isinstance(reply, list) and len(reply) == 1
    item = reply[0]
    assert isinstance(item, TextContent)
    return json.loads(item.text) if audit else item.text


@pytest.mark.parametrize("key", ["x", "y", "type"])
def test_missing_observer_metadata(key):
    """Reject an incomplete observation in both public tools."""
    data = graph()
    del data["devices"][0][key]
    report = invoke(data, True)
    assert (report["outcome"], report["code"], report["verified"]) == (
        "UNKNOWN",
        "INVALID_DEVICE",
        False,
    )
    assert invoke(data) == "[ERROR] INVALID_DEVICE"


def test_no_drift_in_permutation_or_reversal():
    """Preserve endpoint identities independently of link order and direction."""
    data = graph()
    data["links"].reverse()
    for link in data["links"]:
        link["device_a"], link["device_b"] = link["device_b"], link["device_a"]
    assert invoke(data) == invoke(graph())
    report = invoke(data, True)
    assert report["code"] == "MATCH" and report["verified"] is False


def test_same_totals_crossed_ends():
    """Detect changed wiring in reconciliation even when both summaries agree."""
    data = graph()
    left, right = data["links"]
    left["device_b"], right["device_b"] = right["device_b"], left["device_b"]
    assert invoke(data) == invoke(graph())
    report = invoke(data, True)
    assert report["code"] == "DRIFT" and report["verified"] is False
    assert (
        sorted(x["cable"] for x in report["differences"])
        == ["missing"] * 2 + ["unexpected"] * 2
    )


def test_link_signal_totals_are_a_preview():
    """Separate total inventory counts from the planned cable subset."""
    data = graph()
    data["devices"].append(
        dict(
            name="Managed",
            model="Power Distribution Device",
            type=45,
            x=0,
            y=0,
            ports=[],
        )
    )
    data["devices"][0]["ports"].append("Wireless0")
    data["links"].append(
        dict(device_a="A", port_a="Wireless0", device_b=None, port_b=None)
    )
    assert invoke(data).splitlines()[0] == "DEVICES:5|LINKS:3"
    report = invoke(data, True)
    assert (report["code"], report["devices"], report["links"], report["verified"]) == (
        "MATCH",
        4,
        2,
        False,
    )


@pytest.mark.parametrize("new_type", [41, 42, 45, 2000])
def test_query_accepts_types_outside_the_creation_catalog(new_type):
    """An observed model is displayable even if the agent cannot create it."""
    data = graph()
    data["devices"][0].update(type=new_type, model="Observed-Only")
    assert "[Observed-Only]" in invoke(data)


@pytest.mark.parametrize("field", ["x", "y"])
def test_read_positions_are_independent_of_creation_bounds(field):
    """A finite native coordinate is displayable outside the write interval."""
    data = graph()
    data["devices"][0][field] = 100001.5
    assert invoke(data) == invoke(graph())
    assert invoke(data, True)["code"] == "MATCH"


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("x", False),
        ("y", None),
        ("x", float("nan")),
        ("y", float("inf")),
        ("type", True),
        ("type", "41"),
        ("type", 1.5),
    ],
)
def test_metadata_cannot_be_confused_with_numbers(field, bad):
    """Reject absent and ill-typed numeric metadata before returning counts."""
    data = graph()
    data["devices"][0][field] = bad
    assert invoke(data) == "[ERROR] INVALID_DEVICE"


def test_legacy_text_remains_renderable():
    """Keep the original display contract on the legacy read surface."""
    data = graph()
    for device in data["devices"]:
        for key in ("type", "x", "y"):
            del device[key]
    assert invoke(data, version="1.0.0") == invoke(graph())


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("null", "INVALID_LINK"),
        ("duplicate", "INVALID_DEVICE"),
        ("unknown_device", "INVALID_LINK"),
        ("half_signal", "INVALID_LINK"),
        ("missing_port", "INVALID_PORT_BINDING"),
        ("shared_port", "INVALID_PORT_BINDING"),
    ],
)
def test_invalid_graph_has_no_public_counts(fault, code):
    """Refuse misleading totals for incomplete or ambiguous link records."""
    data = graph()
    first = data["links"][0]
    if fault == "null":
        data["links"] = [None] * 219
    elif fault == "duplicate":
        data["devices"].append(data["devices"][0].copy())
    elif fault == "unknown_device":
        first["device_a"] = "absent"
    elif fault == "half_signal":
        first["device_b"] = None
    elif fault == "missing_port":
        first["port_a"] = "absent"
    elif fault == "shared_port":
        data["links"].append(dict(first, device_b=None, port_b=None))
    assert invoke(data) == f"[ERROR] {code}"
    assert invoke(data, True)["code"] == code


def test_long_port_with_ipv4_keeps_native_label_limit():
    """Apply the label length bound before the optional address suffix."""
    data = graph()
    name = "P" * 128
    data["devices"][0]["ports"] = [name + "=192.0.2.1/255.255.255.0"]
    data["links"][0]["port_a"] = name
    assert name in invoke(data)
    data["devices"][0]["ports"] = [name + "X"]
    assert invoke(data) == "[ERROR] INVALID_DEVICE"
