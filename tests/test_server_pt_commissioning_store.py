"""Exercise the real immutable writer at the retirement archive boundary."""

import os
from uuid import UUID

import pytest

from packet_tracer_mcp.infrastructure.persistence import (
    server_pt_commissioning_store as archive,
)


def test_release_and_digest_fit_their_final_paths(tmp_path, monkeypatch):
    """Keep publication within each final name and refuse a second writer."""
    store = archive.ServerPtCommissioningStore(tmp_path)
    holder = "a" * 32
    record = {"released": True}
    published = []
    link = os.link

    def publish(source, destination):
        assert source.parent == destination.parent
        assert len(source.name) <= len(destination.name)
        link(source, destination)
        published.append(destination)

    monkeypatch.setattr(os, "link", publish)
    path = store.save_retirement_claim_release("attempt", holder, record)
    assert published == [path, path.with_suffix(".sha256")]
    assert store.load_retirement_claim_release("attempt", holder) == record
    with pytest.raises(ValueError, match="already exists"):
        store.save_retirement_claim_release("attempt", holder, {"released": False})
    assert store.load_retirement_claim_release("attempt", holder) == record
    assert not list(path.parent.glob("*.tmp"))


def test_staging_collision_preserves_the_other_writer(tmp_path, monkeypatch):
    """A failed exclusive open gives no ownership of the temporary file."""
    store = archive.ServerPtCommissioningStore(tmp_path)
    target = store.ledger_path_for("opening")
    nonce = UUID(int=1)
    monkeypatch.setattr(archive, "uuid4", lambda: nonce)
    occupied = target.with_name(f".{nonce.hex}.tmp")
    occupied.parent.mkdir(parents=True)
    occupied.write_bytes(b"other writer")
    with pytest.raises(FileExistsError):
        store.save_ledger_record("opening", {})
    assert occupied.read_bytes() == b"other writer"
    assert not target.exists()


def test_failed_sync_leaves_no_record(tmp_path, monkeypatch):
    """Propagate the storage error and clean up the owned temporary file."""
    store = archive.ServerPtCommissioningStore(tmp_path)
    target = store.ledger_path_for("opening")

    def fail_sync(_fd):
        raise OSError("sync failed")

    monkeypatch.setattr(os, "fsync", fail_sync)
    with pytest.raises(OSError, match="sync failed"):
        store.save_ledger_record("opening", {})
    assert not list(target.parent.iterdir())
