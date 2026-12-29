"""Store CP-SCALE qualification reports below a confined run directory."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from ...application.ports.cp_scale_artifacts import CPScaleArtifact
from ...shared.utils import resolve_within, safe_name_component


def write_cp_scale_artifacts(
    base_dir: Path,
    run_name: str,
    *,
    fallback: str,
    artifacts: Iterable[CPScaleArtifact],
) -> Path:
    """Resolve each target before rendering and retain prior files on failure."""
    run_dir = resolve_within(base_dir, safe_name_component(run_name, fallback))
    run_dir.mkdir(parents=True, exist_ok=True)
    for artifact in artifacts:
        target = resolve_within(run_dir, artifact.filename)
        target.write_text(artifact.render(), encoding="utf-8")
    return run_dir
