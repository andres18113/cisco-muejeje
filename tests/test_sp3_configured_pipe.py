"""The private child cannot widen or skip a reviewed observation sequence."""

import json
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from packet_tracer_mcp.infrastructure.execution.mail_lab.qt import pipe
from scripts.sp3.private_qt.mail import worker as w

POSITIVE = b'{"Status":"VERIFIED","Restored":true}'
NEGATIVE = b'{"Status":"INCONCLUSIVE","Restored":true}'
SEQUENCE = [
    b"authorize:A2",
    b"observe",
    b"save",
    b"baseline",
    b"fetched",
    POSITIVE,
    None,
]


def _play(lines, decision=True, *, inspect=False, late=-1, sample="recipient"):
    inputs = iter(lines)
    sent = []
    authorized = []
    trace = w.Trace()

    def authorize(phase):
        authorized.append(phase)
        return decision if type(decision) is not dict else decision.get(phase, True)

    def receive():
        return next(inputs, None)

    def exchange():
        return w.exchange(
            "A2",
            inspect,
            receive,
            sent.append,
            authorize,
            lambda: sample,
            lambda: len(sent) == late,
            trace,
        )

    return exchange, sent, authorized, trace


@pytest.mark.parametrize("inspect", [True, False])
def test_message_order_and_explicit_eof(inspect):
    """The last decision may not stand in for receipt of the final result."""
    lines = [b"inspect:A2", POSITIVE, None] if inspect else SEQUENCE
    exchange, sent, approved, trace = _play(lines, inspect=inspect)
    assert exchange() == (POSITIVE, "unrequested" if inspect else "recipient")
    assert approved == (
        ["inspect"] if inspect else ["authorize", "save", "baseline", "fetched"]
    )
    assert sent == (
        ["allow"] if inspect else ["allow", "recipient", "allow", "allow", "allow"]
    )
    assert trace.complete is True and trace.phase == "eof"


@pytest.mark.parametrize("index", range(7))
@pytest.mark.parametrize(
    "fault",
    ["other", "repeat", "empty", "too_large", "missing", "mixed", "early", "space"],
)
def test_corrupt_channel(index, fault):
    """A final object alone never implies an earlier handoff."""
    lines = list(SEQUENCE)
    lines[index] = dict(
        other=b"authorize:A3",
        repeat=SEQUENCE[max(0, index - 1)],
        empty=b"",
        too_large=b"{" + b"a" * 8192,
        missing=None,
        mixed=b"inspect:A2",
        early=POSITIVE,
        space=b"  ",
    )[fault]
    if lines[index] == SEQUENCE[index]:
        lines.insert(index, b"another")
    perform, sent, approved, trace = _play(lines)
    try:
        perform()
    except (ValueError, TimeoutError):
        pass
    assert trace.complete is False
    assert approved == ["authorize", "save", "baseline", "fetched"][: len(approved)]
    assert len(sent) <= min(index, 5)


@pytest.mark.parametrize("phase", ["authorize", "save", "baseline", "fetched"])
@pytest.mark.parametrize("answer", [None, False, 0, 1, "yes", [], {}])
def test_malformed_permissions_stop_before_the_next_effect(phase, answer):
    """Only a literal True opens the next transition."""
    perform, sent, approved, trace = _play(SEQUENCE, {phase: answer})
    try:
        perform()
    except ValueError:
        pass
    assert sent[-1] == "stop" and approved[-1] == phase
    assert not trace.complete


@pytest.mark.parametrize(
    "state", ["unfocused", "absent", "unknown", "other", None, True, "allow"]
)
def test_no_save_without_exact_ipc(state):
    """Prevent the peer from upgrading a non-recipient observation."""
    perform, sent, approved, trace = _play(SEQUENCE, sample=state)
    with pytest.raises(ValueError):
        perform()
    assert approved == ["authorize"]
    assert sent[0] == "allow" and "allow" not in sent[1:]
    assert not trace.complete


@pytest.mark.parametrize("late", range(6))
def test_expired_pipe(late):
    """Every transition observes the same deadline."""
    perform, sent, _, trace = _play(SEQUENCE, late=late)
    with pytest.raises(TimeoutError):
        perform()
    assert not trace.complete and len(sent) == late


@pytest.mark.parametrize("phase", range(6))
def test_early_negative_is_retained(phase):
    """A worker can refuse before any handoff or decline a later handoff."""
    perform, _, _, trace = _play([*SEQUENCE[:phase], NEGATIVE, None])
    assert perform()[0] == NEGATIVE
    assert trace.complete is (phase == 5)


def _spec(tmp_path):
    return w.Target(
        "A2",
        21,
        300,
        101,
        102,
        tmp_path / "CANCEL",
        "user04@host.test",
        "MCP-E6-MAIL-" + "0" * 32,
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("profile", "A4"),
        ("pid", True),
        ("ticks", 0),
        ("document", 102),
        ("log", -2),
        ("sender", "user02@host.test"),
        ("subject", "bad"),
        ("cancel", Path("CANCEL")),
    ],
)
def test_invalid_target_precedes_spawn(tmp_path, field, value):
    """Refuse malformed command parameters before creating the helper."""
    with pytest.raises(ValueError):
        replace(_spec(tmp_path), **{field: value}).validate()


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "cancelled",
        "inventory",
        "denied",
        "positive_early",
        "empty",
        "nonzero",
        "diagnostic",
        "extra",
        "truncated",
        "huge",
        "timeout",
        "secret",
        "exception",
    ],
)
def test_controlled_child_exit_and_redaction(fault, tmp_path, monkeypatch):
    """A real process pipe bounds reads and never returns raw process failures."""
    monkeypatch.setenv("SP3_DESK", "SP3D" + "1" * 32)
    monkeypatch.setenv("PT_MCP_BRIDGE_TOKEN", "private-value")
    monkeypatch.setenv("UNRELATED_SECRET", "private-value")
    target = _spec(tmp_path)
    program = tmp_path / "worker.py"
    program.write_text(
        r"""
import os,sys,time
assert not ({"PT_MCP_BRIDGE_TOKEN","UNRELATED_SECRET"}&os.environ.keys())
mode=sys.argv[1]
def ask(key,answer):
    print(key,flush=True)
    assert input()==answer
if mode=="diagnostic":
    print('{"Failure":{"Phase":"compile","Cause":"exception"}}')
    sys.exit(2)
if mode=="secret":
    print("private-value")
    sys.exit(2)
if mode=="timeout":
    time.sleep(3)
if mode=="inventory":
    ask("inspect:A2","allow")
elif mode=="denied":
    ask("authorize:A2","stop")
elif mode!="positive_early":
    ask("authorize:A2","allow")
    ask("observe","recipient")
    for key in ("save","baseline","fetched"):
        ask(key,"allow")
final='{"Status":"VERIFIED","Restored":true}'
if mode=="huge":final='{"'+"x"*9000+'":123}'
print(final,end="" if mode=="truncated" else "\n",flush=True)
if mode=="empty":print("")
if mode=="extra":print(final)
sys.exit(1 if mode=="nonzero" else 0)
""",
        encoding="utf-8",
    )

    def command(_target, _inspect):
        return [sys.executable, "-I", str(program), fault]

    monkeypatch.setattr(w, "_command", command)

    def authorize(phase):
        if fault == "exception":
            raise ValueError("private-value")
        return fault != "denied"

    def decode(raw, state):
        data = json.loads(raw)
        if "Failure" in data:
            return {
                "Status": "UNKNOWN",
                "Restored": False,
                "Diagnostic": data["Failure"],
            }
        if raw != POSITIVE:
            raise ValueError("private-value")
        return data

    if fault == "timeout":
        monkeypatch.setattr(pipe, "_RELEASE_SECONDS", 0.2)
    now = time.monotonic()
    outcome = w.run(
        target,
        inspect=fault == "inventory",
        deadline=now + (0.2 if fault == "timeout" else 8),
        cancelled=lambda: fault == "cancelled",
        authorize=authorize,
        sample=lambda: "recipient",
        decode=decode,
    )
    assert (outcome["Status"] == "VERIFIED") is (fault in ("ok", "inventory"))
    assert outcome["Restored"] is (fault in ("ok", "inventory"))
    assert "private-value" not in json.dumps(outcome)
    if fault == "diagnostic":
        assert outcome["Diagnostic"] == {"Phase": "compile", "Cause": "exception"}
    if fault == "timeout":
        assert time.monotonic() - now < 3
    if fault in ("ok", "inventory"):
        assert outcome["Protocol"]["complete"] is True
    if fault != "cancelled":
        assert outcome["Protocol"]["exited"] is True


@pytest.mark.parametrize("inspect", [True, False])
@pytest.mark.parametrize("profile,sender", [("A1", "user01"), ("A1-reply", "user02")])
def test_direction_is_fixed_through_each_worker_boundary(
    tmp_path, inspect, profile, sender
):
    """Neither another role nor the other direction can spend this exchange."""
    target = replace(_spec(tmp_path), profile=profile, sender=sender + "@host.test")
    target.validate()
    other = "A1" if profile == "A1-reply" else "A1-reply"
    with pytest.raises(ValueError):
        replace(target, profile=other).validate()
    request = "inspect" if inspect else "authorize"
    role = "authorize" if inspect else "inspect"
    for label in (
        request + ":" + other,
        role + ":" + profile,
        request + ":" + profile + " ",
    ):
        trace = w.Trace()
        sent = []
        with pytest.raises(ValueError):
            w.exchange(
                profile,
                inspect,
                lambda label=label: label.encode(),
                sent.append,
                lambda _: True,
                lambda: "recipient",
                lambda: False,
                trace,
            )
        assert sent == [] and not trace.complete
    tail = [] if inspect else [b"observe", b"save", b"baseline", b"fetched"]
    lines = iter([(request + ":" + profile).encode(), *tail, POSITIVE, None])
    trace = w.Trace()
    sent = []
    assert w.exchange(
        profile,
        inspect,
        lambda: next(lines),
        sent.append,
        lambda _: True,
        lambda: "recipient",
        lambda: False,
        trace,
    ) == (POSITIVE, "unrequested" if inspect else "recipient")
    assert trace.complete and len(sent) == (1 if inspect else 5)


@pytest.mark.parametrize("mode", ["cancel", "protocol", "timeout", "unresponsive"])
def test_abort_signals_before_eof_and_waits_for_private_release(
    mode, tmp_path, monkeypatch
):
    """The child observes revocation before EOF, with time for a bounded release."""
    target = _spec(tmp_path)
    monkeypatch.setenv("SP3_DESK", "SP3D" + "1" * 32)
    marker = tmp_path / "released"
    ready = tmp_path / "ready"
    peer = tmp_path / "peer.py"
    peer.write_text(
        """import os, pathlib, sys, time
cancel = pathlib.Path(os.environ["SP3_CANCEL_PATH"])
mode = sys.argv[1]
cancel.with_name("ready").touch()
if mode == "protocol":
    print("bad phase", flush=True)
else:
    print("inspect:A2", flush=True)
    assert input() == "allow"
assert sys.stdin.readline() == ""
assert cancel.is_file()
time.sleep(30 if mode == "unresponsive" else 0.85)
cancel.with_name("released").touch()
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        w, "_command", lambda *_: [sys.executable, "-I", str(peer), mode]
    )
    if mode == "unresponsive":
        monkeypatch.setattr(pipe, "_RELEASE_SECONDS", 0.2)

    authorized = []

    def cancelled():
        return (
            mode in ("cancel", "unresponsive")
            and bool(authorized)
            and time.monotonic() >= authorized[0] + 0.1
        )

    result = w.run(
        target,
        inspect=True,
        deadline=time.monotonic() + (1.5 if mode == "timeout" else 8),
        cancelled=cancelled,
        authorize=lambda phase: authorized.append(time.monotonic()) is None,
        sample=lambda: pytest.fail("unexpected IPC"),
        decode=lambda *_: pytest.fail("unexpected result"),
    )
    assert ready.exists()
    assert result["Status"] == "UNKNOWN" and result["Restored"] is False
    assert target.cancel.is_file()
    assert marker.exists() is (mode != "unresponsive")
    assert result["Protocol"]["revoked"] is True
    assert result["Protocol"]["killed"] is (mode == "unresponsive")
    assert result["Protocol"]["exited"] is True


def test_stopped_dialog_observation_cannot_claim_ui_release(tmp_path, monkeypatch):
    """Even a cooperative child can exit with an unresolved device dialog."""
    monkeypatch.setenv("SP3_DESK", "SP3D" + "1" * 32)
    peer = tmp_path / "observe.py"
    peer.write_text(
        """import sys
print("authorize:A2",flush=True)
assert input()=="allow"
print("observe",flush=True)
assert sys.stdin.readline()==""
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(w, "_command", lambda *_: [sys.executable, "-I", str(peer)])

    def abort():
        raise TimeoutError

    response = w.run(
        _spec(tmp_path),
        inspect=False,
        deadline=time.monotonic() + 8,
        cancelled=lambda: False,
        authorize=lambda phase: phase == "authorize",
        sample=abort,
        decode=lambda *_: pytest.fail("unexpected result"),
    )
    trace = response["Protocol"]
    assert trace["phase"] == "observe" and trace["sent"] == 1
    assert trace["exited"] and trace["revoked"] and not trace["killed"]
    assert response["Status"] == "UNKNOWN" and response["Restored"] is False
