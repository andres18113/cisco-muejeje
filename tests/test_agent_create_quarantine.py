"""A clean disposal cannot retire a terminal UNKNOWN device creation."""

import json

import pytest

from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    RequestKey,
)
from packet_tracer_mcp.infrastructure.agent import MailboxAgent, session
from packet_tracer_mcp.infrastructure.agent.protocol import arguments, receipt
from tests.test_agent_protocol import BUILD, QUERY, SESSION, make_session
from tests.test_agent_protocol import peer as peer

_OLD = "c" * 32
_OP, _READ, _PIN = "f" * 32, "e" * 32, "d" * 64
_TARGET = dict(name="CM-LAB-R1", model="2911", type=0, x=1, y=2)


def _stopped_lab(root, *, operation="lab.create", code="HANDLER_FAILED", fault=None):
    capabilities = [operation, "lab.observe", "topology.observe"]
    folder = make_session(
        root,
        _OLD,
        state="stopped",
        last_seq=3,
        version="1.1.0",
        capabilities=capabilities,
    )
    identity = AgentIdentity(
        BUILD,
        "9.0.1.0858",
        _OLD,
        frozenset(capabilities),
        "org.ciscomuejeje.agent",
        "1.1.0",
    )
    observation = "topology.observe" if fault == "topology" else "lab.observe"
    for seq, op, name in ((2, _OP, operation), (3, _READ, observation)):
        fields = dict(v=1, session=_OLD, op=op, seq=seq, name=name)
        args = arguments(AgentRequest(name, _TARGET if op == _OP else {}))
        request = dict(fields, args=args, deadline_ms=1000)
        if op == _OP:
            request["install"] = _PIN
        raw = json.dumps(request, separators=(",", ":"))
        reply = dict(fields, build=BUILD, request=raw, end=op, started=True)
        if op == _OP:
            (folder / f"mutation-{op}.pending").write_text(raw)
            reply.update(outcome="UNKNOWN", code=code, value=None)
        else:
            value = dict(state="OWNED", code="OK", devices=[_TARGET], links=[])
            if fault == "quarantined":
                value.update(state="REFUSED", code="LAB_QUARANTINED", devices=[])
            elif fault == "empty":
                value.update(state="EMPTY", devices=[])
            elif fault == "foreign":
                value.update(devices=[dict(_TARGET, name="CM-LAB-R2")])
            elif fault == "topology":
                value = dict(devices=[], links=[])
            reply.update(outcome="COMPLETED", code="OK", value=value)
        # Prove the clean control is fully bound before injecting any fault.
        receipt(reply, RequestKey(_OLD, seq, op), name, raw, identity)
        if op == _OP:
            if fault == "missing":
                continue
            if fault == "request":
                reply["request"] += " "
            elif fault in ("session", "build", "op"):
                reply[fault] = "1" * len(reply[fault])
            elif fault == "started":
                reply["started"] = False
            elif fault == "seq":
                reply["seq"] = 3
        (folder / "out" / f"{op}.json").write_text(json.dumps(reply))
    if fault in ("in", "mark"):
        (folder / fault / f"{_OP}.json").touch()
    elif fault == "another":
        (folder / ("mutation-" + "2" * 32 + ".pending")).touch()
    return folder


def _files(folder):
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def _expect_quarantine(folder, *, pin=_PIN):
    original = _files(folder)
    # The operator's strongest disposal assertion still cannot retire creation.
    with pytest.raises(AgentError, match="DISPOSAL_UNPROVEN"):
        session.record_discard(folder.parent, _OLD, _OP, _READ, pin, discarded=True)
    with pytest.raises(AgentError, match="PRIOR_MUTATION_UNRESOLVED"):
        session.discover(folder.parent, BUILD, mutation=True)
    assert _files(folder) == original


@pytest.mark.parametrize("operation", ["lab.create", "device.create"])
@pytest.mark.parametrize(
    "code", ["HANDLER_FAILED", "RESULT_TOO_LARGE", "RESULT_NOT_SERIALIZABLE"]
)
def test_clean_disposal_preserves_unknown_creation_and_independent_reads(
    tmp_path, peer, operation, code
):
    """Even an exact later OWNED receipt cannot lift the mutation quarantine."""
    old = _stopped_lab(tmp_path, operation=operation, code=code)
    original = _files(old)
    _expect_quarantine(old)
    peer.outcomes[QUERY.name] = {"value": {"devices": [], "links": []}}
    client = MailboxAgent(BUILD, tmp_path)
    observed = client.dispatch(QUERY)
    assert observed.outcome == "COMPLETED" and observed.key.session == SESSION
    assert observed.value == {"devices": [], "links": []}
    assert [r["name"] for r in peer.requests] == ["hello", "topology.observe"]
    with pytest.raises(AgentError, match="PRIOR_MUTATION_UNRESOLVED"):
        session.discover(tmp_path, BUILD, mutation=True)
    assert _files(old) == original


@pytest.mark.parametrize(
    "fault",
    [
        "quarantined",
        "empty",
        "foreign",
        "topology",
        "missing",
        "request",
        "started",
        "session",
        "build",
        "op",
        "seq",
        "pin",
        "in",
        "mark",
        "another",
    ],
)
def test_incomplete_or_conflicting_evidence_preserves_creation_journal(tmp_path, fault):
    """Refuse substitutions, observations without ownership and outstanding work."""
    old = _stopped_lab(tmp_path, fault=fault)
    make_session(tmp_path)
    _expect_quarantine(old, pin="0" * 64 if fault == "pin" else _PIN)
    assert session.discover(tmp_path, BUILD, mutation=False)[0].session == SESSION
