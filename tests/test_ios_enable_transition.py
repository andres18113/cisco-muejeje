"""SP-2 E15 and E16 regressions: one ignored entry must not decide a relay read.

E15 (`209ee68b`, attempt `b6e44628`) read the BR1 relay and then lost BR2:
`enable` was accepted, the prompt stayed `Router>` for the whole eight second
wait, and no `show` was dispatched. One entry had decided the action, so five
clients were blocked. E16 (`15049d03`, attempt `3640f68d`) lost the same read
one step earlier: Return never opened the BR2 console. These tests drive the production executor and relay
verifier through the paged terminal stub, starting from user EXEC.
"""

from __future__ import annotations

import json

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    ControlledIosExecutor,
    OperationalQueryId,
)
from tests.test_sp2_relay_helper_pager import (
    _COMMAND,
    _DEVICE,
    _INTERFACE,
    _PAGE_1,
    _PAGE_2,
    _AttributedPagedTerminal,
    _expectation,
    _runtime,
)


class _UserExecTerminal(_AttributedPagedTerminal):
    """Start at `>` and lose the first `lost` entries of `enable`."""

    def __init__(self, *, lost: int, refuses: bool = False) -> None:
        super().__init__([_PAGE_1, _PAGE_2], prompt=f"{_DEVICE}>", command=_COMMAND)
        self.lost = lost
        self.refuses = refuses
        self.enables = 0
        self.shows = 0

    def __call__(self, js: str, timeout: float) -> str:
        if 'enterCommand("enable")' in js:
            if "prompt_changed" in js and not self.prompt.endswith(">"):
                return '{"ok":false,"reason":"prompt_changed"}'
            self.enables += 1
            if self.refuses:
                return '{"ok":false,"reason":"pager_active"}'
            if self.enables > self.lost:
                self._become("#")
            return '{"ok":true}'
        if 'enterCommand("disable")' in js:
            self._become(">")
            return '{"ok":true}'
        if f"enterCommand({json.dumps(_COMMAND)})" in js:
            self.shows += 1
        return super().__call__(js, timeout)

    def _become(self, mark: str) -> None:
        self.prompt = self.final_tail = f"{_DEVICE}{mark}"
        self.output += f"\n{self.prompt}"


@pytest.mark.parametrize("lost", [0, 1, 2])
def test_a_relay_read_survives_a_lost_enable(lost):
    """RED at 209ee68b for every lost entry: the read ended undispatched."""
    terminal = _UserExecTerminal(lost=lost)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.enables == lost + 1
    assert terminal.shows == 1
    assert terminal.prompt.endswith(">")


def test_a_router_that_never_becomes_privileged_refuses_and_names_the_step():
    """The entries are bounded, nothing is dispatched, and the cause is kept."""
    terminal = _UserExecTerminal(lost=99)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert "executed=False" in row.message
    assert row.message.endswith("stage=privileged_exec_unavailable")
    assert terminal.enables == 3
    assert terminal.shows == 0


def test_a_refused_enable_is_not_entered_again_in_the_same_read():
    """An active pager would consume the entry, so a refusal ends that read."""
    terminal = _UserExecTerminal(lost=0, refuses=True)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert terminal.enables == 1
    assert terminal.shows == 0


_DIALOG = "Would you like to enter the initial configuration dialog? [yes/no]: "


class _FreshConsole(_UserExecTerminal):
    """Open at the setup dialog and ignore chosen entries, as E15 and E16 did.

    `ignored` counts how many `no`, Return and `enable` entries have no effect.
    A `no` entered anywhere but the dialog is recorded as a stray command.
    """

    def __init__(self, **ignored: int) -> None:
        super().__init__(lost=ignored.get("enable", 0))
        self.ignored = {"no": 0, "return": 0} | ignored
        self.stage = "dialog"
        self.stray = 0
        self.prompt, self.output = _DIALOG, _DIALOG

    def __call__(self, js: str, timeout: float) -> str:
        if 'enterCommand("no")' in js:
            if self.stage != "dialog":
                self.stray += 1
            elif not self._ignores("no"):
                self.stage = "waiting"
                self.prompt = ""
                self.output += "no\n\nPress RETURN to get started!\n"
            return '{"ok":true}'
        if 'enterCommand("")' in js:
            if self.stage == "waiting" and not self._ignores("return"):
                self.stage = "exec"
                self._become(">")
            return '{"ok":true}'
        return super().__call__(js, timeout)

    def _ignores(self, entry: str) -> bool:
        self.ignored[entry] -= 1
        return self.ignored[entry] >= 0


@pytest.mark.parametrize(
    "ignored",
    [
        {},
        {"no": 1},
        {"return": 1},
        {"return": 2},
        {"enable": 1},
        {"no": 1, "return": 1, "enable": 1},
    ],
    ids=str,
)
def test_a_relay_read_survives_an_ignored_entry_at_any_console_step(ignored):
    """RED at 15049d03 for an ignored `no` or Return: E16's stop."""
    terminal = _FreshConsole(**ignored)

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.VERIFIED, row.message
    assert terminal.shows == 1
    assert terminal.stray == 0


def test_a_console_that_never_opens_refuses_and_names_the_step():
    """The openings are bounded and nothing is dispatched."""
    terminal = _FreshConsole(**{"return": 99})

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert row.message.endswith("stage=session_not_ready")
    assert 99 - terminal.ignored["return"] == 3
    assert terminal.enables == terminal.shows == terminal.stray == 0


def test_an_attributed_wrong_helper_is_final():
    """A read that answered is never repeated in search of another answer."""
    terminal = _UserExecTerminal(lost=0)
    terminal.pages[0] = terminal.pages[0].replace("10.72.0.2", "10.72.0.99")

    row = _runtime(terminal)._verify_dhcp_relay(_expectation())

    assert row.status is ActionExecutionStatus.FAILED
    assert row.message == "relay_helper_differs"
    assert terminal.shows == 1


def test_the_query_budget_still_ends_the_transition():
    """A governed query ceiling is not extended by the added entries."""
    terminal = _UserExecTerminal(lost=99)
    now, calls = [0.0], []

    def rest(seconds: float) -> None:
        now[0] += seconds

    def answer(js: str, timeout: float) -> str:
        calls.append(js)
        rest(1.0)
        return terminal(js, timeout)

    result = ControlledIosExecutor(
        answer, clock=lambda: now[0], sleeper=rest, max_query_calls=6
    ).execute(
        _DEVICE, OperationalQueryId.SHOW_IP_INTERFACE_HELPER, interface=_INTERFACE
    )

    assert not result.executed
    assert result.failure_reason == "IOS query bridge-call ceiling exhausted."
    assert len(calls) == 6
    assert terminal.enables == 1
    assert terminal.shows == 0
