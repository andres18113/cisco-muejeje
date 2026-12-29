"""Ordered evidence files for a CP-SCALE qualification report."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class CPScaleArtifact:
    """Defer encoding until the destination has passed its path checks."""

    filename: str
    render: Callable[[], str]


class CPScaleArtifactWriter(Protocol):
    """Publish qualification files in order and propagate the first failure."""

    def __call__(
        self,
        base_dir: Path,
        run_name: str,
        *,
        fallback: str,
        artifacts: Iterable[CPScaleArtifact],
    ) -> Path:
        """Prepare the run directory before consuming the ordered artifacts."""
