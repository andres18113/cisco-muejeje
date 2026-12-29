"""Closed assisted-view checks. No real document is opened by pytest."""

import json
from types import SimpleNamespace

import pytest

from scripts.sp3 import device_table as table


def row(handle, **changes):
    """Produce only the facts bound by the launch guard."""
    return SimpleNamespace(
        **(
            dict(
                handle=handle,
                owner_pid=1,
                owner_handle=0,
                visible=True,
                enabled=True,
                title="Workspace List",
            )
            | changes
        )
    )


def test_single_owned_addition():
    """Reject changed, unrelated, ambiguous, disabled and wrong-owner handles."""
    base = [row(11), row(12)]
    assert table.window(base, 1, 11, 12) == 0
    assert table.window([*base, row(13, owner_handle=11)], 1, 11, 12) == 13
    for fault in (
        dict(owner_pid=9),
        dict(owner_handle=4),
        dict(enabled=False),
        dict(title="unknown"),
        dict(handle=11),
    ):
        with pytest.raises(ValueError):
            table.window([*base, row(**(dict(handle=13) | fault))], 1, 11, 12)
    for rows in (base[:1], [*base, row(13), row(14)], [row(11), row(13)]):
        with pytest.raises(ValueError):
            table.window(rows, 1, 11, 12)


def test_exact_device_table():
    """A private, virtual or duplicated projection is never a positive observation."""
    ok = dict(Reason="pair", Nodes=9, Grids=1, Tables=1, First=1, Second=1, Private=0)
    assert table.result(json.dumps(ok).encode())["Status"] == "VERIFIED"
    for change in (
        {"Second": 0},
        {"First": 2},
        {"Tables": 2},
        {"Grids": 0},
        {"Private": 1},
        {"Nodes": False},
        {"Text": "secret"},
        {"Reason": "focus"},
    ):
        with pytest.raises(ValueError):
            table.result(json.dumps(ok | change).encode())


@pytest.mark.parametrize(
    "fault",
    ["ok", "cancel", "lost", "swap", "focus", "late", "timeout", "privacy", "closure"],
)
def test_user_sequence(fault):
    """Never repeat a probe or clean up a changed or occupied lab."""
    now = [0]
    calls = []
    events = []

    def pause(seconds):
        now[0] += seconds

    def observe():
        now[0] += 1
        if len(events) == 0:
            return 0
        if len(events) == 1:
            if fault == "timeout":
                return 0
            if calls and fault == "swap":
                return 14
            return 13
        if fault == "closure":
            return 13
        return 0

    def probe(hwnd):
        assert hwnd == 13
        calls.append(hwnd)
        if fault == "lost":
            raise RuntimeError("private")
        if fault == "late":
            now[0] = 361
        if fault == "privacy":
            raise ValueError("private")
        return {"Status": "INCONCLUSIVE" if fault == "focus" else "VERIFIED"}

    facts = {}
    ok, released = table.assisted(
        observe,
        probe,
        events.append,
        facts.__setitem__,
        lambda: fault == "cancel" and len(events) > 0,
        360,
        clock=lambda: now[0],
        sleep=pause,
    )
    assert ok == (fault == "ok")
    assert released == (fault not in {"lost", "late", "swap", "closure"})
    assert len(calls) == int(fault not in {"timeout", "cancel"})
    assert "private" not in json.dumps(facts)
    assert events == ["open", "close"]


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("window", "unexpected_window"),
        ("ownership", "ownership_check"),
        ("worker", "worker"),
        ("signal", "close_signal"),
    ],
)
def test_safe_stop_distinguishes_refusals(fault, reason):
    """No provider text or action follows a rejected UI boundary."""
    facts = {}
    events = []

    def observe():
        if not events:
            return 0
        if fault == "window":
            return table.window(
                [row(11), row(12), row(13, title="sensitive")], 1, 11, 12
            )
        if fault == "ownership":
            raise ValueError("sensitive")
        return 13

    def probe(_):
        if fault == "worker":
            raise RuntimeError("sensitive")
        return {"Status": "VERIFIED"}

    def signal(event):
        events.append(event)
        if event == "close" and fault == "signal":
            raise BrokenPipeError("sensitive")

    assert table.assisted(
        observe, probe, signal, facts.__setitem__, lambda: False, 360, clock=lambda: 0
    ) == (False, False)
    assert facts["assisted-stop"] == dict(Status="UNKNOWN", Reason=reason)
    assert "sensitive" not in json.dumps(facts)
    assert events == ["open", "close"]
