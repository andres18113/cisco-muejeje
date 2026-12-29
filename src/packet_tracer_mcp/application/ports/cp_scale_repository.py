"""Repository observations used to qualify and resume CP-SCALE runs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


class CPScaleRepositoryState(BaseModel):
    """Repository provenance or the error that prevented its observation."""

    branch: str = ""
    upstream: str = ""
    head: str = ""
    error: str = ""


@dataclass(frozen=True)
class CPScaleCheckpointRepository:
    """Record both the current checkout and changes since the governed source."""

    repository: CPScaleRepositoryState
    upstream_head: str
    dirty: bool
    governed_source_changed: bool


class CPScaleCheckpointRepositoryPort(Protocol):
    """Inspect one bound checkout for the checkpoint policy."""

    def read(self) -> CPScaleRepositoryState:
        """Read the branch, upstream and HEAD or their observation error."""

    def resumed(self, source_head: str) -> CPScaleCheckpointRepository:
        """Compare the governed paths with the original source commit."""
