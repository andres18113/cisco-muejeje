"""Own the native worker, its single-use approval and an independent WSL witness."""

from __future__ import annotations

import json
import os
import re
import select
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO

from packet_tracer_mcp.application.use_cases.mail_flow import (
    Approval,
    Refused,
    canonical,
    digest,
    require,
)
from packet_tracer_mcp.shared.utils import resolve_within

from .history import MAX_RECORD, MailFlowHistory


def _frame(stream: BinaryIO, deadline: float) -> bytes | None:
    """Read one bounded line from an unbuffered WSL pipe before the deadline."""
    pending = bytearray()
    while True:
        left = deadline - time.monotonic()
        require(left > 0 and select.select([stream], [], [], left)[0], "worker_timeout")
        chunk = os.read(stream.fileno(), min(16384, MAX_RECORD + 1 - len(pending)))
        if not chunk:
            require(not pending, "truncated_frame")
            return None
        pending.extend(chunk)
        require(len(pending) <= MAX_RECORD, "worker_limit")
        if b"\n" in chunk:
            # The worker cannot have started another frame before this ACK.
            require(chunk.index(b"\n") == len(chunk) - 1, "pipelined_event")
            return bytes(pending[:-1]).removesuffix(b"\r")


def _label(data: dict, key: str) -> str:
    value = data.get(key)
    require(
        (
            set(data) == {key}
            or (key == "name" and set(data) == {"name", "calls", "seconds"})
        )
        and type(value) is str
        and re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", value),
        "invalid_label",
    )
    return value


@dataclass(frozen=True)
class NativeCheckout:
    """The administrator chooses these paths when starting the dedicated stdio host."""

    root: Path
    git_directory: str

    def command(self, mode: str, *args: str) -> list[str]:
        """Use the reviewed interpreter directly, without a shell or a search path."""
        return [
            str(resolve_within(self.root, ".venv", "Scripts", "python.exe")),
            "-I",
            "-B",
            "-m",
            "packet_tracer_mcp.adapters.cli.mail_lab.native",
            mode,
            self.git_directory,
            *args,
        ]

    def inspect(self) -> dict:
        """Read native source and environment identity without starting Packet Tracer."""
        result = subprocess.run(
            self.command("inspect"),
            cwd=self.root,
            check=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=90,
        )
        return json.loads(result.stdout)


class MailFlowHost:
    """Expose exactly one job, allowing read-only queries during and after execution."""

    def __init__(
        self, grant: Approval, native: NativeCheckout, witness: Path, *, enabled: bool
    ) -> None:
        """Bind a single public job to a separate, owner-private witness."""
        self.approval = grant
        self.native = native
        self.enabled = enabled
        self._lock = threading.Lock()
        self._active = False
        self._progress = "pending"
        self._failure = ""
        base = resolve_within(native.root, "data", "mail-exchange")
        require(base == native.root / "data" / "mail-exchange", "redirected_store")
        if enabled:
            base.mkdir(parents=True, exist_ok=True)
            witness.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(
            witness.resolve() == witness
            and witness.stat().st_uid == os.getuid()
            and witness.stat().st_mode & 0o077 == 0
            and witness.stat().st_dev != base.stat().st_dev,
            "independent_witness_required",
        )
        self._history = MailFlowHistory(base, witness, grant.job)

    def start(self, job: str, profile: str) -> dict:
        """Claim synchronously. Only the successful claim creates a native worker."""
        grant = self.approval
        if (
            not self.enabled
            or (job, profile) != (grant.job, grant.profile)
            or time.time() >= grant.expires
        ):
            return {"status": "REFUSED", "reason": "not_authorized"}
        with self._lock:
            if self._active:
                return {"status": "REFUSED", "reason": "already_started"}
            try:
                self._history.begin(grant)
            except FileExistsError:
                return {"status": "REFUSED", "reason": "already_reserved"}
            except (OSError, ValueError, Refused):
                return {"status": "REFUSED", "reason": "reservation_unavailable"}
            self._active = True
            try:
                threading.Thread(
                    target=self._run, daemon=False, name="mail-exchange"
                ).start()
            except RuntimeError:
                self._active = False
                return {"status": "REFUSED", "reason": "worker_unavailable"}
        return {"status": "STARTED", "job": job, "profile": profile}

    def status(self, job: str) -> dict:
        """Never launch a process or repair an incomplete history from a lookup."""
        if job != self.approval.job:
            return {"status": "REFUSED", "reason": "different_job"}
        with self._lock:
            if self._active:
                return {"status": "RUNNING", "job": job, "stage": self._progress}
            try:
                return self._history.read(self.approval)
            except (ValueError, OSError, KeyError, TypeError, Refused, RecursionError):
                return {
                    "status": "UNAVAILABLE",
                    "job": job,
                    "reason": self._failure or "history_unverified",
                }

    def _run(self) -> None:
        try:
            result = self._launch()
            self._history.append("result", result)
        except Exception as exc:
            self._failure = type(exc).__name__
        finally:
            with self._lock:
                self._active = False

    def _launch(self) -> dict:
        grant = self.approval
        seen = set()
        remaining = grant.expires - time.time()
        require(remaining > 0, "expired")
        deadline = time.monotonic() + min(remaining, grant.limit.seconds + 120)
        child = subprocess.Popen(
            self.native.command("start", canonical(asdict(grant)).decode("ascii")),
            cwd=self.native.root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        # Never use a process context manager here. A broken pipe must not terminate
        # a worker or retry an action with an unknown outcome.
        assert child.stdin and child.stdout
        outcome = {}
        closure = {}
        error = ""
        birth = None
        exited = False
        try:
            with child.stdout, child.stdin:
                while (line := _frame(child.stdout, deadline)) is not None:
                    frame = json.loads(line)
                    require(
                        type(frame) is dict
                        and set(frame) == {"event", "data", "approval"}
                        and line == canonical(frame)
                        and frame["approval"] == grant.identity
                        and frame["event"] not in ("approved", "result")
                        and not closure,
                        "unbound_event",
                    )
                    event, data = frame["event"], frame["data"]
                    require(
                        type(data) is dict and type(event) is str and len(event) <= 110,
                        "invalid_event",
                    )
                    if event == "reserve":
                        effect = _label(data, "effect")
                        require(effect not in seen and not exited, "effect_replay")
                        require(time.time() < grant.expires, "expired")
                        seen.add(effect)
                    if event == "stage":
                        self._progress = _label(data, "name")
                    if event == "failure":
                        reason = _label(data, "reason")
                        error = error or reason
                    if event == "birth":
                        require(
                            birth is None
                            and "process-launch" in seen
                            and set(data) == {"pid", "tid", "creation_ticks"}
                            and all(type(v) is int and v > 0 for v in data.values()),
                            "invalid_birth",
                        )
                        birth = data
                    if event == "outcome":
                        require(
                            birth and not outcome and data and not exited,
                            "invalid_outcome",
                        )
                        outcome = data
                    if event == "exit":
                        require(
                            birth
                            and not exited
                            and set(data) == {"pid", "ticks", "code"}
                            and all(type(v) is int for v in data.values())
                            and data["pid"] == birth["pid"]
                            and data["ticks"] == birth["creation_ticks"]
                            and data["code"] == 0,
                            "invalid_exit",
                        )
                        exited = True
                    if event == "release":
                        require(
                            type(data.get("normal_exit")) is bool
                            and all(
                                data.get(k) is True
                                for k in (
                                    "helpers_absent",
                                    "desktop_absent",
                                    "claim_released",
                                )
                            ),
                            "invalid_release",
                        )
                        closure = data
                    self._history.append(event, data)
                    ack = digest(frame).encode("ascii") + b"\n"
                    left = deadline - time.monotonic()
                    require(
                        left > 0 and select.select([], [child.stdin], [], left)[1],
                        "ack_timeout",
                    )
                    require(child.stdin.write(ack) == len(ack), "ack_lost")
                    child.stdin.flush()
            code = child.wait(timeout=max(0, min(30, deadline - time.monotonic())))
        finally:
            # Closing the pipes revokes further handoffs. Reap a disconnected
            # child without delaying the deadline or sending a process signal.
            if child.poll() is None:
                threading.Thread(
                    target=child.wait, daemon=True, name="mail-worker-exit"
                ).start()
        if code == 0:
            require(
                birth and outcome and exited and closure.get("normal_exit") is True,
                "incomplete_worker",
            )
        return _result(grant, seen, code, outcome, closure, error)


def _result(
    grant: Approval, seen: set[str], code: int, outcome: dict, closure: dict, error: str
) -> dict:
    """Require positive terminal facts independently of subprocess return status."""
    profile = grant.limit
    n = len(profile.sites)
    plan = profile.plan(grant.job)
    rows = outcome.get("messages", [])
    expected = [(op.index, op.sender, op.recipient) for op in plan.messages()]
    pairs = [(r.get("index"), r.get("from"), r.get("to")) for r in rows]
    recipients = {to for _, _, to in expected}
    complete = (
        code == 0
        and not error
        and all(
            closure.get(key) is True
            for key in (
                "normal_exit",
                "helpers_absent",
                "desktop_absent",
                "claim_released",
            )
        )
        and outcome.get("restorations") == 2
        and outcome.get("http_closed") is True
        and outcome.get("configured") == n
        and outcome.get("mailboxes") == len(recipients)
        and (not profile.dhcp or outcome.get("dhcp") == "VERIFIED")
        and pairs == expected
        and len(expected) == plan.count
        and all(
            r.get("delivery") == r.get("client_receipt") == "VERIFIED" for r in rows
        )
        and {f"send-{i}" for i, _, _ in expected} <= seen
        and {f"pc-{i}-receive" for i in recipients} <= seen
    )
    return {
        "status": "VERIFIED" if complete else "STOPPED",
        "job": grant.job,
        "profile": grant.profile,
        "approval": grant.identity,
        "source": grant.source,
        "tree": grant.tree,
        "inventory": grant.inventory,
        "reason": "" if complete else (error or "incomplete_evidence"),
        "planned": plan.count,
        "outcome": outcome,
        "cleanup": closure,
        "worker_exit": code,
    }
