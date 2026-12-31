"""Check service tools against contradictory and malformed independent replies."""

import asyncio
from dataclasses import replace
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp.agent_service_tools import register_service_tools
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    DispatchResult,
    RequestKey,
)

_ID = AgentIdentity("b" * 64, "9.0.1.0858", "a" * 32, frozenset(), "agent", "1.0.0")
_HTTP = {"name": "S1", "service": "https", "enabled": True}
_DNS = {"name": "S1", "hostname": "sw.lab", "address": "192.0.2.9", "present": True}
_ENDPOINT = {
    "name": "PC1",
    "port": "Eth0",
    "address": "192.0.2.3",
    "mask": "255.255.255.0",
    "gateway": "192.0.2.1",
    "dns": "192.0.2.10",
    "dhcp": False,
}


def _reply(seq, value):
    key = RequestKey(_ID.session, seq, f"{seq:032x}")
    return DispatchResult(key, "COMPLETED", True, "OK", value, _ID)


@pytest.fixture
def services():
    """Use the public tool manager and a synthetic transport."""
    agent = Mock()
    server = FastMCP("services")
    register_service_tools(server, agent)
    return server, agent


def _call(server, name, *args):
    return server._tool_manager.get_tool(name).fn(*args)


def test_service_tools_have_no_mail_or_command_writer(services):
    """Read only flags on mail listeners and reject a hidden write channel."""
    server, agent = services
    tools = {
        t.name: t.inputSchema["properties"] for t in asyncio.run(server.list_tools())
    }
    assert len(tools) == 6
    assert set(tools["pt_agent_enable_service"]["service"]["enum"]) == {
        "http",
        "https",
        "dns",
    }
    assert set(tools["pt_agent_service"]["service"]["enum"]) == {
        "http",
        "https",
        "dns",
        "smtp",
        "pop3",
    }
    assert not any(
        {"source", "password", "raw", "secret", "command"} & t.keys()
        for t in tools.values()
    )
    assert not agent.dispatch.called


@pytest.mark.parametrize(
    ("name", "args", "expected", "calls"),
    [
        (
            "pt_agent_enable_service",
            ("S1", "https"),
            _HTTP,
            ["service.enable", "service.observe"],
        ),
        (
            "pt_agent_add_dns_record",
            ("S1", "sw.lab", "192.0.2.9"),
            _DNS,
            ["dns.add", "dns.observe"],
        ),
    ],
)
def test_changes_have_independent_readback(services, name, args, expected, calls):
    """Accept verified state only from a fresh request bound to the same target."""
    server, agent = services
    agent.dispatch.side_effect = [
        _reply(2, {**expected, "changed": False}),
        _reply(3, expected),
    ]
    result = _call(server, name, *args)
    assert result["verified"] and result["value"]["changed"] is False
    assert [call.args[0].name for call in agent.dispatch.call_args_list] == calls


@pytest.mark.parametrize(
    ("observed", "verdict"),
    [
        (_reply(3, {**_HTTP, "enabled": False}), "CONTRADICTED"),
        (_reply(4, _HTTP), "UNOBSERVABLE"),
        (_reply(3, {**_HTTP, "name": "S2"}), "UNOBSERVABLE"),
        (_reply(3, {**_HTTP, "enabled": 1}), "UNOBSERVABLE"),
        (
            replace(_reply(3, _HTTP), identity=replace(_ID, build="f" * 64)),
            "UNOBSERVABLE",
        ),
        (
            replace(_reply(3, _HTTP), key=RequestKey(_ID.session, 3, f"{2:032x}")),
            "UNOBSERVABLE",
        ),
        (AgentError("UNAVAILABLE"), "UNOBSERVABLE"),
    ],
)
def test_service_readback_failure_never_replays(services, observed, verdict):
    """Preserve the original dispatch even when independent evidence is missing."""
    server, agent = services
    agent.dispatch.side_effect = [_reply(2, {**_HTTP, "changed": True}), observed]
    result = _call(server, "pt_agent_enable_service", "S1", "https")
    assert result["outcome"] == "COMPLETED" and not result["verified"]
    assert result["verification"] == verdict and agent.dispatch.call_count == 2


@pytest.mark.parametrize(
    "bad",
    [None, {}, {**_HTTP, "changed": 1}, {**_HTTP, "changed": True, "extra": "secret"}],
)
def test_service_write_requires_complete_acknowledgement(services, bad):
    """Missing and extended reply shapes cannot establish a write."""
    server, agent = services
    agent.dispatch.return_value = _reply(2, bad)
    result = _call(server, "pt_agent_enable_service", "S1", "https")
    assert result["outcome"] == "UNKNOWN" and not result["verified"]
    assert agent.dispatch.call_count == 1 and result["value"] is None


def test_endpoint_observation_requires_the_exact_port_and_typed_bindings(services):
    """A different port, invalid mode or missing gateway is unobservable."""
    server, agent = services
    for override in (
        {"port": "Eth1"},
        {"dhcp": 1},
        {"gateway": None},
        {"dns": "bad"},
        {"mask": "255.0.255.0"},
    ):
        agent.dispatch.return_value = _reply(2, {**_ENDPOINT, **override})
        result = _call(server, "pt_agent_endpoint", "PC1", "Eth0")
        assert result["value"] is None and result["code"] == "INVALID_READBACK"
    agent.dispatch.return_value = _reply(2, _ENDPOINT)
    assert _call(server, "pt_agent_endpoint", "PC1", "Eth0")["value"] == _ENDPOINT
