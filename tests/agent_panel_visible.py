"""Compare one empty-workspace Overview without I/O or retaining input.

Only fixed result codes leave this helper. Chromium accessibility names
approximate ordered UI Automation names. An unexposed view is inconclusive.
"""

import re

_TAIL = "Times include local approval. Results reflect the last observation."
_BLANK = "— Devices — Links — Ports"
_BOOT = "Packet Tracer 9.0.1.0858 Ready"
_MS = r"(?:0|[1-9][0-9]{0,14}) ms"


def _profile(text: str, short_build: str, ax: bool, root: bool) -> str | None:
    """Compare the entire visible overview in one known rendering profile."""

    def label(value: str) -> str:
        # Accessibility trees can contain a heading/button/cell and its text.
        return value + " " + value if ax else value

    prefix = "Muejeje " * (2 if root else 1)
    if ax:
        prefix += "Views "
    prefix += (
        " ".join(map(label, ("Overview", "Activity", "Hardware"))) + " Local agent "
    )
    overview = label("Overview")
    summary = label("Network snapshot")
    heading = label("Recent operations")
    offline = f"{prefix}Disconnected {overview} Packet Tracer Unavailable {summary}"
    if text == f"{offline} {_BLANK} {heading} No activity available {_TAIL}":
        return "UNAVAILABLE"
    ready = f"{prefix}{short_build} {overview} {_BOOT} {summary}"
    if (
        text
        == f"{ready} {_BLANK} {heading} 0 total Waiting for the first request {_TAIL}"
    ):
        return "IDLE"
    if not text.startswith(ready + " "):
        return None
    titles = ("Operation history Recent operations " if ax else "") + " ".join(
        map(label, ("Seq", "Operation", "Handler result", "Time"))
    )

    def row(seq: int, name: str) -> str:
        fixed = " ".join(map(label, (str(seq), name, "Completed")))
        timing = rf"(?P<t{seq}>{_MS})" + (rf" (?P=t{seq})" if ax else "")
        return re.escape(fixed) + " " + timing

    first = row(1, "hello")
    for mode, metrics, count, rows in (
        ("HELLO", _BLANK, 1, first),
        (
            "TWO",
            "0 Devices 0 Links 0 Ports",
            2,
            row(2, "topology.observe") + " " + first,
        ),
    ):
        head = f"{ready} {metrics} {heading} {count} total {titles} "
        if re.fullmatch(re.escape(head) + rows + re.escape(" " + _TAIL), text):
            return mode
    return None


def compare_visible(
    visible: str | list[str] | tuple[str, ...] | None,
    *,
    build: str,
    after_two: bool,
    checkpoint_ms: int,
    captured_ms: int,
    now_ms: int,
    max_age_ms: int,
) -> str:
    """Compare one fresh view. The caller binds the window, milestones and receipts.

    Times share one monotonic clock. checkpoint_ms is the idle boundary or
    the completion of both independently checked receipts. Use a fresh capture.
    A visible build prefix cannot authenticate an artifact or prove its origin.
    """
    if (
        type(after_two) is not bool
        or not isinstance(build, str)
        or not re.fullmatch("[0-9a-f]{64}", build)
    ):
        return "INCONCLUSIVE"
    if any(
        type(x) is not int or x < 0
        for x in (checkpoint_ms, captured_ms, now_ms, max_age_ms)
    ):
        return "INCONCLUSIVE"
    if not max_age_ms or max(checkpoint_ms, captured_ms) > now_ms:
        return "INCONCLUSIVE"
    if isinstance(visible, str):
        names = [visible]
    elif isinstance(visible, (list, tuple)):
        names = visible
    else:
        return "INCONCLUSIVE"
    if len(names) > 256 or not all(isinstance(name, str) for name in names):
        return "INCONCLUSIVE"
    if sum(map(len, names)) > 16384:
        return "INCONCLUSIVE"
    text = " ".join(" ".join(names).split())
    if not all(
        part in text
        for part in ("Network snapshot", "Local agent", "Recent operations", _TAIL)
    ):
        return "INCONCLUSIVE"
    if captured_ms < checkpoint_ms or now_ms - captured_ms > max_age_ms:
        return "STALE"
    for ax, root in ((False, False), (True, False), (True, True)):
        result = _profile(text, build[:10], ax, root)
        if result == "UNAVAILABLE":
            return result
        if result == "TWO":
            return "READY_TWO" if after_two else "INCORRECT"
        if result == "IDLE":
            return "STALE" if after_two else "READY_IDLE"
        if result == "HELLO":
            return "STALE" if after_two else "INCORRECT"
    return "INCORRECT"
