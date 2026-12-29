"""Read the local Git state before starting or resuming CP-SCALE."""

from __future__ import annotations

import subprocess
from pathlib import Path

from ...application.ports.cp_scale_failure import CanonicalLiveFailure
from ...application.ports.cp_scale_repository import (
    CPScaleCheckpointRepository,
    CPScaleRepositoryState,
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
        try:
            branch = self._git("branch", "--show-current")
            upstream = self._git("rev-parse", "--abbrev-ref", "@{upstream}")
            head = self._git("rev-parse", "HEAD")
            return CPScaleRepositoryState(branch=branch, upstream=upstream, head=head)
        except (OSError, subprocess.CalledProcessError) as exc:
            return CPScaleRepositoryState(error=str(exc))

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


def read_git_repository_state(root: Path) -> CPScaleRepositoryState:
    """Read the exact branch/upstream/HEAD without mutating repository state."""
    return CPScaleCheckpointRepositoryReader(root).read()
