"""Verify recorded evidence that exactly the owned Server-PT process exited."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from math import inf
from typing import TypeGuard

from .process_windows import (
    DIALOG_WINDOW_CLASSES,
    BuildWindowSignature,
    launched_blank,
    title_names_file,
    window_signature_for_launch,
)

_INCARNATION = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,7}))?"
    r"(Z|[+-]\d{2}:\d{2})\Z"
)


_TICKS_EPOCH = datetime(1, 1, 1, tzinfo=UTC)


def incarnation_ticks(value: object) -> int | None:
    """Convert an ISO creation time to UTC .NET ticks, exactly, or `None`.

    Windows reports creation time in 100 ns units and the launch record keeps
    all seven fractional digits, which `datetime` would truncate; the
    fraction is therefore carried as an integer.
    """
    if not isinstance(value, str):
        return None
    match = _INCARNATION.fullmatch(value)
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(item) for item in match.groups()[:6])
    fraction = int((match.group(7) or "").ljust(7, "0"))
    offset = match.group(8)
    if offset == "Z":
        zone = UTC
    else:
        sign = -1 if offset[0] == "-" else 1
        zone = timezone(
            sign * timedelta(hours=int(offset[1:3]), minutes=int(offset[4:]))
        )
    try:
        instant = datetime(year, month, day, hour, minute, second, tzinfo=zone)
    except ValueError:
        return None
    elapsed = instant - _TICKS_EPOCH
    return (elapsed.days * 86400 + elapsed.seconds) * 10_000_000 + fraction


#: Win32_Process reports creation to the microsecond (10 ticks); the launch
#: record keeps it to 100 ns, so the same instant may differ by up to 9.
_CENSUS_TICK_RESOLUTION = 10


_HELPER_ARGUMENT = re.compile(r"(?:^|\s)--progress-bar-server(?:\s|$)")


def packet_tracer_process_role(
    launch: Mapping[str, object], start_ticks: int, row: object
) -> str:
    """Name one listed Packet Tracer process relative to the owned launch.

    `owned` is the launched process itself (same PID and creation time).
    `owned_helper` is a `--progress-bar-server` process the launched process
    started: its parent is the owned PID, it was created no earlier than the
    launch, and its command line (and image, when the OS shows it) is the
    launched executable's. Anything else is `foreign`.
    """
    pid = launch.get("pid")
    path = launch.get("process_path")
    ticks = getattr(row, "start_ticks", None)
    if not isinstance(path, str) or not path or not isinstance(ticks, int):
        return "foreign"
    if (
        getattr(row, "process_id", None) == pid
        and abs(ticks - start_ticks) < _CENSUS_TICK_RESOLUTION
    ):
        return "owned"
    command = getattr(row, "command_line", "")
    image = getattr(row, "executable_path", "")
    if (
        getattr(row, "parent_process_id", None) == pid
        and ticks > start_ticks - _CENSUS_TICK_RESOLUTION
        and isinstance(command, str)
        and command.casefold().startswith(f'"{path}"'.casefold())
        and _HELPER_ARGUMENT.search(command) is not None
        and (not image or image.casefold() == path.casefold())
    ):
        return "owned_helper"
    return "foreign"


@dataclass(frozen=True)
class _RetirementProcessRow:
    process_id: int
    parent_process_id: int
    start_ticks: int
    executable_path: str
    command_line: str

    @classmethod
    def read(cls, row: Mapping[str, object]) -> _RetirementProcessRow:
        pid = row.get("process_id")
        parent = row.get("parent_process_id")
        ticks = row.get("start_ticks")
        image = row.get("executable_path")
        command = row.get("command_line")
        if (
            type(pid) is not int
            or pid <= 0
            or type(parent) is not int
            or parent <= 0
            or type(ticks) is not int
            or ticks <= 0
            or not isinstance(image, str)
            or not isinstance(command, str)
        ):
            raise ValueError("retirement process row is malformed")
        return cls(pid, parent, ticks, image, command)

    def continues(self, proved: _RetirementProcessRow) -> bool:
        # Both creation times come from Win32_Process at the same resolution.
        return (
            self.process_id == proved.process_id
            and self.parent_process_id == proved.parent_process_id
            and self.start_ticks == proved.start_ticks
            and (
                not self.executable_path
                or self.executable_path.casefold() == proved.executable_path.casefold()
            )
            and (not self.command_line or self.command_line == proved.command_line)
        )


class RetirementProcessCensus:
    """Attribute rows during one read-only wait for the retired cohort to exit."""

    def __init__(self, launch: Mapping[str, object], start_ticks: int) -> None:
        """Begin with no helper identities carried into this wait."""
        self._launch = launch
        self._start_ticks = start_ticks
        self._proved_helpers: dict[int, _RetirementProcessRow] = {}

    def observe(self, rows: Sequence[Mapping[str, object]]) -> tuple[str, ...]:
        """Derive roles from raw rows and carry proof for helpers still listed.

        Only a complete helper can seed continuity. Pass no rows for an
        unreadable census to discard continuity across the gap.
        """
        seen: set[int] = set()
        roles: list[str] = []
        helpers: dict[int, _RetirementProcessRow] = {}
        for raw in rows:
            row = _RetirementProcessRow.read(raw)
            pid = row.process_id
            if pid in seen:
                raise ValueError("retirement process census contains a duplicate PID")
            seen.add(pid)
            proved = self._proved_helpers.get(pid)
            if proved is None:
                role = packet_tracer_process_role(self._launch, self._start_ticks, row)
                if role == "owned_helper" and row.executable_path and row.command_line:
                    helpers[pid] = row
            elif row.continues(proved):
                role = "owned_helper"
                helpers[pid] = proved
            else:
                role = "foreign"
            roles.append(role)
        self._proved_helpers = helpers
        return tuple(roles)


#: The longest graceful wait a forced termination may follow. A capture that
#: claims a longer or no wait did not bound its graceful attempt.
FORCED_TERMINATION_MAX_GRACEFUL_WAIT_SECONDS = 120.0


def exit_was_forced(close: Mapping[str, object]) -> bool:
    """Whether a close capture records an exact-process termination."""
    return close.get("forced_termination") is not None


#: The graceful requests an exit record may name: the historical
#: `Process.CloseMainWindow` of a capture, and the retirement flow's
#: `WM_CLOSE` posted to one revalidated document window.
GRACEFUL_CLOSE_METHODS = ("CloseMainWindow", "WM_CLOSE")


_WINDOW_DIGEST_LENGTH = 64


def _document_target_proven(
    launch: Mapping[str, object],
    target: object,
    signatures: Mapping[str, BuildWindowSignature],
) -> bool:
    """Whether a recorded close target is one owned, unnamed document window.

    It must have been a visible, enabled top-level window with no owner, and
    its class and title must be the document role of the build the launch
    observed; a modal, a native dialog, the log or an unknown window is not
    a target.
    """
    if not isinstance(target, Mapping):
        return False
    handle = target.get("handle")
    digest = target.get("identity_digest")
    title = target.get("title")
    owner = target.get("owner_handle")
    signature = window_signature_for_launch(launch, signatures)
    return (
        not isinstance(handle, bool)
        and isinstance(handle, int)
        and handle > 0
        and not isinstance(owner, bool)
        and owner == 0
        and target.get("visible") is True
        and target.get("enabled") is True
        and target.get("owner_pid") == launch.get("pid")
        and isinstance(digest, str)
        and len(digest) == _WINDOW_DIGEST_LENGTH
        and isinstance(title, str)
        and bool(title)
        and signature is not None
        and title != signature.extension_log.title
        and not title_names_file(title)
        and target.get("class_name") not in DIALOG_WINDOW_CLASSES
        and target.get("class_name") in signature.document.class_names
        and title == signature.document.title
    )


def _same_document_window(
    close: Mapping[str, object], forced: Mapping[str, object]
) -> bool:
    """Whether the force rechecked the very window the close targeted.

    The termination must also have been bound, in the helper call that
    issued it, to the census's process creation time and visible window set.
    """
    target = close.get("close_target")
    again = forced.get("rechecked_document_window")
    ticks = forced.get("bound_process_start_ticks")
    window_set = forced.get("bound_window_set_digest")
    return (
        close.get("method") == "WM_CLOSE"
        and isinstance(target, Mapping)
        and isinstance(again, Mapping)
        and again.get("handle") == target.get("handle")
        and again.get("identity_digest") == target.get("identity_digest")
        and forced.get("window_census_complete") is True
        and forced.get("modal_windows_visible") is False
        and not isinstance(ticks, bool)
        and isinstance(ticks, int)
        and ticks > 0
        and ticks == incarnation_ticks(forced.get("rechecked_process_incarnation"))
        and isinstance(window_set, str)
        and len(window_set) == _WINDOW_DIGEST_LENGTH
    )


def _recorded_time(value: object) -> TypeGuard[int | float]:
    """Only native JSON numbers preserve the exact monotonic reading."""
    return type(value) in (int, float)


def _retirement_census_proven(
    launch: Mapping[str, object], close: Mapping[str, object]
) -> bool:
    """Replay raw rows in order, ending at the first observed empty census."""
    ticks = incarnation_ticks(launch.get("process_incarnation"))
    readings = close.get("process_census_readings")
    recorded_count = close.get("process_count")
    if (
        ticks is None
        or not isinstance(readings, list)
        or not readings
        or type(recorded_count) is not int
        or recorded_count != 0
    ):
        return False
    cohort = RetirementProcessCensus(launch, ticks)
    previous_answer: int | float = 0
    for index, reading in enumerate(readings):
        if not isinstance(reading, Mapping):
            return False
        started = reading.get("started_monotonic_s")
        answered = reading.get("answered_monotonic_s")
        rows = reading.get("processes")
        error = reading.get("error")
        count = reading.get("count")
        if (
            not _recorded_time(started)
            or not _recorded_time(answered)
            or not 0 <= previous_answer <= started <= answered < inf
            or not isinstance(error, str)
            or not isinstance(rows, list)
            or reading.get("findings") != []
        ):
            return False
        previous_answer = answered
        terminal = index == len(readings) - 1
        if error:
            if count is not None or rows or terminal:
                return False
        elif (
            type(count) is not int
            or count != len(rows)
            or terminal != (count == 0)
            or not all(isinstance(row, Mapping) for row in rows)
        ):
            return False
        try:
            roles = cohort.observe(rows)
        except ValueError:
            return False
        if "foreign" in roles or roles != tuple(row.get("role") for row in rows):
            return False
    return True


def empty_exit_census(census: Mapping[str, object]) -> bool:
    """Recognize the launcher's minimal, fully observed post-exit census."""
    return (
        census.keys() == {"campaign_lock_present", "error", "pending", "processes"}
        and census["campaign_lock_present"] is False
        and census["error"] == ""
        and census["pending"] == []
        and census["processes"] == []
    )


def empty_retirement_mailbox(observation: object) -> bool:
    """Require a successful mailbox observation with an integer zero count."""
    return (
        isinstance(observation, Mapping)
        and observation.get("error") == ""
        and type(observation.get("pending_count")) is int
        and observation["pending_count"] == 0
    )


def exit_evidence_findings(
    launch: Mapping[str, object],
    close: Mapping[str, object],
    *,
    process_count: int | None,
    signatures: Mapping[str, BuildWindowSignature],
    allow_forced: bool = False,
) -> tuple[str, ...]:
    """Require graceful request and actual exit of exactly the owned process.

    A forced termination is admissible only where the caller's campaign
    allows it (`allow_forced`), and only as its own record: the graceful
    request still had to be made and bounded, the termination names the same
    PID, path and creation time as the launch after rechecking them, and the
    exit is still observed independently. It is never read as graceful.

    A force is admissible only as the retirement flow records it: the fresh
    OS reading taken just before it matched the launch's observed identity
    and command line (`observed_process_findings`), the launch proved a new
    unnamed document (`launched_blank`), the window census after the failed
    close was complete, showed no modal window and still held the same
    document window it targeted (`force_window_findings`), and a durable
    ownership basis for the workspace was established from the campaign's
    own records. Windows and titles are auxiliary evidence; they never
    authorize a force by themselves.
    """
    found: list[str] = []
    forced = close.get("forced_termination")
    if forced is not None:
        wait = close.get("graceful_wait_seconds")
        if not allow_forced:
            found.append("forced_termination_not_permitted")
        elif (
            not isinstance(forced, Mapping)
            or forced.get("method") != "Process.Kill"
            or forced.get("pid") != launch.get("pid")
            or forced.get("rechecked_process_path") != launch.get("process_path")
            or forced.get("rechecked_process_incarnation")
            != launch.get("process_incarnation")
            or forced.get("disposable_workspace_rechecked") is not True
            or not isinstance(forced.get("ownership_basis"), str)
            or not forced.get("ownership_basis")
            or not launched_blank(launch)
            or forced.get("rechecked_command_line")
            != launch.get("observed_command_line")
            or not _same_document_window(close, forced)
            or not isinstance(forced.get("requested_at_utc"), str)
            or isinstance(wait, bool)
            or not isinstance(wait, (int, float))
            or not 0 < wait <= FORCED_TERMINATION_MAX_GRACEFUL_WAIT_SECONDS
        ):
            found.append("forced_termination_identity_unproven")
    method = close.get("method")
    if (
        close.get("pid") != launch.get("pid")
        or close.get("process_path") != launch.get("process_path")
        or close.get("process_incarnation") != launch.get("process_incarnation")
        or method not in GRACEFUL_CLOSE_METHODS
        or (
            method == "WM_CLOSE"
            and not _document_target_proven(
                launch, close.get("close_target"), signatures
            )
        )
        or close.get("requested") is not True
    ):
        found.append("graceful_close_identity_unproven")
    if (
        isinstance(process_count, bool)
        or process_count != 0
        or close.get("actual_exit_observed") is not True
    ):
        found.append("process_exit_unobserved")
    elif "process_census_readings" in close and not _retirement_census_proven(
        launch, close
    ):
        found.append("process_census_evidence_unproven")
    return tuple(found)
