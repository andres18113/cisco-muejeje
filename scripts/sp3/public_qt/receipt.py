"""One supervised retrieval per recipient on the product-owned desktop."""

from __future__ import annotations

import math
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
)

from ..private_qt import private_contract
from ..private_qt.mail import proof, worker
from .binding import Batch, NativeTarget, bind

_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class ReceiptResult:
    """Separate the receipt observation from helper release and UI restoration."""

    verified: bool
    restored: bool
    reason: str
    protocol: dict[str, object]
    observations: dict[str, object] = field(default_factory=dict)


@dataclass
class _Session:
    """Guard the five fixed worker challenges and the independent final read."""

    target: NativeTarget
    batch: Batch
    exchange: Callable[[str, str], dict]
    reserve: Callable[[str], bool]
    capture: Callable[[str], bool]
    stop: float
    cancelled: Callable[[], bool]
    trace: worker.Trace
    stage: str = "preflight"
    restored: bool = False
    facts: dict[str, object] = field(default_factory=dict)

    def expired(self) -> bool:
        """Treat missing cancellation information as a stop."""
        return (
            self.cancelled() is not False
            or self.target.cancel.exists()
            or self.target.cancel.is_symlink()
            or time.monotonic() >= self.stop
        )

    def guard(self) -> None:
        """Check process isolation again before permission can cross the pipe."""
        if self.expired():
            raise TimeoutError
        if ImportIsolationPreflight(_ROOT).ensure_isolated().isolated is not True:
            self.stage = "preflight"
            raise ValueError("import isolation")

    def dialog(self, label: str) -> str:
        """Bind each observation to the same PC and running process."""
        self.stage = label + "_dialog"
        self.guard()
        state = self.batch.dialog(self.target.pid, self.exchange, label)
        self.facts[label] = state
        return state

    def authorize(self, phase: str) -> bool:
        """Require a fresh sample and explicit permission for each effect."""
        if phase == "authorize":
            if self.dialog("before") != "absent":
                return False
            effect = "open"
        elif phase in ("save", "baseline", "fetched"):
            if self.dialog(phase) != "recipient":
                return False
            self.stage = phase + "_capture"
            self.guard()
            if self.capture(phase) is not True:
                return False
            if phase == "fetched":
                return True
            effect = "save" if phase == "save" else "receive"
        else:
            return False
        self.stage = effect + "_reservation"
        self.guard()
        return self.reserve(effect) is True

    def observe(self) -> bool:
        """Complete one child exchange without replaying a possible effect."""
        self.guard()
        self.stage = "launch"
        profile = self.batch.profile(self.target)
        child = self.batch.start(self.target)
        raw, state, code = worker._interact(
            child,
            self.trace,
            self.stop,
            self.target.cancel,
            batch=True,
            profile=profile,
            inspect=False,
            authorize=self.authorize,
            sample=lambda: self.dialog("dialog"),
            expired=self.expired,
        )
        self.trace.phase = "decode"
        reading = private_contract.decode_batch(
            raw, state, profile=profile, devices=self.batch.devices
        )
        diagnostic = reading["Diagnostic"]
        self.facts.update(phase=diagnostic["Phase"], cause=diagnostic["Cause"])
        if "Window" in reading:
            self.facts["window"] = reading["Window"]
        tab = reading.get("Tab") or {}
        mail = tab.get("Mail") or {}
        if mail:
            self.facts.update(
                mail=mail["Stage"],
                setup=mail["Setup"]["Stage"],
                rows=mail["Rows"],
                reads=mail["RowReads"],
            )
        self.trace.phase = "returned"
        exact = self.trace == worker.Trace(
            phase="returned", sent=5, complete=True, exited=True
        )
        if code or not self.trace.exited:
            self.stage = "helper_exit"
            return False
        if reading["Restored"] is True:
            stopped = self.stage
            self.restored = self.dialog("released") == "absent" and not self.expired()
            if self.restored:
                self.stage = stopped
        if not exact:
            return False
        self.stage = "restoration"
        if not self.restored:
            return False
        self.stage = "closed_capture"
        self.guard()
        if self.capture("closed") is not True or self.expired():
            return False
        self.stage = "mail_evidence"
        return (
            reading["DialogStatus"] == "VERIFIED"
            and reading["Dialog"] == "recipient"
            and tab.get("EmailAttempted") is tab.get("EmailReturned") is True
            and tab.get("ScopedButton") == "VERIFIED"
            and proof.rows_match(mail, self.batch.messages)
        )


def receive(
    target: NativeTarget,
    *,
    devices: Mapping[str, str],
    recipient: str,
    expected: Sequence[tuple[str, str]],
    exchange: Callable[[str, str], dict],
    reserve: Callable[[str], bool],
    capture: Callable[[str], bool],
    deadline: float,
    cancelled: Callable[[], bool],
) -> ReceiptResult:
    """Retrieve one batch with a monotonic deadline and no retry.

    The owner reserves open, save and receive once. Its independent IPC reader
    checks both mailboxes at save, baseline, fetched and closed. A denied check,
    a lost response or an uncertain helper exit cannot verify the receipt.
    """
    trace = worker.Trace()
    session = None
    verified = False
    try:
        if type(target) is not NativeTarget or type(deadline) not in (int, float):
            raise ValueError("target")
        target.validate()
        if not math.isfinite(deadline):
            raise ValueError("deadline")
        session = _Session(
            target,
            bind(devices, recipient, expected),
            exchange,
            reserve,
            capture,
            min(deadline, time.monotonic() + 115),
            cancelled,
            trace,
        )
        verified = session.observe()
    except (TimeoutError, subprocess.TimeoutExpired):
        trace.reason = "deadline_or_cancel"
    except (Exception, KeyboardInterrupt):
        # A helper or callback may surface private values in an exception.
        trace.reason = "unconfirmed"
    if session is None:
        return ReceiptResult(False, False, "binding", asdict(trace))
    return ReceiptResult(
        verified,
        session.restored,
        "none" if verified else session.stage,
        asdict(trace),
        session.facts,
    )
