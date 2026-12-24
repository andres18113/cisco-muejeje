"""What a second retirement command may do after the first left a prompt open (S30).

A second command is a separate act of the operator. It never sends another close,
and it may answer the prompt only when the record of the first one proves that
nothing was clicked.
"""

import json
from dataclasses import replace

import pytest

from tests.test_server_pt_dhcp_autonomy_campaign import (
    DOCUMENT,
    PID,
    SavePromptResponse,
    _FakeOS,
    _Isolated,
    _window,
)
from tests.test_server_pt_fastloop_retirement import _process_row
from tests.test_sp2_registered_authority import (
    SP2_REGISTERED_CAMPAIGN,
    _open,
    _record_launch,
    commissioning,
    future_review,  # noqa: F401
    policy,
)

UNTOUCHED = ("window_set_changed", "dialog_identity_changed", "prompt_text_changed")


class _PromptOS(_FakeOS):
    """One owned process whose save prompt gets a scripted first answer."""

    def __init__(self, launch, first):
        super().__init__()
        self.launch, self.first = launch, first
        self.incarnation = launch["process_incarnation"]
        self.census_ticks = commissioning.incarnation_ticks(self.incarnation)
        self.on_close = "modal"
        self.closed, self.asked, self.second = 0, [], False

    def _rows(self):
        command, path = (
            self.launch["observed_command_line"],
            self.launch["process_path"],
        )
        row = _process_row(PID, 4, self.census_ticks, command, path)
        return (row,) if self.present else ()

    def observe(self, pid):
        row = super().observe(pid)
        if not self.present:
            return row
        return replace(
            row,
            process_path=self.launch["process_path"],
            command_line=self.launch["observed_command_line"],
        )

    def close_window(self, *arguments, **options):
        result = super().close_window(*arguments, **options)
        self.closed += 1
        self.windows_of[PID][-1] = _window(
            5555,
            "Exit -- Cisco Packet Tracer",
            owner=DOCUMENT.handle,
            class_name="Qt687QWindowIcon",
        )
        return result

    def answer_owned_save_prompt_no(self, pid, handle, *_arguments, **_options):
        self.asked.append(self.second)
        if self.second:
            self.present = False
            return SavePromptResponse(pid, handle, sent=True, button="No")
        if self.first in UNTOUCHED:
            return SavePromptResponse(pid, handle, refusal=self.first)
        if self.first == "error":
            return SavePromptResponse(pid, handle, error="helper_timeout")
        return SavePromptResponse(pid, handle, sent=True, button="No")


@pytest.mark.parametrize("first", [*UNTOUCHED, "error", "sent"])
def test_a_second_command_answers_only_a_prompt_that_nobody_clicked(
    tmp_path,
    future_review,  # noqa: F811
    monkeypatch,
    capsys,
    first,
):
    """A click or an unknown answer is never followed by another one."""
    assert _open(tmp_path, 1) == 0
    with monkeypatch.context() as setup:
        assert _record_launch(tmp_path, 1, future_review, setup) == 0
    attempt = policy.attempt_id_for(1)
    store = commissioning.ServerPtCommissioningStore(tmp_path, policy.CAMPAIGN_ID)
    system = _PromptOS(store.load_process_launch(attempt), first)
    monkeypatch.setattr(commissioning, "_PROCESS_CONTROL", system)
    monkeypatch.setattr(commissioning, "_RETIREMENT_ISOLATION", _Isolated)
    monkeypatch.setattr(commissioning, "_RETIREMENT_COORDINATOR", lambda: future_review)
    monkeypatch.setattr(commissioning, "_MAILBOX_DIR", lambda: tmp_path / "mailbox")
    monkeypatch.setattr(commissioning, "RETIREMENT_GRACE_SECONDS", 0.01)
    monkeypatch.setattr(commissioning, "RETIREMENT_HELPER_WAIT_SECONDS", 0.01)
    monkeypatch.setattr(commissioning, "_retirement_sleep", lambda _: None)
    codes = []
    for second in (False, True):
        system.second = second
        codes.append(commissioning._retire(tmp_path, attempt, SP2_REGISTERED_CAMPAIGN))
    capsys.readouterr()
    assert system.closed == 1
    assert system.asked.count(True) == (first in UNTOUCHED)
    assert codes == [2, 0 if first in UNTOUCHED else 2]
    kept = store.retirement_attempts(attempt)[0]["save_prompt_response"]
    assert first in json.dumps(kept) or kept["sent"] is (first == "sent")
