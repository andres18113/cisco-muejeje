"""A discarded workspace can never become evidence of no effect."""

import json

import pytest

from packet_tracer_mcp.application.ports.packet_tracer_agent import AgentError
from packet_tracer_mcp.infrastructure.agent import session
from tests.test_agent_protocol import BUILD, SESSION, make_session

OP, READ, PIN = "f" * 32, "e" * 32, "d" * 64


def _fixture(root, *, state="stopped", target="CM-LAB-R1", seq=3):
    folder = make_session(
        root,
        state=state,
        last_seq=3,
        version="1.1.0",
        capabilities=["topology.observe", "ios.address", "lab.observe"],
    )
    for op, n, name in [(OP, 2, "ios.address"), (READ, seq, "lab.observe")]:
        fields = dict(v=1, session=SESSION, op=op, seq=n, name=name)
        request = dict(fields, args={}, deadline_ms=1000)
        if op == OP:
            request.update(
                install=PIN,
                args=dict(
                    name=target,
                    port="GigabitEthernet0/0",
                    address="192.0.2.1",
                    mask="255.255.255.0",
                ),
            )
        raw = json.dumps(request)
        reply = dict(
            fields,
            build=BUILD,
            request=raw,
            end=op,
            started=True,
            outcome="COMPLETED",
            code="OK",
            value=dict(state="OWNED", code="OK", devices=[dict(name=target)], links=[]),
        )
        if op == OP:
            (folder / f"mutation-{op}.pending").write_text(raw)
            reply.update(outcome="UNKNOWN", code="HANDLER_FAILED", value=None)
        (folder / "out" / f"{op}.json").write_text(json.dumps(reply))
    return folder


def _record(folder, pin=PIN, discarded=True):
    session.record_discard(folder.parent, SESSION, OP, READ, pin, discarded=discarded)


@pytest.mark.parametrize("fault", ["missing", "changed", "engine", "queued", "second"])
def test_disposition_preserves_all_original_evidence(tmp_path, fault):
    """Retain quarantine until resolution and restore it on any evidence change."""
    old = _fixture(tmp_path)
    make_session(tmp_path, "a" * 32)
    original = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
    with pytest.raises(AgentError, match="PRIOR_MUTATION_UNRESOLVED"):
        session.discover(tmp_path, BUILD, mutation=True)
    _record(old)
    assert all(p.read_bytes() == value for p, value in original.items())
    assert session.discover(tmp_path, BUILD, mutation=True)[0].session == "a" * 32
    if fault == "missing":
        (old / "out" / f"{READ}.json").unlink()
    elif fault == "changed":
        (old / "out" / f"{OP}.json").write_text("{}")
    elif fault == "engine":
        (old / "engine.json").write_text("{}")
    elif fault == "queued":
        (old / "in" / f"{OP}.json").touch()
    else:
        (old / "mutation-other.pending").touch()
    with pytest.raises(AgentError):
        session.discover(tmp_path, BUILD, mutation=True)


@pytest.mark.parametrize(
    "fault", ["running", "foreign", "earlier", "unconfirmed", "pin"]
)
def test_unproven_disposal_never_releases_a_lab(tmp_path, fault):
    """No administrative resolution of active, stale or foreign evidence."""
    folder = _fixture(
        tmp_path,
        state="ready" if fault == "running" else "stopped",
        target="R1" if fault == "foreign" else "CM-LAB-R1",
        seq=2 if fault == "earlier" else 3,
    )
    with pytest.raises(AgentError):
        _record(
            folder,
            pin=("1" * 64 if fault == "pin" else PIN),
            discarded=fault != "unconfirmed",
        )
