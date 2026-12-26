"""Durable at-most-once mail reservations survive restarts and contention."""

import itertools
import os
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailOperationStore,
)

IDENTITY = "a" * 64
OWNER, OPERATION, BINDING, SENDER, MESSAGE, OTHER = (c * 64 for c in "123456")
REQUEST = (OWNER, OPERATION, BINDING, SENDER, MESSAGE)
UNKNOWN = ("UNKNOWN",) * 3
SUCCESS = ("VERIFIED",) * 3


@pytest.fixture
def ledger(tmp_path):
    """Create one trusted deployment root outside request processing."""
    return MailOperationStore.create(tmp_path, IDENTITY)


def test_unknown_after_restart_and_immutable_finish(tmp_path, ledger):
    """Only the matching owner may settle one pending reservation."""
    assert ledger.reserve(*REQUEST)
    reopened = MailOperationStore(tmp_path, IDENTITY)
    assert reopened.lookup(*REQUEST[:2]) == (BINDING, *UNKNOWN)
    assert reopened.lookup(OTHER, OPERATION) is None
    for i in range(3):
        key = list(REQUEST[:3])
        key[i] = OTHER
        assert not reopened.finish(*key, *SUCCESS)
    assert reopened.finish(*REQUEST[:3], *UNKNOWN)
    assert not ledger.finish(*REQUEST[:3], *SUCCESS)
    assert not ledger.reserve(*REQUEST)
    assert ledger.lookup(*REQUEST[:2]) == (BINDING, *UNKNOWN)


@pytest.mark.parametrize("shared", [1, 3, 4])
def test_one_durable_winner(tmp_path, ledger, shared):
    """Independent connections race on operation, sender or message."""

    def worker(i):
        key = [f"{i * 5 + j:064x}" for j in range(5)]
        key[shared] = REQUEST[shared]
        return MailOperationStore(tmp_path, IDENTITY).reserve(*key)

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(worker, range(1, 17))) == 1


def test_only_coherent_outcomes_can_be_recorded(ledger):
    """Reject arbitrary data and outcomes stronger than the evidence."""
    cases = itertools.product(
        ("VERIFIED", "FAILED", "UNKNOWN"),
        ("VERIFIED", "UNKNOWN", "UNOBSERVABLE", "INCONCLUSIVE", "FAILED", "BLOCKED"),
    )
    for i, (dispatch, copy) in enumerate(cases):
        key = tuple(f"{i * 5 + j:064x}" for j in range(5))
        assert ledger.reserve(*key)
        delivery = copy if dispatch == "VERIFIED" else "UNKNOWN"
        wrong = "VERIFIED" if delivery != "VERIFIED" else "UNKNOWN"
        with pytest.raises(ValueError):
            ledger.finish(*key[:3], dispatch, copy, wrong)
        assert ledger.finish(*key[:3], dispatch, copy, delivery)
        assert ledger.lookup(*key[:2]) == (key[2], dispatch, copy, delivery)


def test_private_inputs_do_not_survive(tmp_path, ledger):
    """No arbitrary diagnostic text or credential may reach the database."""
    marker = "diagnostic secret content"
    for index in range(5):
        args = list(REQUEST)
        args[index] = marker
        with pytest.raises(ValueError):
            ledger.reserve(*args)
    assert ledger.reserve(*REQUEST)
    with pytest.raises(ValueError):
        ledger.finish(*REQUEST[:3], "VERIFIED", marker, marker)
    assert all(marker.encode() not in f.read_bytes() for f in tmp_path.iterdir())


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "truncated",
        "replaced",
        "foreign",
        "hardlink",
        "missing_pin",
        "deleted_row",
    ],
)
def test_untrusted_history_blocks_all_future_access(tmp_path, ledger, fault):
    """No unsafe recovery by creating an empty database on a damaged path."""
    db = tmp_path / "mail-operations.sqlite3"
    assert ledger.reserve(*REQUEST)
    if fault == "missing":
        db.unlink()
    elif fault == "missing_pin":
        (tmp_path / "mail-operations.pin").unlink()
    elif fault == "truncated":
        db.write_bytes(b"")
    elif fault == "replaced":
        clone = tmp_path / "clone"
        shutil.copyfile(db, clone)
        os.replace(clone, db)
    elif fault == "hardlink":
        os.link(db, tmp_path / "other")
    elif fault == "foreign":
        foreign = tmp_path / "foreign"
        foreign.mkdir()
        MailOperationStore.create(foreign, IDENTITY)
        shutil.copyfile(foreign / db.name, db)
    else:
        connection = sqlite3.connect(db)
        try:
            with connection:
                connection.execute("DELETE FROM operations")
        finally:
            connection.close()
    with pytest.raises(OSError):
        ledger.reserve(*REQUEST)
    with pytest.raises(OSError):
        MailOperationStore(tmp_path, IDENTITY)
    with pytest.raises(OSError):
        MailOperationStore.create(tmp_path, IDENTITY)


def test_bootstrap_once_and_pin_identity(tmp_path):
    """No opening of missing, foreign or already initialized deployments."""
    with pytest.raises(OSError):
        MailOperationStore(tmp_path, IDENTITY)
    assert not list(tmp_path.iterdir())
    MailOperationStore.create(tmp_path, IDENTITY)
    with pytest.raises(OSError):
        MailOperationStore.create(tmp_path, IDENTITY)
    with pytest.raises(OSError):
        MailOperationStore(tmp_path, OTHER)


def test_interrupted_commit_does_not_admit_dispatch(tmp_path, ledger, monkeypatch):
    """An unconfirmed pin write never authorizes an effect or automatic recovery."""

    def interruption(_):
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", interruption)
        with pytest.raises(OSError):
            ledger.reserve(*REQUEST)
    with pytest.raises(OSError):
        MailOperationStore(tmp_path, IDENTITY)
    with pytest.raises(OSError):
        MailOperationStore.create(tmp_path, IDENTITY)


def test_pending_in_another_interpreter(tmp_path, ledger):
    """A process with no cached state observes the reservation after a restart."""
    import subprocess
    import sys

    assert ledger.reserve(*REQUEST)
    check = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
import sys
from pathlib import Path
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import MailOperationStore
store = MailOperationStore(Path(sys.argv[1]), sys.argv[2])
request = sys.argv[3:]
assert store.lookup(*request[:2]) == (request[2], "UNKNOWN", "UNKNOWN", "UNKNOWN")
assert store.reserve(*request) is False
""",
            str(tmp_path),
            IDENTITY,
            *REQUEST,
        ],
        timeout=30,
        capture_output=True,
        check=False,
    )
    assert check.returncode == 0


def test_stale_database_replay_is_refused(tmp_path, ledger):
    """A misplaced backup must not make a spent request executable again."""
    path = tmp_path / "mail-operations.sqlite3"
    before = path.read_bytes()
    assert ledger.reserve(*REQUEST)
    path.write_bytes(before)
    with pytest.raises(OSError):
        MailOperationStore(tmp_path, IDENTITY)
