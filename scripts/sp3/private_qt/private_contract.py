"""One read-only pass on an independently owned credential-free PT document."""

import json
import re

from .mail import proof
from .tab_contract import decode_tab

CONTEXT = (
    "var a=ipc.appWindow(),flag=null;"
    "try{flag=ipc.options().isAccessible();}catch(err){}"
    "reportResult(JSON.stringify({pid:a.getProcessId(),logical:a.isLogicalMode(),accessible:flag}));"
)


def context(result: object, pid: int) -> dict:
    """Check the IPC identity and return only an observed accessibility setting."""
    if (
        type(result) is dict
        and set(result) == {"pid", "accessible", "logical"}
        and type(pid) is int
        and pid > 0
        and type(result["pid"]) is int
        and result["pid"] == pid
        and result["logical"] is True
        and type(result["accessible"]) is bool
    ):
        return dict(status="VERIFIED", accessible=result["accessible"])
    return dict(status="UNKNOWN")


def _unique(pairs):
    """Reject duplicate keys at every nesting level."""
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("duplicate")
    return record


def decode_menu(raw: bytes) -> dict:
    """Require a complete observation and independent restoration for a candidate."""
    flags = {"Attempted", "Expanded", "Restored"}
    counts = {"Items", "Labels", "Invokable", "Shortcuts", "Matches", "HelpMatches"}
    if len(raw) > 1024:
        raise ValueError("size")
    f = json.loads(raw, object_pairs_hook=_unique)
    flags.add("PrivateDesktop")
    if (
        type(f) is not dict
        or set(f) != flags | counts | {"Stage"}
        or any(type(f[k]) is not bool for k in flags)
        or any(type(f[k]) is not int or not 0 <= f[k] <= 64 for k in counts)
    ):
        raise ValueError("menu schema")
    if f["Stage"] in ("identity", "desktop", "bar", "item", "state"):
        valid = not f["Attempted"] and not f["Expanded"]
    elif f["Stage"] == "expand":
        valid = f["Attempted"] and not f["Expanded"]
    elif f["Stage"] in ("scan", "observed"):
        valid = f["Attempted"] and f["Expanded"]
    else:
        valid = False
    if not (
        valid
        and (not f["Attempted"] or f["PrivateDesktop"])
        and (f["Stage"] == "observed" or not any(f[k] for k in counts))
        and f["Invokable"] <= f["Labels"]
        and max(f["Labels"], f["Shortcuts"], f["HelpMatches"])
        <= f["Matches"]
        <= min(f["Items"], f["Labels"] + f["Shortcuts"] + f["HelpMatches"])
    ):
        raise ValueError("menu sequence")
    candidate = (
        f["Stage"] == "observed"
        and f["Restored"]
        and f["Matches"] == f["Invokable"] == 1
    )
    return dict(f, Status="VERIFIED" if candidate else "INCONCLUSIVE")


def decode_list(raw: bytes, *, interrupted: bool = False) -> dict:
    """Keep the menu, list attribution, exact PC rows and compensation separate."""
    if len(raw) > 2048:
        raise ValueError("size")
    f = json.loads(raw, object_pairs_hook=_unique)
    flags = {"Requested", "Bound", "Closed"}
    counts = {"Counts", "Grids", "Tables", "First", "Second", "Private"}
    fields = flags | counts | {"Menu", "ListStage", "ReleaseStage"}
    cells = {"RecipientName", "RecipientModel"}
    if (
        type(f) is not dict
        or set(f) not in (fields, fields | cells)
        or any(type(f[k]) is not bool for k in flags)
        or any(type(f[k]) is not int or not 0 <= f[k] <= 192 for k in counts)
    ):
        raise ValueError("list schema")
    menu = decode_menu(json.dumps(f["Menu"]).encode())
    stage, release = f["ListStage"], f["ReleaseStage"]
    if not (
        "PrivateDesktop" in menu
        and stage
        in (
            "not_requested",
            "invoke",
            "window",
            "window_count",
            "ownership",
            "desktop",
            "root",
            "controls",
            "scan",
            "observed",
            "timeout",
        )
        and release
        in ("not_bound", "recheck", "pattern", "close", "confirmation", "closed")
        and (stage != "not_requested") == f["Requested"]
        and (release != "not_bound") == f["Bound"]
        and (release == "closed") == f["Closed"]
        and (not f["Bound"] or stage in ("scan", "observed", "timeout", "desktop"))
        and (stage not in ("scan", "observed") or f["Bound"])
        and (
            stage == "observed"
            or (interrupted and f["Bound"])
            or not any(f[k] for k in counts - {"Counts"})
        )
        and f["Closed"] <= f["Bound"] <= f["Requested"] <= menu["Expanded"]
        and f["Counts"] <= 4
        # A fourth match can precede an interrupted walk or a duplicate.
        and (not f["Bound"] or f["Counts"] == 4)
        and (
            not f["Counts"] or f["Bound"] or stage in ("controls", "desktop", "timeout")
        )
        and f["Tables"] <= f["Grids"]
        and f["First"] + f["Second"] <= 2 * f["Tables"]
        and (menu["Status"] != "VERIFIED" or f["Requested"])
    ):
        raise ValueError("list sequence")
    # The menu can collapse while the requested window is still unaccounted for.
    restored = menu["Restored"] and (not f["Requested"] or f["Closed"])
    exact = f["Tables"] == f["First"] == f["Second"] == 1
    observed = (
        menu["Status"] == "VERIFIED"
        and stage == "observed"
        and f["Closed"]
        and restored
        and exact
    )
    if cells <= f.keys():
        for key in cells:
            value = f[key]
            if value is None and (not exact or f["Private"] or interrupted):
                continue
            if (
                not exact
                or type(value) is not dict
                or set(value) != {"Enabled", "Invoke", "Select", "Focusable"}
                or any(type(flag) is not bool for flag in value.values())
            ):
                raise ValueError("recipient cell")
        observed = observed and all(f[k] is not None for k in cells)
        f["CellStatus"] = (
            "VERIFIED" if observed else ("INCONCLUSIVE" if exact else "UNOBSERVABLE")
        )
    return dict(
        f,
        Restored=restored,
        Status="VERIFIED" if observed and not f["Private"] else "INCONCLUSIVE",
    )


def click_complete(sample: dict) -> bool:
    """Require explicit delivery and capture observations for the bound window."""
    if (
        type(sample) is not dict
        or set(sample) != {"Bound", "Down", "Up", "CaptureFree"}
        or any(type(v) is not bool for v in sample.values())
    ):
        raise ValueError("button sample")
    return all(sample.values())


_PROFILES = {"Empty": 2, "A1": 4, "A1-reply": 4, "A2": 9, "A3": 16}
_PHASES = (
    "profile bind authorize dpi menu list controls grid cell click dialog observe tab "
    "email mail tab_release dialog_release list_release menu_release dpi_release complete"
).split()
_CAUSES = (
    "none precondition cancel_path cancel_access cancelled denied access timeout exception "
    "identity private ambiguous shape inventory unavailable selection bounds projection "
    "thread delivery unconfirmed release incomplete ipc"
).split()
_STATES = ("absent", "unrequested", "recipient", "unfocused", "unknown", "other")


def _load(raw: bytes, profile: str, devices: int | None = None) -> dict:
    if (
        type(profile) is not str
        or (
            profile not in _PROFILES
            if devices is None
            else type(devices) is not int
            or not 3 <= devices <= 32
            or not re.fullmatch(r"B[0-9a-f]{64}", profile)
        )
        or type(raw) is not bytes
        or len(raw) > (2048 if profile == "Empty" else 8192)
    ):
        raise ValueError("worker reply")
    try:
        value = json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("worker encoding") from None
    if type(value) is not dict:
        raise ValueError("worker schema")
    return value


def _failure(value: dict) -> dict:
    info = value["Failure"]
    if not (
        set(value) == {"Failure"}
        and type(info) is dict
        and set(info) == {"Phase", "Cause"}
        and info["Phase"] in ("bootstrap", "source", "compile", "run", "serialize")
        and info["Cause"] in ("precondition", "access", "timeout", "exception")
    ):
        raise ValueError("worker failure")
    return dict(
        Status="UNKNOWN", Reason="worker_failure", Restored=False, Diagnostic=info
    )


def _unique_table(info: dict) -> bool:
    """Keep one device table even when the workspace has auxiliary grids."""
    shapes = info["Shapes"]
    if len(shapes) not in (2, 6) or any(v < 0 or v > 192 for v in shapes):
        return False
    candidates = [
        (rows, width)
        for rows, width in zip(shapes[::2], shapes[1::2], strict=True)
        if rows == info["Rows"] and width in (5, 7)
    ]
    return candidates == [(info["Rows"], info["Columns"])]


def _diagnostic(info: object, profile: str, devices: int | None = None) -> dict:
    count = _PROFILES[profile] if devices is None else devices
    flags = {"ObserveAttempted", "ObserveReturned", "DpiEntered", "DpiRestored"}
    counts = {"Rows", "Columns", "Matched"}
    if not (
        type(info) is dict
        and set(info) == flags | counts | {"Profile", "Phase", "Cause", "Shapes"}
        and type(info["Shapes"]) is list
        and len(info["Shapes"]) <= 16
        and len(info["Shapes"]) % 2 == 0
        and all(type(v) is int and -1 <= v <= 193 for v in info["Shapes"])
        and info["Profile"] == profile
        and info["Phase"] in _PHASES
        and info["Cause"] in _CAUSES
        and all(type(info[k]) is bool for k in flags)
        and all(type(info[k]) is int and -1 <= info[k] <= 193 for k in counts)
        and 0 <= info["Matched"] <= count
        and info["ObserveReturned"] <= info["ObserveAttempted"]
        and info["DpiRestored"] <= info["DpiEntered"]
        and (info["Phase"] == "complete") == (info["Cause"] == "none")
        and (
            info["Cause"] != "none"
            or (
                info["Rows"] == info["Matched"] == count
                and info["Columns"] in (5, 7)
                and (profile == "Empty" or _unique_table(info))
            )
        )
    ):
        raise ValueError("worker diagnostic")
    return info


def _candidate(rows: dict, info: dict) -> bool:
    # The aggregate private counter records skipped siblings. CellStatus
    # independently requires both public cells, exact table and restoration.
    name = rows.get("RecipientName")
    return bool(
        rows.get("CellStatus") == "VERIFIED"
        and (rows["Grids"], rows["Private"]) in ((1, 0), (3, 1))
        and len(info["Shapes"]) == 2 * rows["Grids"]
        and name
        and name["Enabled"]
        and name["Invoke"]
        and name["Select"]
    )


def decode_inventory(raw: bytes, *, profile: str) -> dict:
    """Require a separately authorized inspection with no device or mail path."""
    f = _load(raw, profile)
    if profile == "Empty":
        raise ValueError("inventory role")
    if "Failure" in f:
        return _failure(f)
    if set(f) != {"Inventory", "Diagnostic"}:
        raise ValueError("inventory schema")
    info = _diagnostic(f["Diagnostic"], profile)
    if (
        info["ObserveAttempted"]
        or info["DpiEntered"]
        or info["Phase"]
        not in (
            "profile bind authorize menu list controls grid cell "
            "list_release menu_release complete"
        ).split()
    ):
        raise ValueError("inventory action")
    stopped = info["Cause"] != "none"
    rows = f["Inventory"]
    if rows is None and stopped:
        return dict(f, Status="INCONCLUSIVE", Restored=False)
    if info["Phase"] in ("profile", "bind", "authorize"):
        raise ValueError("early inventory action")
    rows = decode_list(json.dumps(rows).encode(), interrupted=stopped)
    valid = not stopped and _candidate(rows, info)
    return dict(
        f,
        Inventory=rows,
        Status="VERIFIED" if valid else "INCONCLUSIVE",
        Restored=rows["Restored"],
    )


def _tab(value: object, configured: bool) -> dict:
    if not configured:
        return decode_tab(value)
    extra = {"EmailAttempted", "EmailReturned", "Mail"}
    if type(value) is not dict or not extra <= value.keys():
        raise ValueError("mail tab")
    tab = decode_tab({key: v for key, v in value.items() if key not in extra})
    mail = value["Mail"]
    if not (
        type(value["EmailAttempted"]) is type(value["EmailReturned"]) is bool
        and value["EmailReturned"] <= value["EmailAttempted"] <= tab["Paired"]
        and (
            mail is None
            or (
                value["EmailReturned"]
                and proof.schema(mail)
                and mail["Setup"]["Released"]
                <= mail["Setup"]["Returned"]
                <= mail["Setup"]["Attempted"]
                and mail["Stable"]
                <= mail["Returned"]
                <= mail["Clicked"]
                <= mail["Empty"]
                <= mail["Setup"]["Released"]
            )
        )
    ):
        raise ValueError("mail order")
    return dict(tab, **{k: value[k] for k in extra})


def _released(tab: dict) -> bool:
    """Keep the outer close independent of any unsettled inner action."""
    if tab["Prior"] and not tab["Restored"]:
        return False
    if tab.get("EmailAttempted") and not tab["EmailReturned"]:
        return False
    mail = tab.get("Mail")
    if mail is None:
        return True
    setup = mail["Setup"]
    return (
        (not setup["Attempted"] or setup["Released"])
        and (not mail["Clicked"] or mail["Returned"])
        and (not mail["Selections"] or mail["Stable"])
    )


def decode_configured(raw: bytes, state: str, *, profile: str) -> dict:
    """Keep device observations independent of the supervisor's mailbox proof."""
    if profile == "Empty":
        raise ValueError("configured role")
    return _recipient(raw, state, profile)


def decode_recipient(raw: bytes, state: str) -> dict:
    """Decode the original empty fixture and its bounded diagnostic successor."""
    return _recipient(raw, state, "Empty")


def _batch_window(value: object, devices: int, reading: dict) -> dict:
    """Constrain the public recipient diagnostics before exposing any field."""
    if not (
        type(value) is dict
        and set(value)
        == {
            "Row",
            "Clipped",
            "Reveal",
            "Visible",
            "WaitMs",
            "Selected",
            "Steps",
            "Changed",
            "First",
            "Last",
        }
        and all(type(value[k]) is int for k in ("Steps", "Changed", "First", "Last"))
        and 0 <= value["Changed"] <= value["Steps"] <= 32
        and (
            (value["First"] == value["Last"] == -1 and value["Steps"] == 0)
            or 0 <= value["First"] <= value["Last"] < devices
        )
        and (not value["Steps"] or value["Clipped"] == 1)
        and (not value["Visible"] or value["Changed"] == value["Steps"])
        and type(value["Row"]) is int
        and -1 <= value["Row"] < devices
        and type(value["Visible"]) is bool
        and type(value["WaitMs"]) is int
        and -1 <= value["WaitMs"] <= 3000
        and all(
            type(value[k]) is int and -1 <= value[k] <= 1
            for k in ("Clipped", "Selected")
        )
        and value["Reveal"] in ("none", "scroll", "maximize")
        and (value["Reveal"] == "none" or value["Clipped"] == 1)
        and (value["Clipped"] == -1 or value["Row"] >= 0)
        and (not value["Visible"] or value["Clipped"] != -1)
        and (not reading["Attempted"] or value["Visible"])
        and (not reading["Shown"] or value["WaitMs"] >= 0)
        and (value["Selected"] == -1 or not reading["Shown"])
        and (value["WaitMs"] == -1 or reading["Returned"])
        and (value["Selected"] == -1 or reading["Returned"])
    ):
        raise ValueError("batch window")
    return value


def decode_batch(raw: bytes, state: str, *, profile: str, devices: int) -> dict:
    """Require the public challenge and the exact observed inventory size."""
    if type(devices) is not int:
        raise ValueError("batch devices")
    return _recipient(raw, state, profile, devices)


def _recipient(
    raw: bytes, state: str, profile: str, devices: int | None = None
) -> dict:
    if type(state) is not str or state not in _STATES:
        raise ValueError("recipient state")
    f = _load(raw, profile, devices)
    if "Failure" in f:
        return dict(_failure(f), Dialog=state, DialogStatus="INCONCLUSIVE")
    configured = profile != "Empty"
    info = (
        _diagnostic(f.pop("Diagnostic"), profile, devices)
        if "Diagnostic" in f
        else None
    )
    if configured and not info:
        raise ValueError("missing profile")
    stopped = bool(info and info["Cause"] != "none")
    window = f.pop("Window", None) if devices is not None else None
    flags = {"Attempted", "Returned", "Shown", "Confirmed", "CloseReturned", "Released"}
    fields = flags | {"List", "Tab"}
    if (
        type(f) is not dict
        or set(f) != fields | {"Click"}
        or any(type(f[k]) is not bool for k in flags)
    ):
        raise ValueError("recipient schema")
    if devices is not None:
        f["Window"] = _batch_window(window, devices, f)
    if (
        f["List"] is None
        and stopped
        and info is not None
        and not any(f[k] for k in flags)
    ):
        click = f["Click"]
        if (
            type(click) is not dict
            or click.get("Stage") != "not_requested"
            or info["ObserveAttempted"]
            or state != "unrequested"
            or any(v is not False for k, v in click.items() if k != "Stage")
        ):
            raise ValueError("early device action")
        click_complete({k: v for k, v in click.items() if k != "Stage"})
        if f["Tab"] is not None:
            raise ValueError("early tab")
        return dict(
            f,
            Diagnostic=info,
            Status="INCONCLUSIVE",
            Restored=False,
            Dialog=state,
            DialogStatus="INCONCLUSIVE",
        )
    rows = decode_list(json.dumps(f["List"]).encode(), interrupted=stopped)
    target = rows.get("RecipientName")
    click = f["Click"]
    if type(click) is not dict or click.get("Stage") not in (
        "not_requested",
        "thread",
        "point",
        "recheck",
        "delivery",
    ):
        raise ValueError("button stage")
    flags_seen = {k: v for k, v in click.items() if k != "Stage"}
    delivered = click_complete(flags_seen)
    if (
        click["Bound"] != (click["Stage"] == "delivery")
        or (click["Bound"] and not f["Attempted"])
        or (not click["Bound"] and any(flags_seen.values()))
    ):
        raise ValueError("button order")
    delivery = not f["Attempted"] or delivered
    if not (
        f["CloseReturned"]
        <= f["Confirmed"]
        <= f["Shown"]
        <= f["Returned"]
        <= f["Attempted"]
        and (state == "unrequested" or f["Returned"])
        and (state != "unrequested" or (not f["Confirmed"] and not f["Released"]))
        and (
            info is None
            or (
                f["Attempted"] == f["Click"]["Bound"]
                and info["ObserveAttempted"] <= f["Returned"]
                and info["ObserveReturned"]
                <= (state != "unrequested")
                <= info["ObserveAttempted"]
                and f["Confirmed"] <= info["ObserveReturned"]
                and info["DpiEntered"]
            )
        )
        and (not f["Attempted"] or rows["Bound"])
        and (not f["Confirmed"] or state in ("recipient", "unfocused"))
        and (
            not f["Released"]
            or (
                f["Returned"]
                and (f["CloseReturned"] or (not f["Shown"] and state == "absent"))
            )
        )
        and (
            not f["Attempted"]
            or rows["ListStage"] != "observed"
            or (target and target["Enabled"] and target["Invoke"])
        )
    ):
        raise ValueError("recipient sequence")
    restored = delivery and rows["Restored"] and (not f["Attempted"] or f["Released"])
    if info is not None:
        restored = restored and info["DpiRestored"]
        f["Diagnostic"] = info
    if f["Tab"] is not None:
        if not f["Confirmed"] or not delivered or (configured and state != "recipient"):
            raise ValueError("tab without dialog")
        f["Tab"] = _tab(f["Tab"], configured)
        restored = restored and _released(f["Tab"])
    dialog = (
        not stopped
        and restored
        and f["Confirmed"]
        and (
            _candidate(rows, info)
            if configured and info is not None
            else rows.get("CellStatus") == "VERIFIED"
        )
    )
    verified = (
        not configured
        and dialog
        and f["Tab"] is not None
        and f["Tab"]["Status"] == "VERIFIED"
    )
    return dict(
        f,
        List=rows,
        Dialog=state,
        DialogStatus="VERIFIED" if dialog else "INCONCLUSIVE",
        Restored=restored,
        Status="VERIFIED" if verified else "INCONCLUSIVE",
    )
