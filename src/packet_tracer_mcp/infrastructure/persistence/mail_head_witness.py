"""Independent authority over the latest accepted mail ledger head.

The host must supply a witness outside both the ledger's administration and
restore domain. Separate paths are necessary for this reference adapter but
cannot establish that operational guarantee. Never select a witness from
caller data or rebuild it from a ledger backup.
"""

from __future__ import annotations

import os
import re
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Protocol

from packet_tracer_mcp.shared.utils import resolve_within


class MailHeadWitness(Protocol):
    """Durable, independently authenticated, linearizable head authority."""

    def initialize(self, identity: str, head: bytes) -> bool:
        """Provision a new identity once. Never replace existing state."""
        ...

    def current(self, identity: str) -> bytes:
        """Return the exact committed head or raise on missing authority."""
        ...

    def advance(self, identity: str, previous: bytes, head: bytes) -> bool:
        """Commit a new head only if previous is still current."""
        ...


_ERROR = "Mail witness is unavailable."
_SCHEMA = """CREATE TABLE history(
 generation INTEGER PRIMARY KEY, identity TEXT NOT NULL, head BLOB UNIQUE NOT NULL
)"""


def _validate(identity: str, *heads: bytes) -> None:
    if (
        type(identity) is not str
        or not re.fullmatch("[a-f0-9]{64}", identity)
        or any(type(h) is not bytes or len(h) != 32 for h in heads)
    ):
        raise ValueError("Invalid witness input.")


class SQLiteMailWitness:
    """Reference append-only history for tests on a separate, trusted volume.

    No user input may choose the root. A local filesystem cannot attest to
    independent administration or protect against rollback of both volumes.
    """

    def __init__(self, root: Path) -> None:
        """Select an existing private directory without initializing state."""
        self._root = root.absolute()
        self._file = self._root / "mail-witness.sqlite3"
        self._check_path()

    def _check_path(self) -> None:
        if (
            self._root.resolve(strict=True) != self._root
            or not self._root.is_dir()
            or self._file.is_symlink()
            or resolve_within(self._root, self._file.name) != self._file
        ):
            raise OSError(_ERROR)

    def require_separate(self, ledger_root: Path) -> None:
        """Reject equal and nested paths within one local backup tree."""
        self._check_path()
        if self._root.is_relative_to(ledger_root) or ledger_root.is_relative_to(
            self._root
        ):
            raise OSError(_ERROR)

    @contextmanager
    def _transaction(self, *, initial: bool = False) -> Iterator[sqlite3.Connection]:
        self._check_path()
        if initial:
            os.close(os.open(self._file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        info = self._file.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError(_ERROR)
        try:
            with (
                closing(
                    sqlite3.connect(
                        self._file.as_uri() + "?mode=rw", uri=True, isolation_level=None
                    )
                ) as db,
                db,
            ):
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN EXCLUSIVE")
                if initial:
                    db.execute(_SCHEMA)
                if db.execute(
                    "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"
                ).fetchall() != [(_SCHEMA,)] or db.execute(
                    "PRAGMA integrity_check(1)"
                ).fetchone() != ("ok",):
                    raise OSError(_ERROR)
                yield db
        except sqlite3.Error as exc:
            raise OSError(_ERROR) from exc

    def initialize(self, identity: str, head: bytes) -> bool:
        """Bootstrap once under exclusive file creation."""
        _validate(identity, head)
        with self._transaction(initial=True) as db:
            db.execute(
                "INSERT INTO history(identity,head) VALUES(?,?)", (identity, head)
            )
        return True

    def current(self, identity: str) -> bytes:
        """Read the latest committed head for the single pinned identity."""
        _validate(identity)
        with self._transaction() as db:
            row = db.execute(
                "SELECT identity,head FROM history ORDER BY generation DESC LIMIT 1"
            ).fetchone()
            if row is None or row[0] != identity:
                raise OSError(_ERROR)
            _validate(identity, row[1])
            return row[1]

    def advance(self, identity: str, previous: bytes, head: bytes) -> bool:
        """Atomically append a fresh head only when its parent is current."""
        _validate(identity, previous, head)
        with self._transaction() as db:
            return (
                db.execute(
                    """INSERT INTO history(identity,head)
                SELECT ?,? FROM history
                WHERE generation=(SELECT MAX(generation) FROM history)
                AND identity=? AND head=?
                ON CONFLICT(head) DO NOTHING""",
                    (identity, head, identity, previous),
                ).rowcount
                == 1
            )
