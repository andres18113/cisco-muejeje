"""Replay the 30 native controller readings recorded in CP03, including refusals."""

import hashlib
import json
from pathlib import Path

import pytest

from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    OperationalQueryId,
    PagerContinuation,
    parse_serial_controller,
)
from tests.test_e95_serial_orientation_pager_capture import _executor, _PagedTerminal

_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures/sp4_cp03_serial.json").read_bytes()
)
_MARKER = _FIXTURE["pager"]
_SERIAL = OperationalQueryId.SHOW_CONTROLLERS_SERIAL
_PROMPT = "Router#"


def _windows(endpoint):
    """Reconstruct only the cumulative, byte-identical windows captured by CP03."""
    prefix = endpoint["header"]
    windows = []
    for page in _FIXTURE["pages"]:
        prefix += "".join(page)
        windows.append(prefix + _MARKER)
    for prompts in _FIXTURE["prompt_windows"]:
        prefix += prompts
        windows.append(prefix)
    return windows


def test_compact_fixture_reproduces_the_native_cp03_records():
    """Pin stages[0].serial_orientation.pager_failures from both native archives."""
    rows = [
        dict(
            device_name=e["device_name"],
            interface=e["interface"],
            pages_captured=3,
            windows=_windows(e),
        )
        for e in _FIXTURE["endpoints"]
    ]
    assert hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest() == (
        "9373430f580adfbfd613ac5907059eee218582d5fd9d497dd317762d761b0bac"
    )


class _Replay(_PagedTerminal):
    """Deliver each controller page after its space and the last redraw on a poll."""

    def __init__(self, windows, *, poll_prompt=_PROMPT):
        super().__init__(windows, command=windows[0].splitlines()[0])
        self.poll_prompt = poll_prompt

    def _emit_first_page(self):
        self.index = 0
        self.output = _PROMPT + self.pages[0]

    def _advance(self):
        if self.index < 3:
            self.index += 1
            self.output = _PROMPT + self.pages[self.index]
        if self.index == 3:
            self.prompt = self.poll_prompt

    def _state(self):
        state = super()._state()
        if self.index == 3 and self.cancels == 0:
            self.index = 4
            self.output = _PROMPT + self.pages[4]
        return state


@pytest.mark.parametrize(
    "endpoint",
    _FIXTURE["endpoints"],
    ids=lambda e: e["device_name"] + "-" + e["interface"],
)
def test_registered_controller_recognizes_cp03_completion(endpoint):
    """The observed footer and exact prompt transition close one registered read."""
    terminal = _Replay(_windows(endpoint))
    result = _executor(terminal, step=0.1).execute(
        endpoint["device_name"], _SERIAL, interface=endpoint["interface"]
    )
    assert result.executed and result.fresh_output_observed
    assert result.output_complete and not result.truncated_by_pager, (
        result.failure_reason
    )
    assert result.pager_continuation == PagerContinuation.COMPLETED.value
    assert result.pager_pages_captured == 4
    assert terminal.advances == 3 and terminal.cancels == 0
    assert result.dispatch_attempts == 1
    assert result.output.count("0 aborted short frames") == 1
    assert "--More--" not in result.output
    parsed = parse_serial_controller(result.output)
    assert parsed is not None and parsed.interface == endpoint["interface"]
    dce = "DCE V.35" in endpoint["header"]
    assert parsed.endpoint_role == ("dce" if dce else "dte")
    assert parsed.clock_rate_bps == (2_000_000 if dce else None)


@pytest.mark.parametrize(
    "tail",
    [
        "",
        "\n",
        "\nRouter#",
        "\nRouter#\nRouter#\nRouter#",
        "\nRouter#\nRouter#\nRouter#\nRouter#",
        "\nSwitch#\nRouter#",
        "\nRouter#\nSwitch#",
        "\nRouter>\nRouter>",
        "\n%LINK-3-UPDOWN: interrupted\nRouter#\nRouter#",
        _MARKER,
        _MARKER + "\nRouter#\nRouter#",
    ],
)
def test_prompt_or_marker_alone_never_closes_the_controller(tail):
    """Held, absent, incomplete, inconsistent and ambiguous responses stay denied."""
    endpoint = _FIXTURE["endpoints"][0]
    windows = _windows(endpoint)
    windows[3:] = [windows[2].removesuffix(_MARKER) + tail] * 2
    _refused(endpoint, windows)


@pytest.mark.parametrize("prompt", ["", "Router>", "Switch#"])
def test_controller_needs_the_original_session_prompt(prompt):
    """The terminal's attributed prompt must agree with the captured echo."""
    endpoint = _FIXTURE["endpoints"][0]
    _refused(endpoint, _windows(endpoint), prompt=prompt)


@pytest.mark.parametrize(
    "footer",
    [
        "",
        "0 aborted short frame",
        "0 aborted short frames extra",
        "1 aborted short frames",
    ],
)
def test_controller_needs_the_complete_measured_footer(footer):
    """Earlier DCE evidence alone cannot decide whether the last page was complete."""
    endpoint = _FIXTURE["endpoints"][0]
    windows = [w.replace("0 aborted short frames", footer) for w in _windows(endpoint)]
    _refused(endpoint, windows)


def test_controller_cannot_drop_earlier_text_on_the_last_redraw():
    """A changed prefix makes the final prompt transition unattributable."""
    endpoint = _FIXTURE["endpoints"][0]
    windows = _windows(endpoint)
    windows[3:] = [
        w.replace("Hardware is PowerQUICC MPC860\n", "") for w in windows[3:]
    ]
    _refused(endpoint, windows)


def test_controller_completion_does_not_apply_to_other_paged_queries():
    """An identical terminal suffix must not complete a registered trunk read."""
    endpoint = _FIXTURE["endpoints"][0]
    command = endpoint["header"].splitlines()[0]
    windows = [w.replace(command, "show interfaces trunk") for w in _windows(endpoint)]
    _refused(endpoint, windows, query=OperationalQueryId.SHOW_INTERFACES_TRUNK)


def _refused(endpoint, windows, *, prompt=_PROMPT, query=_SERIAL):
    terminal = _Replay(windows, poll_prompt=prompt)
    args = {"interface": endpoint["interface"]} if query is _SERIAL else {}
    result = _executor(terminal, step=0.1).execute(
        endpoint["device_name"], query, **args
    )
    if windows[2] != windows[3]:
        assert terminal.advances == 3
    assert not result.output_complete
    assert result.truncated_by_pager
    assert result.pager_continuation == PagerContinuation.FAILED.value
    assert result.dispatch_attempts == 1
