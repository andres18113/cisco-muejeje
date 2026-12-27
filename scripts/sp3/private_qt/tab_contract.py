"""Decode structural observations separately from window and mail evidence."""


def decode_tab(value: object) -> dict:
    """Accept only a complete fixed-shape probe result and preserve partial facts."""
    flags = {"Paired", "Prior", "Attempted", "Selected", "RestoreAttempted", "Restored"}
    counts = {
        "Labels",
        "GroupItems",
        "ButtonSkipped",
        "Nodes",
        "Tabs",
        "Desktop",
        "Buttons",
        "Matches",
        "Ids",
        "Names",
        "Help",
        "Invokable",
        "Excluded",
    }
    stages = (
        "root",
        "tabs",
        "prior",
        "select",
        "readback",
        "buttons",
        "observed",
        "timeout",
    )
    if (
        type(value) is not dict
        or set(value) != flags | counts | {"Stage", "Release"}
        or any(type(value[k]) is not bool for k in flags)
        or any(type(value[k]) is not int or not 0 <= value[k] <= 641 for k in counts)
        or value["Release"]
        not in ("none", "original", "select", "settle", "confirmed", "timeout")
        or value["Stage"] not in stages
    ):
        raise ValueError("tab schema")
    f = value
    if not (
        f["Restored"] == (f["Release"] == "confirmed")
        and (not f["Paired"] or f["Ids"] == f["Labels"] == 1)
        and f["GroupItems"] <= min(5, f["Tabs"])
        and f["ButtonSkipped"] <= f["Excluded"]
        and (not f["Prior"] or f["GroupItems"] == f["Tabs"] == 5)
        and f["Desktop"] <= f["Tabs"]
        and f["Tabs"] + f["Buttons"] + f["Excluded"] <= f["Nodes"]
        and max(f["Ids"], f["Names"], f["Help"], f["Invokable"])
        <= f["Matches"]
        <= f["Buttons"]
        and f["Matches"] <= f["Ids"] + f["Names"] + f["Help"]
        and f["RestoreAttempted"] <= f["Attempted"] <= f["Prior"]
        and max(f["Restored"], f["Selected"]) <= f["Prior"]
        and (not f["Prior"] or f["Desktop"] == 1)
        and (not f["Restored"] or f["Attempted"] == f["RestoreAttempted"])
        and (not f["Buttons"] or f["Selected"])
        and (f["Stage"] != "observed" or f["Selected"])
    ):
        raise ValueError("tab sequence")
    scoped = (
        f["Stage"] == "observed"
        and f["Restored"]
        and f["Matches"] == f["Ids"] == f["Invokable"] == 1
        and (f["Names"] or f["Help"] or f["Paired"])
    )
    exact = scoped and not f["Excluded"]
    return dict(
        f,
        ScopedButton="VERIFIED" if scoped else "INCONCLUSIVE",
        Status="VERIFIED" if exact else "INCONCLUSIVE",
    )
