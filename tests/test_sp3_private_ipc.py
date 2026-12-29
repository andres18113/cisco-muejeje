"""Exercise the one-shot IPC handshake without opening PT."""

import json

import pytest

from scripts.sp3.private_qt import recipient


def test_dialog_read_binds_each_challenge():
    """Reject uncorrelated or malformed IPC replies."""

    def resolve(payload):
        def exchange(label, js):
            nonce = json.loads(js.split(";", 1)[0].split("=", 1)[1])
            assert label == "after" and len(nonce) == 32
            return {"nonce": nonce, "state": "recipient"} | payload

        return recipient.read(exchange, "after")

    assert resolve({}) == "recipient"
    for bad in (
        {"state": "arbitrary"},
        {"state": []},
        {"nonce": "old"},
        {"secret": "x"},
    ):
        assert resolve(bad) == "unknown"


@pytest.mark.parametrize(
    "fault", ["none", "absent", "stale", "extra", "cancel", "timeout", "lost"]
)
def test_handshake(fault):
    """Sample at most once across cancellation, timeouts and lost replies."""
    events = []
    messages = iter([b"observe", b"observe" if fault == "extra" else b"{}", b""])

    def sample():
        events.append("sample")
        if fault == "lost":
            raise RuntimeError()
        return {"none": "recipient", "absent": "absent"}.get(fault, "unknown")

    if fault in ("extra", "cancel", "timeout", "lost"):
        with pytest.raises((TimeoutError, RuntimeError, ValueError)):
            recipient.handshake(
                lambda: next(messages),
                sample,
                events.append,
                lambda: fault in ("cancel", "timeout"),
            )
    else:
        raw, status = recipient.handshake(
            lambda: next(messages), sample, events.append, lambda: False
        )
        assert raw == b"{}"
        assert status == {"none": "recipient", "absent": "absent"}.get(fault, "unknown")
    assert events.count("sample") <= 1
    if fault != "none":
        assert "recipient" not in events


def test_one_child_pipe_and_joined_reader():
    """A normal or stalled observer releases the pipe reader."""
    import sys
    import threading
    import time

    threads = set(threading.enumerate())

    def exchange(label, js):
        nonce = json.loads(js.split(";", 1)[0].split("=", 1)[1])
        return {"nonce": nonce, "state": "recipient"}

    command = [
        sys.executable,
        "-c",
        "print('observe',flush=True);print('{}' if input()=='recipient' else 'unexpected')",
    ]
    assert recipient.run(command, exchange, lambda: False, time.monotonic() + 10) == (
        b"{}",
        "recipient",
    )
    assert not set(threading.enumerate()) - threads
    command[-1] = "import time;time.sleep(8)"
    with pytest.raises(TimeoutError):
        recipient.run(command, exchange, lambda: False, time.monotonic() + 0.25)
    assert not set(threading.enumerate()) - threads


@pytest.mark.parametrize(
    "fault",
    [
        "foreign_desktop",
        "same_window",
        "cancel",
        "stale",
        "held",
        "expired",
        "wrong_pid",
    ],
)
def test_precondition_before_ui_worker(monkeypatch, fault):
    """No window action follows an ambiguous baseline or stale lab identity."""
    import time

    from scripts.sp3.private_qt import selector

    monkeypatch.setenv(
        "SP3_DESK", "Default" if fault == "foreign_desktop" else "SP3D" + "a" * 32
    )
    monkeypatch.setattr(
        recipient, "run", lambda *a: pytest.fail("worker must not start")
    )

    def exchange(label, js):
        if label == "context":
            return dict(
                pid=2 if fault == "wrong_pid" else 1, logical=True, accessible=False
            )
        nonce = json.loads(js.split(";", 1)[0].split("=", 1)[1])
        return dict(
            nonce="old" if fault == "stale" else nonce,
            state="recipient" if fault == "held" else "absent",
        )

    result = selector.probe(
        exchange=exchange,
        pid=1,
        ticks=2,
        document=3,
        log_handle=3 if fault == "same_window" else 4,
        deadline=time.monotonic() + (0 if fault == "expired" else 80),
        cancelled=lambda: fault == "cancel",
    )
    assert result["Status"] != "VERIFIED"
    assert result["Restored"] is True


def test_isolated_probe_accepts_complete_dialog_with_partial_tree(monkeypatch):
    """Replay the observed worker reply through the packaged IPC entry."""
    import time
    from pathlib import Path

    from scripts.sp3.private_qt import selector

    root = Path(__file__).resolve().parents[1]
    record = root / "docs/reference/server-pt/evidence/sp3c/discovery-20.json"
    payload = json.loads(record.read_bytes())["metadata"]
    for key in ("Status", "DialogStatus", "Dialog", "Restored"):
        del payload[key]
    for key in ("Status", "CellStatus", "Restored"):
        del payload["List"][key]
    for key in ("Status", "ScopedButton"):
        del payload["Tab"][key]
    calls = []

    def exchange(label, js):
        calls.append(label)
        if label == "context":
            return dict(pid=12, logical=True, accessible=False)
        nonce = json.loads(js.split(";", 1)[0].split("=", 1)[1])
        return dict(nonce=nonce, state="absent")

    def worker(command, *args):
        calls.append("worker")
        assert command[-8:] == [
            "-ProcessId",
            "12",
            "-StartTicks",
            "3",
            "-Document",
            "4",
            "-LogHandle",
            "5",
        ]
        return json.dumps(payload).encode(), "recipient"

    monkeypatch.setenv("SP3_DESK", "SP3D" + "a" * 32)
    monkeypatch.setattr(recipient, "run", worker)
    result = selector.probe(
        exchange=exchange,
        pid=12,
        ticks=3,
        document=4,
        log_handle=5,
        deadline=time.monotonic() + 80,
        cancelled=lambda: False,
    )
    assert calls == ["context", "before", "worker"]
    assert result["DialogStatus"] == result["Tab"]["ScopedButton"] == "VERIFIED"
    assert result["Restored"] and result["Tab"]["Restored"]
    assert result["Status"] == "INCONCLUSIVE"
