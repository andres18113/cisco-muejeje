"""Fail closed on unbound native identity, cancellation or repeated retirement."""

from __future__ import annotations

import sys
from hashlib import sha256
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters.cli.mail_lab import history, host, lifecycle, native
from packet_tracer_mcp.application.use_cases.mail_flow import Approval, Refused
from packet_tracer_mcp.infrastructure.execution.mail_lab import access

_USER = "S-1-5-21-11-22-33-1000"
_ID = sha256(b"SP3B6C-operator/" + _USER.encode("ascii")).hexdigest()


def test_windows_worker_cannot_start_the_posix_host(monkeypatch, tmp_path):
    """Refuse the WSL host before creating either journal on a native worker."""
    grant = Approval("1" * 32, "pair", "2" * 40, "3" * 40, "4" * 64, 2100000000)
    native_checkout = host.NativeCheckout(tmp_path, "")
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(Refused, match="linux_host_required"):
        host.MailFlowHost(grant, native_checkout, tmp_path / "witness", enabled=True)
    assert not list(tmp_path.iterdir())


def test_native_history_read_refuses_before_a_file_open(monkeypatch, tmp_path):
    """Refuse a direct journal read when the POSIX safety flags are unavailable."""
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(Refused, match="linux_host_required"):
        history._read_record(tmp_path / "absent")


def test_does_not_require_a_sandbox_group_on_private_hosts():
    """A three-entry private ACL works without any sandbox identity."""
    record = {"uid": _USER, "group": "", "local": [], "retired": []}
    assert access.cohort(record, _ID) == record
    rows = [(0, 3, 2032127, sid) for sid in (_USER, *access.CORE_IDS)]
    assert access.eligible(_USER, _USER, rows, "", ())
    for wrong in [[*rows, (0, 3, 2032127, "S-1-1-0")], rows[:-1], [*rows, rows[0]]]:
        assert not access.eligible(_USER, _USER, wrong, "", ())
    with pytest.raises(ValueError):
        access.cohort(record, "0" * 64)
    with pytest.raises(ValueError):
        access.cohort(dict(record, local=[_USER]), _ID)


def test_existing_cohort_requires_exact_local_group_and_two_retired_users():
    """The operator's legacy configuration cannot grant access to another host."""
    group = "S-1-5-21-11-22-33-2001"
    record = dict(
        uid=_USER,
        group=group,
        local=["S-1-5-21-11-22-33-1111", "S-1-5-21-11-22-33-1112"],
        retired=["S-1-5-21-44-55-66-1234", "S-1-5-21-44-55-66-1235"],
    )
    assert access.cohort(record, _ID) == record
    with pytest.raises(ValueError):
        access.cohort(dict(record, group="S-1-5-21-44-55-66-1000"), _ID)
    rows = [(0, 19, 2032127, sid) for sid in (_USER, *access.CORE_IDS)]
    rows.extend((0, 19, 1245631, sid) for sid in (group, *record["retired"]))
    assert access.eligible(_USER, _USER, rows, group, tuple(record["retired"]))
    assert not access.eligible(_USER, _USER, rows, "", ())
    assert not access.eligible(_USER, _USER, rows[:-1], group, tuple(record["retired"]))


@pytest.mark.parametrize("fault", ["none", "deny", "address", "wrong_birth", "lost"])
def test_retirement_spends_close_and_optional_response_once(fault):
    """No release after a lost close acknowledgement, even on a later valid reading."""
    actions = []

    def perform(*a, **kw):
        actions.append(a[1])
        if fault == "lost":
            raise TimeoutError
        return SimpleNamespace(sent=True)

    control = SimpleNamespace(close_window=perform, answer_owned_save_prompt_no=perform)
    gate = lifecycle.Retirement(control, lambda phase: fault != "deny", 42, 44, 99)

    def close():
        return gate.close_window(
            42,
            45 if fault == "address" else 44,
            "digest",
            set_digest="set",
            start_ticks=98 if fault == "wrong_birth" else 99,
        )

    def answer():
        return gate.answer_owned_save_prompt_no(
            42, 52, 44, "dialog", set_digest="set", start_ticks=99
        )

    with pytest.raises(Refused):
        answer()
    if fault == "none":
        assert close().sent
        assert answer().sent
    else:
        with pytest.raises((Refused, TimeoutError)):
            close()
    with pytest.raises(Refused):
        close()
    with pytest.raises(Refused):
        answer()
    assert actions == ([44, 52] if fault == "none" else [44] if fault == "lost" else [])


def test_sanitized_error_classification():
    """Never publish a runtime error, remote reply or arbitrary credential text."""
    assert native.failure(Refused("invalid_frame")) == "invalid_frame"
    assert native.failure(ValueError("private")) == "ValueError"
    assert native.failure(Refused("unexpected: private payload")) == "Refused"
