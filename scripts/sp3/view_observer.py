"""Private SP-3 observer for an already guarded, credential-free lab.

The launcher supplies an independent process gate and the absolute deadline.
No mailbox, display value, control name or raw window identifier is retained.
"""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

_SHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
_SCRIPT = Path("scripts/sp3/observe.ps1")
_PHASES = {"baseline", "shown", "unfocused", "hidden", "restored"}
_COUNTS = {
    "Windows",
    "Nodes",
    "Lists",
    "Tabs",
    "Buttons",
    "Excluded",
    "MailIds",
    "LabelIds",
}
_FLAGS = {"Attributed", "Focused", "InvokeAvailable"}
_REASONS = {
    "not_observed",
    "focus",
    "limit",
    "handle",
    "provider_owner",
    "identity",
    "thread",
    "cancelled",
    "deadline",
    "provider_error",
    "candidate",
    "no_unique_selector",
    "document_only",
}


def _decode(raw: bytes) -> tuple[int, dict]:
    if len(raw) > 1024:
        raise ValueError("oversize")
    f = json.loads(raw)
    if (
        type(f) is not dict
        or set(f) != _COUNTS | _FLAGS | {"Reason", "Status", "Candidate"}
        or f["Status"] not in {"INCONCLUSIVE", "VERIFIED", "UNOBSERVABLE"}
        or f["Reason"] not in _REASONS
        or any(type(f[k]) is not int or not 0 <= f[k] <= 256 for k in _COUNTS)
        or any(type(f[k]) is not bool for k in _FLAGS)
        or type(f["Candidate"]) is not int
    ):
        raise ValueError("invalid_facts")
    return f.pop("Candidate"), f


def _invoke(
    command: list[str], deadline: float, cancelled: Callable[[], bool]
) -> bytes:
    stop = min(deadline, time.monotonic() + 35)
    if cancelled() or time.monotonic() >= stop:
        raise TimeoutError("before_start")
    child = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
    )
    try:
        while True:
            left = stop - time.monotonic()
            if left <= 0 or cancelled():
                raise TimeoutError("observation")
            try:
                out, _ = child.communicate(timeout=min(0.2, left))
            except subprocess.TimeoutExpired:
                continue
            if child.returncode != 0 or time.monotonic() >= stop or cancelled():
                raise RuntimeError("worker")
            return out
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=3)
        if child.stdout:
            child.stdout.close()


class WindowProbe:
    """Correlate the named IPC challenges and ephemeral Windows observations."""

    def __init__(
        self,
        *,
        pid: int,
        ticks: int,
        document: int,
        log_handle: int,
        deadline: float,
        cancelled: Callable[[], bool],
        guard: Callable[[], object],
    ):
        """Require positive native identifiers supplied by the private launch gate."""
        if (
            any(
                type(n) is not int or n <= 0 for n in (pid, ticks, document, log_handle)
            )
            or document == log_handle
        ):
            raise ValueError("identity")
        self.document = document
        self.log = log_handle
        self.command = [
            str(_SHELL),
            "-NoProfile",
            "-NonInteractive",
            "-Mta",
            "-File",
            str(_SCRIPT),
            "-ProcessId",
            str(pid),
            "-StartTicks",
            str(ticks),
            "-Document",
            str(document),
            "-LogHandle",
            str(log_handle),
        ]
        self.deadline = deadline
        self.cancelled = cancelled
        self.guard = guard
        self.facts: list[dict] = []
        self.handles: dict[int, int] = {}
        self.opened = 0
        self.released = True
        self.restored = False

    def _sample(self, phase: str, index: int) -> bool:
        self.guard()
        raw = _invoke([*self.command, "-Phase", phase], self.deadline, self.cancelled)
        hwnd, facts = _decode(raw)
        self.guard()
        self.facts.append(dict(phase=phase, device=index, **facts))
        if not facts["Attributed"]:
            return False
        if phase in {"shown", "unfocused"}:
            if (
                self.opened
                or index in self.handles
                or hwnd in (0, self.document, self.log)
                or facts["Windows"] != 3
            ):
                return False
            self.handles[index] = hwnd
            self.opened = index
            # A safe named hide is distinct from a usable selector or focused view.
            return True
        if hwnd or facts["Windows"] != 2 or facts["Reason"] != "document_only":
            return False
        if phase == "hidden":
            if self.opened != index:
                return False
            self.opened = 0
        return self.opened == 0

    def observe(self, phase: str, index: int) -> bool:
        """Return attribution for compensation only. Keep outcome evidence separate."""
        if phase not in _PHASES or index not in (
            {0} if phase in {"baseline", "restored"} else {1, 2}
        ):
            return False
        try:
            if phase == "restored":
                self.restored = self._sample(phase, index) and self._sample(
                    phase, index
                )
                return self.restored
            return self._sample(phase, index)
        except (Exception, KeyboardInterrupt) as ex:
            self.released = False
            reason = (
                "interrupted"
                if isinstance(ex, (TimeoutError, KeyboardInterrupt))
                else "helper_error"
            )
            self.facts.append(
                dict(phase=phase, device=index, Status="UNKNOWN", Reason=reason)
            )
            return False

    def result(self) -> dict:
        """Only return fixed fields and aggregate counts. No UI text or identifiers."""
        controls = [r for r in self.facts if r["phase"] == "shown"]
        distinct = len(set(self.handles.values())) == 2
        selectors = (
            distinct
            and [(r["phase"], r["device"]) for r in self.facts]
            == [
                ("baseline", 0),
                ("shown", 2),
                ("hidden", 2),
                ("shown", 1),
                ("hidden", 1),
                ("restored", 0),
                ("restored", 0),
            ]
            and len(controls) == 2
            and all(
                f["Status"] == "VERIFIED"
                and f["Reason"] == "candidate"
                and f["Focused"]
                and f["Attributed"]
                and f["MailIds"] == 1
                and f["InvokeAvailable"]
                and not f["Excluded"]
                for f in controls
            )
        )
        return dict(
            distinct=distinct,
            restored=self.restored,
            helper_release=self.released,
            selector_candidate=selectors and self.restored and self.released,
            observations=self.facts,
        )
