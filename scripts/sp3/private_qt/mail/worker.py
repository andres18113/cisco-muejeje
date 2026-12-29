"""Single-use exchanges with the configured helper on the owned non-input desktop."""

from __future__ import annotations

import math
import os
import queue
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

_SENDERS = {"A1": "user01", "A1-reply": "user02", "A2": "user04", "A3": "user07"}
_SHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
_LIMIT = 8192
# Leave the isolated child time to release a button, tab, dialog, list and
# menu, even when the budget for observations or actions has expired.
_RELEASE_SECONDS = 20.0


@dataclass(frozen=True)
class Target:
    """Inputs previously bound to a reviewed deployment and process incarnation."""

    profile: str
    pid: int
    ticks: int
    document: int
    log: int
    cancel: Path
    sender: str
    subject: str

    def validate(self) -> None:
        """Reject unknown profiles and unexpected data before spawning a child."""
        if not (
            type(self.profile) is str
            and self.profile in _SENDERS
            and all(
                type(x) is int and x > 0
                for x in (self.pid, self.ticks, self.document, self.log)
            )
            and self.document != self.log
            and self.cancel.resolve() == self.cancel
            and self.cancel.name == "CANCEL"
            and self.cancel.parent.is_dir()
            and type(self.sender) is str
            and self.sender.startswith(_SENDERS[self.profile] + "@")
            and re.fullmatch(r"user[0-9]{2}@[a-z0-9.-]{1,253}", self.sender)
            and type(self.subject) is str
            and re.fullmatch(r"MCP-E6-MAIL-[a-f0-9]{32}", self.subject)
        ):
            raise ValueError("private target")


@dataclass
class Trace:
    """Bounded protocol observations. All names come from the supervisor."""

    phase: str = "start"
    sent: int = 0
    complete: bool = False
    exited: bool = False
    killed: bool = False
    revoked: bool = False
    reason: str = "none"


def exchange(
    profile: str,
    inspect: bool,
    receive: Callable[[], bytes | None],
    send: Callable[[str], None],
    authorize: Callable[[str], bool],
    sample: Callable[[], str],
    expired: Callable[[], bool],
    trace: Trace,
    *,
    batch: bool = False,
) -> tuple[bytes, str]:
    """Issue each allowance once, after its own check and before its deadline."""
    if (
        type(profile) is not str
        or type(batch) is not bool
        or (
            (inspect or not re.fullmatch(r"B[0-9a-f]{64}", profile))
            if batch
            else profile not in _SENDERS
        )
        or type(inspect) is not bool
        or trace != Trace()
    ):
        raise ValueError("profile")
    state = "unrequested"
    phases = (
        ("inspect",)
        if inspect
        else ("authorize", "observe", "save", "baseline", "fetched")
    )
    permitted = True

    def guard() -> None:
        if expired() is not False:
            raise TimeoutError()

    for phase in (*phases, "result"):
        trace.phase = phase
        guard()
        raw = receive()
        guard()
        if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
            raise ValueError("framing")
        if raw.startswith(b"{"):
            if receive() is not None:
                raise ValueError("trailing data")
            guard()
            trace.complete = phase == "result" and permitted
            trace.phase = "eof"
            return raw, state
        request = phase + ":" + profile if phase in ("authorize", "inspect") else phase
        if not permitted or phase == "result" or raw != request.encode("ascii"):
            raise ValueError("sequence")
        if phase == "observe":
            state = sample()
            if type(state) is not str or state not in (
                "absent",
                "recipient",
                "unfocused",
                "unknown",
                "other",
            ):
                raise ValueError("dialog")
            permitted = state == "recipient"
            answer = state
        else:
            permitted = authorize(phase) is True
            answer = "allow" if permitted else "stop"
        guard()
        send(answer)
        trace.sent += 1
    raise ValueError("missing result")


def _command(target: Target, inspect: bool) -> list[str]:
    return [
        str(_SHELL),
        "-NoProfile",
        "-NonInteractive",
        "-Mta",
        "-File",
        str(Path(__file__).resolve().with_name("Configured.ps1")),
        "-ProcessId",
        str(target.pid),
        "-StartTicks",
        str(target.ticks),
        "-Document",
        str(target.document),
        "-LogHandle",
        str(target.log),
        "-Profile",
        target.profile,
        *(["-Inspect"] if inspect else []),
    ]


def _environment(target: Target) -> dict[str, str]:
    return dict(
        desktop_environment(target.cancel),
        SP3_SENDER=target.sender,
        SP3_SUBJECT=target.subject,
    )


def desktop_environment(cancel: Path) -> dict[str, str]:
    """Limit helper inheritance to the owned desktop and operating system."""
    desktop = os.environ.get("SP3_DESK", "")
    if not re.fullmatch(r"SP3D[0-9a-f]{32}", desktop):
        raise ValueError("desktop")
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "COMSPEC",
    }
    return dict(
        {k: v for k, v in os.environ.items() if k.upper() in allowed},
        SP3_DESK=desktop,
        SP3_CANCEL_PATH=str(cancel),
    )


def _lines(stream, inbox: queue.Queue[bytes | None]) -> None:
    # At most five challenges, one terminal JSON object and a real EOF.
    try:
        for _ in range(7):
            raw = stream.readline(_LIMIT + 3)
            if raw == b"":
                inbox.put(None)
                return
            line = raw.removesuffix(b"\n").removesuffix(b"\r")
            if not raw.endswith(b"\n") or not 0 < len(line) <= _LIMIT or b"\r" in line:
                inbox.put(b"")
                return
            inbox.put(line)
    except (ValueError, OSError):
        inbox.put(b"")


def _interact(
    child: subprocess.Popen[bytes], trace: Trace, stop: float, cancel: Path, **actions
) -> tuple[bytes, str, int]:
    inbox: queue.Queue[bytes | None] = queue.Queue()
    incoming, outgoing = child.stdout, child.stdin
    if incoming is None or outgoing is None:
        raise ValueError("pipe")
    pump = threading.Thread(target=_lines, args=(incoming, inbox), daemon=True)

    def receive() -> bytes | None:
        while actions["expired"]() is False:
            try:
                return inbox.get(timeout=0.05)
            except queue.Empty:
                continue
        raise TimeoutError()

    def send(message: str) -> None:
        outgoing.write(message.encode("ascii") + b"\n")
        outgoing.flush()

    returned = False
    try:
        pump.start()
        raw, state = exchange(receive=receive, send=send, trace=trace, **actions)
        code = child.wait(timeout=max(0.0, stop - time.monotonic()))
        returned = True
        return raw, state, code
    finally:
        if not returned:
            # Publish revocation before EOF. Never replace an existing signal.
            try:
                with cancel.open("xb"):
                    pass
                trace.revoked = True
            except FileExistsError:
                trace.revoked = True
            except OSError:
                trace.revoked = False
        try:
            outgoing.close()
        except OSError:
            pass
        if child.poll() is None:
            try:
                child.wait(timeout=_RELEASE_SECONDS)
            except subprocess.TimeoutExpired:
                # Only our ephemeral PowerShell peer. Never target Packet Tracer.
                trace.killed = True
                child.kill()
                child.wait(timeout=3)
        pump.join(timeout=1)
        if pump.is_alive():
            raise RuntimeError("pipe held")
        incoming.close()
        trace.exited = child.poll() is not None


def run(
    target: Target,
    *,
    inspect: bool,
    deadline: float,
    cancelled: Callable[[], bool],
    authorize: Callable[[str], bool],
    sample: Callable[[], str],
    decode: Callable[[bytes, str], dict],
) -> dict:
    """Return only observations checked by the profile decoder and supervisor."""
    trace = Trace()
    unknown = {"Status": "UNKNOWN", "Restored": False}
    result = unknown
    try:
        target.validate()
        if (
            type(inspect) is not bool
            or type(deadline) is not float
            or not math.isfinite(deadline)
        ):
            raise ValueError("parameters")
        stop = min(deadline, time.monotonic() + 115)

        def expired() -> bool:
            return (
                cancelled() is not False
                or target.cancel.exists()
                or target.cancel.is_symlink()
                or time.monotonic() >= stop
            )

        if expired():
            raise TimeoutError()
        child = subprocess.Popen(
            _command(target, inspect),
            env=_environment(target),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        raw, state, code = _interact(
            child,
            trace,
            stop,
            target.cancel,
            profile=target.profile,
            inspect=inspect,
            authorize=authorize,
            sample=sample,
            expired=expired,
        )
        trace.phase = "decode"
        reading = decode(raw, state)
        if expired() or not trace.exited:
            raise TimeoutError()
        if code or not trace.complete:
            trace.reason = "worker" if code else "incomplete"
            result = (
                {**reading, **unknown}
                if not code or reading.get("Status") == "UNKNOWN"
                else unknown
            )
        else:
            result = reading
        trace.phase = "returned"
    except (TimeoutError, subprocess.TimeoutExpired):
        trace.reason = "deadline_or_cancel"
    except (Exception, KeyboardInterrupt):
        trace.reason = "unconfirmed"
    return {**result, "Protocol": asdict(trace)}
