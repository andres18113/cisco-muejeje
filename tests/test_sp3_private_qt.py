"""The isolated Qt discovery worker must stay independent of user input."""

import subprocess
import sys
from itertools import product
from pathlib import Path

import pytest

from packet_tracer_mcp.infrastructure.execution.mail_lab.qt.tab_contract import (
    decode_tab,
)
from scripts.sp3.view_observer import _SHELL

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "scripts/sp3/private_qt"


def test_selector_cannot_replace_tab_or_release_evidence():
    """A single enabled Email button needs correlated tab and restoration facts."""
    for selected, restored, match, excluded, returned in product(
        (True, False), repeat=5
    ):
        sample = dict(
            Stage="observed" if returned else "timeout",
            Labels=0,
            Paired=False,
            Release="confirmed" if restored else "settle",
            Nodes=39,
            Tabs=5,
            GroupItems=5,
            ButtonSkipped=0,
            Desktop=1,
            Prior=True,
            Attempted=True,
            Selected=selected,
            Buttons=9,
            Matches=1,
            Ids=int(match),
            Names=1,
            Help=0,
            Invokable=1,
            RestoreAttempted=True,
            Restored=restored,
            Excluded=int(excluded),
        )
        expected = selected and restored and match and not excluded and returned
        try:
            assert (decode_tab(sample)["Status"] == "VERIFIED") == expected
        except ValueError:
            assert not expected


def test_no_global_input_or_mail_actions():
    """Check the entire isolated worker and its UI entry surface."""
    paths = [*WORKER.glob("*.cs"), WORKER / "Workspace.ps1"]
    code = "\n".join(path.read_text(encoding="utf-8") for path in paths)
    for name in (
        "SetForegroundWindow",
        "SwitchDesktop",
        "SetCursorPos",
        "SendInput",
        "SendKeys",
        "GetLastInputInfo",
        "GetForegroundWindow",
        "Clipboard",
        "GetWindowText",
        "PrintWindow",
        "mouse_event",
        "keybd_event",
        "ValuePattern",
        "TextPattern",
        "AutomationElement.FromPoint",
    ):
        assert name not in code
    tab = (WORKER / "DesktopTab.cs").read_text(encoding="utf-8")
    assert ".Invoke(" not in tab and "SendMessage" not in tab


@pytest.mark.skipif(sys.platform != "win32", reason="Windows UI Automation assemblies")
def test_real_worker_compiles_and_rejects_foreign_desktop():
    """Run synthetic checks only. No PT, windows or UI messages are needed."""
    result = subprocess.run(
        [
            str(_SHELL),
            "-NoProfile",
            "-NonInteractive",
            "-Mta",
            "-File",
            str(ROOT / "tests/fixtures/sp3/PrivateQtCheck.ps1"),
        ],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=40,
        check=True,
    )
    assert b"VERIFIED private Qt controls" in result.stdout


def test_partial_group_is_not_an_actionable_target():
    """Even a unique visible name cannot substitute for ownership and coverage."""
    for size in range(7):
        for skipped in (0, 1):
            sample = dict(
                Stage="observed",
                Labels=1,
                Paired=True,
                Release="confirmed",
                Nodes=50,
                Tabs=5,
                Desktop=1,
                Prior=True,
                GroupItems=size,
                ButtonSkipped=skipped,
                Excluded=skipped,
                Attempted=True,
                Selected=True,
                Buttons=10,
                Matches=1,
                Ids=1,
                Names=0,
                Help=0,
                Invokable=1,
                RestoreAttempted=True,
                Restored=True,
            )
            if size != 5:
                with pytest.raises(ValueError):
                    decode_tab(sample)
            else:
                result = decode_tab(sample)
                assert result["ScopedButton"] == "VERIFIED"
                assert (result["Status"] == "VERIFIED") == (skipped == 0)


def test_missing_up_reply_remains_inconclusive():
    """The discovery 17 fault must never become a confirmed click."""
    from packet_tracer_mcp.infrastructure.execution.mail_lab.qt.private_contract import (
        click_complete,
    )

    for values in product((True, False), repeat=4):
        sample = dict(zip(("Down", "Up", "Bound", "CaptureFree"), values, strict=True))
        assert click_complete(sample) == all(values)


def test_named_dialog_needs_both_the_window_and_fresh_ipc():
    """Replay the public cell observations independently of tab discovery."""
    import json

    from packet_tracer_mcp.infrastructure.execution.mail_lab.qt.private_contract import (
        decode_recipient,
    )

    evidence = ROOT / "docs/reference/server-pt/evidence/sp3c/discovery-18.json"
    row = json.loads(evidence.read_bytes())["metadata"]
    for key in ("Dialog", "Status", "DialogStatus", "Restored"):
        del row[key]
    for key in ("Status", "CellStatus", "Restored"):
        del row["List"][key]
    row["Tab"] = None
    wire = json.dumps(row).encode()
    assert len(wire) < 2048
    result = decode_recipient(wire, "recipient")
    assert result["DialogStatus"] == "VERIFIED" and result["Status"] == "INCONCLUSIVE"
    for state in ("other", "unknown", "absent", "unrequested"):
        with pytest.raises(ValueError):
            decode_recipient(wire, state)
    row["Click"]["Up"] = False
    result = decode_recipient(json.dumps(row).encode(), "recipient")
    assert result["DialogStatus"] == "INCONCLUSIVE" and not result["Restored"]
