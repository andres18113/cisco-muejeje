"""Append-only exchange journal on Windows, independently witnessed by the WSL host."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import asdict
from pathlib import Path

from packet_tracer_mcp.application.use_cases.mail_flow import (
    Approval,
    canonical,
    digest,
    require,
)
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.shared.utils import resolve_within

MAX_RECORD = 128 * 1024
MAX_EVENTS = 5000


def _head(previous: bytes, raw: bytes) -> bytes:
    return hashlib.sha256(previous + raw).digest()


class MailFlowHistory:
    """One writer, append-before-handoff, with an independent CAS for every event."""

    def __init__(self, store: Path, witness: Path, job: str) -> None:
        """Reject path substitution before creating either permanent name."""
        if type(job) is not str or not re.fullmatch("[a-f0-9]{32}", job):
            raise ValueError("Bad mail job.")
        self.job = job
        self.identity = digest(["mail-exchange", job])
        self.directory = resolve_within(store, job)
        self.authority = resolve_within(witness, job)
        for path, parent in ((self.directory, store), (self.authority, witness)):
            require(path == parent / job, "redirected_history")
        self.head = bytes(32)
        self.count = 0
        self.finished = False

    def _witness(self) -> SQLiteMailWitness:
        witness = SQLiteMailWitness(self.authority)
        witness.require_separate(self.directory)
        return witness

    def begin(self, grant: Approval) -> None:
        """Reserve both names permanently, even if startup is interrupted."""
        require(self.job == grant.job, "different_job")
        self.authority.mkdir(mode=0o700)
        self.directory.mkdir(mode=0o700)
        self.append("approved", asdict(grant))

    def append(self, event: str, data: dict) -> None:
        """Commit exactly one canonical event. An ambiguous write stops this run."""
        require(not self.finished and self.count < MAX_EVENTS, "journal_closed")
        require((self.count == 0) == (event == "approved"), "journal_sequence")
        raw = canonical({"event": event, "data": data, "index": self.count})
        require(len(raw) <= MAX_RECORD, "event_size")
        head = _head(self.head, raw)
        witness = self._witness()
        target = resolve_within(self.directory, f"{self.count:05}.json")
        self.finished = True
        with target.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        confirmed = (
            witness.initialize(self.identity, head)
            if self.count == 0
            else witness.advance(self.identity, self.head, head)
        )
        require(
            confirmed is True and witness.current(self.identity) == head,
            "unwitnessed_event",
        )
        self.head = head
        self.count += 1
        self.finished = event == "result"

    def read(self) -> dict:
        """Reconstruct status without the worker, the bridge or any mail effects."""
        witness = self._witness()
        expected = witness.current(self.identity)
        items = sorted(self.directory.iterdir())
        require(0 < len(items) <= MAX_EVENTS, "incomplete_history")
        head = bytes(32)
        last = ""
        for i, path in enumerate(items):
            info = path.lstat()
            require(
                path.name == f"{i:05}.json"
                and stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and info.st_size <= MAX_RECORD
                and path.resolve(strict=True) == path
                and last != "result",
                "unexpected_event",
            )
            raw = path.read_bytes()
            row = json.loads(raw)
            require(canonical(row) == raw and row["index"] == i, "damaged_event")
            head = _head(head, raw)
            last = row["event"]
            if i == 0:
                grant = Approval(**row["data"])
                require(last == "approved" and grant.job == self.job, "wrong_history")
        require(witness.current(self.identity) == expected == head, "stale_history")
        if last != "result":
            return {
                "status": "INTERRUPTED",
                "job": self.job,
                "last_event": last,
                "events": len(items),
            }
        result = row["data"]
        require(
            result["job"] == self.job and result["approval"] == grant.identity,
            "wrong_approval",
        )
        return {**result, "events": len(items), "witness": head.hex()}
