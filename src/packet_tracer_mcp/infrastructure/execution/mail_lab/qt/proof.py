"""Bounded A1 POP3 evidence. A server transition alone never verifies receipt."""

FLAGS = "Empty Clicked Returned Sender Subject Stable".split()
COUNTS = "Enabled Save SaveEnabled ReceiveEnabled SetupGroups SetupButtons Rows Grids Headers Nodes Buttons Receive Compose Configure Selections Skipped Columns Labels FromColumn SubjectColumn RowReads".split()
STAGES = "open browser setup baseline receive poll row select post complete".split()


def schema(f: object) -> bool:
    """No unrecognized properties or raw text from the UI worker."""
    return (
        type(f) is dict
        and set(f) == set(FLAGS + COUNTS + ["Stage", "Setup"])
        and type(f["Setup"]) is dict
        and set(f["Setup"]) == {"Stage", "Attempted", "Returned", "Released"}
        and f["Setup"]["Stage"]
        in "idle shape mask bounds permit recheck match pattern invoke restore observed".split()
        and all(
            type(f["Setup"][k]) is bool for k in ("Attempted", "Returned", "Released")
        )
        and f["Stage"] in STAGES
        and all(type(f[k]) is bool for k in FLAGS)
        and all(type(f[k]) is int and -1 <= f[k] <= 400 for k in COUNTS)
    )


def _observed(checks: object) -> bool:
    """Require exactly the three typed, ordered snapshots from the trusted supervisor."""
    if type(checks) is not dict or tuple(checks) != ("save", "baseline", "fetched"):
        return False
    for name, pair in checks.items():
        if type(pair) is not tuple or len(pair) != 2 or type(pair[0]) is not bool:
            return False
        if name == "fetched":
            if pair[0] or pair[1] != "exact":
                return False
        elif not pair[0] or pair[1] != "empty":
            return False
    return True


def matches(f: dict, checks: dict) -> bool:
    """Require fresh account binding, one new UI row and a full PC mailbox match."""
    return _observed(checks) and rows_match(f, 1)


def rows_match(f: dict, count: int) -> bool:
    """Require four complete table reads around one selection and IPC capture."""
    return bool(
        type(count) is int
        and 1 <= count <= 32
        and schema(f)
        and f["Stage"] == "complete"
        and f["Setup"]
        == dict(Stage="observed", Attempted=True, Returned=True, Released=True)
        and f["ReceiveEnabled"] == 1
        and f["SetupGroups"] == f["SetupButtons"] == f["Save"] == f["SaveEnabled"] == 0
        and min(f[k] for k in COUNTS) >= 0
        and f["ReceiveEnabled"] <= f["Enabled"] <= f["Buttons"] <= f["Nodes"]
        and f["Nodes"] <= 380
        and 1 + f["Buttons"] + f["Grids"] + f["Skipped"] <= f["Nodes"]
        and f["Labels"] + f["Receive"] + f["Compose"] + f["Configure"] <= f["Buttons"]
        and all(f[k] for k in FLAGS)
        and f["Rows"] == count
        and f["Grids"] == f["Selections"] == 1
        and f["Receive"] == f["Compose"] == f["Configure"] == 1
        and f["Columns"] == 3
        and f["Headers"] in (0, 3)
        and f["FromColumn"] == 0
        and f["SubjectColumn"] == 1
        and f["RowReads"] == 4
    )
