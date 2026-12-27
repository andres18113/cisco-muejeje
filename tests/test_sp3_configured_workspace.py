"""Check the compiled configured worker independently from the empty launcher."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.domain.enterprise.models.service_plan import ConfigureEmailClient
from scripts.sp3.view_observer import _SHELL

ROOT = Path(__file__).resolve().parents[1]
QT = ROOT / "scripts/sp3/private_qt"
MAIL = QT / "mail"
CHECK = ROOT / "tests/fixtures/sp3/ConfiguredCheck.ps1"


def _read(path):
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("episode,sender,recipient", [(1, 1, 2), (2, 4, 1), (3, 7, 1)])
def test_configured_selector_is_pinned_to_the_whole_public_fixture(
    episode, sender, recipient
):
    """Compare every name and model including the non-mail devices."""
    lab = sp3a_fixture(episode, "9.0.1.0858", "sp3-discovery-27")
    source = _read(MAIL / "Configured.cs")
    section = source.split(f'case "A{episode}":', 1)[1].split("case ", 1)[0]
    clients = {
        a.username: a.host_device_name
        for a in lab.service_plan.actions
        if isinstance(a, ConfigureEmailClient)
    }
    assert (
        f'WorkspaceScope("{clients[f"user{recipient:02d}"]}", "user{sender:02d}"'
        in section
    )
    rows = re.findall(r'\{"([^"]+)", "([^"]+)"\}', section)
    assert sorted(rows) == sorted((x.device_name, x.model) for x in lab.inventory)
    assert source.count("case ") == 4


def test_compile_check_has_no_operational_route_or_arguments():
    """Compile the same sources without loading the operational script."""
    empty = _read(QT / "Workspace.ps1")
    configured = _read(MAIL / "Configured.ps1")
    controls = _read(CHECK)

    def files(code):
        return re.findall(r"""['"]([A-Za-z/]+\.cs)['"]""", code)

    assert (
        files(configured)
        == [
            *files(empty),
            "mail/MailSetup.cs",
            "mail/MailProbe.cs",
            "mail/Configured.cs",
        ]
        == files(controls)
    )
    assert "Configured" not in empty and "[Recipient]::ClickName" in empty
    assert "[Configured]::Run(" in configured
    assert "[ConfiguredCheck]::Check()" in controls
    for operation in (
        "[Configured]::",
        "Configured.Run(",
        "[Recipient]",
        "Recipient.Click",
        "param(",
        "$env:",
        "Start-Process",
        "Invoke-Expression",
        "Console.",
    ):
        assert operation not in controls
    assert all(
        word not in configured
        for word in ("Set-Item", "Start-Process", "Invoke-Expression")
    )


def test_guarded_actions_and_no_global_input_or_secret_sources():
    """Require permission at new effects and keep input directed to owned controls."""
    configured = _read(MAIL / "Configured.cs")
    shared = [_read(path) for path in QT.glob("*.cs")]
    all_code = "\n".join([*shared, *[_read(path) for path in MAIL.glob("*.cs")]])
    for api in (
        "SetCursorPos",
        "SendInput",
        "SendKeys",
        "SwitchDesktop",
        "SetForegroundWindow",
        "Clipboard",
        "PrintWindow",
        "GetWindowText",
        "ValuePattern",
        "TextPattern",
        "mouse_event",
        "keybd_event",
        "SetEnvironmentVariable",
        "FromPoint",
    ):
        assert api not in all_code
    assert set(re.findall(r'GetEnvironmentVariable\("([^"]+)"\)', all_code)) == {
        "SP3_DESK",
        "SP3_CANCEL_PATH",
        "SP3_SENDER",
        "SP3_SUBJECT",
    }
    assert configured.count(".Invoke();") == 1
    assert "MailProbe.Run(pid,handle,dialog,scope.CanProceed)" in configured
    assert '"authorize:" + profile' in configured
    for filename, action in [
        ("ViewMenu.cs", "pattern.Expand();"),
        ("ListProbe.cs", "action.Invoke();"),
        ("DirectedName.cs", "Pair(f,"),
        ("mail/Configured.cs", "action.Invoke();"),
    ]:
        code = _read(QT / filename)
        before = code[: code.index(action)]
        assert "scope.RequirePermission();" in before[-180:], action
    assert "if (!restoring) scope.RequirePermission();" in _read(QT / "DesktopTab.cs")
    assert "scope.Actionable(table)" in _read(QT / "ListProbe.cs")
    assert "scope == WorkspaceScope.Empty || focused" in _read(QT / "Recipient.cs")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows UI Automation assemblies")
def test_compile_only_with_synthetic_profile_faults():
    """Exercise inventory and cancellation controls without any running lab."""
    result = subprocess.run(
        [str(_SHELL), "-NoProfile", "-NonInteractive", "-Mta", "-File", str(CHECK)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=40,
        check=True,
    )
    assert result.stdout.strip() == b"VERIFIED configured Qt controls"


def test_inverse_requires_the_identical_a1_inventory_and_explicit_role():
    """The inverse must pair user02 with PC01 and keep the full A1 map."""
    source = _read(MAIL / "Configured.cs")
    section = source.split('case "A1-reply":', 1)[1].split('case "A2":', 1)[0]
    assert 'case "A1":' in section
    assert section.count("new Dictionary<string,string>") == 1
    for pc, user in (("01", "02"), ("02", "01")):
        assert (
            f'WorkspaceScope("HQ-DEFAULT-PC-{pc}", "user{user}", profile, active, a1)'
            in section
        )
    launcher = _read(MAIL / "Configured.ps1")
    assert r"\A(?:A[123]|A1-reply)\z" in launcher
