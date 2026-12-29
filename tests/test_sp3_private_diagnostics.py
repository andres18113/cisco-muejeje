"""Generated private worker stops, staged IPC and role-specific decoding."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_sp3_private_receipt import observations, sample

from packet_tracer_mcp.infrastructure.execution.mail_lab.qt import (
    private_contract as contract,
)
from packet_tracer_mcp.infrastructure.execution.mail_lab.qt import proof
from scripts.sp3.private_qt.recipient import handshake
from scripts.sp3.view_observer import _SHELL

ROOT = Path(__file__).resolve().parents[1]
QT = ROOT / "scripts/sp3/private_qt"
COUNTS = {"Empty": 2, "A1": 4, "A1-reply": 4, "A2": 9, "A3": 16}


def _wire(value):
    return json.dumps(value, separators=(",", ":")).encode()


def _row(profile="A2"):
    menu = dict(
        Stage="observed",
        Attempted=True,
        Expanded=True,
        Restored=True,
        PrivateDesktop=True,
        Items=4,
        HelpMatches=1,
        Labels=1,
        Invokable=1,
        Shortcuts=1,
        Matches=1,
    )
    cell = dict(Enabled=True, Invoke=True, Select=True, Focusable=True)
    listing = dict(
        Menu=menu,
        RecipientName=cell,
        RecipientModel=cell.copy(),
        ListStage="observed",
        ReleaseStage="closed",
        Requested=True,
        Bound=True,
        Closed=True,
        Counts=4,
        Grids=1,
        Tables=1,
        First=1,
        Second=1,
        Private=0,
    )
    tab = dict(
        Stage="observed",
        Labels=1,
        Paired=True,
        Release="confirmed",
        Nodes=45,
        Tabs=5,
        GroupItems=5,
        ButtonSkipped=0,
        Desktop=1,
        Prior=True,
        Attempted=True,
        Selected=True,
        Buttons=9,
        Matches=1,
        Ids=1,
        Names=1,
        Help=1,
        Invokable=1,
        RestoreAttempted=True,
        Restored=True,
        Excluded=0,
    )
    if profile != "Empty":
        tab.update(EmailAttempted=True, EmailReturned=True, Mail=sample())
    diag = dict(
        Profile=profile,
        Phase="complete",
        Cause="none",
        Rows=COUNTS[profile],
        Columns=7,
        Shapes=[COUNTS[profile], 7],
        Matched=COUNTS[profile],
        ObserveAttempted=True,
        ObserveReturned=True,
        DpiEntered=True,
        DpiRestored=True,
    )
    return dict(
        List=listing,
        Tab=tab,
        Diagnostic=diag,
        Attempted=True,
        Returned=True,
        Shown=True,
        Confirmed=True,
        CloseReturned=True,
        Released=True,
        Click=dict(Stage="delivery", Bound=True, Down=True, Up=True, CaptureFree=True),
    )


def _reject(profile="A2", phase="grid", cause="shape"):
    f = _row(profile)
    f.update(
        Attempted=False,
        Returned=False,
        Shown=False,
        Confirmed=False,
        CloseReturned=False,
        Released=False,
        Tab=None,
        Click=dict(
            Stage="not_requested", Bound=False, Down=False, Up=False, CaptureFree=False
        ),
    )
    f["List"].update(
        First=0, Second=0, Tables=0, RecipientName=None, RecipientModel=None
    )
    f["Diagnostic"].update(
        Phase=phase,
        Cause=cause,
        Rows=COUNTS[profile] + 1,
        Shapes=[COUNTS[profile] + 1, 7],
        Matched=0,
        ObserveAttempted=False,
        ObserveReturned=False,
    )
    return f


def _decode(f, state="unrequested", profile="A2"):
    return contract.decode_configured(_wire(f), state, profile=profile)


def test_private_sibling_suppresses_cells_without_discarding_the_negative():
    """A2 can identify the grid and still omit both observations by design."""
    rows = _row()["List"]
    rows.update(Private=1, RecipientName=None, RecipientModel=None)
    result = contract.decode_list(_wire(rows))
    assert result["Status"] == "INCONCLUSIVE" and result["CellStatus"] != "VERIFIED"
    assert result["Private"] == 1 and result["RecipientName"] is None


def test_legacy_return_before_observe_retains_uncertain_release():
    """A synchronous click can return before the dialog challenge is issued."""
    f = _row("Empty")
    del f["Diagnostic"]
    f.update(
        Shown=False, Confirmed=False, CloseReturned=False, Released=False, Tab=None
    )
    result = contract.decode_recipient(_wire(f), "unrequested")
    assert result["Returned"] and result["Status"] == "INCONCLUSIVE"
    assert not result["Restored"]


@pytest.mark.parametrize("profile", COUNTS)
def test_raw_role_is_fixed_and_complete(profile):
    """Decode each actual inventory shape and keep mailbox proof independent."""
    f = _row(profile)
    if profile == "Empty":
        assert len(_wire(f)) + 2 <= 2048
        result = contract.decode_recipient(_wire(f), "recipient")
        assert result["Status"] == "VERIFIED"
    else:
        result = _decode(f, "recipient", profile)
        assert result["Status"] == "INCONCLUSIVE"
        assert proof.matches(result["Tab"]["Mail"], observations())
        with pytest.raises(ValueError):
            contract.decode_recipient(_wire(f), "recipient")
    assert result["DialogStatus"] == "VERIFIED" and result["Restored"]
    for wrong in (*COUNTS, "A2 ", "A2\n", None, True):
        if wrong != profile:
            with pytest.raises(ValueError):
                _decode(f, "recipient", wrong)


@pytest.mark.parametrize("rows", [-1, 0, 8, 10, 16, 192, 193])
def test_extra_or_unknown_row_is_diagnostic_only(rows):
    """Even a known-looking tenth row has no IPC identity in this protocol."""
    f = _reject()
    f["Diagnostic"]["Rows"] = rows
    result = _decode(f)
    assert result["Diagnostic"]["Rows"] == rows
    assert not result["Attempted"] and result["DialogStatus"] == "INCONCLUSIVE"
    assert result["Restored"] and result["Status"] == "INCONCLUSIVE"
    forged = _row()
    forged["Diagnostic"]["Rows"] = rows
    with pytest.raises(ValueError):
        _decode(forged, "recipient")


@pytest.mark.parametrize(
    "fault", ["private", "incomplete", "interrupted", "unavailable"]
)
def test_partial_cells_never_authorize(fault):
    """Keep the public cell that actually returned and the independent release facts."""
    f = _reject(phase="cell", cause="unavailable")
    f["Diagnostic"].update(Rows=9, Matched=9)
    f["List"].update(First=1, Second=1, Tables=1)
    if fault == "private":
        f["List"]["Private"] = 1
    elif fault == "interrupted":
        f["List"].update(
            RecipientName=_row()["List"]["RecipientName"], ListStage="timeout"
        )
    elif fault == "unavailable":
        f["List"].update(
            RecipientName=_row()["List"]["RecipientName"],
            RecipientModel=_row()["List"]["RecipientModel"],
        )
        f["List"]["RecipientName"]["Invoke"] = False
    result = _decode(f)
    assert result["Status"] == "INCONCLUSIVE" and not result["Attempted"]
    if fault == "interrupted":
        assert result["List"]["RecipientName"]["Enabled"]


@pytest.mark.parametrize(
    "state", ["unrequested", "recipient", "unknown", "other", "unfocused"]
)
def test_dialog_read_and_click_return_are_independent(state):
    """Retain the delivered click when the later dialog or IPC step fails."""
    f = _row()
    f.update(
        Shown=False, Confirmed=False, CloseReturned=False, Released=False, Tab=None
    )
    f["Diagnostic"].update(
        Phase="observe", Cause="ipc", ObserveAttempted=True, ObserveReturned=False
    )
    result = _decode(f, state)
    assert result["Returned"] and not result["Restored"]
    assert result["DialogStatus"] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    "phase", ["bootstrap", "source", "compile", "run", "serialize"]
)
@pytest.mark.parametrize("cause", ["precondition", "access", "timeout", "exception"])
def test_shell_failure_is_never_a_release(phase, cause):
    """Keep the closed failure even if there are no C# facts or no emitted observe."""
    info = dict(Phase=phase, Cause=cause)
    raw = _wire(dict(Failure=info))
    for row in (
        contract.decode_recipient(raw, "unrequested"),
        contract.decode_configured(raw, "recipient", profile="A2"),
    ):
        assert row["Status"] == "UNKNOWN" and row["Reason"] == "worker_failure"
        assert row["Diagnostic"] == info and row["Restored"] is False
        assert row["DialogStatus"] == "INCONCLUSIVE" and "Click" not in row


@pytest.mark.parametrize(
    "phase,cause",
    [
        ("profile", "precondition"),
        ("bind", "identity"),
        ("authorize", "cancelled"),
        ("authorize", "cancel_path"),
        ("authorize", "cancel_access"),
        ("authorize", "denied"),
        ("dpi", "unavailable"),
    ],
)
def test_pre_handoff_diagnostic_contains_no_invented_window(phase, cause):
    """Binding failure, cancellation and inaccessible signaling stay separate."""
    f = _reject(phase=phase, cause=cause)
    f["List"] = None
    f["Diagnostic"].update(
        DpiEntered=False, DpiRestored=False, Rows=-1, Columns=-1, Shapes=[]
    )
    result = _decode(f)
    assert result["Diagnostic"]["Cause"] == cause
    assert not result["Restored"] and result["Status"] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    "fault",
    [
        "unknown",
        "raw",
        "row",
        "float",
        "bool",
        "neg",
        "phase",
        "profile",
        "role",
        "duplicate",
        "extra",
        "oversized",
        "flags",
        "mail",
        "bad_state",
        "cross_scope",
        "wrong_dialog",
    ],
)
def test_untrusted_data_cannot_reach_the_projection(fault):
    """Reject ambiguity, unknown fields, flags, profile drift and secret-like content."""
    f = _row()
    d = f["Diagnostic"]
    if fault == "unknown":
        d["Cause"] = "private-canary"
    if fault == "raw":
        f["List"]["Raw"] = "private-canary"
    if fault == "row":
        d["Rows"] = 194
    if fault == "float":
        d["Rows"] = 9.0
    if fault == "bool":
        d["Columns"] = True
    if fault == "neg":
        d["Matched"] = -1
    if fault == "phase":
        d["Phase"] = "private-canary"
    if fault == "profile":
        d["Profile"] = "A3"
    if fault == "role":
        del f["Tab"]["Mail"]
    if fault == "extra":
        f["Failure"] = dict(Phase="run", Cause="exception")
    if fault == "flags":
        d["ObserveAttempted"] = False
    if fault == "mail":
        f["Tab"]["Mail"]["Setup"]["Returned"] = False
    if fault == "cross_scope":
        f["Tab"]["EmailAttempted"] = False
    raw = _wire(f)
    if fault == "duplicate":
        raw = raw.replace(b'"Rows":9', b'"Rows":8,"Rows":9')
    if fault == "oversized":
        raw += b" " * 8192
    state = {"bad_state": "private-canary", "wrong_dialog": "unfocused"}.get(
        fault, "recipient"
    )
    with pytest.raises(ValueError) as exc:
        contract.decode_configured(raw, state, profile="A2")
    assert "private-canary" not in str(exc.value)


def test_empty_child_boundary_keeps_one_noninteractive_result():
    """An early stop is one bounded JSON record, with no IPC request or reply."""
    f = _reject("Empty")
    child = iter([_wire(f), b""])

    def forbidden(*_):
        pytest.fail("unexpected IPC")

    reply, state = handshake(lambda: next(child), forbidden, forbidden, lambda: False)
    result = contract.decode_recipient(reply, state)
    assert state == "unrequested" and not result["Attempted"]
    assert result["Status"] == "INCONCLUSIVE"


def _inventory(profile="A2", *, success=True):
    f = _row(profile) if success else _reject(profile)
    f["Diagnostic"].update(
        ObserveAttempted=False,
        ObserveReturned=False,
        DpiEntered=False,
        DpiRestored=False,
    )
    return dict(Inventory=f["List"], Diagnostic=f["Diagnostic"])


@pytest.mark.parametrize("profile", ["A1", "A1-reply", "A2", "A3"])
def test_inventory_only_is_exclusive_and_requires_release(profile):
    """Verify the complete fixed inventory before SMTP without a device effect."""
    accepted = _inventory(profile)
    result = contract.decode_inventory(_wire(accepted), profile=profile)
    assert result["Status"] == "VERIFIED" and result["Restored"]
    assert result["Inventory"]["CellStatus"] == "VERIFIED"
    assert "Click" not in result and "Tab" not in result
    with pytest.raises(ValueError):
        _decode(accepted, profile=profile)
    for other in (_row(profile), _reject(profile), _inventory("Empty")):
        with pytest.raises(ValueError):
            contract.decode_inventory(_wire(other), profile=profile)
    extra = _inventory(profile, success=False)
    result = contract.decode_inventory(_wire(extra), profile=profile)
    assert result["Status"] == "INCONCLUSIVE" and result["Restored"]
    assert result["Diagnostic"]["Rows"] == COUNTS[profile] + 1


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "returned",
        "released",
        "menu",
        "private",
        "grid",
        "identity",
        "model",
        "pruned",
        "enabled",
        "invoke",
        "select",
        "attempted",
        "width",
        "dpi",
        "profile",
        "no_list",
    ],
)
def test_inventory_foreign_effect_or_drift_is_never_verified(fault):
    """Challenge all three releases, profile identity and the candidate controls."""
    f = _inventory()
    rows = f["Inventory"]
    if fault == "extra":
        f["Tab"] = None
    if fault == "returned":
        f["Diagnostic"]["ObserveReturned"] = True
    if fault == "released":
        rows.update(Closed=False, ReleaseStage="confirmation")
    if fault == "menu":
        rows["Menu"]["Restored"] = False
    if fault == "private":
        rows["Private"] = 1
    if fault == "grid":
        rows["Grids"] = 2
    if fault == "identity":
        rows.update(First=0, Second=0)
    if fault == "model":
        rows["RecipientModel"] = None
    if fault == "pruned":
        f["Diagnostic"]["Matched"] = 8
    if fault == "enabled":
        rows["RecipientName"]["Enabled"] = False
    if fault == "invoke":
        rows["RecipientName"]["Invoke"] = False
    if fault == "select":
        rows["RecipientName"]["Select"] = False
    if fault == "attempted":
        f["Diagnostic"]["ObserveAttempted"] = True
    if fault == "width":
        f["Diagnostic"]["Columns"] = 6
    if fault == "dpi":
        f["Diagnostic"]["DpiEntered"] = True
    if fault == "profile":
        f["Diagnostic"]["Profile"] = "A1"
    if fault == "no_list":
        f["Inventory"] = None
    try:
        result = contract.decode_inventory(_wire(f), profile="A2")
    except ValueError:
        return
    assert result["Status"] != "VERIFIED"


def test_inspection_worker_uses_only_the_authorized_list_path():
    """The separate mode must not enter a recipient action, even on rejection."""
    configured = (QT / "mail/Configured.cs").read_text()
    shell = (QT / "mail/Configured.ps1").read_text()
    assert "[switch]$Inspect" in shell and "[Configured]::Inspect(" in shell
    inspect = configured.split("public static InventoryResult Inspect(", 1)[1].split(
        "\n    }", 1
    )[0]
    assert "ListProbe.Observe(" in inspect and "null,null" in inspect
    assert '"inspect:"' in configured and '"authorize:" + profile' in configured
    for item in ("Recipient.", "DesktopTab", "MailProbe", "DirectedName", ".Invoke("):
        assert item not in inspect
    for source in (shell, (QT / "Workspace.ps1").read_text()):
        assert "Failure" in source and "ConvertTo-Json" in source
        assert ".Message" not in source and ".StackTrace" not in source


@pytest.mark.skipif(sys.platform != "win32", reason="Windows UI Automation assemblies")
def test_synthetic_worker_failures_round_trip_through_the_real_decoder():
    """Compile the worker and drive injected closures only, with no attached process."""
    shell = ROOT / "tests/fixtures/sp3/PrivateDiagnosticCheck.ps1"
    result = subprocess.run(
        [str(_SHELL), "-NoProfile", "-NonInteractive", "-Mta", "-File", str(shell)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=40,
        check=True,
    )
    records = result.stdout.splitlines()
    assert len(records) == 5
    shape, private, guard, dialog, positive = records
    for raw, cause in [(shape, "shape"), (private, "private")]:
        reading = contract.decode_inventory(raw, profile="A2")
        assert reading["Diagnostic"]["Cause"] == cause
        assert reading["Status"] == "INCONCLUSIVE" and reading["Restored"]
    for raw, attempted in [(guard, False), (dialog, True)]:
        reading = contract.decode_configured(raw, "unrequested", profile="A2")
        assert reading["Attempted"] is reading["Returned"] is attempted
        assert reading["Status"] == "INCONCLUSIVE"
    assert contract.decode_inventory(positive, profile="A2")["Status"] == "VERIFIED"


@pytest.mark.parametrize("effect", ["tab", "email", "save", "receive"])
def test_outer_close_cannot_release_an_uncertain_inner_effect(effect):
    """Preserve each positive outer close and retain custody of the lost handoff."""
    f = _row()
    tab = f["Tab"]
    mail = tab["Mail"]
    f["Diagnostic"].update(Phase="mail", Cause="incomplete")
    if effect == "tab":
        tab.update(Restored=False, Release="timeout")
        f["Diagnostic"].update(Phase="tab_release", Cause="release")
    elif effect == "email":
        tab.update(EmailReturned=False, Mail=None)
        f["Diagnostic"].update(Phase="email", Cause="exception")
    elif effect == "save":
        mail.update(
            Empty=False, Clicked=False, Returned=False, Stable=False, Stage="setup"
        )
        mail["Setup"].update(Stage="invoke", Returned=False, Released=False)
    elif effect == "receive":
        mail.update(Stage="receive", Returned=False, Stable=False)
    result = _decode(f, "recipient")
    assert result["Released"] and result["List"]["Closed"]
    assert not result["Restored"] and result["Status"] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    "phase",
    [
        "dpi",
        "click",
        "dialog",
        "observe",
        "tab",
        "email",
        "mail",
        "tab_release",
        "dpi_release",
    ],
)
def test_inspection_rejects_any_device_phase(phase):
    """An inspection permit can only attest list-side observations."""
    row = _inventory(success=False)
    row["Diagnostic"].update(Phase=phase, Cause="exception")
    with pytest.raises(ValueError):
        contract.decode_inventory(_wire(row), profile="A2")


def test_shape_summary_reports_multiple_grids_without_widening_the_selector():
    """Capture a ten-row candidate even when the first grid is unrelated."""
    row = _inventory(success=False)
    row["Inventory"]["Grids"] = 3
    row["Diagnostic"].update(
        Rows=2, Columns=2, Shapes=[2, 2, 10, 7, 1, 1], Cause="ambiguous"
    )
    observed = contract.decode_inventory(_wire(row), profile="A2")
    assert observed["Status"] == "INCONCLUSIVE"
    assert observed["Diagnostic"]["Shapes"] == [2, 2, 10, 7, 1, 1]


@pytest.mark.parametrize(
    "value", [[1] * 17, [1, True], [8, 194], [2], [3.0, 7], ["canary", 3]]
)
def test_grid_summary_is_bounded_integer_pairs(value):
    """Reject malformed count telemetry without exposing supplier details."""
    row = _inventory(success=False)
    row["Diagnostic"]["Shapes"] = value
    with pytest.raises(ValueError):
        contract.decode_inventory(_wire(row), profile="A2")


def test_worker_vocabulary_is_covered_by_the_decoder():
    """Every fixed phase and stop literal must survive the controller boundary."""
    import re

    code = "\n".join(p.read_text() for p in QT.rglob("*.cs"))
    for call, allowed in (("Step", contract._PHASES), ("Stop", contract._CAUSES)):
        emitted = set(re.findall(r"\b" + call + r'\("([a-z_]+)"\)', code))
        assert emitted and emitted <= set(allowed)


def test_mail_row_attempt_without_stability_retains_custody():
    """An attempted row selection can lose a directed delivery response."""
    f = _row()
    f["Diagnostic"].update(Phase="mail", Cause="incomplete")
    f["Tab"]["Mail"].update(Stage="select", Stable=False)
    assert not _decode(f, "recipient")["Restored"]


@pytest.mark.parametrize("profile", ["A1", "A1-reply", "A2", "A3"])
@pytest.mark.parametrize("width", [5, 7])
@pytest.mark.parametrize("offset", [0, 2, 4])
def test_unique_public_table_among_workspace_siblings(profile, width, offset):
    """A1-29 had three grids, one table and one skipped sibling."""
    dims = [0, 2, 2, 3]
    dims[offset:offset] = [COUNTS[profile], width]
    for inspect in (True, False):
        row = _inventory(profile) if inspect else _row(profile)
        row["Inventory" if inspect else "List"].update(Grids=3, Private=1)
        row["Diagnostic"].update(Shapes=dims, Columns=width)
        if inspect:
            result = contract.decode_inventory(_wire(row), profile=profile)
            assert result["Status"] == "VERIFIED"
        else:
            result = _decode(row, "recipient", profile)
            assert result["DialogStatus"] == "VERIFIED"
        assert result["Restored"] and result["Diagnostic"]["Shapes"] == dims


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "width",
        "missing",
        "partial",
        "unknown",
        "overflow",
        "private",
        "four",
        "count",
        "cell",
        "identity",
        "select",
        "release",
    ],
)
def test_extra_grids_cannot_change_the_recipient_or_release(fault):
    """The permitted layout still needs one complete, public, bound table."""
    row = _inventory()
    listing = row["Inventory"]
    listing.update(Grids=3, Private=1)
    dims = [0, 2, 9, 7, 2, 3]
    row["Diagnostic"]["Shapes"] = dims
    if fault == "duplicate":
        dims[:2] = [9, 5]
    if fault == "width":
        dims[3] = 5
    if fault == "missing":
        del dims[2:4]
    if fault == "partial":
        del dims[-2:]
    if fault == "unknown":
        dims[0] = -1
    if fault == "overflow":
        dims[0] = 193
    if fault == "private":
        listing["Private"] = 2
    if fault == "four":
        listing["Grids"] = 4
    if fault == "count":
        listing["Tables"] = 2
    if fault == "cell":
        listing["RecipientModel"] = None
    if fault == "identity":
        listing["Second"] = 0
    if fault == "select":
        listing["RecipientName"]["Select"] = False
    if fault == "release":
        listing.update(Closed=False, ReleaseStage="confirmation")
    try:
        result = contract.decode_inventory(_wire(row), profile="A2")
    except ValueError:
        return
    assert result["Status"] != "VERIFIED"
