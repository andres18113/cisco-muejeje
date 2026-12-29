"""Bounded server observations. Even a valid response cannot outlive the window."""

import itertools
from dataclasses import replace

import pytest
import test_service_mail_script_harness as harness

from packet_tracer_mcp.application.use_cases.monitor_server_mail import (
    MailboxScope,
    monitor_server_mail,
)
from packet_tracer_mcp.domain.enterprise.services.mail_census import ServerMailCensus


def _action():
    nonce = "7" * 32
    return harness._send(nonce=nonce).model_copy(
        update={"id": "sp3b-" + nonce, "message_ref": "msg/" + nonce}
    )


SCOPE = MailboxScope("a" * 64, harness.SERVER, ("user1", "user2"))


def _sample(seq, kind="empty", **changes):
    action = _action()
    counts, matches = {
        "empty": ((0, 0), (0, 0)),
        "exact": ((0, 1), (0, 1)),
        "foreign": ((1, 0), (0, 0)),
        "duplicate": ((0, 2), (0, 2)),
    }[kind]
    row = ServerMailCensus(
        seq,
        f"{seq:032x}",
        "",
        harness.SERVER,
        SCOPE.accounts,
        "user2",
        True,
        "",
        "user1",
        harness.SERVER_IP,
        counts,
        matches,
        scope_digest=SCOPE.digest,
    )
    row = replace(row, **changes)
    return replace(row, binding=row.operation_binding(action))


def _run(read, **kwargs):
    options = dict(
        scope=SCOPE,
        baseline=_sample(0),
        deadline=30,
        clock=lambda: 0,
        wait=lambda _: None,
        cancelled=lambda: False,
    )
    return monitor_server_mail(_action(), read, **{**options, **kwargs})


@pytest.mark.parametrize(
    "fault",
    [
        {"server_name": "foreign"},
        {"accounts": ("user2",), "counts": (0,), "matches": (0,)},
        {"configured_sender": "user2"},
        {"configured_server": "127.0.0.1"},
        {"scope_digest": "b" * 64},
        {"missing": "other"},
        {"smtp_enabled": False},
        {"recipient_username": "user1"},
        {"sequence": 1},
        {"counts": (0, 1)},
        {"reason": "transport"},
    ],
)
def test_even_consistently_rebound_foreign_baseline_cannot_start(fault):
    """The trusted deployment is independent of returned sample fields."""
    calls = []
    before = replace(_sample(0), **fault)
    before = replace(before, binding=before.operation_binding(_action()))
    result = _run(lambda *a: calls.append(a), baseline=before)
    assert result.status == "BLOCKED" and not calls


def test_all_short_traces_have_a_single_terminal_outcome():
    """Once a contradiction is observed, later samples cannot repair it."""
    for trace in itertools.product(
        ("empty", "exact", "foreign", "duplicate"), repeat=3
    ):
        calls = []

        def read(i, t, trace=trace, calls=calls):
            calls.append(i)
            return _sample(i, trace[i - 1] if i <= 3 else "empty")

        result = _run(read)
        verified = trace[:2] == ("exact", "exact") or trace == (
            "empty",
            "exact",
            "exact",
        )
        assert (result.status == "VERIFIED") == verified
        assert result.delivery(dispatch_verified=False) == "UNKNOWN"
        assert result.delivery(dispatch_verified=True) == result.status
        assert calls == list(range(1, len(calls) + 1)) and 1 <= len(calls) <= 16
        if "foreign" in trace or "duplicate" in trace:
            assert len(calls) <= 3


@pytest.mark.parametrize(
    "event",
    [
        "cancel",
        "deadline",
        "nan",
        "timeout",
        "repeated",
        "bad",
        "substitution",
        "malformed",
    ],
)
def test_late_or_unknown_results_do_not_reenter_monitor(event):
    """Stop at the affected read even if that would have been the second match."""
    calls = []
    now = [0.0]
    cancelled = [False]

    def read(i, timeout):
        calls.append(i)
        assert 0 < timeout <= 5
        if i == 1:
            return _sample(i, "exact")
        if event == "cancel":
            cancelled[0] = True
        if event == "deadline":
            now[0] = 30
        if event == "nan":
            now[0] = float("nan")
        if event == "timeout":
            raise TimeoutError("sensitive provider reply")
        if event == "repeated":
            return _sample(i, "exact", challenge=f"{1:032x}")
        if event == "bad":
            return _sample(i, reason="transport")
        if event == "substitution":
            return _sample(i, "exact", scope_digest="b" * 64)
        if event == "malformed":
            return None
        return _sample(i, "exact")

    result = _run(read, clock=lambda: now[0], cancelled=lambda: cancelled[0])
    assert result.status in ("INCONCLUSIVE", "UNOBSERVABLE")
    assert calls == [1, 2] and "sensitive" not in repr(result)


@pytest.mark.parametrize("deadline", [0, -1, float("nan"), float("inf")])
def test_invalid_time_stops_before_ipc(deadline):
    """Reject an invalid deadline before reading the bridge."""
    calls = []
    assert _run(lambda *a: calls.append(a), deadline=deadline).status == "INCONCLUSIVE"
    assert not calls


def test_cancellation_during_pause_and_empty_budget():
    """Check the pause boundary and absolute sample cap."""
    calls = []
    stop = []

    def read(
        i,
        t,
    ):
        calls.append(i)
        return _sample(i)

    result = _run(read, wait=stop.append, cancelled=lambda: bool(stop))
    assert result.status == "INCONCLUSIVE" and len(calls) <= 1
    calls.clear()
    result = _run(read)
    assert result.status == "INCONCLUSIVE" and len(calls) == 16


def test_server_read_cannot_replace_pc_identity_for_dispatch(tmp_path):
    """A fresh server observation lacks the required sending PC profile evidence."""
    from packet_tracer_mcp.adapters.cli.sp3b_dispatch import dispatch_once

    calls = []
    result = dispatch_once(
        tmp_path,
        _action(),
        lambda action: calls.append(action),
        channel="http",
        build="9.0.1.0858",
        deployment_id="qualification/episode",
        baseline=_sample(0),
    )
    assert result.status == "BLOCKED" and not calls and not list(tmp_path.iterdir())


def test_legacy_assessment_cannot_mix_server_only_runs():
    """A different server-read scope cannot provide a PC-bound proof."""
    from packet_tracer_mcp.domain.enterprise.services.mail_census import assess_delivery

    samples = [
        _sample(0),
        _sample(1, "exact"),
        _sample(2, "exact", scope_digest="c" * 64),
    ]
    assert assess_delivery(_action(), samples, dispatch_verified=True) == "BLOCKED"
