"""Per-call budgets for registered IOS reads that expand into several calls."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from itertools import pairwise
from math import isfinite
from typing import Protocol

from .ios_terminal import IosCommandResult, OperationalQueryId

#: Admission only. Four ordinary calls prepare the session, issue the show,
#: read its output and attribute it. A pager or a slow answer can still take
#: longer, so each individual dispatch checks its own grant as well.
ACCESS_CALL_SECONDS = 0.25
ACCESS_SAMPLE_SECONDS = 4 * ACCESS_CALL_SECONDS
INSUFFICIENT_DISPATCH_TIME = "insufficient_dispatch_time"


class RegisteredIosReader(Protocol):
    """Run one registered operational query on the bounded channel."""

    def execute(
        self, device_name: str, query_id: OperationalQueryId
    ) -> IosCommandResult:
        """Return the query's answer with its provenance."""


@dataclass
class AccessSampleTiming:
    """Budget one kind of registered readiness read in this episode alone."""

    seconds: float = ACCESS_SAMPLE_SECONDS
    after_prompt: float = 0.0
    ordinary_peak: float = ACCESS_SAMPLE_SECONDS
    starts: list[float] = dataclass_field(default_factory=list)

    def admit(self, now: float, remaining: float) -> bool:
        """After the first call, leave room for the previously measured show."""
        if len(self.starts) == 1 and remaining < self.after_prompt:
            return False
        self.starts.append(now)
        return True

    def completed(self, end: float) -> None:
        """Use only real, monotonic observations of the registered query."""
        if len(self.starts) < 4:
            return
        times = [*self.starts, end]
        if not all(isfinite(t) for t in times) or any(
            later < earlier for earlier, later in pairwise(times)
        ):
            return
        elapsed = end - times[0]
        if not isfinite(elapsed) or elapsed <= 0:
            return
        # A dialogue or paged read can cost more than a normal sample.
        # Only a four-call cycle identifies the show and sets a lasting floor.
        if len(self.starts) == 4:
            self.ordinary_peak = max(self.ordinary_peak, elapsed)
            self.after_prompt = max(self.after_prompt, end - times[1])
        self.seconds = max(self.ordinary_peak, elapsed)


class BoundedTerminalChannel:
    """Carry a per-sample call budget and the remaining deadline into the I/O.

    A registered IOS query expands into several channel calls that its caller
    cannot see, so a deadline checked between calls caps nothing. This channel
    sits underneath the executor: it caps each call's timeout by the time the
    sample has left, and refuses past the sample's call budget. A refusal is
    returned as "no answer", which the executor already models, so the sample
    ends as an unobserved one instead of an unbounded one.

    `remaining_seconds` is the port the executor bounds its nested waits with,
    and it reports the EFFECTIVE allowance rather than the clock alone. Time
    left on a channel that can no longer dispatch is not allowance: a waiter
    that kept polling it would spin, because nothing it asks can change the
    answer. So it is zero once the call budget is spent, once the deadline has
    passed, and once the channel underneath has stopped granting calls at all.
    Only the access observer sets an admission floor. Other observers share
    the terminal and its quarantine, but keep their own dispatch policy.
    """

    def __init__(
        self,
        send_and_wait: Callable[[str, float], str | None],
        clock: Callable[[], float],
        sleeper: Callable[[float], None],
    ) -> None:
        """Wrap one channel; nothing is bounded until a sample opens."""
        self._send_and_wait = send_and_wait
        self._clock = clock
        self._sleeper = sleeper
        self._remaining = 0
        self._deadline: float | None = None
        self._access_minimum: float | None = None
        self._timing: AccessSampleTiming | None = None
        self.calls = 0
        self.exhausted = False
        self.short_grant = False
        #: Whether the channel underneath refused terminally. It is a fact
        #: about the invocation's own allowance, not about one sample, so it
        #: survives the next `open()` instead of being asked again per sample.
        self.stopped = False
        self.stop_reason = ""

    def open(
        self,
        *,
        calls: int,
        deadline: float | None,
        access_minimum: float | None = None,
        timing: AccessSampleTiming | None = None,
    ) -> None:
        """Open one sample. An explicit zero preserves a short access invocation."""
        self._remaining = int(calls)
        self._deadline = deadline
        self._access_minimum = access_minimum
        self._timing = timing
        if timing is not None:
            timing.starts.clear()
        self.exhausted = False
        self.short_grant = False

    def _grant(self, timeout: float, *, dispatch: bool = False) -> float:
        """Remember a refusal at the decision point, even inside a polling loop."""
        now = self._clock()
        remaining = (
            max(0.0, self._deadline - now)
            if self._deadline is not None
            else float("inf")
        )
        allowed = min(timeout, remaining)
        if (
            self.short_grant
            or allowed < (self._access_minimum or 0.0)
            or (
                dispatch
                and self._timing is not None
                and not self._timing.admit(now, remaining)
            )
        ):
            self.short_grant = True
            return 0.0
        return allowed

    def remaining_seconds(self) -> float:
        """Return the allowance a nested waiter may still spend polling."""
        if self.stopped or self._remaining <= 0:
            return 0.0
        return self._grant(float("inf"))

    def sleep(self, seconds: float) -> None:
        """Bound an executor wait by the same absolute sample deadline."""
        remaining = self.remaining_seconds()
        if remaining > 0:
            self._sleeper(min(seconds, remaining))

    def admit_call(self, timeout: float) -> float:
        """Charge only a usable grant, including an injected clock read."""
        if self.stopped or self._remaining <= 0:
            self.exhausted = True
            return 0.0
        allowed = self._grant(float(timeout), dispatch=True)
        if allowed <= 0:
            self.exhausted = not self.short_grant
            return 0.0
        self._remaining -= 1
        self.calls += 1
        return allowed

    def __call__(self, script: str, timeout: float) -> str | None:
        """Dispatch one call, or refuse it because the sample is spent."""
        allowed = self.admit_call(timeout)
        if not allowed:
            return None
        try:
            answer = self._send_and_wait(script, allowed)
        except Exception as exc:
            # The channel underneath refused or failed this dispatch. Whatever
            # its type -- and this layer deliberately does not know the
            # application's -- the caller that owns the budget has stopped
            # granting calls, so the answer is the "no answer" the executor
            # already models and the channel stops offering more. The type is
            # kept so the episode can report which boundary ended it.
            self.stopped = True
            self.stop_reason = f"channel_refused:{type(exc).__name__}"
            self.exhausted = True
            return None
        if answer is None and self._access_minimum is not None:
            # Ledgered transports can return an unknown outcome without
            # raising. Keep optional unobserved clock data distinct from
            # call exhaustion, but never dispatch again on this channel.
            self.stopped = True
            self.stop_reason = "channel_refused:no_response"
        return answer
