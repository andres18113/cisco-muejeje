"""Bounded, private evidence of one independently controlled single-message retrieval."""

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum

from packet_tracer_mcp.domain.enterprise.models.mail_authorization import is_digest
from packet_tracer_mcp.domain.enterprise.models.mail_trace import MailTrace


class ReceiptState(StrEnum):
    """Keep uncertainty about a handoff separate from a complete negative reading."""

    PENDING = "UNKNOWN"
    INCONCLUSIVE = "INCONCLUSIVE"
    EXACT = "VERIFIED"


@dataclass(frozen=True, repr=False)
class ReceiptObservation:
    """Share the verdict and an opaque digest only after a complete reading."""

    state: ReceiptState
    digest: str | None = None

    def valid(self) -> bool:
        """Require a digest exactly when the supervisor returned a complete reading."""
        return type(self.state) is ReceiptState and (
            self.digest is None
            if self.state is ReceiptState.PENDING
            else self.digest is not None and is_digest(self.digest)
        )


BASELINES = ("empty", "empty", "exact", "empty", "exact", "empty")
ReportRow = tuple[str, str, str, str, MailTrace | None]
ReceiptRow = tuple[str, str, str, str, MailTrace, ReceiptObservation]


PAIRED_CLAIM = "a1-pair-v1/"
_READS = (
    ("before_send", "pc"),
    ("delivered", "pc"),
    ("before_save", "server"),
    ("before_save", "pc"),
    ("before_receive", "server"),
    ("before_receive", "pc"),
    ("fetched", "server"),
    ("fetched", "pc"),
    ("closed", "server"),
    ("closed", "pc"),
)


def valid_receipt_claim(value: str) -> bool:
    """Recognize only a historical digest or a versioned paired reservation."""
    return type(value) is str and is_digest(value.removeprefix(PAIRED_CLAIM))


def _scope(first: str, second: str, slot: int) -> str:
    if not (
        is_digest(first)
        and is_digest(second)
        and type(slot) is int
        and 0 <= slot < len(_READS)
    ):
        raise ValueError("Invalid receipt read identity")
    raw = json.dumps(["a1-pair-v1", first, second, slot, *_READS[slot]])
    return hashlib.sha256(raw.encode()).hexdigest()


def receipt_seed(ledger: str, claim: str, slot: int) -> str:
    """Keep the authorization-bound claim private to the recorder and ledger."""
    if not (type(claim) is str and claim.startswith(PAIRED_CLAIM)):
        raise ValueError("Missing paired receipt claim")
    return _scope(ledger, claim.removeprefix(PAIRED_CLAIM), slot)


def receipt_challenge(seed: str, binding: str, slot: int) -> str:
    """Correlate an actual reader grant, phase and origin to this private slot."""
    return _scope(seed, binding, slot)[:32]


def receipt_server_slot(slot: int) -> bool:
    """Select the one source admitted for this paired slot."""
    return _READS[slot][1] == "server"


@dataclass(frozen=True, repr=False)
class SingleReceiptEvidence:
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

    @property
    def paired(self) -> bool:
        """Keep the profile fixed by the original reservation."""
        return self.binding.startswith(PAIRED_CLAIM)

    def correlated(self, ledger: str, binding: str) -> bool:
        """Recompute each paired challenge against the witnessed operation."""
        return self.paired is True and self.challenges == tuple(
            hashlib.sha256(
                receipt_challenge(
                    receipt_seed(ledger, self.binding, slot), binding, slot
                ).encode()
            ).hexdigest()
            for slot in range(len(_READS))
        )

    def assessment(self) -> ReceiptState:
        """Reject missing or ambiguous handoffs and incomplete, repeated readings."""
        if not (
            valid_receipt_claim(self.binding)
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
