"""Coordinate one user-opened Workspace List. No automated input or mail."""

import json
import time


class _UnexpectedWindow(ValueError):
    """An owned window could not be bound to the requested list."""


def window(rows, pid: int, document: int, log: int) -> int:
    """Recognize a single owned addition to the launcher's validated document and log."""
    visible = [r for r in rows if r.visible]
    handles = {r.handle for r in visible}
    if (
        document == log
        or not {document, log} <= handles
        or len(handles) != len(visible)
        or any(r.owner_pid != pid or r.handle <= 0 for r in visible)
    ):
        raise ValueError("ownership")
    extra = [r for r in visible if r.handle not in {document, log}]
    if not extra:
        return 0
    if (
        len(extra) != 1
        or extra[0].owner_handle not in (0, document)
        or extra[0].enabled is not True
        or extra[0].title != "Workspace List"
    ):
        raise _UnexpectedWindow("unexpected window")
    return extra[0].handle


def _unique(items):
    record = dict(items)
    if len(record) != len(items):
        raise ValueError("duplicate")
    return record


def result(raw: bytes) -> dict:
    """Reject unlisted fields and recompute the verdict from the bounded counts."""
    if len(raw) > 768:
        raise ValueError("oversize")
    f = json.loads(raw, object_pairs_hook=_unique)
    counts = {"Nodes", "Grids", "Tables", "First", "Second", "Private"}
    if (
        type(f) is not dict
        or set(f) != counts | {"Reason"}
        or any(type(f[k]) is not int or not 0 <= f[k] <= 192 for k in counts)
    ):
        raise ValueError("schema")
    if f["Reason"] in ("focus", "identity", "deadline", "limit", "provider", "cell"):
        if any(f[k] for k in counts):
            raise ValueError("partial")
    else:
        if not (
            f["Nodes"]
            and f["Tables"] <= f["Grids"] <= f["Nodes"]
            and f["First"] + f["Second"] <= 2 * f["Tables"]
            and f["Private"] <= f["Nodes"]
        ):
            raise ValueError("counts")
        pair = f["Tables"] == f["First"] == f["Second"] == 1 and not f["Private"]
        if f["Reason"] != ("pair" if pair else "incomplete"):
            raise ValueError("verdict")
    return dict(f, Status="VERIFIED" if f["Reason"] == "pair" else "INCONCLUSIVE")


def assisted(
    observe,
    probe,
    signal,
    save,
    cancelled,
    deadline,
    *,
    clock=time.monotonic,
    sleep=time.sleep,
) -> tuple[bool, bool]:
    """Wait for the human to open and close the list. Never restore through uncertainty."""
    report = {"Status": "INCONCLUSIVE", "Reason": "no_window"}
    released = True
    stable = True
    expected = 0
    stage = "ownership_check"
    try:
        if observe() != 0 or cancelled() or clock() >= deadline - 150:
            return False, False
        stage = "open_signal"
        signal("open")
        stage = "ownership_check"
        try:
            while clock() < deadline - 150 and not cancelled():
                candidate = observe()
                if candidate:
                    expected = candidate
                    if cancelled() or clock() >= deadline - 150:
                        break
                    stage = "worker"
                    released = False
                    try:
                        report = probe(expected)
                    except (ValueError, TimeoutError):
                        report = {"Status": "INCONCLUSIVE", "Reason": "wire"}
                    released = True
                    stage = "ownership_check"
                    stable = observe() == expected
                    break
                sleep(0.5)
        finally:
            previous = stage
            stage = "close_signal"
            signal("close")
            stage = previous
        empty = 0
        while clock() < deadline and empty < 2:
            handle = observe()
            if handle and handle != expected:
                stable = False
                break
            empty = 0 if handle else empty + 1
            if empty < 2:
                sleep(1)
        if cancelled() or clock() >= deadline or not stable or empty != 2:
            report = {"Status": "INCONCLUSIVE", "Reason": "interrupted"}
        stage = "evidence"
        save("device-table", report)
        safe = released and stable and empty == 2 and clock() < deadline
        return safe and report["Status"] == "VERIFIED", safe
    except (Exception, KeyboardInterrupt) as error:
        reason = "unexpected_window" if isinstance(error, _UnexpectedWindow) else stage
        save("assisted-stop", {"Status": "UNKNOWN", "Reason": reason})
        return False, False
