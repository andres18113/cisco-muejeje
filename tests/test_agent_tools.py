"""Acceptance checks for the optional typed MCP operation surface."""

import asyncio
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp.agent_tools import register_agent_tools
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    DispatchResult,
    RequestKey,
)

_ID = AgentIdentity("b" * 64, "9.0.1.0858", "a" * 32, frozenset(), "agent", "1.0.0")


def _reply(seq, value, *, outcome="COMPLETED", session=_ID.session):
    key = RequestKey(session, seq, f"{seq:032x}")
    return DispatchResult(
        key, outcome, True, "OK" if outcome == "COMPLETED" else "UNKNOWN", value, _ID
    )


@pytest.fixture
def tools():
    """Capture requests at the port, never at the native bridge."""
    agent = Mock()
    server = FastMCP("typed")
    register_agent_tools(server, agent)
    return agent, server


def _call(server, name, *args):
    return server._tool_manager.get_tool(name).fn(*args)


def test_tools_exclude_raw_source_and_bound_query_ids(tools):
    """Only five reviewed queries may enter the IOS request envelope."""
    agent, server = tools
    schemas = {item.name: item.inputSchema for item in asyncio.run(server.list_tools())}
    assert len(schemas) == 10 and "pt_agent_operation" not in schemas
    queries = schemas["pt_agent_ios_query"]["properties"]["query"]["enum"]
    assert set(queries) == {
        "show_ip_interface_brief",
        "show_interfaces_trunk",
        "show_etherchannel_summary",
        "show_ip_route",
        "show_vlan_brief",
    }
    for query in queries:
        agent.dispatch.return_value = _reply(1, {"output": "ok"})
        result = _call(server, "pt_agent_ios_query", "R1", query)
        assert result["verified"] is False
        agent.dispatch.assert_called_with(
            AgentRequest("ios.query", {"name": "R1", "query": query})
        )


def test_device_lookup_and_root_slot_consent_precede_dispatch(tools):
    """Unknown devices and unapproved power cycles cause no call."""
    agent, server = tools
    assert (
        _call(server, "pt_add_device", "R1", "not-a-model")["outcome"]
        == "NOT_SUBMITTED"
    )
    assert (
        _call(server, "pt_agent_install_module", "R1", "0", "HWIC", False)["outcome"]
        == "NOT_SUBMITTED"
    )
    agent.dispatch.assert_not_called()


@pytest.mark.parametrize(
    "peer,session,expected",
    [("Fa0", "a" * 32, True), ("Fa1", "a" * 32, False), ("Fa0", "c" * 32, False)],
)
def test_link_requires_matching_fresh_observation(tools, peer, session, expected):
    """Reverse enumeration is fine, but a different peer or session cannot verify."""
    agent, server = tools
    link = {"device_a": "PC", "port_a": peer, "device_b": "SW", "port_b": "Fa1"}
    agent.dispatch.side_effect = [
        _reply(1, {"created": True}),
        _reply(
            2,
            {
                "devices": [
                    dict(name="SW", type=1, model="2960-24TT", x=0, y=0, ports=["Fa1"]),
                    dict(
                        name="PC", type=8, model="PC-PT", x=1, y=1, ports=["Fa0", "Fa1"]
                    ),
                ],
                "links": [link],
            },
            session=session,
        ),
    ]
    result = _call(server, "pt_add_link", "SW", "Fa1", "PC", "Fa0", "straight")
    assert result["verified"] is expected
    assert [call.args[0].name for call in agent.dispatch.call_args_list] == [
        "link.create",
        "topology.observe",
    ]


def test_link_inference_preserves_catalog_rules(tools):
    """Read endpoint models and choose a cable only before the mutation."""
    agent, server = tools
    devices = [{"name": "SW", "model": "2960-24TT"}, {"name": "PC", "model": "PC-PT"}]
    agent.dispatch.side_effect = [
        _reply(1, {"devices": devices}),
        _reply(2, None, outcome="UNKNOWN"),
    ]
    result = _call(server, "pt_add_link", "SW", "Fa1", "PC", "Fa0")
    assert result["outcome"] == "UNKNOWN" and not result["verified"]
    assert agent.dispatch.call_count == 2
    assert agent.dispatch.call_args.args[0].args["cable"] == 8100


def test_module_power_and_slot_are_verified(tools):
    """A matching slot plus restored power requires a fresh inventory."""
    agent, server = tools
    card = {"slot": "0", "model": "card", "type": 1}
    agent.dispatch.side_effect = [
        _reply(1, {"power": True, "modules": []}),
        _reply(2, {"installed": True, **card}),
        _reply(3, {"power": True, "modules": [card]}),
    ]
    result = _call(server, "pt_agent_install_module", "R1", "0", "card", True)
    assert result["verified"] and result["verification"] == "VERIFIED"
    assert [call.args[0].name for call in agent.dispatch.call_args_list] == [
        "module.observe",
        "module.install",
        "module.observe",
    ]


def test_failed_readback_preserves_dispatch_and_never_retries(tools):
    """Readback errors cannot be described as non-submission."""
    agent, server = tools
    agent.dispatch.side_effect = [
        _reply(1, {"created": True}),
        AgentError("SESSION_CHANGED"),
    ]
    result = _call(server, "pt_add_link", "SW", "Fa1", "PC", "Fa0", "cross")
    assert result["outcome"] == "COMPLETED" and result["verification"] == "UNOBSERVABLE"
    assert (
        result["observation_code"] == "SESSION_CHANGED"
        and agent.dispatch.call_count == 2
    )


def test_addressing_uses_named_port_and_no_implicit_fallback(tools):
    """Both assignment modes require an exact port and a single handler."""
    agent, server = tools
    agent.dispatch.side_effect = [
        _reply(1, {"configured": True}),
        _reply(2, None, outcome="UNKNOWN"),
    ]
    assert not _call(server, "pt_agent_dhcp", "PC", "Fa2")["verified"]
    result = _call(
        server,
        "pt_agent_static",
        "PC",
        "Fa2",
        "1.1.1.10",
        "255.255.255.0",
        "1.1.1.1",
        "1.1.1.2",
    )
    assert result["outcome"] == "UNKNOWN"
    assert [call.args[0].args["port"] for call in agent.dispatch.call_args_list] == [
        "Fa2",
        "Fa2",
    ]


@pytest.mark.parametrize("value", [{}, {"created": 1}, {"created": False}])
def test_malformed_link_receipt_cannot_verify_existing_link(tools, value):
    """A matching read after an invalid write receipt cannot verify that request."""
    agent, server = tools
    link = {"device_a": "PC", "port_a": "Fa0", "device_b": "SW", "port_b": "Fa1"}
    agent.dispatch.side_effect = [_reply(1, value), _reply(2, {"links": [link]})]
    result = _call(server, "pt_add_link", "SW", "Fa1", "PC", "Fa0", "straight")
    assert not result["verified"] and result["code"] == "INVALID_WRITE_RECEIPT"


def test_wrong_module_type_never_verified(tools):
    """A model name alone cannot verify the observed module type."""
    agent, server = tools
    card = {"slot": "0", "model": "card", "type": 1}
    agent.dispatch.side_effect = [
        _reply(1, {"power": True, "modules": []}),
        _reply(2, {"installed": True, **card}),
        _reply(3, {"power": True, "modules": [{**card, "type": 2}]}),
    ]
    result = _call(server, "pt_agent_install_module", "R1", "0", "card", True)
    assert not result["verified"] and result["verification"] == "CONTRADICTED"


@pytest.mark.parametrize(
    ("model", "canonical", "native_type"),
    [
        ("2911", "2911", 0),
        ("2811", "2811", 0),
        ("2960-24TT", "2960-24TT", 1),
        ("3560-24PS", "3560-24PS", 16),
        ("3560", "3560-24PS", 16),
        ("3650-24PS", "3650-24PS", 16),
        ("3650", "3650-24PS", 16),
        ("7960", "7960", 12),
        ("ip_phone", "7960", 12),
    ],
)
def test_add_device_maps_catalog_to_explicit_device_type(
    tools, monkeypatch, model, canonical, native_type
):
    """Resolve the canonical pair before the agent checks model admission."""
    agent, server = tools
    creator = Mock(return_value={"verified": True})
    monkeypatch.setattr(
        "packet_tracer_mcp.adapters.mcp.agent_tools.create_device", creator
    )
    _call(server, "pt_add_device", "R1", model)
    creator.assert_called_once_with(
        agent,
        {"name": "R1", "model": canonical, "type": native_type, "x": 200, "y": 200},
        allow_existing=False,
    )
