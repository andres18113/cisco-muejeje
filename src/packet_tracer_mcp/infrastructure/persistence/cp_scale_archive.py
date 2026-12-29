"""Create immutable CP-SCALE archives under a governed directory."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from ...application.ports.cp_scale_archive import (
    CPScaleArchiveStore,
    CPScaleEvidenceArchive,
    cp_scale_evidence_json,
)
from ...shared.utils import resolve_within, safe_name_component


def _prepare_directory(directory: Path) -> None:
    """Check the existing ancestor, then create and check each missing level."""
    try:
        directory.lstat()
    except FileNotFoundError:
        if directory == directory.parent:
            raise
        _prepare_directory(directory.parent)
        directory.mkdir(exist_ok=True)
    if directory.is_symlink() or directory.resolve(strict=True) != directory:
        raise ValueError("CP-SCALE archive directory was redirected.")


class _FileArchiveStore:
    def write_once(self, target: Path, payload: bytes) -> int:
        """Reserve one file exclusively and retain it on any uncertain outcome."""
        if target.parent.resolve(strict=True) != target.parent:
            raise ValueError("CP-SCALE archive directory was redirected.")
        with target.open("xb") as stream:
            count = stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        return count


def archive_cp_scale_canonical_evidence(
    evidence: object,
    *,
    base_dir: Path,
    run_identity: str,
    phase: str,
    store: CPScaleArchiveStore | None = None,
) -> CPScaleEvidenceArchive:
    """Publish a receipt only after an exact, exclusive write to the requested path."""
    if not isinstance(run_identity, str) or not isinstance(phase, str):
        raise TypeError("CP-SCALE archive identity and phase must be strings.")
    safe_run = safe_name_component(run_identity, "canonical-cp-scale")
    safe_phase = safe_name_component(phase, "evidence")
    name = f"{safe_run}-{safe_phase}.json"
    directory = base_dir.absolute()
    if ".." in directory.parts:
        raise ValueError("CP-SCALE archive path was redirected.")
    payload = (cp_scale_evidence_json(evidence) + "\n").encode("utf-8")
    if store is None:
        # Avoid a Windows realpath race when parents appear during leaf lookup.
        _prepare_directory(directory)
    target = resolve_within(directory, name)
    if target != directory / name:
        raise ValueError("CP-SCALE archive path was redirected.")

    writer = _FileArchiveStore() if store is None else store
    count = writer.write_once(target, payload)
    if type(count) is not int or count != len(payload):
        raise OSError("CP-SCALE archive write was incomplete.")
    return CPScaleEvidenceArchive(
        run_identity=run_identity,
        phase=phase,
        path=target,
        sha256=hashlib.sha256(payload).hexdigest(),
    )
