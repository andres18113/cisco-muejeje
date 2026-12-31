"""One controlled agent creation, with receipts and separate observations."""

import asyncio
import json
from dataclasses import replace

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp.agent_tools import register_agent_tools
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    DispatchResult,
    RequestKey,
)
from packet_tracer_mcp.application.use_cases.agent_device import create_device

_TARGET = {"name": "R1", "model": "2911", "type": 0, "x": 123, "y": 456}
_ID = AgentIdentity(
    "a" * 64,
    "9.0.1.0858",
    "1" * 32,
    frozenset({"topology.observe", "device.create"}),
    "org.ciscomuejeje.agent",
    "1.0.0",
)


def _reply(seq, value):
    return DispatchResult(
        RequestKey(_ID.session, seq, f"{seq:032x}"), "COMPLETED", True, "OK", value, _ID
    )


def _inventory(*devices):
    return {"devices": [dict(d, ports=[]) for d in devices], "links": []}


class _Agent:
    def __init__(self):
        self.calls = []
        self.steps = [
            _reply(2, _inventory()),
            _reply(3, {"created": True, "name": "R1", "type": 0, "model": "2911"}),
            _reply(4, _inventory(_TARGET)),
        ]

    def identity(self):
        return _ID

    def dispatch(self, request):
        step = self.steps[len(self.calls)]
        self.calls.append(request)
        if isinstance(step, AgentError):
            raise step
        return step


def test_only_fresh_inventory_verifies():
    """A successful result binds all three operations to one engine."""
    agent = _Agent()
    result = create_device(agent, _TARGET)
    assert [r.name for r in agent.calls] == [
        "topology.observe",
        "device.create",
        "topology.observe",
    ]
    assert agent.calls[1].args == _TARGET
    assert result["dispatch"] == "COMPLETED" and result["verified"] is True
    assert result["verification"] == "VERIFIED"
    assert [e["seq"] for e in result["evidence"]] == [2, 3, 4]
    assert all(
        e["session"] == _ID.session and e["build"] == _ID.build
        for e in result["evidence"]
    )


@pytest.mark.parametrize(
    "initial",
    [
        _inventory(_TARGET),
        _inventory(dict(_TARGET, name="other")),
        {},
        None,
        {"devices": [], "links": [{}]},
    ],
)
def test_refuse_nonempty_or_unseen_inventory(initial):
    """Do not admit effects outside the empty lab."""
    agent = _Agent()
    agent.steps[0] = _reply(2, initial)
    result = create_device(agent, _TARGET)
    assert result["dispatch"] == "NOT_SUBMITTED" and not result["verified"]
    assert len(agent.calls) == 1


@pytest.mark.parametrize(
    "bad", [{"name": ""}, {"type": False}, {"x": float("nan")}, {"source": "blocked"}]
)
def test_invalid_arguments_do_not_reach_agent(bad):
    """Reject unexpected fields and type confusion before IPC."""
    agent = _Agent()
    assert not create_device(agent, dict(_TARGET, **bad))["verified"]
    assert not agent.calls


@pytest.mark.parametrize(
    "outcome,code",
    [
        ("REFUSED", "EXPIRED"),
        ("REFUSED", "NOT_AUTHORIZED"),
        ("UNKNOWN", "RECEIPT_MISSING"),
    ],
)
def test_no_retry_or_false_attribution(outcome, code):
    """No follow-up dispatch on a missing or refused receipt."""
    agent = _Agent()
    agent.steps[1] = replace(
        agent.steps[1],
        outcome=outcome,
        code=code,
        started=False if outcome == "REFUSED" else None,
        value=None,
    )
    result = create_device(agent, _TARGET)
    assert len(agent.calls) == 2
    assert result["dispatch"] == outcome and result["code"] == code
    assert not result["verified"]


def test_pre_effect_refusal_after_handler_entry():
    """An entered handler may refuse a model before creating anything."""
    agent = _Agent()
    agent.steps[1] = replace(
        agent.steps[1],
        outcome="REFUSED",
        started=True,
        code="MODEL_UNAVAILABLE",
        value=None,
    )
    result = create_device(agent, _TARGET)
    assert result["dispatch"] == "REFUSED" and not result["verified"]
    assert len(agent.calls) == 2


@pytest.mark.parametrize(
    "bad", [{"type": 1}, {"model": "other"}, {"y": 455}, {"name": "R2"}]
)
def test_wrong_device_is_contradicted(bad):
    """Matching only a device name cannot establish identity or placement."""
    agent = _Agent()
    agent.steps[2] = _reply(4, _inventory(dict(_TARGET, **bad)))
    result = create_device(agent, _TARGET)
    assert result["dispatch"] == "COMPLETED" and not result["verified"]
    assert result["verification"] == "CONTRADICTED"


@pytest.mark.parametrize("index", [0, 1, 2])
def test_foreign_receipt_never_establishes_success(index):
    """Reject session or build changes across the sequence."""
    agent = _Agent()
    agent.steps[index] = replace(
        agent.steps[index], identity=replace(_ID, session="f" * 32)
    )
    result = create_device(agent, _TARGET)
    assert not result["verified"]
    assert len(agent.calls) == index + 1


def test_boolean_type_is_malformed_instead_of_a_numeric_observation():
    """Malformed readback cannot prove a match or a contradictory observed type."""
    agent = _Agent()
    agent.steps[2] = _reply(4, _inventory(dict(_TARGET, type=False)))
    result = create_device(agent, _TARGET)
    assert result["verification"] == "UNOBSERVABLE"
    assert result["code"] == "INVALID_DEVICE"
    assert not result["verified"]


def test_conflicting_create_ack_is_not_success():
    """Preserve ambiguity on a mismatched acknowledgment."""
    agent = _Agent()
    agent.steps[1] = _reply(3, dict(agent.steps[1].value, model="other"))
    result = create_device(agent, _TARGET)
    assert result["dispatch"] == "UNKNOWN" and not result["verified"]
    assert len(agent.calls) == 2


def test_stale_post_read_is_not_evidence():
    """An old acknowledgement cannot be reused for verification."""
    agent = _Agent()
    agent.steps[2] = replace(agent.steps[2], key=agent.steps[0].key)
    result = create_device(agent, _TARGET)
    assert result["dispatch"] == "COMPLETED" and not result["verified"]


def test_restart_preserves_dispatch_fact():
    """A later outage must not erase a completed dispatch."""
    agent = _Agent()
    agent.steps[2] = AgentError("SESSION_CHANGED")
    result = create_device(agent, _TARGET)
    assert result["dispatch"] == "COMPLETED" and result["code"] == "SESSION_CHANGED"
    assert result["verification"] == "UNOBSERVABLE" and len(result["evidence"]) == 2


@pytest.mark.parametrize("drift", [False, True])
def test_existing_lab_requires_preservation(drift):
    """Opt-in additions must preserve all previously observed devices."""
    agent = _Agent()
    old = dict(_TARGET, name="R2")
    agent.steps[0] = _reply(2, _inventory(old))
    agent.steps[2] = _reply(4, _inventory(_TARGET, dict(old, x=0) if drift else old))
    result = create_device(agent, _TARGET, allow_existing=True)
    assert result["verified"] is (not drift)


def test_failed_source_preflight_is_not_a_submission():
    """An adapter rejection before publication is different from a lost receipt."""
    agent = _Agent()
    agent.steps[1] = AgentError("LOADED_SOURCE_UNAVAILABLE")
    result = create_device(agent, _TARGET)
    assert result["dispatch"] == "NOT_SUBMITTED"
    assert result["code"] == "LOADED_SOURCE_UNAVAILABLE"
    assert len(agent.calls) == 2


@pytest.mark.parametrize("observed_type", [16, 17])
def test_3650_alias_uses_canonical_multilayer_pair(observed_type):
    """Route the public alias through creation and independent inventory readback."""
    agent = _Agent()
    target = {"name": "MLS3", "model": "3650-24PS", "type": 16, "x": 8460, "y": 620}
    agent.steps[1] = _reply(
        3, {"created": True, "name": "MLS3", "type": 16, "model": "3650-24PS"}
    )
    agent.steps[2] = _reply(4, _inventory(dict(target, type=observed_type)))
    server = FastMCP("typed")
    register_agent_tools(server, agent)
    request = {"name": "MLS3", "model": "3650", "x": 8460, "y": 620}
    reply = asyncio.run(server.call_tool("pt_add_device", request))
    result = reply[1] if isinstance(reply, tuple) else json.loads(reply[0].text)
    assert [call.name for call in agent.calls] == [
        "topology.observe",
        "device.create",
        "topology.observe",
    ]
    assert agent.calls[1].args == target
    assert result["verified"] is (observed_type == 16)
    assert result["code"] == ("OK" if observed_type == 16 else "DEVICE_MISMATCH")
