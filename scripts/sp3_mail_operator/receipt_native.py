"""Read a single committed A1 operation using its native file identities."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
    _regular,
)

from .receipt_session import canonical_report
from .receipt_session_binding import require

if TYPE_CHECKING:
    from .receipt_authority import ReceiptOrder


class _Pinned:
    """The supervisor checks the remote history on both sides of the native read."""

    def __init__(self, identity: str, head: bytes):
        require(type(head) is bytes and len(head) == 32)
        self.identity, self.head = identity, head

    def current(self, identity: str) -> bytes:
        require(identity == self.identity)
        return self.head

    def initialize(self, identity: str, head: bytes) -> bool:
        raise ValueError("Read-only receipt")

    def advance(self, identity: str, previous: bytes, head: bytes) -> bool:
        raise ValueError("Read-only receipt")


class _View(MailReceiptStore):
    """Keep the store's seal, history and decoding while denying SQLite recovery."""

    @contextmanager
    def _transaction(self, *, initial: bool = False) -> Iterator[sqlite3.Connection]:
        require(not initial and self.guarded)
        db, pin = self._paths(self._db.parent)
        require(db == self._db and pin == self._pin)

        def closed() -> None:
            require(
                not any(
                    os.path.lexists(db.with_suffix(suffix))
                    for suffix in (".sqlite3-journal", ".sqlite3-wal", ".sqlite3-shm")
                )
            )
            _regular(db)
            require(_regular(pin).st_size == 32)

        closed()
        with closing(
            sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, isolation_level=None)
        ) as conn:
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            size = conn.execute("PRAGMA page_size").fetchone()[0]
            pages = conn.execute("PRAGMA page_count").fetchone()[0]
            require(
                conn.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",)
                and conn.execute("SELECT count(*) FROM operations").fetchone() == (1,)
            )

            def confirmed() -> None:
                closed()
                head = self._seal(conn)
                require(db.stat().st_size == size * pages and pin.read_bytes() == head)
                self._verify_witness(head)

            confirmed()
            yield conn
            confirmed()


def read_native(
    storage: Path, order: ReceiptOrder, head: bytes, observation: str = ""
) -> str:
    """Return a verified projection to the independent parent on the original OS."""
    require(storage.resolve(strict=True) == storage)
    approval = order.approval
    require(MailGrantStore(storage).load(order.pin) == approval.grant)
    ledger = _View.open_guarded(
        storage, approval.ledger, _Pinned(approval.ledger, head)
    )
    return canonical_report(ledger, approval.grant, observation)
