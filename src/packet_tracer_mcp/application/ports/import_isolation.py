"""Read-only boundary for the existing mutating process preflight."""

from enum import StrEnum
from typing import Protocol


class IsolationReading(Protocol):
    """One check of the current process, including its refusal evidence."""

    @property
    def isolated(self) -> bool:
        """Report whether every process identity check passed."""

    @property
    def state(self) -> StrEnum:
        """Identify the exact preflight result in evidence records."""

    def render(self) -> str:
        """Explain the observed result."""


class IsolationPreflight(Protocol):
    """Check isolation in the process that will execute the operation."""

    def ensure_isolated(self) -> IsolationReading:
        """Examine the current environment before admitting an effect."""
