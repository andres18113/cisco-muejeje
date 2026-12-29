"""What a later retirement command may do after an earlier one (S30).

One episode sends at most one close, and only the command that sent it answers
its save prompt. A later command of the operator records what it sees. It may
send the close only when every earlier command proves that it sent none.
"""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from packet_tracer_mcp.adapters.cli import sp2_registered_authority
from packet_tracer_mcp.infrastructure.persistence import campaign_coordination
from tests.test_server_pt_dhcp_autonomy_campaign import (
    DOCUMENT,
    LOG,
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

PROMPT = _window(
    5555,
    "Exit -- Cisco Packet Tracer",
    owner=DOCUMENT.handle,
    class_name="Qt687QWindowIcon",
)
HINT = _window(6666, "Hint", owner=DOCUMENT.handle, class_name="Qt687QWindowIcon")
#: The windows that a later command finds; `None` is a process that has gone.
STATES = {
    "prompt_open": (replace(DOCUMENT, enabled=False), LOG, PROMPT),
    "prompt_gone": (DOCUMENT, LOG),
    "document_only": (DOCUMENT,),
    "other_window": (DOCUMENT, LOG, HINT),
    "other_dialog": (replace(DOCUMENT, enabled=False), LOG, HINT),
    "no_window": (),
    "process_gone": None,
}
UNTOUCHED = ("window_set_changed", "dialog_identity_changed", "prompt_text_changed")
#: First commands that sent the close, or that cannot prove that they did not.
MAY_HAVE_CLOSED = (
    *UNTOUCHED,
    "answer_error",
    "answer_sent",
    "no_prompt",
    "close_error",
    "interrupted",
)
#: First commands whose record proves that no close was sent.
SENT_NOTHING = ("close_refused", "windows_refused")


class _Clock(datetime):
    """Share one simulated timeline across opening, reservation and retirement."""

    shift = 0
    epoch = datetime(2026, 12, 26, tzinfo=UTC)

    @classmethod
    def now(cls, tz=None):
        now = cls.epoch + timedelta(seconds=cls.shift)
        return now.astimezone(tz) if tz else now.astimezone().replace(tzinfo=None)


class _OwnedOS(_FakeOS):
    """One owned process whose first command ends in a scripted way."""

    def __init__(self, launch, first):
        super().__init__()
        self.launch, self.first, self.later = launch, first, False
        self.incarnation = launch["process_incarnation"]
        self.census_ticks = commissioning.incarnation_ticks(self.incarnation)
        self.answered = []
        if first == "close_error":
            self.close_error = "helper_timeout"
        if first == "close_refused":
            self.close_refusal = "window_set_changed"
        if first == "windows_refused":
            self.windows_of[PID] = [DOCUMENT, LOG, HINT]

    def _rows(self):
        if not self.present:
            return ()
        command = self.launch["observed_command_line"]
        path = self.launch["process_path"]
        return (_process_row(PID, 4, self.census_ticks, command, path),)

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
        self.on_close = "stay" if self.first == "no_prompt" else "modal"
        result = super().close_window(*arguments, **options)
        if result.sent and self.on_close == "modal":
            self.windows_of[PID][-1] = PROMPT
        return result

    def answer_owned_save_prompt_no(self, pid, handle, *_arguments, **_options):
        self.answered.append(self.later)
        if self.later or self.first in SENT_NOTHING:
            self.present = False
            return SavePromptResponse(pid, handle, sent=True, button="No")
        if self.first == "interrupted":
            raise KeyboardInterrupt
        if self.first == "answer_error":
            return SavePromptResponse(pid, handle, error="helper_timeout")
        if self.first == "answer_sent":
            return SavePromptResponse(pid, handle, sent=True, button="No")
        return SavePromptResponse(pid, handle, refusal=self.first)

    def show(self, state):
        """Set what the next command finds, with every helper working."""
        self.later, self.close_error, self.close_refusal = True, "", ""
        self.present = STATES[state] is not None
        self.windows_of[PID] = list(STATES[state] or ())


@pytest.fixture
def lab(tmp_path, future_review, monkeypatch, capsys):  # noqa: F811
    """Return a runner of retirement commands on one launched episode."""
    for module in (commissioning, campaign_coordination, sp2_registered_authority):
        monkeypatch.setattr(module, "datetime", _Clock)
    assert _open(tmp_path, 1) == 0
    # The fixture places birth one microsecond after reservation. Observe it
    # later even when both Python calls happen on the same host clock tick.
    monkeypatch.setattr(_Clock, "shift", 1)
    with monkeypatch.context() as setup:
        assert _record_launch(tmp_path, 1, future_review, setup) == 0
    attempt = policy.attempt_id_for(1)
    store = commissioning.ServerPtCommissioningStore(tmp_path, policy.CAMPAIGN_ID)
    monkeypatch.setattr(commissioning, "_RETIREMENT_ISOLATION", _Isolated)
    monkeypatch.setattr(commissioning, "_RETIREMENT_COORDINATOR", lambda: future_review)
    monkeypatch.setattr(commissioning, "_MAILBOX_DIR", lambda: tmp_path / "mailbox")
    monkeypatch.setattr(commissioning, "RETIREMENT_GRACE_SECONDS", 0.01)
    monkeypatch.setattr(commissioning, "RETIREMENT_HELPER_WAIT_SECONDS", 0.01)
    monkeypatch.setattr(commissioning, "_retirement_sleep", lambda _: None)

    def start(first):
        system = _OwnedOS(store.load_process_launch(attempt), first)
        monkeypatch.setattr(commissioning, "_PROCESS_CONTROL", system)

        def command(number):
            monkeypatch.setattr(_Clock, "shift", 2 + 100 * number)
            capsys.readouterr()
            try:
                code = commissioning._retire(tmp_path, attempt, SP2_REGISTERED_CAMPAIGN)
            except KeyboardInterrupt:
                return "interrupted", {}
            return code, json.loads(capsys.readouterr().out.splitlines()[-1])

        return system, command

    return start


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("first", MAY_HAVE_CLOSED)
def test_a_later_command_only_observes_once_a_close_may_have_been_sent(
    lab, first, state
):
    """No window state makes a later command close, answer or force."""
    system, command = lab(first)
    code, _ = command(0)
    assert code == ("interrupted" if first == "interrupted" else 2)
    assert len(system.posted) == 1
    answers = len(system.answered)
    # The third command follows one that sent nothing, and is bound all the same.
    for number in (1, 2):
        system.show(state)
        system.calls.clear()
        code, output = command(number)
        assert code == 2
        assert set(system.calls) <= {"observe", "windows"}
        assert (len(system.posted), len(system.answered)) == (1, answers)
        assert output["requested"] is False
        assert "attempt_unrecorded" not in output
        if state == "process_gone":
            assert output["refusal"] == ["process_absent"]
            continue
        assert "earlier_close_sent_or_unknown" in output["refusal"]
        seen = output["window_census_before"]["windows"]
        assert len(seen) == len(STATES[state])


@pytest.mark.parametrize("state", ["prompt_gone", "document_only"])
@pytest.mark.parametrize("first", SENT_NOTHING)
def test_a_later_command_retires_after_one_that_sent_nothing(lab, first, state):
    """A refusal that proves that no close was sent never costs the retirement."""
    system, command = lab(first)
    assert command(0)[0] == 2
    assert (system.posted, system.answered) == ([], [])
    system.show(state)
    code, output = command(1)
    assert code == 0, output
    assert output["outcome"] == "exited_before_setup"
    assert (len(system.posted), system.answered) == (1, [True])


def test_an_unreadable_retirement_history_sends_nothing(lab, monkeypatch):
    """Earlier commands that cannot be read prove nothing."""
    system, command = lab("close_refused")
    assert command(0)[0] == 2
    system.show("prompt_gone")

    def unreadable(_store, _attempt_id):
        raise ValueError("retirement history archive is unverified")

    monkeypatch.setattr(
        commissioning.ServerPtCommissioningStore, "retirement_attempts", unreadable
    )
    code, output = command(1)
    assert code == 2
    assert output["refusal"] == ["retirement_history_unverified:ValueError"]
    assert (system.posted, system.answered) == ([], [])


def test_clock_before_process_birth_never_posts_close(lab):
    """A command earlier than the simulated process birth has no authority."""
    system, command = lab("no_prompt")
    code, output = command(-1)
    assert code == 2
    assert (system.posted, system.answered) == ([], [])
    assert output["reason"] == "retirement_unestablished:ValueError"
