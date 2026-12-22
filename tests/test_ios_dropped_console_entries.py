"""SP-2 E15 to E17 regression: no dropped console entry decides a read.

Three LIVE runs lost the same BR2 relay read because its console dropped one
entry, and each run dropped a different one: `enable`, Return, then `show`. In
E17 (`54d7577a`, attempt `4337b37f`) the console printed something other than the
command and went idle, and the executor took that for the answer. These tests
drop every entry of the read in turn instead of the ones a run has shown.
"""

from __future__ import annotations

import itertools
import json

import pytest

import tests.test_e95_serial_orientation_pager_capture as pager_tests
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    _PROMPT_OR_MARKER_PIECES,
    _shows_overlapping_dispatches,
    command_is_unseen,
    parse_show_ip_interface_helpers,
)
from tests.test_ios_enable_transition import _FreshConsole, _UserExecTerminal
from tests.test_sp2_relay_helper_pager import (
    _COMMAND,
    _DEVICE,
    _PAGE_1,
    _expectation,
    _runtime,
)

_LOG = "\n%SYS-5-CONFIG_I: Configured from console by console\n\n"
#: `no`, Return, `enable`, `show`, the pager key and `disable`.
_ENTRIES = 6


class _DroppingConsole(_FreshConsole):
    """Acknowledge every entry and drop the chosen ones, as PT does."""

    def __init__(self, dropped=frozenset(), *, log="", late=0) -> None:
        super().__init__()
        self.dropped, self.log, self.late = dropped, log, late
        self.entries = 0
        self.held = None
        self.disable_dropped = False

    def __call__(self, js: str, timeout: float) -> str:
        if "owner_candidate_names" in js and _COMMAND not in self.output:
            return json.dumps({"found": True, "output": self.output})
        if "enterCommand(" not in js:
            self._release()
            return super().__call__(js, timeout)
        index, self.entries = self.entries, self.entries + 1
        shows = f"enterCommand({json.dumps(_COMMAND)})" in js
        if 'enterCommand("disable")' in js:
            self.disable_dropped = index in self.dropped
        if index not in self.dropped and not (shows and self.late):
            return super().__call__(js, timeout)
        before = self.output
        if shows and self.late:
            self.held = self.late
        if self.log and "--More--" not in self.output[-12:]:
            self.output += self.log + (self.prompt if self.log == _LOG else "")
        if shows:
            return json.dumps({"ok": True, "before": before})
        return '{"ok":true}'

    def _release(self) -> None:
        """Print a delayed command once its polls have passed."""
        if self.held is None:
            return
        self.held -= 1
        if self.held <= 0:
            self.held, self.late = None, 0
            self._emit_first_page()


@pytest.mark.parametrize(
    "noise", ["", _LOG, "\r\n"], ids=["silent", "log_line", "blank_line"]
)
@pytest.mark.parametrize("run", [1, 2], ids=["once", "twice"])
@pytest.mark.parametrize("first", range(_ENTRIES))
def test_a_relay_read_survives_any_dropped_entry(first, run, noise):
    """RED at 54d7577a for `show` and the pager key: E17's stop.

    An active pager gets no noise here; the tests below cover that case.
    """
    terminal = _DroppingConsole(frozenset(range(first, first + run)), log=noise)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.stray == 0
    # The answer is already complete when `disable` is entered, so a dropped one
    # leaves privileged mode behind; the next read accepts that mode.
    assert terminal.prompt.endswith("#" if terminal.disable_dropped else ">")


def test_the_clean_read_makes_exactly_the_covered_entries():
    """A new entry must join the sweep above instead of escaping it."""
    terminal = _DroppingConsole()

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED
    assert terminal.entries == _ENTRIES


def test_a_log_line_before_a_late_command_is_not_its_answer():
    """The read waits for its own command and does not send it again."""
    terminal = _DroppingConsole(log=_LOG, late=3)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.entries == _ENTRIES


def test_a_console_that_drops_everything_refuses_within_its_bounds():
    """Dropped commands never become evidence, and the record names the step."""
    terminal = _DroppingConsole(frozenset(range(3, 200)), log=_LOG)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert row.message.endswith("stage=command_not_seen")
    assert terminal.entries < 40


class _Scripted(_DroppingConsole):
    """Run one hook before each bridge call, to place an event exactly."""

    def __init__(self, hook, **kwargs) -> None:
        super().__init__(**kwargs)
        self.hook = hook
        self.queries_sent = 0
        self.keys = 0

    def __call__(self, js: str, timeout: float) -> str:
        if f"enterCommand({json.dumps(_COMMAND)})" in js:
            self.queries_sent += 1
        self.hook(self, js)
        if "String.fromCharCode(32)" in js:
            if '__expected="";' not in js and json.dumps(self.output) not in js:
                return '{"ok":false,"reason":"transcript_changed"}'
            self.keys += 1
        return super().__call__(js, timeout)

    def _advance(self) -> None:
        """Erase the marker only where Packet Tracer can: at the very end."""
        if not self.output.endswith(pager_tests._MORE):
            self.output += pager_tests._MORE
        super()._advance()


def test_a_late_first_answer_is_never_taken_for_an_unfinished_second():
    """Codex review: the first output arrived while the second was printing."""
    done = []

    def hook(terminal, js):
        if terminal.queries_sent == 2 and not done:
            if "owner_candidate_names" in js:
                # The second echo starts after the read had already gone idle.
                terminal.output += _COMMAND + "\n"
                done.append(True)
            elif "configuration_channel:o!==" in js and _PAGE_1 not in terminal.output:
                terminal.output += f"{_COMMAND}\n{_PAGE_1}{terminal.prompt}"

    terminal = _Scripted(hook, dropped=frozenset({3, 4, 5}))

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert done
    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.queries_sent == 3


def test_one_relay_read_never_sends_its_query_more_than_three_times():
    """Codex review: an outer repeat renewed the limit and sent five."""

    class _Withholding(_Scripted):
        """Drop every query and refuse privilege once after the second."""

        withheld = 0

        def __call__(self, js: str, timeout: float) -> str:
            if (
                'enterCommand("enable")' in js
                and self.queries_sent == 2
                and self.withheld < 3
            ):
                self.withheld += 1
                return '{"ok":true}'
            if f"enterCommand({json.dumps(_COMMAND)})" in js:
                self.dropped |= {self.entries}
            return super().__call__(js, timeout)

    terminal = _Withholding(lambda *_: None)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert terminal.queries_sent <= 3


def test_a_repeated_pager_key_needs_the_unchanged_transcript():
    """Codex review: a page that lands before the repeat made it skip one."""
    polls = []

    def hook(terminal, js):
        if "String.fromCharCode(32)" in js:
            polls.append(js)
            if len(polls) == 2:
                terminal._advance()

    terminal = _Scripted(hook, dropped=frozenset({4}))

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert len(polls) == 2
    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.keys == 1


@pytest.mark.parametrize(
    ("dropped", "sent"),
    [(frozenset(), 1), (frozenset({4}), 2)],
    ids=["key_delivered", "key_dropped"],
)
def test_a_log_line_at_the_pager_never_ends_the_read(dropped, sent):
    """Codex review: a lost key plus a log line left the capture unfinished.

    The changed transcript forbids another key, so the whole query is repeated.
    """
    logged = []

    def hook(terminal, js):
        if not logged and "String.fromCharCode(32)" in js:
            logged.append(True)
            terminal.output += _LOG

    terminal = _Scripted(hook, dropped=dropped)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert logged
    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.queries_sent == sent


def test_enable_is_not_repeated_into_a_password_prompt():
    """Codex review: the repeat answered an enable secret with `enable`."""

    class _Secret(_UserExecTerminal):
        def _become(self, mark: str) -> None:
            self.prompt = "Password:"
            self.output += "\nPassword:"

    terminal = _Secret(lost=0)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert terminal.enables == 1


@pytest.mark.parametrize(
    ("after", "unseen"),
    [
        ("R1#", True),
        ("R1#" + _LOG + "R1#", True),
        ("R1#\r\n", True),
        ("R1#show clock\n12:00\nR1#", False),
        ("R1#\n% Unknown text\nR1#", False),
        ("another console entirely", False),
    ],
    ids=[
        "unchanged",
        "log_line",
        "blank_line",
        "command",
        "other_text",
        "not_a_continuation",
    ],
)
def test_only_a_known_empty_addition_counts_as_unseen(after, unseen):
    """A transcript that cannot be continued stays with its own refusals."""
    assert command_is_unseen("R1#", after) is unseen


@pytest.mark.parametrize("rolled", [False, True], ids=["whole", "rolled"])
@pytest.mark.parametrize(
    "noise",
    [_LOG, _LOG.lstrip(), "\r\n", "", "\b" * 3 + "--More--" + _LOG.lstrip()],
    ids=["log_line", "same_line_log", "blank_line", "prompt_only", "partial_redraw"],
)
def test_a_redrawn_prompt_over_a_held_pager_is_not_the_last_page(noise, rolled):
    """Codex review: a lost key, a log line and a prompt hid a second helper."""
    redrawn = []

    def hook(terminal, js):
        if terminal.keys == 1 and not redrawn and "enterCommand(" not in js:
            redrawn.append(True)
            terminal.output += noise + "\n" * (not noise) + terminal.prompt
            if rolled:
                terminal.output = terminal.output[terminal.output.index(_COMMAND) :]

    terminal = _Scripted(hook, dropped=frozenset({4}))
    terminal.pages = [_PAGE_1, "  Helper address is 10.72.0.99\n" + terminal.pages[1]]

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert redrawn
    assert row.status is not ActionExecutionStatus.VERIFIED


class _HeldPager(_UserExecTerminal):
    """Start inside a foreign pager and lose the first cancellations."""

    def __init__(self, lost: int, noise: str = "") -> None:
        super().__init__(lost=0)
        self.noise = noise
        self.lost_cancels = lost
        self.cancels = 0
        self.output += "\nold output\n--More--"

    def __call__(self, js: str, timeout: float) -> str:
        if "String.fromCharCode(3)" in js:
            if '__expected="";' not in js and json.dumps(self.output) not in js:
                return '{"ok":false,"reason":"transcript_changed"}'
            self.cancels += 1
            self.output += (
                f"\n{self.prompt}" if self.cancels > self.lost_cancels else self.noise
            )
            return '{"ok":true}'
        return super().__call__(js, timeout)


@pytest.mark.parametrize(
    "noise", ["", _LOG, "\r\n"], ids=["silent", "log_line", "blank_line"]
)
@pytest.mark.parametrize("lost", [0, 1, 2])
def test_a_relay_read_survives_a_lost_pager_cancellation(lost, noise):
    """Codex review: one lost Ctrl+C ended the read before its query."""
    terminal = _HeldPager(lost, noise)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.cancels == lost + 1


def test_a_password_prompt_that_appears_late_receives_no_enable():
    """Codex review: the prompt changed between the check and the entry."""

    class _LateSecret(_UserExecTerminal):
        def __call__(self, js: str, timeout: float) -> str:
            if 'enterCommand("enable")' in js and self.enables == 1:
                self.prompt = "Password:"
                self.output += "\nPassword:"
            return super().__call__(js, timeout)

    terminal = _LateSecret(lost=1)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert terminal.enables == 1


@pytest.mark.parametrize(
    ("line", "overlap"),
    [
        (f"  Description: For port stats run {_COMMAND}", False),
        (f"R1#{_COMMAND}", True),
        (_COMMAND, True),
        (_COMMAND[1:], True),
    ],
    ids=["description", "prompt_echo", "bare_echo", "clipped_echo"],
)
def test_only_an_echo_line_counts_as_a_second_dispatch(line, overlap):
    """Codex review: a description quoting the command refused valid output."""
    window = f"{_COMMAND}\n{line}\nR1#"

    assert _shows_overlapping_dispatches(window, _COMMAND) is overlap


def test_a_page_held_after_real_progress_is_not_the_end_either():
    """A later pager under a log line and a prompt still hides its next page."""
    redrawn = []

    def hook(terminal, js):
        if terminal.keys == 2 and not redrawn and "enterCommand(" not in js:
            redrawn.append(True)
            terminal.output += _LOG + terminal.prompt

    terminal = _Scripted(hook, dropped=frozenset({5}))
    last = "  Helper address is 10.72.0.99\n" + terminal.pages[1]
    terminal.pages = [_PAGE_1, "  Proxy ARP is enabled\n", last]

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert redrawn
    assert row.status is not ActionExecutionStatus.VERIFIED


def test_a_lost_cancellation_under_a_redrawn_prompt_is_repeated():
    """Codex review: the pager is held while `getPrompt()` is still empty."""

    class _EmptyPrompt(_HeldPager):
        def _state(self) -> str:
            state = json.loads(super()._state())
            if self.cancels <= self.lost_cancels:
                state["prompt"] = ""
            return json.dumps(state)

    terminal = _EmptyPrompt(1, _LOG + f"{_UserExecTerminal(lost=0).prompt}")

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.cancels == 2


def test_a_cancellation_that_lands_after_its_wait_is_accepted():
    """Codex review: the reading that proved the late success was refused."""
    terminal = _HeldPager(1)
    executor = _runtime(terminal)._ios
    waited = []

    def expired(_name, _predicate):
        waited.append(True)
        terminal.output += f"\n{terminal.prompt}"
        return False

    executor._wait_for = expired
    held = terminal.output

    assert executor._cancel_pager(json.dumps(_DEVICE), held)
    assert (len(waited), terminal.cancels) == (1, 1)


_NOISES = (_LOG, _LOG.lstrip(), "\r\n", "REDRAW", "PROMPT")


@pytest.mark.parametrize("partial", [False, True], ids=["whole", "rolled"])
@pytest.mark.parametrize("second", ["10.72.0.99", ""], ids=["conflict", "same"])
@pytest.mark.parametrize("moment", ["poll", "attribution", "first_key", "lost_key"])
@pytest.mark.parametrize("marker", ["--More--", " --More-- "], ids=["bare", "native"])
def test_no_noise_over_a_held_pager_hides_the_next_page(
    second, partial, moment, marker, monkeypatch
):
    """Sweep every sequence of up to three noises instead of chosen examples.

    The noise lands before the first reading of the page, between that reading
    and its attribution, right before the first continuation key, or after a
    lost one. Packet Tracer 9.0.1 pads its marker with display spaces.
    """
    monkeypatch.setattr(pager_tests, "_MORE", marker)
    redraw = "\b" * 3 + marker
    outcomes = {}
    sequences = [
        item for size in range(1, 4) for item in itertools.product(_NOISES, repeat=size)
    ]
    for sequence in sequences:
        done = []

        def hook(terminal, js, sequence=sequence, done=done):
            if done or terminal.queries_sent == 0:
                return
            if ("String.fromCharCode(32)" in js) is not (moment == "first_key"):
                return
            if "enterCommand(" in js and moment != "first_key":
                return
            if {
                "poll": True,
                "first_key": True,
                "attribution": "owner_candidate_names" in js,
                "lost_key": terminal.keys == 1,
            }[moment]:
                done.append(True)
                for noise in sequence:
                    if noise == "PROMPT":
                        noise = terminal.prompt
                    elif noise == "REDRAW":
                        # A redraw erases only its own marker, never a prompt.
                        held = terminal.output.endswith(marker)
                        noise = redraw if held else marker
                    terminal.output += noise
                if partial:
                    start = terminal.output.index(_COMMAND)
                    terminal.output = terminal.output[start:]

        terminal = _Scripted(
            hook, dropped=frozenset({4} if moment == "lost_key" else ())
        )
        if second:
            hidden = f"  Helper address is {second}\n"
            terminal.pages = [_PAGE_1, hidden + terminal.pages[1]]
        row = _runtime(terminal)._verify_dhcp_relay(_expectation())
        assert done
        outcomes[sequence] = row.status

    verified = {
        item
        for item, status in outcomes.items()
        if status is ActionExecutionStatus.VERIFIED
    }
    assert len(outcomes) == 155
    # Losing the whole baseline before the first reading is never attributable.
    recovers = not second and not (partial and moment in {"poll", "attribution"})
    assert verified == (set(sequences) if recovers else set())


def test_a_banner_row_is_judged_in_linear_time():
    """A long near-miss must not make the leftover pattern backtrack."""
    row = "#" * 5000 + "x"

    assert _PROMPT_OR_MARKER_PIECES.fullmatch(row) is None
    assert _PROMPT_OR_MARKER_PIECES.sub("", row) == "x"


@pytest.mark.parametrize("blank_prompt", [False, True], ids=["prompt", "no_prompt"])
@pytest.mark.parametrize("marker", ["--More--", " --More-- "], ids=["bare", "native"])
def test_no_erasure_length_or_blank_prompt_hides_a_second_helper(
    marker, blank_prompt, monkeypatch
):
    """Codex review: a lone `-` or an unread prompt still hid the address."""
    monkeypatch.setattr(pager_tests, "_MORE", marker)

    class _Blank(_Scripted):
        def _state(self) -> str:
            state = json.loads(super()._state())
            if blank_prompt and self.keys:
                state["prompt"] = ""
            return json.dumps(state)

    noises = ["\b" * size + marker for size in range(1, len(marker) + 1)]
    for noise in [*noises, _LOG + _UserExecTerminal(lost=0).prompt[:-1] + "#"]:
        done = []

        def hook(terminal, js, noise=noise, done=done):
            if not done and "String.fromCharCode(32)" in js:
                done.append(True)
                terminal.output += noise

        terminal = _Blank(hook)
        hidden = "  Helper address is 10.72.0.99\n"
        terminal.pages = [_PAGE_1, hidden + terminal.pages[1]]

        row = _runtime(terminal)._verify_dhcp_relay(_expectation())

        assert done
        assert row.status is not ActionExecutionStatus.VERIFIED, repr(noise)


@pytest.mark.parametrize("exact", [False, True])
@pytest.mark.parametrize("leftover", ["-", " --", "--Mor", "R1#", "%SYS text", "x"])
def test_a_helper_that_is_not_on_its_own_row_makes_the_answer_unreadable(
    leftover, exact
):
    """The parser refuses what it cannot read instead of leaving it out."""
    page = _PAGE_1 + f"{leftover}  Helper address is 10.72.0.99\n"

    assert parse_show_ip_interface_helpers(_PAGE_1, require_exact_section=exact)
    assert parse_show_ip_interface_helpers(page, require_exact_section=exact) is None
