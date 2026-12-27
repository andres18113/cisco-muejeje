"""Read the local Git state before starting or resuming CP-SCALE."""

from __future__ import annotations

import subprocess
from pathlib import Path

from ...application.cp_scale_live.checkpoint import CPScaleCheckpointRepository
from ...application.cp_scale_live.errors import CanonicalLiveFailure
from ...application.use_cases.qualify_cp_scale_live import (
    CPScaleRepositoryState,
    read_git_repository_state,
)

GOVERNED_SOURCE_PATHS = (
    "src",
    "tests",
    "tools/cp_scale_canonical_live.py",
    "docs/reference/cp-scale/diseno_logico_IMP.md",
    "docs/reference/cp-scale/topologia_completa_IMP.md",
)


class CPScaleCheckpointRepositoryReader:
    """Inspect one governed checkout for checkpoint provenance."""

    def __init__(self, governed_root: Path) -> None:
        """Bind the checkout without reading Git state."""
        self.root = governed_root

    def read(self) -> CPScaleRepositoryState:
        """Read the current repository identity."""
        return read_git_repository_state(self.root)

    def _git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def resumed(self, source_head: str) -> CPScaleCheckpointRepository:
        """Recheck upstream, dirty state and the governed paths since the checkpoint."""
        repository = self.read()
        try:
            upstream_head = self._git("rev-parse", "@{upstream}")
            dirty = bool(self._git("status", "--porcelain"))
            diff = subprocess.run(
                ["git", "diff", "--quiet", source_head, "--", *GOVERNED_SOURCE_PATHS],
                cwd=self.root,
                check=False,
                capture_output=True,
                text=True,
            )
            if diff.returncode not in {0, 1}:
                raise CanonicalLiveFailure(
                    "Governed source comparison failed: " + diff.stderr.strip()
                )
        except (OSError, subprocess.CalledProcessError) as exc:
            raise CanonicalLiveFailure(
                f"Checkpoint repository revalidation failed: {exc}"
            ) from exc
        return CPScaleCheckpointRepository(
            repository, upstream_head, dirty, diff.returncode == 1
        )
