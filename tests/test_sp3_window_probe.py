"""Test the private UIA supervisor without starting an external process."""

import json
import subprocess
import time
from types import SimpleNamespace

import pytest

from scripts.sp3 import view_observer as views


def _reply(phase, handle=22, **overrides):
    shown = phase in {"shown", "unfocused"}
    row = dict.fromkeys(views._COUNTS, 0)
    row.update(
        Windows=3 if shown else 2,
        Nodes=3 if shown else 0,
        MailIds=int(shown),
        Buttons=int(shown),
        InvokeAvailable=shown,
        Attributed=True,
        Focused=shown,
        Candidate=handle if shown else 0,
        Reason="candidate" if shown else "document_only",
        Status="VERIFIED",
    )
    return json.dumps({**row, **overrides}).encode()


def _probe(monkeypatch, callback):
    monkeypatch.setattr(views, "_invoke", lambda args, *_: callback(args[-1]))
    return views.WindowProbe(
        pid=9,
        ticks=10,
        document=11,
        log_handle=12,
        deadline=time.monotonic() + 10,
        cancelled=lambda: False,
        guard=lambda: None,
    )


@pytest.mark.parametrize("same_handle", [True, False])
def test_selectors_require_distinct_controls_and_two_restored_censuses(
    monkeypatch, same_handle
):
    """A reused handle cannot independently identify both empty device windows."""
    replies = iter(
        [
            _reply("baseline"),
            _reply("shown"),
            _reply("hidden"),
            _reply("shown", 22 if same_handle else 23),
            _reply("hidden"),
            _reply("restored"),
            _reply("restored"),
        ]
    )
    p = _probe(monkeypatch, lambda _: next(replies))
    assert p.observe("baseline", 0)
    for i in (2, 1):
        assert p.observe("shown", i)
        assert p.observe("hidden", i)
    assert not p.result()["selector_candidate"]
    assert p.observe("restored", 0)
    assert p.result()["selector_candidate"] is not same_handle
    assert "Candidate" not in json.dumps(p.result())


@pytest.mark.parametrize(
    "fault",
    [
        {"Focused": False},
        {"Status": "INCONCLUSIVE"},
        {"Reason": "focus"},
        {"Excluded": 1},
        {"MailIds": 2},
        {"InvokeAvailable": False},
    ],
)
def test_ownership_for_cleanup_is_not_selector_credit(monkeypatch, fault):
    """A controlled window can be hidden after a focus or privacy refusal."""
    replies = iter(
        [
            _reply("baseline"),
            _reply("shown", **fault),
            _reply("hidden"),
            _reply("shown", 23),
            _reply("hidden"),
            _reply("restored"),
            _reply("restored"),
        ]
    )
    p = _probe(monkeypatch, lambda _: next(replies))
    assert p.observe("baseline", 0)
    for i in (2, 1):
        assert p.observe("shown", i)
        assert p.observe("hidden", i)
    assert p.observe("restored", 0)
    assert not p.result()["selector_candidate"]


@pytest.mark.parametrize(
    "bad",
    [
        {"Candidate": 11},
        {"Candidate": 0},
        {"Attributed": False},
        {"Focused": 1},
        {"Windows": 4},
        {"Candidate": 12},
        {"Reason": "private secret"},
        {"Value": "private secret"},
        {"Status": "private secret"},
        {"Nodes": -1},
        {"MailIds": True},
    ],
)
def test_malformed_or_unowned_reply_refuses_effects(monkeypatch, bad):
    """Unknown provider material is never echoed to the diagnostic record."""
    p = _probe(monkeypatch, lambda phase: _reply(phase, **bad))
    assert not p.observe("shown", 2)
    assert "private secret" not in json.dumps(p.result())
    assert not p.result()["selector_candidate"]


@pytest.mark.parametrize("fault", ["cancel", "deadline", "interrupt"])
def test_stalled_helper_is_reaped_on_interruption(monkeypatch, fault):
    """An interrupted provider cannot strand the child or substitute a PT PID."""
    actions = []
    clock = iter([0, 0, 0, 40])

    def communicate(timeout):
        if fault == "interrupt":
            raise KeyboardInterrupt
        raise subprocess.TimeoutExpired("private", timeout)

    child = SimpleNamespace(
        communicate=communicate,
        poll=lambda: None,
        kill=lambda: actions.append("kill"),
        wait=lambda timeout: actions.append("wait"),
        stdout=SimpleNamespace(close=lambda: actions.append("close")),
    )
    monkeypatch.setattr(views.subprocess, "Popen", lambda *a, **kw: child)
    monkeypatch.setattr(views, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    checks = iter([False, False, True])
    with pytest.raises((TimeoutError, KeyboardInterrupt)):
        views._invoke(["synthetic"], 60, lambda: fault == "cancel" and next(checks))
    assert actions == ["kill", "wait", "close"]


def test_cancel_before_start_has_no_child(monkeypatch):
    """An already cancelled operation cannot launch a UIA helper."""
    monkeypatch.setattr(
        views.subprocess, "Popen", lambda *a, **kw: pytest.fail("started")
    )
    with pytest.raises(TimeoutError):
        views._invoke(["synthetic"], time.monotonic() + 60, lambda: True)
