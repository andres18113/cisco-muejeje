"""Bounded SP-3B mailbox evidence for one already identified operation."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from ipaddress import IPv4Address

from packet_tracer_mcp.domain.enterprise.models.execution import OperationSemantics
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    SendMailMessage,
    ServicePhase,
    ServiceType,
)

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
    if (
        not samples
        or any(type(s) is not MailCensus for s in samples)
        or not samples[0].empty
    ):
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


@dataclass(frozen=True)
class ServerMailCensus(MailCensus):
    """Server-only observation bound to an independently authorized operation.

    Sender and IP are planned identities. Client verification belongs to
    configuration and dispatch. A server sample never substitutes for it.
    """

    scope_digest: str = ""

    def operation_binding(self, action: SendMailMessage) -> str:
        """Domain-separate these reads from the original PC and server census."""
        fields = [
            "server-mail-v1",
            self.scope_digest,
            super().operation_binding(action),
        ]
        return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def valid_server_mail_scope(
    action: SendMailMessage,
    server_name: str,
    accounts: tuple[str, ...],
    scope_digest: str,
) -> bool:
    """Allow only a bound, positive, one-pair operation over distinct lab accounts."""
    if not (
        isinstance(action, SendMailMessage)
        and type(scope_digest) is str
        and re.fullmatch("[0-9a-f]{64}", scope_digest)
        and type(server_name) is str
        and server_name.strip() == server_name
        and server_name.isprintable()
        and server_name
        and type(accounts) is tuple
        and 2 <= len(accounts) <= MAX_ACCOUNTS
        and all(
            type(a) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", a)
            for a in accounts
        )
        and len(set(a.casefold() for a in accounts)) == len(accounts)
        and action.host_model == "PC-PT"
        and type(action.host_device_name) is str
        and action.host_device_name.strip()
        and action.host_device_name.strip() == action.host_device_name
        and action.host_device_name.isprintable()
        and action.operation is OperationSemantics.EXECUTE_ONCE
        and action.host_device_name.casefold() != server_name.casefold()
        and action.service_type is ServiceType.SMTP
        and action.phase is ServicePhase.MESSAGE
        and type(action.nonce) is str
        and re.fullmatch("[0-9a-f]{32}", action.nonce)
        and action.id == "sp3b-" + action.nonce
        and action.message_ref == "msg/" + action.nonce
        and type(action.sender_mail_id) is str
        and type(action.smtp_server) is str
    ):
        return False
    try:
        IPv4Address(action.smtp_server)
    except ValueError:
        return False
    sender, _, domain = action.sender_mail_id.partition("@")
    target = action.recipient_username
    return (
        sender in accounts
        and target in accounts
        and sender != target
        and 0 < len(domain) <= 253
        and all(
            re.fullmatch("[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in domain.split(".")
        )
        and action.recipient_mail_id == target + "@" + domain
    )
