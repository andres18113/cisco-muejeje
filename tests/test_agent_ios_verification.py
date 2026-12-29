"""Consecutive, bound IOS readback through the public lab adapter."""

from dataclasses import replace
from unittest.mock import Mock, call

import pytest

from packet_tracer_mcp.adapters.mcp.agent_lab_tools import _ios
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    DispatchResult,
    RequestKey,
)

_TARGET = {"name": "CM-LAB-A", "port": "GigabitEthernet0/1"}
_IP = {"address": "192.0.2.1", "mask": "255.255.255.0"}
_ID = AgentIdentity(
    "a" * 64,
    "9.0.1.0858",
    "b" * 32,
    frozenset({"ios.address", "ios.trunk", "ios.access", "ios.interface", "ios.state"}),
    "org.ciscomuejeje.agent",
    "1.1.0",
)


def _receipt(seq, value):
    key = RequestKey(_ID.session, seq, f"{seq:032x}")
    return DispatchResult(key, "COMPLETED", True, "OK", value, _ID)


def _state(rows, count=4, hostname="Switch"):
    return {
        "available": True,
        "hostname": hostname,
        "ports": rows,
        "last": {
            "name": _TARGET["name"],
            "step": count,
            "status": 0,
            "shape": "object",
            "fields": ["first", "second"],
            "output": "string",
        },
        "console": {"mode": "user"},
        "ipc": {"mode": "enable"},
        "extra": "private",
    }


@pytest.mark.parametrize(
    ("operation", "count", "args", "expected", "fault"),
    [
        ("ios.address", 3, _IP, _IP, {"address": "192.0.2.2"}),
        ("ios.address", 3, _IP, _IP, {"mask": "255.255.255.128"}),
        ("ios.trunk", 3, {}, {"admin": 2}, {"admin": 1}),
        ("ios.access", 4, {"vlan": 20}, {"admin": 3, "vlan": 20}, {"admin": 2}),
        ("ios.access", 4, {"vlan": 20}, {"admin": 3, "vlan": 20}, {"vlan": 1}),
    ],
)
def test_configured_values_only(operation, count, args, expected, fault):
    """Exercise both matching and contradictory reads, without leaking diagnostics."""
    for delta in ({}, fault):
        agent = Mock()
        agent.identity.return_value = _ID
        port = {"name": _TARGET["port"], **expected, **delta}
        value = _state(
            [{"name": "Other"}, port], count, "Router" if args == _IP else "Switch"
        )
        agent.dispatch.side_effect = [
            _receipt(2, {"accepted": count}),
            _receipt(3, value),
        ]
        request = {**_TARGET, **args}
        report = _ios(agent, operation, **request)
        assert report["verified"] is (not delta)
        assert report["verification"] == ("CONTRADICTED" if delta else "VERIFIED")
        assert report["observation_op"] == f"{3:032x}"
        assert report["observation_seq"] == 3
        assert report["seq"] == 2 and report["op"] == f"{2:032x}"
        assert "private" not in str(report)
        assert agent.dispatch.call_args_list == [
            call(AgentRequest(operation, request)),
            call(AgentRequest("ios.state", {"name": _TARGET["name"]})),
        ]


def test_unobservable_read_never_reissues_admitted_write():
    """Reject ambiguous ports, coercion, malformed snapshots and foreign reads."""
    row = {"name": _TARGET["port"], "admin": 3, "vlan": 20}
    ok = _receipt(3, _state([row]))
    for fault in (
        AgentError("RECEIPT_MISSING"),
        None,
        replace(ok, started=False),
        replace(ok, outcome="UNKNOWN"),
        replace(ok, code="WRONG"),
        replace(ok, identity=replace(_ID, build="d" * 64)),
        replace(ok, key=replace(ok.key, session="e" * 32)),
        replace(ok, key=replace(ok.key, op=f"{2:032x}")),
        replace(ok, key=replace(ok.key, op="")),
        replace(ok, key=replace(ok.key, seq=3.0)),
        replace(ok, key=replace(ok.key, seq=4)),
        replace(ok, value=None),
        *(
            _receipt(3, _state(rows))
            for rows in (
                None,
                [],
                [row, row],
                [row, None],
                [dict(row, name="Other")],
                [dict(row, admin=3.0)],
                [dict(row, vlan=20.0)],
                [dict(row, vlan=True)],
                [dict(row, admin=9)],
                [dict(row, vlan=-1)],
                [{"name": _TARGET["port"]}],
            )
        ),
    ):
        agent = Mock()
        agent.identity.return_value = _ID
        agent.dispatch.side_effect = [_receipt(2, {"accepted": 4}), fault]
        result = _ios(agent, "ios.access", **_TARGET, vlan=20)
        assert result["outcome"] == "COMPLETED" and result["code"] == "OK"
        assert result["verified"] is False and result["verification"] == "UNOBSERVABLE"
        assert [c.args[0].name for c in agent.dispatch.call_args_list] == [
            "ios.access",
            "ios.state",
        ]


def test_no_observation_for_unadmitted_or_unsupported_changes():
    """Keep previous behavior when acceptance or an independent observer is absent."""
    good = _receipt(2, {"accepted": 3})
    for name, extra, reply in (
        ("ios.interface", {"enabled": True}, good),
        ("ios.trunk", {}, replace(good, outcome="UNKNOWN", value=None, code="LOST")),
        ("ios.trunk", {}, replace(good, outcome="REFUSED", value=None, code="BUSY")),
        ("ios.trunk", {}, replace(good, value={"accepted": 0})),
    ):
        agent = Mock()
        agent.identity.return_value = _ID
        agent.dispatch.return_value = reply
        result = _ios(agent, name, **_TARGET, **extra)
        assert not result["verified"] and result["verification"] == "UNOBSERVABLE"
        agent.dispatch.assert_called_once()


@pytest.mark.parametrize(
    "delta",
    [
        {"last": None},
        {"last": []},
        {"last": {}},
        {"available": False},
        {"available": 1},
        {"hostname": "-bad"},
        {"hostname": "bad-"},
        {"hostname": "Router\n"},
        {"hostname": "a" * 64},
        *(
            {"last": dict(_state([])["last"], **change)}
            for change in (
                {"name": "CM-LAB-OTHER"},
                {"step": 3},
                {"step": 4.0},
                {"status": False},
                {"status": 1},
                {"status": 0.0},
            )
        ),
        *({"missing": key} for key in ("hostname", "available", "last")),
    ],
)
def test_mismatched_ios_state_never_confirms_another_device(delta):
    """A consecutive read must describe this device and its accepted final command."""
    state = _state([{"name": _TARGET["port"], "admin": 3, "vlan": 20}])
    if "missing" in delta:
        del state[delta["missing"]]
    else:
        state.update(delta)
    agent = Mock()
    agent.identity.return_value = _ID
    agent.dispatch.side_effect = [_receipt(2, {"accepted": 4}), _receipt(3, state)]
    result = _ios(agent, "ios.access", **_TARGET, vlan=20)
    assert result["verified"] is False and result["verification"] == "UNOBSERVABLE"
    assert result["outcome"] == "COMPLETED" and agent.dispatch.call_count == 2
