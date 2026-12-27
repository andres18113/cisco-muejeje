"""Bounded, private evidence of one independently controlled A1 retrieval."""

from dataclasses import dataclass
from enum import StrEnum

from packet_tracer_mcp.domain.enterprise.models.mail_authorization import is_digest
from packet_tracer_mcp.domain.enterprise.models.mail_trace import MailTrace


class ReceiptState(StrEnum):
    """Keep uncertainty about a handoff separate from a complete negative reading."""

    PENDING = "UNKNOWN"
    INCONCLUSIVE = "INCONCLUSIVE"
    EXACT = "VERIFIED"


BASELINES = ("empty", "empty", "exact", "empty", "exact", "empty")
ReportRow = tuple[str, str, str, str, MailTrace | None]
ReceiptRow = tuple[str, str, str, str, MailTrace, ReceiptState]


@dataclass(frozen=True, repr=False)
class A1ReceiptEvidence:
    """Two PC baselines, then server and PC pairs before and after each effect.

    The supervisor verifies the UI and the restored windows separately. The
    binding covers the independent authorization and one fresh reservation.
    Neither these digests nor a server transition authorize any further action.
    """

    binding: str
    evidence_sha256: str
    challenges: tuple[str, ...]
    states: tuple[str, ...]
    returned: bool
    restored: bool
    confirmed: bool

    def assessment(self) -> ReceiptState:
        """Reject missing or ambiguous handoffs and incomplete, repeated readings."""
        if not (
            is_digest(self.binding)
            and is_digest(self.evidence_sha256)
            and self.returned is self.restored is True
            and type(self.confirmed) is bool
            and type(self.challenges) is type(self.states) is tuple
            and len(self.challenges) == len(self.states) == 10
            and all(is_digest(key) for key in self.challenges)
            and len(set(self.challenges)) == 10
            and all(
                type(s) is str and s in ("empty", "exact", "other") for s in self.states
            )
            and self.states[:6] == BASELINES
        ):
            raise ValueError("Invalid private mail receipt")
        if self.confirmed and self.states[6:] == ("empty", "exact", "empty", "exact"):
            return ReceiptState.EXACT
        return ReceiptState.INCONCLUSIVE
