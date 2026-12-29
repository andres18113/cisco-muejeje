"""Single-use exchanges with the configured helper on the owned non-input desktop."""

from __future__ import annotations

import math
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from packet_tracer_mcp.infrastructure.execution.mail_lab.qt.pipe import (
    _SENDERS,
    _SHELL,
    Trace,
    _interact,
    desktop_environment,
    exchange,
)

__all__ = ["Target", "Trace", "exchange", "run"]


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
