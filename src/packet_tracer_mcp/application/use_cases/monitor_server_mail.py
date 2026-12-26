"""Bounded synchronous observation of one already submitted synthetic message.

The trusted operator owns the deployment, transport, baseline and dispatch.
This use case receives only a read port and cannot submit, fetch or release.
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from packet_tracer_mcp.domain.enterprise.models.service_plan import SendMailMessage
from packet_tracer_mcp.domain.enterprise.services.mail_census import (
    ServerMailCensus,
    valid_server_mail_scope,
)


@dataclass(frozen=True)
class MailboxScope:
    """Pinned by the caller from the authorized deployment before any read."""

    digest: str
    server_name: str
    accounts: tuple[str, ...]

    def accepts(
        self, action: SendMailMessage, sample: ServerMailCensus, sequence: int
    ) -> bool:
        """Refuse self-consistent replies for another operation or account subset."""
        return bool(
            valid_server_mail_scope(
                action, self.server_name, self.accounts, self.digest
            )
            and type(sample) is ServerMailCensus
            and sample.complete
            and sample.sequence == sequence
            and sample.scope_digest == self.digest
            and sample.server_name == self.server_name
            and sample.accounts == self.accounts
            and sample.recipient_username == action.recipient_username
            and sample.configured_sender == action.sender_mail_id.partition("@")[0]
            and sample.configured_server == action.smtp_server
            and sample.smtp_enabled
            and sample.missing == ""
            and sample.binding == sample.operation_binding(action)
        )


@dataclass(frozen=True)
class MailboxObservation:
    """Evidence of server presence only, bounded by the accepted samples."""

    status: str
    reason: str
    samples: tuple[ServerMailCensus, ...]

    def delivery(self, *, dispatch_verified: bool) -> str:
        """Keep a lost dispatch unresolved even when the copy is visible."""
        return self.status if dispatch_verified is True else "UNKNOWN"


def monitor_server_mail(
    action: SendMailMessage,
    read: Callable[[int, float], ServerMailCensus],
    *,
    scope: MailboxScope,
    baseline: ServerMailCensus,
    deadline: float,
    cancelled: Callable[[], bool],
    clock: Callable[[], float] = time.monotonic,
    wait: Callable[[float], None] = time.sleep,
) -> MailboxObservation:
    """Inspect up to 16 samples. A deadline bounds admission, not native execution.

    The pre-dispatch sample must come from this invocation. Stop at any
    contradiction. A late response earns no credit. No background task or
    listener survives return, even when the underlying bridge is unresolved.
    """
    action = action.model_copy(deep=True)
    if not scope.accepts(action, baseline, 0) or not baseline.empty:
        return MailboxObservation("BLOCKED", "baseline", ())
    samples = [baseline]
    challenges = {baseline.challenge}

    def stop(status: str, reason: str) -> MailboxObservation:
        return MailboxObservation(status, reason, tuple(samples))

    def left(*, authorize: bool = True) -> float:
        if authorize and cancelled() is not False:
            return 0.0
        remaining = deadline - clock()
        return remaining if math.isfinite(remaining) else 0.0

    for sequence in range(1, 17):
        try:
            # The last read already checked authority before this local pause.
            remaining = left(authorize=sequence == 1)
            if remaining <= 0:
                return stop("INCONCLUSIVE", "cancelled_or_expired")
            wait(min(0.75, remaining))
            remaining = left()
            if remaining <= 0:
                return stop("INCONCLUSIVE", "cancelled_or_expired")
            sample = read(sequence, min(remaining, 5.0))
            if left() <= 0:
                return stop("INCONCLUSIVE", "cancelled_or_expired")
        except Exception:
            return stop("UNOBSERVABLE", "read_interrupted")
        if (
            not scope.accepts(action, sample, sequence)
            or sample.challenge in challenges
        ):
            return stop("UNOBSERVABLE", "invalid_observation")
        challenges.add(sample.challenge)
        samples.append(sample)
        if sample.exact and samples[-2].exact:
            return stop("VERIFIED", "two_exact_samples")
        if not sample.exact and (not sample.empty or samples[-2].exact):
            return stop("FAILED", "unexpected_mailbox_state")
    return stop("INCONCLUSIVE", "sample_limit")
