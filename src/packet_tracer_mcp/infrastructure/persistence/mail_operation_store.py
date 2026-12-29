"""Private, restart-safe, single-use reservations for synthetic mail.

The host pins the identity and an existing, application-owned directory.
Only trusted provisioning may call create. An interrupted commit can leave
the pin ahead of SQLite. This makes the ledger unavailable, never reusable.
Guarded stores require a trusted, independently administered witness on
each transaction. The original private format has no rollback authority.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Self

from packet_tracer_mcp.domain.enterprise.models.mail_client_receipt import (
    PAIRED_CLAIM,
    ReceiptObservation,
    ReceiptRow,
    ReceiptState,
    ReportRow,
    SingleReceiptEvidence,
    valid_receipt_claim,
)
from packet_tracer_mcp.domain.enterprise.models.mail_trace import MailSample, MailTrace
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    MailHeadWitness,
    SQLiteMailWitness,
)
from packet_tracer_mcp.shared.utils import resolve_within

_SCHEMA = """CREATE TABLE operations(
 owner TEXT NOT NULL, operation TEXT PRIMARY KEY NOT NULL, binding TEXT NOT NULL,
 sender TEXT NOT NULL UNIQUE, message TEXT NOT NULL UNIQUE,
 dispatch TEXT NOT NULL DEFAULT 'UNKNOWN', copy TEXT NOT NULL DEFAULT 'UNKNOWN',
 delivery TEXT NOT NULL DEFAULT 'UNKNOWN', finished INTEGER NOT NULL DEFAULT 0
)"""
_GUARDED_SCHEMA = _SCHEMA.replace(
    "operation TEXT PRIMARY KEY NOT NULL",
    "operation TEXT PRIMARY KEY NOT NULL CHECK(length(operation)=64)",
)
_UNRESOLVED = "SELECT 1 FROM operations WHERE finished=0 OR dispatch='UNKNOWN' LIMIT 1"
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

    _guarded_schema = _GUARDED_SCHEMA
    _unresolved = _UNRESOLVED

    def __init__(self, root: Path, identity: str) -> None:
        """Reopen only a complete ledger belonging to the pinned deployment."""
        self._bind(root, identity, None)
        with self._transaction():
            pass

    def _bind(self, root: Path, identity: str, witness: MailHeadWitness | None) -> None:
        _digests(identity)
        self._identity = identity
        self._db, self._pin = self._paths(root)
        self._witness = witness
        if isinstance(witness, SQLiteMailWitness):
            witness.require_separate(self._db.parent)

    @property
    def guarded(self) -> bool:
        """Whether this handle requires a witness on every transaction."""
        return self._witness is not None

    @classmethod
    def open_guarded(cls, root: Path, identity: str, witness: MailHeadWitness) -> Self:
        """Recover guarded history only with its independently pinned head."""
        if witness is None:
            raise ValueError("A mail witness is required.")
        store = cls.__new__(cls)
        store._bind(root, identity, witness)
        with store._transaction():
            pass
        return store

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
    def create(cls, root: Path, identity: str) -> Self:
        """Provision both files exclusively, retaining any partial artifacts."""
        return cls._provision(root, identity, None)

    @classmethod
    def create_guarded(
        cls, root: Path, identity: str, witness: MailHeadWitness
    ) -> Self:
        """Provision guarded history and a new independent witness exactly once."""
        if witness is None:
            raise ValueError("A mail witness is required.")
        return cls._provision(root, identity, witness)

    @classmethod
    def _provision(
        cls, root: Path, identity: str, witness: MailHeadWitness | None
    ) -> Self:
        store = cls.__new__(cls)
        store._bind(root, identity, witness)
        for path in (store._pin, store._db):
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with store._transaction(initial=True) as conn:
            conn.execute(store._guarded_schema if store.guarded else _SCHEMA)
        return store

    def _verify_witness(
        self, head: bytes, *, advance: bool = False, previous: bytes | None = None
    ) -> None:
        witness = self._witness
        if witness is None:
            return
        try:
            if advance:
                acknowledged = (
                    witness.initialize(self._identity, head)
                    if previous is None
                    else witness.advance(self._identity, previous, head)
                )
                if acknowledged is not True:
                    raise OSError(_ERROR)
            seen = witness.current(self._identity)
            if type(seen) is not bytes or seen != head:
                raise OSError(_ERROR)
        except Exception:
            raise OSError(_ERROR) from None

    def _seal(self, conn: sqlite3.Connection) -> bytes:
        """Cover the deployment, file identities, exact schema and every row."""
        if conn.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"
        ).fetchall() != [((self._guarded_schema if self.guarded else _SCHEMA),)]:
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
                previous = None
                if not initial:
                    previous = self._seal(conn)
                    with self._pin.open("rb") as stream:
                        if stream.read(33) != previous:
                            raise OSError(_ERROR)
                    # Revalidate on every read, even for an already open handle.
                    self._verify_witness(previous)
                yield conn
                if initial or conn.total_changes:
                    seal = self._seal(conn)
                    with self._pin.open("r+b") as stream:
                        stream.write(seal)
                        stream.flush()
                        os.fsync(stream.fileno())
                    # The authority moves before local commit. An interruption
                    # leaves a mismatch and no permission to submit.
                    self._verify_witness(seal, advance=True, previous=previous)
        except (OSError, sqlite3.Error) as exc:
            raise OSError(_ERROR) from exc

    def _pending(self, conn: sqlite3.Connection) -> bool:
        return conn.execute(self._unresolved).fetchone() is not None

    def has_unresolved(self) -> bool:
        """Report whether any reservation may still reach Packet Tracer."""
        with self._transaction() as conn:
            return self._pending(conn)

    def reserve(
        self, owner: str, operation: str, binding: str, sender: str, message: str
    ) -> bool:
        """Commit the three independent unique keys before allowing a send."""
        params = (owner, operation, binding, sender, message)
        _digests(*params)
        with self._transaction() as conn:
            if self.guarded and self._pending(conn):
                return False
            return (
                conn.execute(
                    "INSERT INTO operations(owner,operation,binding,sender,message) VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                    params,
                ).rowcount
                == 1
            )

    def lookup(
        self, owner: str, operation: str
    ) -> tuple[str, str, str, str] | ReportRow | ReceiptRow | None:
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
        *,
        trace: MailTrace | None = None,
    ) -> bool:
        """Settle a pending operation once without releasing any unique key."""
        _digests(owner, operation, binding)
        if not (
            trace is None
            and all(type(x) is str for x in (dispatch, copy, delivery))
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


class MailReportStore(MailOperationStore):
    """Require a guarded ledger with atomic evidence storage for tool results.

    The schema is deliberately distinct. Never upgrade an existing ledger
    in place or provision a replacement to bypass a pending reservation.
    """

    # A lost read can outlive the synchronous reader even after a confirmed send.
    _unresolved = """SELECT 1 FROM operations
        WHERE finished=0 OR dispatch='UNKNOWN'
        OR copy IN ('UNOBSERVABLE','INCONCLUSIVE') LIMIT 1"""
    _guarded_schema = _GUARDED_SCHEMA.replace(
        "finished INTEGER", "trace TEXT, finished INTEGER"
    )

    def _bind(self, root: Path, identity: str, witness: MailHeadWitness | None) -> None:
        if witness is None:
            raise ValueError("Mail reports require an independent witness.")
        super()._bind(root, identity, witness)

    def lookup(self, owner: str, operation: str) -> ReportRow | ReceiptRow | None:
        """Read one coherent snapshot or refuse unreadable history."""
        _digests(owner, operation)
        with self._transaction() as conn:
            return self._report(conn, owner, operation)

    def _report(
        self, conn: sqlite3.Connection, owner: str, operation: str
    ) -> ReportRow | None:
        row = conn.execute(
            "SELECT binding,dispatch,copy,delivery,trace,finished FROM operations WHERE owner=? AND operation=?",
            (owner, operation),
        ).fetchone()
        if row is None:
            return None
        binding, dispatch, copy, delivery, raw, finished = row
        if not finished and raw is None and dispatch == copy == delivery == "UNKNOWN":
            return binding, dispatch, copy, delivery, None
        try:
            data = json.loads(raw)
            samples = tuple(
                MailSample(
                    sequence=x["sequence"],
                    elapsed_ms=x["elapsed_ms"],
                    counts=tuple(x["counts"]),
                    matches=tuple(x["matches"]),
                )
                for x in data.pop("samples")
            )
            trace = MailTrace(**data, samples=samples)
            if finished == 1 and self._encode(trace, dispatch, copy, delivery) == raw:
                return binding, dispatch, copy, delivery, trace
        except (ValueError, TypeError, KeyError, AttributeError):
            pass
        raise OSError(_ERROR)

    @staticmethod
    def _encode(
        trace: MailTrace | None, dispatch: str, copy: str, delivery: str
    ) -> str:
        if not (
            type(trace) is MailTrace
            and all(type(x) is str for x in (dispatch, copy, delivery))
            and (dispatch, copy) == (trace.dispatch, trace.copy)
            and delivery == (copy if dispatch == "VERIFIED" else "UNKNOWN")
            and trace.valid(
                "dispatch_only"
                if trace.copy_reason == "not_requested"
                else "dispatch_and_observe"
            )
        ):
            raise ValueError("Invalid mail observation.")
        return json.dumps(asdict(trace), sort_keys=True, separators=(",", ":"))

    def finish(
        self,
        owner: str,
        operation: str,
        binding: str,
        dispatch: str,
        copy: str,
        delivery: str,
        *,
        trace: MailTrace | None = None,
    ) -> bool:
        """Seal the terminal observations and outcomes in one witnessed commit."""
        _digests(owner, operation, binding)
        raw = self._encode(trace, dispatch, copy, delivery)
        with self._transaction() as conn:
            return (
                conn.execute(
                    "UPDATE operations SET dispatch=?,copy=?,delivery=?,trace=?,finished=1 WHERE owner=? AND operation=? AND binding=? AND finished=0",
                    (dispatch, copy, delivery, raw, owner, operation, binding),
                ).rowcount
                == 1
            )


_ReceiptHistory = dict[tuple[str, str], SingleReceiptEvidence | None]
_StoredReceipt = tuple[str, str, str, str, str | None]


def _encode_receipt(facts: SingleReceiptEvidence) -> str:
    if type(facts) is not SingleReceiptEvidence:
        raise ValueError("Invalid private mail receipt")
    facts.assessment()
    return json.dumps(asdict(facts), sort_keys=True, separators=(",", ":"))


def _decode_receipt(claim: str, raw: str) -> SingleReceiptEvidence:
    try:
        data = json.loads(raw)
        facts = SingleReceiptEvidence(
            challenges=tuple(data.pop("challenges")),
            states=tuple(data.pop("states")),
            **data,
        )
        if facts.binding != claim or _encode_receipt(facts) != raw:
            raise OSError(_ERROR)
        return facts
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise OSError(_ERROR) from None


def _receipt_history(
    identity: str, entries: Iterable[_StoredReceipt]
) -> _ReceiptHistory:
    """Check canonical bytes, claim correlation and uniqueness across all receipts."""
    history: _ReceiptHistory = {}
    challenges: set[str] = set()
    transcripts: set[str] = set()
    for owner, operation, binding, claim, raw in entries:
        if not valid_receipt_claim(claim):
            raise OSError(_ERROR)
        facts = None if raw is None else _decode_receipt(claim, raw)
        if facts is not None:
            if facts.paired and not facts.correlated(identity, binding):
                raise OSError(_ERROR)
            if facts.evidence_sha256 in transcripts or not challenges.isdisjoint(
                facts.challenges
            ):
                raise OSError(_ERROR)
            challenges.update(facts.challenges)
            transcripts.add(facts.evidence_sha256)
        history[owner, operation] = facts
    profiles = {facts.paired for facts in history.values() if facts is not None}
    if len(profiles) > 1:
        raise OSError(_ERROR)
    return history


def _settled_profiles(history: _ReceiptHistory) -> dict[tuple[str, str], bool] | None:
    """Hold the entire ledger if any receipt is incomplete."""
    profiles = {}
    for key, facts in history.items():
        if facts is None or facts.assessment() is not ReceiptState.EXACT:
            return None
        profiles[key] = facts.paired
    return profiles


def _can_append_receipt(facts: SingleReceiptEvidence, history: _ReceiptHistory) -> bool:
    """Reject mixed profiles and reuse of any challenge or transcript."""
    challenges = set(facts.challenges)
    return not any(
        prior is not None
        and (
            prior.paired != facts.paired
            or prior.evidence_sha256 == facts.evidence_sha256
            or not challenges.isdisjoint(prior.challenges)
        )
        for prior in history.values()
    )


def _receipt_result(
    report: ReportRow, key: tuple[str, str], history: _ReceiptHistory
) -> ReportRow | ReceiptRow:
    """Retain the SMTP trace and expose only the receipt assessment and digest."""
    if key not in history:
        return report
    binding, dispatch, copy, delivery, trace = report
    if trace is None or report[1:4] != ("VERIFIED",) * 3:
        raise OSError(_ERROR)
    facts = history[key]
    observation = (
        ReceiptObservation(ReceiptState.PENDING)
        if facts is None
        else ReceiptObservation(facts.assessment(), facts.evidence_sha256)
    )
    return binding, dispatch, copy, delivery, trace, observation


class MailReceiptStore(MailReportStore):
    """New campaigns only. Preserve the SMTP trace and witness each PC transition."""

    _guarded_schema = MailReportStore._guarded_schema.replace(
        "trace TEXT,", "trace TEXT, retrieval TEXT UNIQUE, receipt TEXT,"
    )

    def _pending(self, conn: sqlite3.Connection) -> bool:
        return self._settled(conn) is None

    def _settled(self, conn: sqlite3.Connection) -> dict[tuple[str, str], bool] | None:
        """Return the existing receipt profiles only if the whole ledger is settled."""
        if super()._pending(conn):
            return None
        return _settled_profiles(self._history(conn))

    def _history(self, conn: sqlite3.Connection) -> _ReceiptHistory:
        """Validate the entire snapshot inside the caller's witnessed transaction."""
        entries = conn.execute(
            "SELECT owner,operation,binding,retrieval,receipt FROM operations "
            "WHERE retrieval IS NOT NULL OR receipt IS NOT NULL"
        )
        return _receipt_history(self.identity, entries)

    def ready_for_pair(self, previous: tuple[str, str, str] | None) -> bool:
        """Require fresh history or only the witnessed, exactly matched first receipt."""
        with self._transaction() as conn:
            count = conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
            if previous is None:
                return count == 0
            owner, operation, binding = previous
            _digests(owner, operation, binding)
            if count != 1 or self._settled(conn) != {(owner, operation): True}:
                return False
            report = self._report(conn, owner, operation)
            return report is not None and report[:4] == (
                binding,
                "VERIFIED",
                "VERIFIED",
                "VERIFIED",
            )

    @property
    def identity(self) -> str:
        """Expose the pinned ledger identity to the private authorization check."""
        return self._identity

    def _seal(self, conn: sqlite3.Connection) -> bytes:
        # Switch formats in the transaction that reserves the first paired
        # reading. A v1 reader must refuse even a pending row or a stale handle.
        paired = conn.execute(
            "SELECT 1 FROM operations WHERE retrieval GLOB ? LIMIT 1",
            (PAIRED_CLAIM + "*",),
        ).fetchone()
        version = b"sp3c-paired-v1:" if paired else b"sp3c-receipt-v1:"
        return hashlib.sha256(version + super()._seal(conn)).digest()

    def reserve_receipt(
        self, owner: str, operation: str, binding: str, claim: str
    ) -> bool:
        """Hold the campaign before UI entry, exactly once after verified delivery."""
        _digests(owner, operation, binding)
        if not valid_receipt_claim(claim):
            raise ValueError("Invalid receipt reservation")
        with self._transaction() as conn:
            previous = self._settled(conn)
            paired = claim.startswith(PAIRED_CLAIM)
            if previous is None or any(value != paired for value in previous.values()):
                return False
            if paired and (
                len(previous) > 1
                or any(key[0] != owner for key in previous)
                or conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
                != len(previous) + 1
            ):
                return False
            report = self._report(conn, owner, operation)
            if report is None or report[:4] != (
                binding,
                "VERIFIED",
                "VERIFIED",
                "VERIFIED",
            ):
                return False
            return (
                conn.execute(
                    "UPDATE operations SET retrieval=? WHERE owner=? AND operation=? AND binding=? "
                    "AND finished=1 AND retrieval IS NULL AND receipt IS NULL",
                    (claim, owner, operation, binding),
                ).rowcount
                == 1
            )

    def holds_receipt(
        self, owner: str, operation: str, binding: str, claim: str
    ) -> bool:
        """Revalidate the live reservation and independent head before each handoff."""
        _digests(owner, operation, binding)
        if not valid_receipt_claim(claim):
            raise ValueError("Invalid receipt reservation")
        with self._transaction() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM operations WHERE owner=? AND operation=? AND binding=? "
                    "AND retrieval=? AND receipt IS NULL",
                    (owner, operation, binding, claim),
                ).fetchone()
                is not None
            )

    _receipt_text = staticmethod(_encode_receipt)

    def finish_receipt(
        self, owner: str, operation: str, binding: str, facts: SingleReceiptEvidence
    ) -> bool:
        """Seal one complete private reading. No second completion or claim reset."""
        _digests(owner, operation, binding)
        raw = self._receipt_text(facts)
        if facts.paired and not facts.correlated(self.identity, binding):
            return False
        with self._transaction() as conn:
            if not _can_append_receipt(facts, self._history(conn)):
                return False
            return (
                conn.execute(
                    "UPDATE operations SET receipt=? WHERE owner=? AND operation=? "
                    "AND binding=? AND retrieval=? AND receipt IS NULL",
                    (raw, owner, operation, binding, facts.binding),
                ).rowcount
                == 1
            )

    def lookup(self, owner: str, operation: str) -> ReportRow | ReceiptRow | None:
        """Recover both observations under the same transaction and witness."""
        _digests(owner, operation)
        with self._transaction() as conn:
            report = self._report(conn, owner, operation)
            if report is None:
                return None
            history = self._history(conn)
        return _receipt_result(report, (owner, operation), history)
