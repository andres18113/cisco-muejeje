"""Closed evidence vocabulary for one authorized two-account mail operation."""

from dataclasses import dataclass

from packet_tracer_mcp.domain.enterprise.services.mail_census import MAX_MESSAGES


@dataclass(frozen=True)
class MailSample:
    """One accepted server read, with the sender first and recipient second."""

    sequence: int
    elapsed_ms: int
    counts: tuple[int, int]
    matches: tuple[int, int]

    def valid(self, index: int, previous_ms: int) -> bool:
        """Check the reader's bounds and reject impossible exact-match counts."""
        return (
            type(self.sequence) is int
            and self.sequence == index
            and type(self.elapsed_ms) is int
            and previous_ms < self.elapsed_ms < 40_000
            and type(self.counts) is type(self.matches) is tuple
            and len(self.counts) == len(self.matches) == 2
            and all(
                type(n) is type(m) is int and 0 <= m <= n <= MAX_MESSAGES
                for n, m in zip(self.counts, self.matches, strict=True)
            )
        )

    @property
    def exact(self) -> bool:
        """One exact recipient item and an empty sender mailbox."""
        return self.counts == self.matches == (0, 1)


@dataclass(frozen=True)
class MailTrace:
    """Only enumerated reasons and numeric observations may leave the operator."""

    dispatch: str
    dispatch_reason: str
    copy: str
    copy_reason: str
    samples: tuple[MailSample, ...]

    def valid(self, mode: str) -> bool:
        """Require evidence consistent with dispatch and the reader's first stop."""
        if not (
            all(
                type(x) is str
                for x in (
                    self.dispatch,
                    self.dispatch_reason,
                    self.copy,
                    self.copy_reason,
                )
            )
            and (
                (
                    self.dispatch in ("VERIFIED", "FAILED")
                    and self.dispatch_reason == "native_return"
                )
                or (
                    self.dispatch == "UNKNOWN"
                    and self.dispatch_reason
                    in (
                        "response_unavailable",
                        "identity_mismatch",
                        "submission_interrupted",
                        "call_unconfirmed",
                    )
                )
            )
            and type(self.samples) is tuple
            and 1 <= len(self.samples) <= 17
            and self.samples[0] == MailSample(0, 0, (0, 0), (0, 0))
        ):
            return False
        previous = -1
        matched = False
        verdict = None
        for i, sample in enumerate(self.samples):
            if (
                verdict
                or type(sample) is not MailSample
                or not sample.valid(i, previous)
            ):
                return False
            if sample.exact and matched:
                verdict = ("VERIFIED", "two_exact_samples")
            elif not sample.exact and (matched or any(sample.counts)):
                verdict = ("FAILED", "unexpected_mailbox_state")
            previous = sample.elapsed_ms
            matched = sample.exact
        pair = (self.copy, self.copy_reason)
        if mode == "dispatch_only":
            return len(self.samples) == 1 and pair == ("UNKNOWN", "not_requested")
        if mode != "dispatch_and_observe":
            return False
        if verdict:
            return pair == verdict
        if len(self.samples) == 17:
            return pair == ("INCONCLUSIVE", "sample_limit")
        return pair in {
            ("UNOBSERVABLE", "invalid_observation"),
            ("UNOBSERVABLE", "read_interrupted"),
            ("INCONCLUSIVE", "cancelled_or_expired"),
        }
