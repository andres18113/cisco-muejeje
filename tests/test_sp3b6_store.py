"""Exercise independent rollback detection and cross-process sender exclusion."""

import subprocess
import sys
import time

import pytest

from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailOperationStore,
)

IDENTITY = "a" * 64
REQUEST = tuple(c * 64 for c in "bcdef")
VERIFIED = ("VERIFIED",) * 3
UNKNOWN = ("UNKNOWN",) * 3


@pytest.fixture
def roots(tmp_path):
    """Keep the reference witness outside the local restore set."""
    data, remote = tmp_path / "data", tmp_path / "remote"
    data.mkdir()
    remote.mkdir()
    return data, remote


def _new(roots):
    data, remote = roots
    return MailOperationStore.create_guarded(data, IDENTITY, SQLiteMailWitness(remote))


def _open(roots):
    data, remote = roots
    return MailOperationStore.open_guarded(data, IDENTITY, SQLiteMailWitness(remote))


@pytest.mark.parametrize("point", ["empty", "pending"])
def test_in_place_restore_of_both_files_after_reopen_is_refused(roots, point):
    """Old, internally consistent bytes cannot free an operation or roll back status."""
    data, _ = roots
    store = _new(roots)
    if point == "pending":
        assert store.reserve(*REQUEST)
    before = {f: f.read_bytes() for f in data.iterdir()}
    assert len(before) == 2
    if point == "empty":
        assert store.reserve(*REQUEST)
    assert store.finish(*REQUEST[:3], *VERIFIED)
    reopened = _open(roots)
    for file, content in before.items():
        file.write_bytes(content)
    for ledger in (store, reopened):
        with pytest.raises(OSError):
            ledger.lookup(*REQUEST[:2])
        with pytest.raises(OSError):
            ledger.reserve(*REQUEST)
        with pytest.raises(OSError):
            ledger.finish(*REQUEST[:3], *VERIFIED)
    with pytest.raises(OSError):
        _open(roots)
    with pytest.raises(OSError):
        MailOperationStore(data, IDENTITY)


def test_protected_store_and_witness_cannot_be_silently_replaced(roots):
    """Reject missing heads at bootstrap, reopen and redirection to a new authority."""
    data, remote = roots
    with pytest.raises((OSError, ValueError)):
        MailOperationStore.create_guarded(data, IDENTITY, None)
    assert not list(data.iterdir())
    with pytest.raises(OSError):
        _open(roots)
    assert not list(remote.iterdir())
    store = _new(roots)
    assert store.guarded
    with pytest.raises(OSError):
        MailOperationStore(data, IDENTITY)
    with pytest.raises((OSError, ValueError)):
        MailOperationStore.open_guarded(data, IDENTITY, None)
    with pytest.raises(OSError):
        MailOperationStore.open_guarded(data, "1" * 64, SQLiteMailWitness(remote))
    with pytest.raises(OSError):
        _new(roots)
    assert store.reserve(*REQUEST)
    witness = SQLiteMailWitness(remote)
    assert _open(roots).lookup(*REQUEST[:2]) == (REQUEST[2], *UNKNOWN)
    (path,) = remote.iterdir()
    path.unlink()
    for operation in (
        lambda: _open(roots),
        lambda: store.lookup(*REQUEST[:2]),
        lambda: store.finish(*REQUEST[:3], *VERIFIED),
        lambda: witness.current(IDENTITY),
    ):
        with pytest.raises(OSError):
            operation()
        assert not list(remote.iterdir())


def test_legacy_private_schema_cannot_replace_guarded_history(roots):
    """Keep unguarded B5 readers independent of admission to the guarded path."""
    data, remote = roots
    private = MailOperationStore.create(data, IDENTITY)
    assert not private.guarded
    with pytest.raises(OSError):
        _open(roots)
    assert not list(remote.iterdir())
    assert private.reserve(*REQUEST)


@pytest.mark.parametrize("scope", ["equal", "child", "parent"])
def test_local_restore_set_cannot_include_reference_witness(roots, scope):
    """Require explicit, disjoint administrator-managed locations."""
    data, _ = roots
    remote = {"equal": data, "child": data / "child", "parent": data.parent}[scope]
    remote.mkdir(exist_ok=True)
    with pytest.raises((OSError, ValueError)):
        MailOperationStore.create_guarded(data, IDENTITY, SQLiteMailWitness(remote))
    assert not any(f.is_file() for f in data.iterdir())


@pytest.mark.parametrize(
    "fault", ["lost", "refused", "false_ack", "non_boolean", "unreadable"]
)
def test_witness_fault_never_acknowledges_a_reservation(roots, monkeypatch, fault):
    """Refuse a lost reply, failed CAS, or acknowledgement without durable readback."""
    data, remote = roots
    witness = SQLiteMailWitness(remote)
    store = MailOperationStore.create_guarded(data, IDENTITY, witness)
    old = witness.advance
    marker = "private-provider-failure"

    def broken(*args):
        if fault == "lost":
            assert old(*args)
            raise RuntimeError(marker)
        if fault == "non_boolean":
            assert old(*args)
            return 1
        return fault == "false_ack"

    if fault == "unreadable":
        witness_head = witness.current(IDENTITY)
        monkeypatch.setattr(witness, "current", lambda _: bytearray(witness_head))
    else:
        monkeypatch.setattr(witness, "advance", broken)
    with pytest.raises(OSError) as exc:
        store.reserve(*REQUEST)
    assert marker not in str(exc.value)
    if fault in ("lost", "non_boolean", "refused", "false_ack"):
        with pytest.raises(OSError):
            _open(roots)


def test_reference_head_advances_once_per_exact_parent(roots):
    """A previous head cannot be acknowledged twice or installed again."""
    _, remote = roots
    w = SQLiteMailWitness(remote)
    a, b, c = (bytes([n]) * 32 for n in (1, 2, 3))
    assert w.initialize(IDENTITY, a)
    assert w.advance(IDENTITY, a, b)
    assert w.advance(IDENTITY, a, c) is False
    assert w.advance(IDENTITY, b, a) is False
    assert w.advance("b" * 64, b, c) is False
    assert w.current(IDENTITY) == b
    with pytest.raises(OSError):
        w.initialize(IDENTITY, c)
    assert w.current(IDENTITY) == b


_WORKER = """
import sys,time
from pathlib import Path
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import MailOperationStore
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import SQLiteMailWitness
p=Path(sys.argv[1])
store=MailOperationStore.open_guarded(p/'data','a'*64,SQLiteMailWitness(p/'remote'))
(p/sys.argv[2]).touch()
end=time.monotonic()+20
while not (p/'go').exists():
    if time.monotonic()>end: raise TimeoutError
    time.sleep(0.01)
print(int(store.reserve(*sys.argv[3:])))
"""


@pytest.mark.parametrize(
    "shared", ["distinct", "same", "operation", "sender", "message"]
)
def test_guarded_subprocess_race_has_one_winner(roots, shared):
    """Race independent interpreters using one or all shared durable keys."""
    _new(roots)
    p = roots[0].parent
    requests = []
    for i in range(4):
        request = [f"{i * 10 + j:064x}" for j in range(5)]
        for j in (
            []
            if shared == "distinct"
            else range(5)
            if shared == "same"
            else [{"operation": 1, "sender": 3, "message": 4}[shared]]
        ):
            request[j] = REQUEST[j]
        requests.append(request)
    workers = []
    try:
        for i, request in enumerate(requests):
            workers.append(
                subprocess.Popen(
                    [sys.executable, "-B", "-c", _WORKER, str(p), str(i), *request],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )
        end = time.monotonic() + 20
        while not all((p / str(i)).exists() for i in range(4)):
            assert time.monotonic() < end and all(w.poll() is None for w in workers)
            time.sleep(0.01)
        (p / "go").touch()
        results = [w.communicate(timeout=30)[0].strip() for w in workers]
        assert all(w.returncode == 0 for w in workers)
        assert sorted(results) == [b"0", b"0", b"0", b"1"]
    finally:
        for w in workers:
            if w.poll() is None:
                w.kill()
            w.wait()
    winner = requests[results.index(b"1")]
    reopened = _open(roots)
    assert reopened.lookup(*winner[:2]) == (winner[2], *UNKNOWN)
    assert not any(reopened.reserve(*request) for request in requests)


@pytest.mark.parametrize("dispatch", [None, "UNKNOWN", "VERIFIED", "FAILED"])
def test_unresolved_handoff_retains_entire_session_across_restart(roots, dispatch):
    """A confirmed server copy cannot release the outstanding dispatch barrier."""
    store = _new(roots)
    assert not store.has_unresolved()
    assert store.reserve(*REQUEST)
    assert store.has_unresolved()
    if dispatch:
        assert store.finish(
            *REQUEST[:3],
            dispatch,
            "VERIFIED",
            "VERIFIED" if dispatch == "VERIFIED" else "UNKNOWN",
        )
    db = _open(roots)
    unresolved = dispatch in (None, "UNKNOWN")
    assert db.has_unresolved() is unresolved
    assert db.reserve(*(c * 64 for c in "01234")) is not unresolved
