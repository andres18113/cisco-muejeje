"""Private, restart-safe, single-use reservations for synthetic mail.

The host pins the identity and an existing, application-owned directory.
Only trusted provisioning may call create. An interrupted commit can leave
the pin ahead of SQLite. This makes the ledger unavailable, never reusable.
Restoring both files from a backup requires external rollback protection.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from packet_tracer_mcp.shared.utils import resolve_within

_SCHEMA = """CREATE TABLE operations(
 owner TEXT NOT NULL, operation TEXT PRIMARY KEY NOT NULL, binding TEXT NOT NULL,
 sender TEXT NOT NULL UNIQUE, message TEXT NOT NULL UNIQUE,
 dispatch TEXT NOT NULL DEFAULT 'UNKNOWN', copy TEXT NOT NULL DEFAULT 'UNKNOWN',
 delivery TEXT NOT NULL DEFAULT 'UNKNOWN', finished INTEGER NOT NULL DEFAULT 0
)"""
_DISPATCH = {"VERIFIED", "FAILED", "UNKNOWN"}
_COPY = _DISPATCH | {"INCONCLUSIVE", "UNOBSERVABLE", "BLOCKED"}
_ERROR = "Mail reservation history is unavailable."


def _digests(*values: str) -> None:
    if any(
        type(value) is not str or not re.fullmatch("[a-f0-9]{64}", value)
        for value in values
    ):
        raise ValueError("Invalid mail reservation identity.")


def _regular(path: Path) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino:
        raise OSError(_ERROR)
    return info


class MailOperationStore:
    """Serialize reservations and settlement across threads and processes."""

    def __init__(self, root: Path, identity: str) -> None:
        """Reopen only a complete ledger belonging to the pinned deployment."""
        _digests(identity)
        self._identity = identity
        self._db, self._pin = self._paths(root)
        with self._transaction():
            pass

    @staticmethod
    def _paths(root: Path) -> tuple[Path, Path]:
        root = root.absolute()
        if root.resolve(strict=True) != root or not root.is_dir():
            raise OSError(_ERROR)
        db = root / "mail-operations.sqlite3"
        pin = root / "mail-operations.pin"
        for path in (db, pin):
            if path.is_symlink() or resolve_within(root, path.name) != path:
                raise OSError(_ERROR)
        return db, pin

    @classmethod
    def create(cls, root: Path, identity: str) -> MailOperationStore:
        """Provision both files exclusively, retaining any partial artifacts."""
        _digests(identity)
        db, pin = cls._paths(root)
        for path in (pin, db):
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        store = cls.__new__(cls)
        store._db, store._pin, store._identity = db, pin, identity
        with store._transaction(initial=True) as conn:
            conn.execute(_SCHEMA)
        return store

    def _seal(self, conn: sqlite3.Connection) -> bytes:
        """Cover the deployment, file identities, exact schema and every row."""
        if conn.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"
        ).fetchall() != [(_SCHEMA,)]:
            raise OSError(_ERROR)
        digest = hashlib.sha256(self._identity.encode())
        for path in (self._db, self._pin):
            info = _regular(path)
            digest.update(f"/{info.st_dev}/{info.st_ino}".encode())
        for row in conn.execute("SELECT * FROM operations ORDER BY operation"):
            digest.update(repr(row).encode())
        return digest.digest()

    @contextmanager
    def _transaction(self, *, initial: bool = False) -> Iterator[sqlite3.Connection]:
        """Verify and advance the pin under the same exclusive transaction."""
        try:
            self._paths(self._db.parent)
            _regular(self._db)
            _regular(self._pin)
            uri = self._db.as_uri() + "?mode=rw"
            with (
                closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as conn,
                conn,
            ):
                conn.execute("PRAGMA trusted_schema=OFF")
                conn.execute("PRAGMA synchronous=FULL")
                conn.execute("BEGIN EXCLUSIVE")
                if conn.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",):
                    raise OSError(_ERROR)
                if not initial:
                    with self._pin.open("rb") as stream:
                        if stream.read(33) != self._seal(conn):
                            raise OSError(_ERROR)
                yield conn
                if initial or conn.total_changes:
                    seal = self._seal(conn)
                    with self._pin.open("r+b") as stream:
                        stream.write(seal)
                        stream.flush()
                        os.fsync(stream.fileno())
        except (OSError, sqlite3.Error) as exc:
            raise OSError(_ERROR) from exc

    def reserve(
        self, owner: str, operation: str, binding: str, sender: str, message: str
    ) -> bool:
        """Commit the three independent unique keys before allowing a send."""
        params = (owner, operation, binding, sender, message)
        _digests(*params)
        with self._transaction() as conn:
            return (
                conn.execute(
                    "INSERT INTO operations(owner,operation,binding,sender,message) VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                    params,
                ).rowcount
                == 1
            )

    def lookup(self, owner: str, operation: str) -> tuple[str, str, str, str] | None:
        """Read only the matching owner's recorded outcomes."""
        _digests(owner, operation)
        with self._transaction() as conn:
            return conn.execute(
                "SELECT binding,dispatch,copy,delivery FROM operations WHERE owner=? AND operation=?",
                (owner, operation),
            ).fetchone()

    def finish(
        self,
        owner: str,
        operation: str,
        binding: str,
        dispatch: str,
        copy: str,
        delivery: str,
    ) -> bool:
        """Settle a pending operation once without releasing any unique key."""
        _digests(owner, operation, binding)
        if not (
            all(type(x) is str for x in (dispatch, copy, delivery))
            and dispatch in _DISPATCH
            and copy in _COPY
            and delivery == (copy if dispatch == "VERIFIED" else "UNKNOWN")
        ):
            raise ValueError("Invalid mail reservation outcome.")
        with self._transaction() as conn:
            return (
                conn.execute(
                    "UPDATE operations SET dispatch=?,copy=?,delivery=?,finished=1 WHERE owner=? AND operation=? AND binding=? AND finished=0",
                    (dispatch, copy, delivery, owner, operation, binding),
                ).rowcount
                == 1
            )
