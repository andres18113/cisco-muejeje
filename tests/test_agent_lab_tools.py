"""Public MCP wiring for isolated lab workflows, IOS and endpoint observations."""

import asyncio
import json
from dataclasses import replace
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp import agent_lab_tools
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    DispatchResult,
    RequestKey,
)

_EDGE = {
    "device_a": "A",
    "port_a": "FastEthernet0/0",
    "device_b": "B",
    "port_b": "FastEthernet0/1",
    "cable": 8100,
}
_PORT = {"name": "A", "port": "GigabitEthernet0/0"}
_CASES = {
    "interface": (dict(_PORT, enabled=True), 3),
    "address": (dict(_PORT, address="192.0.2.1", mask="255.255.255.0"), 3),
    "vlan": ({"name": "SW", "vlan": 42}, 2),
    "access": (dict(_PORT, vlan=12), 4),
    "trunk": (_PORT, 3),
    "route": (
        {"name": "A", "prefix": 24, "network": "192.0.2.0", "next_hop": "198.51.100.1"},
        2,
    ),
}
_ID = AgentIdentity(
    "a" * 64,
    "9.0.1.0858",
    "b" * 32,
    frozenset({"endpoint.batch"} | {"ios." + kind for kind in _CASES}),
    "org.ciscomuejeje.agent",
    "1.0.0",
)


def _reply(value):
    key = RequestKey(_ID.session, 2, "c" * 32)
    return DispatchResult(key, "COMPLETED", True, "OK", value, _ID)


@pytest.fixture
def pair():
    """Exercise actual FastMCP argument validation with a recorded port."""
    server = FastMCP("lab")
    agent = Mock()
    agent.identity.return_value = _ID
    agent_lab_tools.register_lab_tools(server, agent)
    return agent, server


def _call(server, name, args):
    content = asyncio.run(server.call_tool(name, args))
    if isinstance(content, tuple):
        return content[1]
    return json.loads(content[0].text)


def test_exact_laboratory_surface(pair):
    """The public server exposes typed operations, never an arbitrary dispatcher."""
    _, server = pair
    tools = {tool.name: tool.inputSchema for tool in asyncio.run(server.list_tools())}
    assert set(tools) == {
        "pt_lab_create",
        "pt_lab_delete",
        "pt_lab_connect",
        "pt_lab_disconnect",
        "pt_lab_reconcile",
        "pt_agent_endpoints",
    } | {"pt_agent_ios_" + key for key in _CASES}
    for key, (args, _) in _CASES.items():
        assert set(tools["pt_agent_ios_" + key]["properties"]) == args.keys()


@pytest.mark.parametrize(
    ("key", "args"),
    [
        ("create", {"name": "A", "model": "PC-PT", "type": 8, "x": 1.5, "y": -2}),
        ("delete", {"name": "A"}),
        ("connect", _EDGE),
        ("disconnect", _EDGE),
    ],
)
def test_lab_request_delegates_unchanged(pair, key, args, monkeypatch):
    """Neither changes nor recovery may skip the ownership use case."""
    agent, server = pair
    change = Mock(return_value={"verified": False, "dispatch": "UNKNOWN"})
    monkeypatch.setattr(agent_lab_tools, "lab_change", change)
    assert _call(server, "pt_lab_" + key, args) == change.return_value
    change.assert_called_once_with(agent, "lab." + key, args)
    agent.dispatch.assert_not_called()


def test_public_reconciliation_is_read_only(pair, monkeypatch):
    """Return the cleanup plan verbatim without executing it."""
    agent, server = pair
    reconcile = Mock(
        return_value={"cleanup": [{"name": "lab.delete", "args": {"name": "A"}}]}
    )
    monkeypatch.setattr(agent_lab_tools, "lab_reconcile", reconcile)
    assert _call(server, "pt_lab_reconcile", {}) == reconcile.return_value
    reconcile.assert_called_once_with(agent)
    agent.dispatch.assert_not_called()


@pytest.mark.parametrize("key", _CASES)
def test_ios_commands_do_not_claim_verification(pair, key):
    """The exact accepted command count is evidence of dispatch only."""
    agent, server = pair
    args, count = _CASES[key]
    agent.dispatch.return_value = _reply({"accepted": count})
    result = _call(server, "pt_agent_ios_" + key, args)
    assert result["outcome"] == "COMPLETED" and result["verified"] is False
    assert result["verification"] == "UNOBSERVABLE" and result["value"] == {
        "accepted": count
    }
    agent.dispatch.assert_called_once_with(AgentRequest("ios." + key, args))


@pytest.mark.parametrize(
    "bad",
    [dict(accepted=True), dict(accepted=2), dict(accepted=3, debug="unsafe"), {}, None],
)
def test_ios_malformed_receipt_is_unknown(pair, bad):
    """A malformed answer never reaches the client as completed or leaks raw detail."""
    agent, server = pair
    agent.dispatch.return_value = _reply(bad)
    result = _call(server, "pt_agent_ios_trunk", _PORT)
    assert (
        result["outcome"] == "UNKNOWN"
        and not result["verified"]
        and "unsafe" not in str(result)
    )
    agent.dispatch.assert_called_once()


def test_ios_unbound_identity_and_refusal(pair):
    """Reject a foreign response and never retry pre-publication refusals."""
    agent, server = pair
    agent.dispatch.side_effect = [
        replace(_reply({"accepted": 3}), identity=replace(_ID, session="e" * 32)),
        AgentError("SOURCE_PIN_REQUIRED"),
    ]
    assert _call(server, "pt_agent_ios_trunk", _PORT)["outcome"] == "UNKNOWN"
    assert _call(server, "pt_agent_ios_trunk", _PORT)["outcome"] == "NOT_SUBMITTED"
    assert agent.dispatch.call_count == 2


def test_untrusted_port_rejected_before_dispatch(pair):
    """CLI text does not substitute for a canonical interface name."""
    agent, server = pair
    result = _call(
        server, "pt_agent_ios_trunk", dict(_PORT, port="GigabitEthernet0/0\nend")
    )
    assert result["outcome"] == "NOT_SUBMITTED"
    agent.dispatch.assert_not_called()


def test_endpoint_observation_preserves_partial_result(pair):
    """An unobservable endpoint cannot silently become an empty success."""
    agent, server = pair
    agent.dispatch.return_value = _reply(
        {"results": [dict(_PORT, error="UNOBSERVABLE")]}
    )
    result = _call(server, "pt_agent_endpoints", {"targets": [_PORT]})
    assert result["outcome"] == "PARTIAL" and not result["verified"]
    agent.dispatch.assert_called_once_with(
        AgentRequest("endpoint.batch", {"targets": [_PORT]})
    )
