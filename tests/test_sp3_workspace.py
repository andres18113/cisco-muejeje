"""Exact menu metadata, origin and privacy rules for a private empty PT lab."""

import json
import subprocess
import sys
from itertools import product
from pathlib import Path

import pytest

from scripts.sp3 import workspace
from scripts.sp3.view_observer import _SHELL


def reading(**changes):
    """Simulate a single visible and invokable label."""
    return json.dumps(
        dict(
            Status="VERIFIED",
            Reason="candidate",
            Foreground="document",
            Nodes=6,
            Actions=2,
            Matches=1,
            Labels=1,
            Shortcuts=1,
            Invokable=1,
            Excluded=1,
            Private=0,
        )
        | changes
    ).encode()


def test_only_a_foreground_invokable_label_can_be_a_candidate():
    """Generate every combination including a shortcut with no label."""
    for focus, label, shortcut, invoke, private in product(
        ("document", "log", "other"), (0, 1), (0, 1), (0, 1), (0, 1)
    ):
        wire = reading(
            Foreground=focus,
            Labels=label,
            Shortcuts=shortcut,
            Matches=max(label, shortcut),
            Invokable=invoke,
            Private=private,
        )
        if focus == "document" and invoke and label and not private:
            assert workspace.decode(wire)["Status"] == "VERIFIED"
        else:
            with pytest.raises(ValueError):
                workspace.decode(wire)


@pytest.mark.parametrize(
    "patch",
    [
        dict(Nodes=True),
        dict(Notes="private"),
        dict(Private=2),
        dict(Excluded=5),
        dict(Matches=2),
        dict(Foreground=""),
        dict(Nodes=193),
        dict(Actions=0),
        dict(Reason="focus", Status="INCONCLUSIVE"),
    ],
)
def test_malformed_or_partial_metadata(patch):
    """Discard malformed counts and incomplete responses."""
    with pytest.raises(ValueError):
        workspace.decode(reading(**patch))


def test_stable_background_is_separate_from_selector_or_receipt():
    """Keep passive metadata separate from foreground evidence."""
    background = reading(Status="INCONCLUSIVE", Reason="background", Foreground="other")
    assert workspace.decode(background)["Reason"] == "background"
    no_entry = reading(
        Status="UNOBSERVABLE",
        Reason="no_selector",
        Labels=0,
        Matches=0,
        Invokable=0,
        Shortcuts=0,
    )
    assert workspace.decode(no_entry)["Status"] == "UNOBSERVABLE"


def test_process_and_logical_mode_required_before_observation():
    """Never turn untyped, foreign or stale observations into a valid context."""
    expected = {"pid": 41, "logical": True, "accessible": False}
    assert workspace.context(expected, 41) == {
        "status": "VERIFIED",
        "accessible": False,
    }
    for change in (
        {"pid": 42},
        {"pid": 41.0},
        {"logical": 1},
        {"logical": False},
        {"accessible": None},
        {"accessible": "false"},
        {"extra": "secret"},
    ):
        assert workspace.context(expected | change, 41) == {"status": "UNKNOWN"}


def test_installed_context_script_returns_only_the_three_reviewed_facts():
    """Run the exact IPC expression against a simulated host with a missing setting."""
    import subprocess

    harness = """
    const read = new Function("ipc", "reportResult", JSON.parse(require('fs').readFileSync(0, 'utf8')));
    for (let flag of [true,false,null]) {
        const ipc = {
            appWindow: () => ({getProcessId:()=>41,isLogicalMode:()=>true}),
            options: () => flag === null ? {} : {isAccessible:()=>flag}
        };
        read(ipc, x=>console.log(x));
    }
    """
    result = subprocess.run(
        ["node", "-e", harness],
        check=True,
        capture_output=True,
        input=json.dumps(workspace.CONTEXT),
        text=True,
        timeout=10,
    )
    assert [json.loads(row) for row in result.stdout.splitlines()] == [
        dict(pid=41, logical=True, accessible=value) for value in (True, False, None)
    ]


@pytest.mark.parametrize("stage", ["before_root", "root", "scan", "restoration"])
def test_focus_stop_identifies_stage_without_retaining_partial_facts(stage):
    """A focus stop has no title, handle, node counts or usable menu evidence."""
    stop = dict(
        Status="INCONCLUSIVE",
        Reason="focus_" + stage,
        Foreground="",
        Nodes=0,
        Actions=0,
        Excluded=0,
        Matches=0,
        Labels=0,
        Shortcuts=0,
        Invokable=0,
        Private=0,
    )
    assert workspace.decode(reading(**stop)) == stop
    for fault in (
        {"Foreground": "document"},
        {"Status": "VERIFIED"},
        {"Nodes": 1},
        {"Reason": "focus_arbitrary"},
        {"Title": "foreign"},
    ):
        with pytest.raises(ValueError):
            workspace.decode(reading(**(stop | fault)))


def test_installed_action_and_help_are_distinct_evidence():
    """The same action can expose a name, a shortcut and help at once."""
    fields = dict(ActionLabels=1, HelpMatches=1, ViewMenus=1, Expandable=1)
    assert workspace.decode(reading(**fields))["Matches"] == 1
    help_only = fields | dict(
        ActionLabels=0,
        Labels=0,
        Shortcuts=0,
        Invokable=0,
        Status="INCONCLUSIVE",
        Reason="metadata_only",
    )
    assert workspace.decode(reading(**help_only))["HelpMatches"] == 1
    for change in (
        dict(ActionLabels=2),
        dict(HelpMatches=2),
        dict(ViewMenus=3),
        dict(Expandable=True),
        dict(ViewMenus=0),
        dict(Expandable=2),
    ):
        with pytest.raises(ValueError):
            workspace.decode(reading(**(fields | change)))
    for missing in fields:
        with pytest.raises(ValueError):
            workspace.decode(
                reading(**{k: v for k, v in fields.items() if k != missing})
            )
    with pytest.raises(ValueError):
        workspace.decode(
            reading(**(help_only | dict(Status="VERIFIED", Reason="candidate")))
        )


def test_expansion_and_compensation_are_independent():
    """A close request alone never licenses removal or a positive result."""
    for attempted, expanded, restored, unique in product((False, True), repeat=4):
        facts = dict(
            Stage="observed" if expanded else "expand" if attempted else "focus",
            Attempted=attempted,
            Expanded=expanded,
            Restored=restored,
            Items=3 if expanded else 0,
            HelpMatches=0,
            Labels=(1 if unique else 2) if expanded else 0,
            Invokable=int(expanded),
            Shortcuts=int(expanded),
            Matches=(1 if unique else 2) if expanded else 0,
            Initial="log",
        )
        if expanded and not attempted:
            with pytest.raises(ValueError):
                workspace.decode_menu(json.dumps(facts).encode())
            continue
        result = workspace.decode_menu(json.dumps(facts).encode())
        assert (result["Status"] == "VERIFIED") is (expanded and restored and unique)
        assert result["Restored"] is restored
        for fault in (
            dict(Initial="secret"),
            dict(Title="sensitive"),
            dict(Stage="raw"),
            dict(Restored=1),
            dict(Items=65),
            dict(Matches=5),
            dict(Labels=-1),
            dict(Invokable=4),
            dict(Shortcuts=True),
        ):
            with pytest.raises(ValueError):
                workspace.decode_menu(json.dumps(facts | fault).encode())


def test_only_observed_automatic_foreground_can_follow_an_idle_request():
    """Non-null foreground alone cannot establish a bound active menu."""
    sample = dict(
        Stage="observed",
        Initial="other",
        Attempted=True,
        Expanded=True,
        Restored=True,
        Items=3,
        HelpMatches=0,
        Labels=1,
        Invokable=1,
        Shortcuts=1,
        Matches=1,
        Idle=True,
        Foreground=True,
    )
    assert workspace.decode_menu(json.dumps(sample).encode())["Status"] == "VERIFIED"
    for change in (
        {"Initial": "unknown"},
        {"Idle": False},
        {"Foreground": False},
        {"Idle": 1},
    ):
        with pytest.raises(ValueError):
            workspace.decode_menu(json.dumps(sample | change).encode())


def test_one_autonomous_workspace_list_and_verified_close():
    """Only both fixed PC entries, complete scan and verified release establish a pair."""
    menu = dict(
        Stage="observed",
        Initial="log",
        Attempted=True,
        Expanded=True,
        Restored=True,
        Items=8,
        HelpMatches=0,
        Labels=1,
        Invokable=1,
        Shortcuts=0,
        Matches=1,
        Idle=True,
        Foreground=True,
    )
    for bound, closed, pair, restored in product((True, False), repeat=4):
        raw = dict(
            Menu=menu | dict(Restored=restored),
            ListStage="observed",
            ReleaseStage="closed" if closed else "close",
            Requested=True,
            Bound=bound,
            Closed=closed,
            Counts=4 if bound else 0,
            Grids=2,
            Tables=1,
            First=1,
            Second=int(pair),
            Private=0,
        )
        if not bound:
            with pytest.raises(ValueError):
                workspace.decode_list(json.dumps(raw).encode())
            continue
        result = workspace.decode_list(json.dumps(raw).encode())
        assert (result["Status"] == "VERIFIED") is (pair and restored and closed)
        assert result["Restored"] is (closed and restored)
    ok = raw | dict(
        Menu=menu, Bound=True, Closed=True, Counts=4, Second=1, ReleaseStage="closed"
    )
    for fault in (
        dict(Title="raw"),
        dict(Menu=menu | dict(Matches=2)),
        dict(Requested=1),
        dict(Counts=0),
        dict(Grids=0),
        dict(First=-1),
    ):
        with pytest.raises(ValueError):
            workspace.decode_list(json.dumps(ok | fault).encode())
    for fault in (dict(First=2, Second=0), dict(Private=1), dict(Tables=2)):
        assert (
            workspace.decode_list(json.dumps(ok | fault).encode())["Status"]
            == "INCONCLUSIVE"
        )

    # A missing reply cannot release a requested operation. Even if a worker
    # reports the list closed, menu compensation remains independently required.
    for changes in (
        {"Requested": False},
        {"Bound": False, "Closed": False, "Counts": 0},
    ):
        with pytest.raises(ValueError):
            workspace.decode_list(json.dumps(ok | changes).encode())
    for malformed in (b"", b'{"Menu":{},"Menu":{}}', b"{}", b"null", b'["value"]'):
        with pytest.raises(ValueError):
            workspace.decode_list(malformed)
    for fault in ("timeout", "input", "focus", "scan"):
        negative = ok | dict(ListStage=fault, First=0, Second=0, Grids=0, Tables=0)
        result = workspace.decode_list(json.dumps(negative).encode())
        assert result["Restored"] and result["Status"] == "INCONCLUSIVE"
    for patch in [
        dict(ListStage="raw"),
        dict(ReleaseStage="close"),
        dict(ListStage="window_count"),
    ]:
        with pytest.raises(ValueError):
            workspace.decode_list(json.dumps(ok | patch).encode())


@pytest.mark.parametrize("stage", ["focus", "input", "controls", "timeout"])
def test_four_buttons_before_interruption_preserve_the_cause_without_binding(stage):
    """A complete count during a partial walk never licenses a close or cleanup."""
    menu = dict(
        Stage="scan",
        Initial="log",
        Idle=True,
        Foreground=True,
        Attempted=True,
        Expanded=True,
        Restored=False,
        Items=0,
        HelpMatches=0,
        Labels=0,
        Invokable=0,
        Shortcuts=0,
        Matches=0,
    )
    raw = dict(
        Menu=menu,
        Requested=True,
        Bound=False,
        Closed=False,
        Counts=4,
        Grids=0,
        Tables=0,
        First=0,
        Second=0,
        Private=0,
        ListStage=stage,
        ReleaseStage="not_bound",
    )
    for count, restored in product(range(5), (False, True)):
        sample = raw | dict(Counts=count, Menu=menu | dict(Restored=restored))
        result = workspace.decode_list(json.dumps(sample).encode())
        assert result["ListStage"] == stage and result["Counts"] == count
        assert result["Status"] == "INCONCLUSIVE"
        assert not any(result[k] for k in ("Bound", "Closed", "Restored"))
    for fault in (
        dict(Closed=True),
        dict(Counts=5),
        dict(ReleaseStage="closed"),
        dict(Grids=1),
        dict(ListStage="root"),
    ):
        with pytest.raises(ValueError):
            workspace.decode_list(json.dumps(raw | fault).encode())


@pytest.mark.parametrize("bound", [False, True])
def test_restored_menu_cannot_clear_a_missing_list_confirmation(bound):
    """A missing third window and a late close keep their distinct reasons."""
    menu = dict(
        Stage="scan" if not bound else "observed",
        Initial="log",
        Idle=True,
        Foreground=True,
        Attempted=True,
        Expanded=True,
        Restored=True,
        Items=int(bound),
        HelpMatches=0,
        Labels=int(bound),
        Invokable=int(bound),
        Shortcuts=0,
        Matches=int(bound),
    )
    raw = dict(
        Menu=menu,
        Requested=True,
        Bound=bound,
        Closed=False,
        Counts=4 if bound else 0,
        ListStage="observed" if bound else "window_count",
        ReleaseStage="confirmation" if bound else "not_bound",
        Grids=int(bound),
        Tables=int(bound),
        First=int(bound),
        Second=int(bound),
        Private=0,
    )
    result = workspace.decode_list(json.dumps(raw).encode())
    assert result["ListStage"] == raw["ListStage"]
    assert result["ReleaseStage"] == raw["ReleaseStage"]
    assert result["Menu"]["Restored"] and not result["Restored"]
    assert result["Status"] == "INCONCLUSIVE"


def test_public_cells_are_independent_of_skipped_nodes_and_never_grant_activation():
    """Scope the facts to the exact pair, even on a partially observable tree."""
    menu = dict(
        Stage="observed",
        Initial="log",
        Attempted=True,
        Expanded=True,
        Restored=True,
        Items=8,
        HelpMatches=0,
        Labels=1,
        Invokable=1,
        Shortcuts=0,
        Matches=1,
        Idle=True,
        Foreground=True,
    )
    cell = dict(Enabled=True, Invoke=False, Select=True, Focusable=True)
    raw = dict(
        Menu=menu,
        ListStage="observed",
        ReleaseStage="closed",
        Requested=True,
        Bound=True,
        Closed=True,
        Counts=4,
        Grids=3,
        Tables=1,
        First=1,
        Second=1,
        Private=1,
        RecipientName=cell,
        RecipientModel=cell,
    )

    def decode(**patch):
        return workspace.decode_list(json.dumps(raw | patch).encode())

    for bits in product((False, True), repeat=4):
        observed = dict(zip(cell, bits, strict=True))
        result = decode(RecipientName=observed)
        assert result["CellStatus"] == "VERIFIED"
        assert result["Status"] == "INCONCLUSIVE"
        assert result["RecipientName"] == observed
    assert decode(Private=0)["Status"] == "VERIFIED"
    assert decode(ReleaseStage="close", Closed=False)["CellStatus"] == "INCONCLUSIVE"
    assert decode(Menu=menu | {"Restored": False})["CellStatus"] == "INCONCLUSIVE"
    empty = dict(RecipientName=None, RecipientModel=None)
    assert decode(**empty, Tables=2)["CellStatus"] == "UNOBSERVABLE"
    for fault in (
        dict(First=0),
        dict(Second=2, First=0),
        dict(Tables=2),
        empty,
        dict(RecipientName=None),
        dict(RecipientModel=None),
        dict(RecipientModel=cell | {"Extra": True}),
        dict(RecipientName={}),
        *(dict(RecipientName=cell | {key: 1}) for key in cell),
    ):
        with pytest.raises(ValueError):
            decode(**fault)


def test_recipient_needs_independent_dialog_and_restoration():
    """Reject partial delivery, ambiguous focus and missing release independently."""
    menu = dict(
        Stage="observed",
        Initial="log",
        Attempted=True,
        Expanded=True,
        Restored=True,
        Items=8,
        HelpMatches=0,
        Labels=1,
        Invokable=1,
        Shortcuts=0,
        Matches=1,
        Idle=True,
        Foreground=True,
    )
    cell = dict(Enabled=True, Invoke=True, Select=True, Focusable=True)
    rows = dict(
        Menu=menu,
        ListStage="observed",
        ReleaseStage="closed",
        Requested=True,
        Bound=True,
        Closed=True,
        Counts=4,
        Grids=3,
        Tables=1,
        First=1,
        Second=1,
        Private=1,
        RecipientName=cell,
        RecipientModel=cell,
    )
    keys = "Attempted Returned Shown Confirmed CloseReturned Released".split()
    for flags in product((False, True), repeat=6):
        raw = dict(zip(keys, flags, strict=True), List=rows)
        for state in ("absent", "recipient", "other", "unknown", "unrequested"):
            try:
                result = workspace.decode_recipient(json.dumps(raw).encode(), state)
            except ValueError:
                assert not (all(flags) and state == "recipient")
                continue
            assert (result["Status"] == "VERIFIED") == (
                all(flags) and state == "recipient"
            )
            assert result["List"]["Status"] == "INCONCLUSIVE"
            if raw["Attempted"] and not raw["Released"]:
                assert not result["Restored"]
    ok = dict.fromkeys(keys, True) | {"List": rows}
    for fault in (
        {"Extra": "x"},
        {"Returned": 1},
        {"List": rows | {"RecipientName": cell | {"Invoke": False}}},
    ):
        with pytest.raises(ValueError):
            workspace.decode_recipient(json.dumps(ok | fault).encode(), "recipient")
    lost = rows | dict(Closed=False, ReleaseStage="close")
    result = workspace.decode_recipient(
        json.dumps(ok | {"List": lost}).encode(), "recipient"
    )
    assert result["Status"] == "INCONCLUSIVE" and not result["Restored"]

    # The IPC and window evidence cannot repair a missing mouse-up or capture read.
    click = dict(Stage="delivery", Bound=True, Down=True, Up=True, CaptureFree=True)
    for fault in ({}, {"Down": False}, {"Up": False}, {"CaptureFree": False}):
        result = workspace.decode_recipient(
            json.dumps(ok | {"Click": click | fault}).encode(), "recipient"
        )
        assert result["Restored"] is (not fault)
        assert (result["Status"] == "VERIFIED") is (not fault)
    for fault in ({"Stage": "bad"}, {"Bound": False}, {"Stage": "point"}):
        with pytest.raises(ValueError):
            workspace.decode_recipient(
                json.dumps(ok | {"Click": click | fault}).encode(), "recipient"
            )

    # Selection can affect focus without producing any attributable dialog.
    selected = ok | dict(Shown=False, Confirmed=False, CloseReturned=False)
    for chosen, focus in product((True, False, None), repeat=2):
        patch = dict(Selected=chosen, Focused=focus)
        wire = json.dumps(selected | dict(Selection=patch)).encode()
        if (chosen is None) != (focus is None):
            with pytest.raises(ValueError):
                workspace.decode_recipient(wire, "absent")
        else:
            observation = workspace.decode_recipient(wire, "absent")
            assert observation["Status"] == "INCONCLUSIVE"
            assert observation["Selection"] == patch
    flags = dict(Selected=True, Focused=True)
    for fault in [
        {"Selection": flags | {"Focused": 1}},
        {"Selection": flags | {"Extra": False}},
        {"Selection": None},
        {"Selection": {}},
        {"Attempted": False, "Returned": False},
        {"List": rows | {"RecipientName": cell | {"Select": False}}},
    ]:
        with pytest.raises(ValueError):
            workspace.decode_recipient(
                json.dumps(selected | {"Selection": flags} | fault).encode(), "absent"
            )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows UI Automation assemblies")
def test_workspace_worker_compiles_in_windows_powershell():
    """Compile the real worker and exercise synthetic faults without Packet Tracer."""
    root = Path(__file__).resolve().parents[1]
    check = root / "tests" / "fixtures" / "sp3" / "WorkspaceCheck.ps1"
    result = subprocess.run(
        [str(_SHELL), "-NoProfile", "-NonInteractive", "-Mta", "-File", str(check)],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=45,
        check=True,
    )
    assert b"VERIFIED synthetic metadata" in result.stdout


def test_directed_button_pair_is_required_for_entry():
    """An attempted click needs confirmed delivery, release, capture and identity."""
    for flags in product((False, True), repeat=4):
        sample = dict(zip(("Down", "Up", "CaptureFree", "Bound"), flags, strict=True))
        assert workspace.click_complete(sample) == all(flags)
    for fault in ({"Down": 1}, {"More": False}, {"Bound": "yes"}):
        with pytest.raises(ValueError):
            workspace.click_complete(sample | fault)
