"""One read-only pass on an independently owned credential-free PT document."""

import json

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


def decode_list(raw: bytes) -> dict:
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
        and (stage == "observed" or not any(f[k] for k in counts - {"Counts"}))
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
            if not exact and value is None:
                continue
            if (
                not exact
                or type(value) is not dict
                or set(value) != {"Enabled", "Invoke", "Select", "Focusable"}
                or any(type(flag) is not bool for flag in value.values())
            ):
                raise ValueError("recipient cell")
        f["CellStatus"] = (
            "VERIFIED" if observed else ("INCONCLUSIVE" if exact else "UNOBSERVABLE")
        )
    pair = observed and not f["Private"]
    return dict(f, Restored=restored, Status="VERIFIED" if pair else "INCONCLUSIVE")


def click_complete(sample: dict) -> bool:
    """Require explicit delivery and capture observations for the bound window."""
    if (
        type(sample) is not dict
        or set(sample) != {"Bound", "Down", "Up", "CaptureFree"}
        or any(type(v) is not bool for v in sample.values())
    ):
        raise ValueError("button sample")
    return all(sample.values())


def decode_recipient(raw: bytes, state: str) -> dict:
    """Correlate a named IPC challenge with an independent private-window transition."""
    if len(raw) > 2048 or state not in (
        "absent",
        "unrequested",
        "recipient",
        "unfocused",
        "unknown",
        "other",
    ):
        raise ValueError("recipient reply")
    f = json.loads(raw, object_pairs_hook=_unique)
    flags = {"Attempted", "Returned", "Shown", "Confirmed", "CloseReturned", "Released"}
    fields = flags | {"List", "Tab"}
    if (
        type(f) is not dict
        or set(f) != fields | {"Click"}
        or any(type(f[k]) is not bool for k in flags)
    ):
        raise ValueError("recipient schema")
    rows = decode_list(json.dumps(f["List"]).encode())
    target = rows.get("RecipientName")
    action = "Invoke"
    delivery = True
    if "Click" in f:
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
        and (f["Returned"] == (state != "unrequested"))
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
            or (target and target["Enabled"] and target[action])
        )
    ):
        raise ValueError("recipient sequence")
    restored = delivery and rows["Restored"] and (not f["Attempted"] or f["Released"])
    dialog = restored and f["Confirmed"] and rows.get("CellStatus") == "VERIFIED"
    if f["Tab"] is not None:
        if not f["Confirmed"] or not delivered:
            raise ValueError("tab without dialog")
        f["Tab"] = decode_tab(f["Tab"])
    verified = dialog and f["Tab"] is not None and f["Tab"]["Status"] == "VERIFIED"
    return dict(
        f,
        List=rows,
        Dialog=state,
        DialogStatus="VERIFIED" if dialog else "INCONCLUSIVE",
        Restored=restored,
        Status="VERIFIED" if verified else "INCONCLUSIVE",
    )
