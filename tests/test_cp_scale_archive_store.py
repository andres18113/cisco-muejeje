"""Contract tests for immutable CP-SCALE evidence and cleanup under storage faults."""

from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier

import pytest

from packet_tracer_mcp.application.cp_scale_live.run_contracts import (
    CPScaleCleanupAttestation,
    CPScaleCleanupRealtime,
    CPScaleCleanupResult,
    CPScaleRunOutcome,
)
from packet_tracer_mcp.application.use_cases.qualify_cp_scale_live import (
    CPScaleEvidenceArchive,
    CPScaleFinalDisposition,
    CPScalePointStatus,
)
from packet_tracer_mcp.infrastructure.persistence.cp_scale_archive import (
    archive_cp_scale_canonical_evidence,
)
from packet_tracer_mcp.infrastructure.persistence.cp_scale_live import (
    CPScaleLivePersistence,
)
from tests.test_cp_scale_live_terminal_persistence import _controlled_coordinator


@dataclass
class _Evidence:
    status: CPScalePointStatus
    observed: datetime


@dataclass
class _CaptureStore:
    fault: str = ""
    calls: list[tuple[Path, bytes]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return False

    def write_once(self, target: Path, payload: bytes) -> int:
        """Record each dispatch, including any attempted recovery."""
        self.calls.append((target, payload))
        if self.fault == "error":
            raise OSError("storage unavailable")
        if self.fault == "short":
            return len(payload) - 1
        if self.fault == "over":
            return len(payload) + 1
        return len(payload)


def test_archive_bytes_and_receipt_are_exact_even_with_a_falsey_store(
    tmp_path: Path,
) -> None:
    """Freeze the historical projection independently from the production encoder."""
    capture = _CaptureStore()
    adapter = CPScaleLivePersistence(tmp_path, archive_store=capture)
    data = {
        "z": "España",
        7: (
            _Evidence(CPScalePointStatus.BLOCKED, datetime(2026, 1, 2, tzinfo=UTC)),
            None,
        ),
    }
    receipt = adapter.archive("pre cleanup", data, run_identity="run/1")
    expected = (
        '{\n  "7": [\n    {\n      "observed": "2026-01-02T00:00:00+00:00",\n'
        '      "status": "blocked"\n    },\n    null\n  ],\n  "z": "España"\n}\n'
    ).encode()
    target = adapter.archive_dir / "run_1-pre_cleanup.json"
    assert capture.calls == [(target, expected)]
    assert receipt == CPScaleEvidenceArchive(
        run_identity="run/1",
        phase="pre cleanup",
        path=target,
        sha256=hashlib.sha256(expected).hexdigest(),
    )
    assert not adapter.archive_dir.exists()


def test_typed_cleanup_keeps_its_historical_digest(tmp_path: Path) -> None:
    """Match the original canonical serializer on a fixed, platform-neutral attestation."""
    previous = CPScaleEvidenceArchive(
        run_identity="partial",
        phase="precleanup",
        path=Path("precleanup.json"),
        sha256="0" * 64,
    )
    attestation = CPScaleCleanupAttestation(
        run_identity="partial",
        source_head="a" * 40,
        precleanup=previous,
        cleanup=CPScaleCleanupResult(True),
        realtime=CPScaleCleanupRealtime(True),
        completed_at=datetime(2026, 9, 9, tzinfo=UTC),
    )
    receipt = CPScaleLivePersistence(tmp_path).archive(
        "cleanup", attestation, run_identity="partial"
    )
    payload = receipt.path.read_bytes()
    assert (
        receipt.sha256
        == "dbe6a2f4a318a6a5fcb5ca99bf7a6c08aa9db8a3ef3cb642a1c1d1439224e240"
    )
    assert hashlib.sha256(payload).hexdigest() == receipt.sha256
    assert json.loads(payload)["canonical_evidence_precleanup"] == previous.model_dump(
        mode="json"
    )


@pytest.mark.parametrize("member", [*CPScalePointStatus, *CPScaleFinalDisposition])
def test_status_display_and_json_remain_distinct(member) -> None:
    """Keep the qualified enum name in diagnostics and the original value in JSON."""
    expected = f"{type(member).__name__}.{member.name}"
    assert str(member) == expected
    assert f"{member:>40}" == expected.rjust(40)
    assert json.loads(json.dumps(member)) == member.value


@pytest.mark.parametrize("fault", ["error", "short", "over"])
def test_no_receipt_retry_or_disk_fallback_on_store_fault(
    tmp_path: Path, fault: str
) -> None:
    """Refuse even a one-byte discrepancy without invoking the real filesystem store."""
    capture = _CaptureStore(fault)
    adapter = CPScaleLivePersistence(tmp_path, archive_store=capture)
    with pytest.raises(OSError):
        adapter.archive("cleanup", {}, run_identity="r")
    assert capture.calls == [(adapter.archive_dir / "r-cleanup.json", b"{}\n")]
    assert not adapter.archive_dir.exists()


@pytest.mark.parametrize("redirect", ["ancestor", "directory", "leaf", "outside"])
def test_archive_refuses_redirected_paths(tmp_path: Path, redirect: str) -> None:
    """A link cannot select a different archive identity, even inside the archive tree."""
    adapter = CPScaleLivePersistence(tmp_path)
    alternate = tmp_path / "alternate"
    directory_link = redirect in {"ancestor", "directory"}
    if directory_link:
        alternate.mkdir()
        link = tmp_path / "docs" if redirect == "ancestor" else adapter.archive_dir
    else:
        link = adapter.archive_dir / "r-cleanup.json"
        if redirect == "leaf":
            alternate = adapter.archive_dir / "other.json"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(alternate, target_is_directory=directory_link)
    except OSError as exc:
        pytest.skip(f"Test host denies symbolic links: {exc}")
    with pytest.raises(ValueError):
        adapter.archive("cleanup", {}, run_identity="r")
    assert link.is_symlink()
    if directory_link:
        assert not list(alternate.iterdir())
    else:
        assert not alternate.exists()


@pytest.mark.parametrize("run_identity,phase", [(None, "cleanup"), ("r", None)])
def test_invalid_receipt_fields_fail_before_storage(
    tmp_path: Path, run_identity, phase
) -> None:
    """A missing identity cannot consume a fallback name before validation."""
    adapter = CPScaleLivePersistence(tmp_path)
    with pytest.raises((TypeError, ValueError)):
        adapter.archive(phase, {}, run_identity=run_identity)
    assert not adapter.archive_dir.exists()


def test_serialization_failure_creates_nothing(tmp_path: Path) -> None:
    """Refuse unrepresentable evidence before any path is reserved."""
    adapter = CPScaleLivePersistence(tmp_path)
    with pytest.raises(TypeError):
        adapter.archive("cleanup", {"unknown": object()}, run_identity="r")
    assert not adapter.archive_dir.exists()


def test_parent_traversal_cannot_prepare_any_directory(tmp_path: Path) -> None:
    """Reject an ambiguous base before creating even its first component."""
    with pytest.raises(ValueError, match="redirected"):
        archive_cp_scale_canonical_evidence(
            {},
            base_dir=tmp_path / "unused" / ".." / "reports",
            run_identity="r",
            phase="cleanup",
        )
    assert not list(tmp_path.iterdir())


def test_first_archive_handles_concurrent_parent_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Model Windows resolving a missing parent and then a missing file."""
    adapter = CPScaleLivePersistence(tmp_path)
    directory = adapter.archive_dir
    target = directory / "one-cleanup.json"
    resolve = Path.resolve

    def race(path: Path, strict: bool = False) -> Path:
        if path == target and not strict and not directory.exists():
            # Another writer creates the parents during the leaf lookup. On
            # Windows 3.11 realpath can then return an extended spelling.
            directory.mkdir(parents=True)
            return directory / "different-spelling" / target.name
        return resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", race)
    receipt = adapter.archive("cleanup", {"i": 1}, run_identity="one")
    assert receipt.path == target
    assert json.loads(target.read_bytes()) == {"i": 1}
    assert list(directory.iterdir()) == [target]


def test_sanitized_collisions_have_one_winner(tmp_path: Path) -> None:
    """Concurrent callers cannot replace the first complete artifact."""
    adapter = CPScaleLivePersistence(tmp_path)
    barrier = Barrier(4)

    def submit(index: int) -> tuple[int, CPScaleEvidenceArchive] | None:
        barrier.wait(timeout=10)
        identity = "run/1" if index % 2 else "run\\1"
        try:
            return index, adapter.archive(
                "cleanup", {"i": index}, run_identity=identity
            )
        except FileExistsError:
            return None

    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(submit, range(4)))
    [(index, receipt)] = [result for result in results if result is not None]
    assert receipt.path == adapter.archive_dir / "run_1-cleanup.json"
    data = receipt.path.read_bytes()
    assert json.loads(data) == {"i": index}
    assert hashlib.sha256(data).hexdigest() == receipt.sha256


def test_failed_sync_keeps_the_name_reserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sync failure withholds the receipt and leaves the uncertain bytes untouched."""
    adapter = CPScaleLivePersistence(tmp_path)
    calls = []

    def fail_sync(fd: int) -> None:
        calls.append(fd)
        raise OSError("sync failed")

    monkeypatch.setattr(os, "fsync", fail_sync)
    with pytest.raises(OSError, match="sync failed"):
        adapter.archive("..", {"i": 1}, run_identity="...")
    with pytest.raises(FileExistsError):
        adapter.archive("..", {"i": 2}, run_identity="...")
    assert len(calls) == 1
    assert (
        adapter.archive_dir / "canonical-cp-scale-evidence.json"
    ).read_bytes() == b'{\n  "i": 1\n}\n'


def test_cleanup_archive_fault_keeps_partial_bytes_and_cleanup_observations(
    tmp_path: Path,
) -> None:
    """Reporting fails closed while already completed restoration stays observed."""
    fixture = _controlled_coordinator(tmp_path)
    written = []

    class FaultyStore:
        def write_once(self, target: Path, payload: bytes) -> int:
            """Fail during the first cleanup write after reserving its permanent name."""
            target.parent.mkdir(exist_ok=True, parents=True)
            with target.open("xb") as stream:
                written.append(target)
                if target.name.endswith("-cleanup.json"):
                    return stream.write(payload[:8])
                return stream.write(payload)

    adapter = CPScaleLivePersistence(tmp_path, archive_store=FaultyStore())
    fixture.coordinator.persistence = adapter
    result = fixture.coordinator.run(fixture.request)
    assert result.outcome is CPScaleRunOutcome.FAILED
    assert result.cleanup.verified is True
    assert fixture.calls.count("stop") == 1
    assert "terminal_published" not in fixture.calls
    precleanup, cleanup = written
    evidence = json.loads(adapter.evidence_path.read_bytes())
    [receipt] = evidence["archives"]
    assert receipt["phase"] == "precleanup"
    assert receipt["sha256"] == hashlib.sha256(precleanup.read_bytes()).hexdigest()
    assert "incomplete" in evidence["failure"].lower()
    assert cleanup.read_bytes() == b'{\n  "can'
