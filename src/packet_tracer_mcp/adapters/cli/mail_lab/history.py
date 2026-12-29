"""Append-only exchange journal on Windows, independently witnessed by the WSL host."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from dataclasses import asdict, replace
from itertools import islice
from pathlib import Path

from packet_tracer_mcp.application.use_cases.mail_flow import (
    Approval,
    Refused,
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


def _directory(path: Path) -> os.stat_result:
    info = path.lstat()
    require(
        stat.S_ISDIR(info.st_mode) and path.resolve(strict=True) == path,
        "redirected_history",
    )
    return info


def _record(event: object, data: object) -> None:
    require(
        type(event) is str
        and re.fullmatch(r"[A-Za-z0-9_.:-]{1,110}", event)
        and type(data) is dict,
        "invalid_event",
    )


def _read_record(path: Path) -> bytes:
    # The WSL host must never follow a newly substituted link or block on a FIFO.
    if sys.platform != "linux":
        raise Refused("linux_host_required")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and 0 < info.st_size <= MAX_RECORD
            and path.resolve(strict=True) == path,
            "unexpected_event",
        )
        raw = stream.read(MAX_RECORD + 1)
        require(
            len(raw) == info.st_size and os.path.samestat(info, path.lstat()),
            "changed_event",
        )
        return raw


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
        self._roots = {p: _directory(p) for p in (store, witness)}
        for path, parent in ((self.directory, store), (self.authority, witness)):
            require(path == parent / job, "redirected_history")
        self.head = bytes(32)
        self.count = 0
        self.finished = False

    def _check_roots(self) -> None:
        for path, original in self._roots.items():
            require(os.path.samestat(_directory(path), original), "replaced_history")

    def _witness(self) -> SQLiteMailWitness:
        self._check_roots()
        for path in (self.directory, self.authority):
            if path not in self._roots:
                self._roots[path] = _directory(path)
        witness = SQLiteMailWitness(self.authority)
        witness.require_separate(self.directory)
        return witness

    def begin(self, grant: Approval) -> None:
        """Reserve both names permanently, even if startup is interrupted."""
        require(self.job == grant.job, "different_job")
        self._check_roots()
        self.authority.mkdir(mode=0o700)
        self.directory.mkdir(mode=0o700)
        for path in (self.authority, self.directory):
            self._roots[path] = _directory(path)
        self.append("approved", asdict(grant))

    def append(self, event: str, data: dict) -> None:
        """Commit exactly one canonical event. An ambiguous write stops this run."""
        _record(event, data)
        require(not self.finished and self.count < MAX_EVENTS, "journal_closed")
        require((self.count == 0) == (event == "approved"), "journal_sequence")
        raw = canonical({"event": event, "data": data, "index": self.count})
        require(len(raw) <= MAX_RECORD, "event_size")
        head = _head(self.head, raw)
        witness = self._witness()
        name = f"{self.count:05}.json"
        target = resolve_within(self.directory, name)
        require(target == self.directory / name, "redirected_event")
        self.finished = True
        with target.open("xb") as stream:
            require(stream.write(raw) == len(raw), "short_write")
            stream.flush()
            os.fsync(stream.fileno())
            info = os.fstat(stream.fileno())
        self._check_roots()
        require(
            info.st_nlink == 1 and os.path.samestat(info, target.lstat()),
            "changed_event",
        )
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

    def read(self, approval: Approval) -> dict:
        """Reconstruct status without the worker, the bridge or any mail effects."""
        require(approval.job == self.job, "different_job")
        witness = self._witness()
        expected = witness.current(self.identity)
        items = sorted(islice(self.directory.iterdir(), MAX_EVENTS + 1))
        require(0 < len(items) <= MAX_EVENTS, "incomplete_history")
        head = bytes(32)
        last = ""
        for i, path in enumerate(items):
            require(
                path.name == f"{i:05}.json" and last != "result",
                "unexpected_event",
            )
            raw = _read_record(path)
            row = json.loads(raw)
            require(
                type(row) is dict
                and set(row) == {"event", "data", "index"}
                and canonical(row) == raw
                and type(row["index"]) is int
                and row["index"] == i,
                "damaged_event",
            )
            _record(row["event"], row["data"])
            head = _head(head, raw)
            last = row["event"]
            require((i == 0) == (last == "approved"), "journal_sequence")
            if i == 0:
                grant = Approval(**row["data"])
                # A status-only launch has a new deadline. Keep the original witnessed
                # identity for the terminal result and bind every other field.
                require(
                    grant == replace(approval, expires=grant.expires), "wrong_history"
                )
        self._check_roots()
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
            result["status"] in ("VERIFIED", "STOPPED")
            and result["approval"] == grant.identity
            and all(
                result[key] == getattr(grant, key)
                for key in ("job", "profile", "source", "tree", "inventory")
            ),
            "wrong_approval",
        )
        return {**result, "events": len(items), "witness": head.hex()}
