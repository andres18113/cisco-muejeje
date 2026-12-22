"""SP-2 E15 to E17 regression: no dropped console entry decides a read.

Three LIVE runs lost the same BR2 relay read because its console dropped one
entry, and each run dropped a different one: `enable`, Return, then `show`. In
E17 (`54d7577a`, attempt `4337b37f`) the console printed something other than the
command and went idle, and the executor took that for the answer. These tests
drop every entry of the read in turn instead of the ones a run has shown.
"""

from __future__ import annotations

import json

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import command_is_unseen
from tests.test_ios_enable_transition import _FreshConsole
from tests.test_sp2_relay_helper_pager import _COMMAND, _expectation, _runtime

_LOG = "\n%SYS-5-CONFIG_I: Configured from console by console\n\n"
#: `no`, Return, `enable`, `show`, the pager key and `disable`.
_ENTRIES = 6


class _DroppingConsole(_FreshConsole):
    """Acknowledge every entry and drop the chosen ones, as PT does."""

    def __init__(self, dropped=frozenset(), *, log=False, late=0) -> None:
        super().__init__()
        self.dropped, self.log, self.late = dropped, log, late
        self.entries = 0
        self.held = None

    def __call__(self, js: str, timeout: float) -> str:
        if "owner_candidate_names" in js and _COMMAND not in self.output:
            return json.dumps({"found": True, "output": self.output})
        if "enterCommand(" not in js:
            self._release()
            return super().__call__(js, timeout)
        index, self.entries = self.entries, self.entries + 1
        shows = f"enterCommand({json.dumps(_COMMAND)})" in js
        if index not in self.dropped and not (shows and self.late):
            return super().__call__(js, timeout)
        before = self.output
        if shows and self.late:
            self.held = self.late
        if self.log and "--More--" not in self.output[-12:]:
            self.output += _LOG + self.prompt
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


@pytest.mark.parametrize("log", [False, True], ids=["silent", "log_line"])
@pytest.mark.parametrize("run", [1, 2], ids=["once", "twice"])
@pytest.mark.parametrize("first", range(_ENTRIES))
def test_a_relay_read_survives_any_dropped_entry(first, run, log):
    """RED at 54d7577a for `show` and the pager key: E17's stop."""
    terminal = _DroppingConsole(frozenset(range(first, first + run)), log=log)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.stray == 0


def test_the_clean_read_makes_exactly_the_covered_entries():
    """A new entry must join the sweep above instead of escaping it."""
    terminal = _DroppingConsole()

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED
    assert terminal.entries == _ENTRIES


def test_a_log_line_before_a_late_command_is_not_its_answer():
    """The read waits for its own command and does not send it again."""
    terminal = _DroppingConsole(log=True, late=3)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.entries == _ENTRIES


def test_a_console_that_drops_everything_refuses_within_its_bounds():
    """Dropped commands never become evidence, and the record names the step."""
    terminal = _DroppingConsole(frozenset(range(3, 200)), log=True)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert row.message.endswith("stage=command_not_seen")
    assert terminal.entries < 40


@pytest.mark.parametrize(
    ("after", "unseen"),
    [
        ("R1#", True),
        ("R1#" + _LOG + "R1#", True),
        ("R1#show clock\n12:00\nR1#", False),
        ("R1#\n% Unknown text\nR1#", False),
        ("another console entirely", False),
    ],
    ids=["unchanged", "log_line", "command", "other_text", "not_a_continuation"],
)
def test_only_a_known_empty_addition_counts_as_unseen(after, unseen):
    """A transcript that cannot be continued stays with its own refusals."""
    assert command_is_unseen("R1#", after) is unseen
