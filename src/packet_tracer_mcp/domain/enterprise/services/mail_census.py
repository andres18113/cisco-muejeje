"""Bounded SP-3B mailbox evidence for one already identified operation."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from packet_tracer_mcp.domain.enterprise.models.service_plan import SendMailMessage

MAX_ACCOUNTS = 9
MAX_MESSAGES = 100


@dataclass(frozen=True)
class MailCensus:
    """Planned identity and one correlated, complete count per owned account."""

    sequence: int
    challenge: str
    binding: str
    server_name: str
    accounts: tuple[str, ...]
    recipient_username: str
    smtp_enabled: bool
    missing: str
    configured_sender: str
    configured_server: str
    counts: tuple[int, ...] = ()
    matches: tuple[int, ...] = ()
    reason: str = ""

    def operation_binding(self, action: SendMailMessage) -> str:
        """Bind one response to the planned operation, cohort and ordered read."""
        data = [
            action.model_dump(mode="json"),
            self.sequence,
            self.challenge,
            self.server_name,
            self.accounts,
            self.recipient_username,
            self.smtp_enabled,
            self.missing,
            self.configured_sender,
            self.configured_server,
        ]
        return hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    @property
    def complete(self) -> bool:
        """Reject failures, omitted boxes and impossible or loosely typed totals."""
        return (
            self.reason == ""
            and type(self.sequence) is int
            and self.sequence >= 0
            and type(self.smtp_enabled) is bool
            and isinstance(self.challenge, str)
            and re.fullmatch("[0-9a-f]{32}", self.challenge) is not None
            and isinstance(self.binding, str)
            and re.fullmatch("[0-9a-f]{64}", self.binding) is not None
            and 1 <= len(self.accounts) <= MAX_ACCOUNTS
            and len(self.accounts)
            == len(set(self.accounts))
            == len(self.counts)
            == len(self.matches)
            and all(
                type(n) is int and type(k) is int and 0 <= k <= n <= MAX_MESSAGES
                for n, k in zip(self.counts, self.matches, strict=True)
            )
        )

    @property
    def empty(self) -> bool:
        """Prove every named account empty in this sample alone."""
        return self.complete and not any(self.counts)

    @property
    def exact(self) -> bool:
        """Require one exact envelope in the target and no other mail."""
        return (
            self.complete
            and self.recipient_username in self.accounts
            and sum(self.counts) == 1
            and self.matches[self.accounts.index(self.recipient_username)] == 1
        )


def assess_delivery(
    action: SendMailMessage, samples: Sequence[MailCensus], *, dispatch_verified: bool
) -> str:
    """Grade server delivery only, preserving every failed or ambiguous observation."""
    if not samples or not samples[0].empty:
        return "BLOCKED"
    if dispatch_verified is not True:
        return "UNKNOWN"
    before = samples[0]
    if not action.nonce or not action.message_ref or not action.id:
        return "BLOCKED"
    if any(not sample.complete for sample in samples):
        return "UNOBSERVABLE"
    if len({sample.challenge for sample in samples}) != len(samples) or any(
        s.sequence != i
        or s.binding != s.operation_binding(action)
        or s.accounts != before.accounts
        or s.server_name != before.server_name
        or s.smtp_enabled is not before.smtp_enabled
        or s.missing != before.missing
        or s.recipient_username != action.recipient_username
        or s.configured_sender != before.configured_sender
        or s.configured_server != before.configured_server
        for i, s in enumerate(samples)
    ):
        return "INCONCLUSIVE"
    exact = 0
    for sample in samples[1:]:
        if sample.exact:
            exact += 1
        elif exact or not sample.empty:
            return "FAILED"
    if (
        before.missing
        or not before.smtp_enabled
        or before.configured_server != action.smtp_server
    ):
        return "INCONCLUSIVE"
    return "VERIFIED" if exact >= 2 else "INCONCLUSIVE"
