"""Preserve failed CP-SCALE controller readings without changing the IOS decision.

CP02 retained the three-page denial, but no raw response. The held redraw
below is a synthetic fault that produces that denial, not a native transcript.
"""

import json
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters.cli.cp_scale_live import build_stage_executor
from packet_tracer_mcp.application.use_cases.observe_serial_orientation import (
    SerialOrientationObserver,
)
from packet_tracer_mcp.infrastructure.execution import serial_orientation_runtime
from tests.test_e95_serial_orientation_observer import _manifest, _topology
from tests.test_e95_serial_orientation_pager_capture import (
    _COMMAND,
    _MORE,
    _dce_pages,
    _dte_pages,
    _executor,
    _PagedTerminal,
)


def _observe(failed, topology, manifest, *, record):
    terminals = {}
    for name, pages in (("MCP-R1", _dce_pages()), ("MCP-R2", _dte_pages())):
        if name in failed:
            pages[1] += "enable secret 0 fixture-token\n"
            pages.append(f"{_MORE}\n%LINK-3-UPDOWN: {name} redraw\n")
        else:
            pages.append(f"Last controller register for {name}\n")
        terminal = _PagedTerminal(pages)
        terminal.output = f"Router#{_COMMAND}\nold-response\nRouter#"
        terminals[name] = terminal

    def send(script, timeout):
        (name,) = [name for name in terminals if json.dumps(name) in script]
        return terminals[name](script, timeout)

    if record:
        # Exercise the actual CP observation adapter and the serialization
        # used for both progress and immutable precleanup records.
        adapter = build_stage_executor(
            physical=None,
            configuration_runtime=None,
            control_runtime=None,
            voice_runtime=None,
            transport=SimpleNamespace(send_and_wait=send),
            packet_tracer_version="9.0.1.0858",
            capture_serial_failures=True,
        ).observations
        result = adapter.serial_orientation(
            SimpleNamespace(topology=topology), manifest, None, None
        )
    else:
        runtime = serial_orientation_runtime.PacketTracerSerialOrientationRuntime(send)
        result = SerialOrientationObserver(runtime).observe(topology, manifest)
    return result.model_dump(mode="json"), {k: t.sent for k, t in terminals.items()}


@pytest.mark.parametrize("failed", [(), ("MCP-R1",), ("MCP-R2",), ("MCP-R1", "MCP-R2")])
def test_cp_serial_denial_preserves_the_held_redraw_and_never_changes_the_result(
    monkeypatch, failed
):
    """Record exactly the failed endpoints, with no extra terminal interactions."""
    monkeypatch.setattr(serial_orientation_runtime, "ControlledIosExecutor", _executor)
    topology = _topology()
    manifest = _manifest(topology)
    baseline, original_calls = _observe(failed, topology, manifest, record=False)
    recorded, calls = _observe(failed, topology, manifest, record=True)
    assert calls == original_calls
    if not failed:
        assert baseline["status"] == "verified"
        assert [o["pages_captured"] for o in baseline["observations"]] == [4, 4]
        assert recorded == baseline
        return
    assert recorded["status"] == "failed"
    assert recorded["oriented_manifest"] is None
    for row in recorded["observations"]:
        if row["device_name"] in failed:
            assert row["fresh_evidence"] and row["executed"]
            assert row["pages_captured"] == 3 and row["pagination"] == "failed"
            assert row["truncated"] and not row["complete"] and not row["observed"]
            assert row["orientation"] == "unresolved"
            assert "semantic page progress" in row["message"]
    raw = json.dumps(recorded)
    assert "fixture-token" not in raw and "old-response" not in raw
    failures = recorded.pop("pager_failures")
    assert recorded == baseline
    assert sorted(f["device_name"] for f in failures) == list(failed)
    for failure in failures:
        name = failure["device_name"]
        assert failure["interface"] == "Serial0/0/0" and failure["pages_captured"] == 3
        windows = failure["windows"]
        assert _COMMAND in windows[0]
        assert "SCC Registers:" in "\n".join(windows)
        assert "Interrupt Registers:" in "\n".join(windows)
        assert any(w.endswith(_MORE) for w in windows[:-1])
        assert any(
            f"{_MORE}\n%LINK-3-UPDOWN: {name} redraw\nRouter#" in w for w in windows
        )
        other = "MCP-R1" if name == "MCP-R2" else "MCP-R2"
        assert other not in "\n".join(windows)


def test_serial_capture_accepts_only_an_exact_echo_after_prompt_redraw():
    """Use the reader's echo policy without retaining history before the command."""
    from packet_tracer_mcp.adapters.cli.cp_scale_serial import _windows

    for echo in (_COMMAND, "Router#" + _COMMAND, _COMMAND[1:]):
        window = echo + "\nSCC Registers:\n" + _MORE
        replies = [
            json.dumps(dict(ok=True, before="old\nRouter#")),
            json.dumps(dict(output="old\nRouter#" + window)),
        ]
        assert _windows(replies, "Serial0/0/0") == (
            [window] if echo.endswith(_COMMAND) else []
        )
