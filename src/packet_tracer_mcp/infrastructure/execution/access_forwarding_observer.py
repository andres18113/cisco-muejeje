"""Observe one switch/VLAN access-forwarding episode within hard bounds.

The bounds, the extension evidence and the final verdict are plain decisions
over values. Only `AccessForwardingObserver` and the extension it grants
dispatch reads, and both do so through the caller's bounded channel, clock and
sleeper.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from math import isfinite

from ...domain.enterprise.models.forwarding import (
    AccessForwardingExtension,
    AccessForwardingObservation,
    AccessForwardingSampleEvidence,
)
from ...domain.enterprise.services.access_forwarding import (
    CAUSE_AUXILIARY_READ_AFTER_DEADLINE,
    CAUSE_EPISODE_WINDOW_ENDED,
    CAUSE_SAMPLE_AFTER_DEADLINE,
    CAUSE_SAMPLE_BUDGET_EXHAUSTED,
)
from .bounded_terminal_channel import (
    ACCESS_CALL_SECONDS,
    ACCESS_SAMPLE_SECONDS,
    INSUFFICIENT_DISPATCH_TIME,
    AccessSampleTiming,
    BoundedTerminalChannel,
    RegisteredIosReader,
)
from .forwarding_evidence import AccessForwardingSample, read_access_forwarding_sample
from .ios_terminal import IosCommandResult, OperationalQueryId
from .simulation_time_convergence import (
    SimulationTimeConvergenceWaiter,
    classify_extension_stop_reason,
)
from .simulation_trace_runtime import SimulationStateObservation

_ALL_FORWARDING = "all_requested_interfaces_observed_forwarding"
_EPISODE_CALLS_SPENT = "episode_call_budget_exhausted"


@dataclass(frozen=True)
class AccessForwardingBounds:
    """The validated sample, time and call limits of one episode."""

    max_samples: int
    window_seconds: float
    window_scope: str
    parent_window_seconds: float
    interval_seconds: float
    sample_calls: int
    episode_calls: int | None
    extension_seconds: float
    #: A caller may explicitly cap its entire invocation below one ordinary
    #: sample, without offering any extension. That first bounded observation
    #: is preserved. A normal window's tail, or an offer to borrow from a
    #: later phase, never qualifies for this exception.
    short_invocation: bool

    @classmethod
    def resolve(
        cls,
        *,
        max_samples: int,
        deadline_seconds: float,
        interval_seconds: float,
        sample_calls: int,
        remaining_seconds: float | None,
        episode_calls: int | None,
        extension_seconds: float,
    ) -> AccessForwardingBounds:
        """Refuse malformed limits, then apply the shorter of the two windows."""
        if (
            isinstance(max_samples, bool)
            or not isinstance(max_samples, int)
            or max_samples < 0
        ):
            raise ValueError("access forwarding max_samples must be a non-negative int")
        numeric_bounds = [deadline_seconds, interval_seconds, extension_seconds]
        if remaining_seconds is not None:
            numeric_bounds.append(remaining_seconds)
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not isfinite(float(value))
            or float(value) < 0
            for value in numeric_bounds
        ):
            raise ValueError(
                "access forwarding time bounds must be finite and non-negative"
            )
        if isinstance(sample_calls, bool) or not isinstance(sample_calls, int):
            raise ValueError("access forwarding sample_calls must be an int")
        if sample_calls < 1:
            raise ValueError("access forwarding sample_calls must be positive")
        if episode_calls is not None and (
            isinstance(episode_calls, bool)
            or not isinstance(episode_calls, int)
            or episode_calls < 1
        ):
            raise ValueError("access forwarding episode_calls must be a positive int")
        group = float(deadline_seconds)
        parent = (
            float(remaining_seconds) if remaining_seconds is not None else float("inf")
        )
        return cls(
            max_samples=max_samples,
            window_seconds=min(group, parent),
            window_scope=(
                "group"
                if group < parent
                else "invocation_remaining"
                if parent < group
                else "group_equals_remaining"
            ),
            parent_window_seconds=parent,
            interval_seconds=float(interval_seconds),
            sample_calls=sample_calls,
            episode_calls=episode_calls,
            extension_seconds=float(extension_seconds),
            short_invocation=(
                parent < min(group, ACCESS_SAMPLE_SECONDS) and not extension_seconds
            ),
        )

    @property
    def call_minimum(self) -> float:
        """Return the least time one window dispatch must still be granted."""
        return 0.0 if self.short_invocation else ACCESS_CALL_SECONDS

    def episode_calls_spent(self, spent: int) -> bool:
        """Whether the shared call allowance, when there is one, is used up."""
        return self.episode_calls is not None and spent >= self.episode_calls

    def sample_grant(self, spent: int) -> int:
        """Return the calls one sample may make; zero once none are left."""
        if self.episode_calls is None:
            return self.sample_calls
        return max(0, min(self.sample_calls, self.episode_calls - spent))

    def extension_cap(self, state_cap: float, *, started: float, now: float) -> float:
        """Return the wall time an earned extension may still use.

        The offer is anchored to the episode's start, so a window read that
        overran the window shortens the extension instead of pushing it later;
        and it never passes the caller's own invocation allowance, whatever
        the offer says.
        """
        return min(
            state_cap,
            self.extension_seconds,
            started + self.window_seconds + self.extension_seconds - now,
            started + self.parent_window_seconds - now,
        )


@dataclass
class ExtensionEvidence:
    """Keep what the window's samples prove about earning an extension.

    Only the most recent timely authoritative sample can seed one, and any
    later failure other than a read cut by the window's own deadline denies it.
    """

    seed: AccessForwardingSample | None = None
    contradicted: bool = False

    def record(
        self, sample: AccessForwardingSample, *, late: bool, complete: bool
    ) -> None:
        """Account for one window sample in the order it was taken."""
        if sample.authoritative and not late:
            self.seed = sample
            self.contradicted = False
        elif sample.authoritative:
            # A late complete read seeds nothing; one that has left the
            # transitional path contradicts what came before it.
            if sample.extension_budget is None:
                self.contradicted = True
        elif complete or not late:
            # Only an incomplete read that the window's own deadline cut
            # is not a contradiction; any other failed read is.
            self.contradicted = True

    def budget(self) -> tuple[float, float] | None:
        """Return the (simulation ms, wall cap) the window earned, if any."""
        if self.seed is None or self.contradicted:
            return None
        return self.seed.extension_budget


@dataclass(frozen=True)
class _BoundedSample:
    """One registered read together with how its own bounds ended."""

    show: IosCommandResult
    sample: AccessForwardingSample
    budget_exhausted: bool
    late: bool

    @property
    def timely(self) -> bool:
        """Whether the read has authority inside its boundary and budget."""
        return self.sample.authoritative and not self.late and not self.budget_exhausted


@dataclass(frozen=True)
class _AuxiliaryReading:
    """The simulation-time read, whose bounds never describe a sample."""

    text: str
    budget_exhausted: bool = False
    after_deadline: bool = False


@dataclass
class _Episode:
    """Mutable facts of one observation, owned by its single observer call."""

    device_name: str
    vlan_id: int
    interfaces: tuple[str, ...]
    bounds: AccessForwardingBounds
    started: float
    timing: AccessSampleTiming = field(default_factory=AccessSampleTiming)
    evidence: ExtensionEvidence = field(default_factory=ExtensionEvidence)
    history: list[AccessForwardingSampleEvidence] = field(default_factory=list)
    samples: int = 0
    #: The last sample is the one a decision reads. Its exhaustion replaces the
    #: previous sample's, while the episode keeps, under its own name, that an
    #: exhaustion happened somewhere in it.
    last: _BoundedSample | None = None
    budget_exhausted: bool = False
    end_reason: str = ""

    @property
    def deadline(self) -> float:
        """Return the absolute end of the wall-clock window."""
        return self.started + self.bounds.window_seconds

    def accept(self, reading: _BoundedSample, *, samples: int) -> None:
        """Make one reading the sample an admission decision is about."""
        self.last = reading
        self.samples += samples
        self.budget_exhausted = self.budget_exhausted or reading.budget_exhausted


class _BoundedSampleReader:
    """Take registered spanning-tree reads against one phase's boundary."""

    def __init__(
        self,
        channel: BoundedTerminalChannel,
        ios: RegisteredIosReader,
        clock: Callable[[], float],
    ) -> None:
        """Bind the bounded channel, the executor above it and one clock."""
        self._channel = channel
        self._ios = ios
        self._clock = clock

    def take(
        self,
        episode: _Episode,
        *,
        calls: int,
        deadline: float,
        access_minimum: float,
        phase: str,
    ) -> _BoundedSample:
        """Take one registered read against one phase's boundary and keep it."""
        channel = self._channel
        channel.open(
            calls=calls,
            deadline=deadline,
            access_minimum=access_minimum,
            timing=episode.timing,
        )
        calls_before = channel.calls
        show = self._ios.execute(
            episode.device_name, OperationalQueryId.SHOW_SPANNING_TREE
        )
        exhausted = channel.exhausted
        # An answer that arrived after the bounded window is late evidence
        # about this sample, not authority. It is kept and it grants nothing.
        finished = self._clock()
        reading = _BoundedSample(
            show=show,
            sample=read_access_forwarding_sample(
                show, episode.device_name, episode.vlan_id, episode.interfaces
            ),
            budget_exhausted=exhausted,
            late=finished >= deadline,
        )
        if reading.timely and reading.sample.every_row_resolved:
            episode.timing.completed(finished)
        episode.history.append(
            AccessForwardingSampleEvidence(
                elapsed_ms=int(max(0.0, self._clock() - episode.started) * 1000),
                rows=reading.sample.rows,
                executed=show.executed,
                fresh_output_observed=show.fresh_output_observed,
                output_complete=show.output_complete,
                observed_device_name=show.observed_device_name,
                device_identity_provenance=show.device_identity_provenance,
                vlan_present=reading.sample.vlan_present,
                channel_calls=channel.calls - calls_before,
                sample_budget_exhausted=exhausted,
                deadline_reached=reading.late,
                phase=phase,
            )
        )
        return reading


class AccessForwardingObserver:
    """Sample one group's exact interfaces without reconfiguring anything."""

    def __init__(
        self,
        channel: BoundedTerminalChannel,
        ios: RegisteredIosReader,
        *,
        clock: Callable[[], float],
        sleeper: Callable[[float], None],
        read_simulation_state: Callable[[], SimulationStateObservation],
        describe_simulation_time: Callable[[], str],
    ) -> None:
        """Bind the bounded channel, its reader and the caller's clock."""
        self._channel = channel
        self._reader = _BoundedSampleReader(channel, ios, clock)
        self._clock = clock
        self._sleeper = sleeper
        self._read_simulation_state = read_simulation_state
        self._describe_simulation_time = describe_simulation_time

    def observe(
        self,
        device_name: str,
        vlan_id: int,
        interfaces: tuple[str, ...],
        bounds: AccessForwardingBounds,
    ) -> AccessForwardingObservation:
        """Run the window, its auxiliary read and at most one extension."""
        episode = _Episode(
            device_name, vlan_id, interfaces, bounds, started=self._clock()
        )
        self._channel.calls = 0
        self._sample_window(episode)
        auxiliary = self._read_auxiliary(episode)
        extension = self._extend(episode)
        return self._conclude(episode, auxiliary, extension)

    def _sample_window(self, episode: _Episode) -> None:
        """Sample until forwarding, a refusal or the end of a window bound."""
        ceiling = episode.bounds.max_samples
        while episode.samples < ceiling:
            episode.end_reason = self._refuse_window_sample(episode)
            if episode.end_reason:
                return
            # The bound travels with the call, not around it: each nested
            # dispatch is capped by the time this observation has left and
            # refused past the sample's own call budget.
            reading = self._reader.take(
                episode,
                calls=episode.bounds.sample_grant(self._channel.calls),
                deadline=episode.deadline,
                access_minimum=episode.bounds.call_minimum,
                phase="window",
            )
            episode.accept(reading, samples=1)
            episode.evidence.record(
                reading.sample,
                late=reading.late,
                complete=bool(
                    reading.show.executed
                    and reading.show.fresh_output_observed
                    and reading.show.output_complete
                ),
            )
            episode.end_reason = self._window_end_reason(episode, reading)
            if episode.end_reason:
                return
            remaining = episode.deadline - self._clock()
            if remaining <= 0:
                episode.end_reason = "deadline"
                return
            self._sleeper(min(episode.bounds.interval_seconds, remaining))
        episode.end_reason = "max_samples_reached" if ceiling else "no_sample_requested"

    def _refuse_window_sample(self, episode: _Episode) -> str:
        """Return why no further window sample may start, or nothing."""
        if self._channel.stopped:
            # Nothing below will answer again, so polling for it is not
            # patience, it is a spin. The reason the channel gave is kept.
            return self._channel.stop_reason
        remaining = episode.deadline - self._clock()
        if remaining <= 0 or (
            remaining < episode.timing.seconds
            and (episode.samples or not episode.bounds.short_invocation)
        ):
            # A too-short tail provides no new evidence. Close it on
            # the original boundary before starting an earned extension.
            if remaining > 0 and episode.samples:
                self._sleeper(remaining)
                # A coarse clock can wake just shy of the boundary.
                # Require progress and never loop on a stalled clock.
                tail = episode.deadline - self._clock()
                if 0 < tail < remaining:
                    self._sleeper(tail)
            return (
                "deadline"
                if self._clock() >= episode.deadline
                else INSUFFICIENT_DISPATCH_TIME
            )
        if episode.bounds.episode_calls_spent(self._channel.calls):
            # The episode's allowance is spent. Starting a sample that
            # can dispatch nothing would only record an exhaustion.
            episode.budget_exhausted = True
            return _EPISODE_CALLS_SPENT
        return ""

    def _window_end_reason(self, episode: _Episode, reading: _BoundedSample) -> str:
        """Return why this sample ends the window, or nothing."""
        if self._channel.stopped:
            return self._channel.stop_reason
        if not reading.late and self._channel.short_grant:
            return INSUFFICIENT_DISPATCH_TIME
        if reading.sample.every_row_forwarding:
            return _ALL_FORWARDING
        if episode.samples >= episode.bounds.max_samples:
            return "max_samples_reached"
        return ""

    def _read_auxiliary(self, episode: _Episode) -> _AuxiliaryReading:
        """Read simulation time once when the window still allows a call."""
        channel = self._channel
        if channel.stopped:
            return _AuxiliaryReading("not_sampled_channel_refused")
        if not episode.samples:
            return _AuxiliaryReading("not_sampled")
        if episode.bounds.episode_calls_spent(channel.calls):
            return _AuxiliaryReading("not_sampled_call_budget")
        if (
            episode.end_reason == INSUFFICIENT_DISPATCH_TIME
            or self._clock() >= episode.deadline
        ):
            return _AuxiliaryReading("not_sampled_deadline")
        # The default reader performs one bridge call over the same bounded
        # channel. An injected reader is an opaque auxiliary call; it is
        # charged here and its elapsed time is checked before permission.
        # Both facts belong to the auxiliary read, never to the sample.
        channel.open(
            calls=1,
            deadline=episode.deadline,
            access_minimum=episode.bounds.call_minimum,
        )
        text = self._describe_simulation_time()
        if channel.short_grant:
            episode.end_reason = INSUFFICIENT_DISPATCH_TIME
            text = "not_sampled_deadline"
        elif channel.stopped:
            episode.end_reason = channel.stop_reason
        return _AuxiliaryReading(
            text,
            budget_exhausted=channel.exhausted,
            after_deadline=(
                not channel.short_grant and self._clock() >= episode.deadline
            ),
        )

    def _extend(self, episode: _Episode) -> AccessForwardingExtension:
        """Continue on simulation time when the closed window earned it.

        Nothing about an extension is recorded unless one was a candidate:
        the offer derives from the caller's remaining time, and a run that
        never needed it must record the same facts as any equivalent run.
        """
        bounds = episode.bounds
        budget = (
            episode.evidence.budget()
            if (
                bounds.extension_seconds > 0
                and episode.end_reason in {"deadline", "max_samples_reached"}
                and not self._channel.stopped
                and not bounds.episode_calls_spent(self._channel.calls)
            )
            else None
        )
        if budget is None:
            return AccessForwardingExtension()
        target_ms, state_cap = budget
        now = self._clock()
        cap = bounds.extension_cap(state_cap, started=episode.started, now=now)
        if cap <= 0:
            return AccessForwardingExtension()
        window = _ExtensionWindow(
            self._reader,
            episode,
            self._channel,
            clock=self._clock,
            read_simulation_state=self._read_simulation_state,
            target_ms=target_ms,
            deadline=now + cap,
        )
        # The waiter is the one simulation-time contract Trunk and Voice
        # use; it is built here with this observer's own clock and
        # ledger-capped sleeper instead of the process defaults.
        result = SimulationTimeConvergenceWaiter(
            window.inspect,
            observe_simulation_state=window.read_clock,
            required_simulation_progress_ms=target_ms,
            max_wall_seconds=cap,
            interval_seconds=bounds.interval_seconds,
            clock=self._clock,
            sleeper=self._sleeper,
        ).wait()
        if window.last is not None:
            episode.accept(window.last, samples=window.samples)
        episode.budget_exhausted = (
            episode.budget_exhausted or window.episode_calls_spent
        )
        converged = bool(result.converged and window.converged)
        stop_reason = window.stop_reason or result.stop_reason
        episode.end_reason = (
            _ALL_FORWARDING if converged else f"extension:{stop_reason}"
        )
        return AccessForwardingExtension(
            candidate=True,
            target_ms=target_ms,
            wall_cap_seconds=cap,
            allowance_seconds=bounds.extension_seconds,
            authorized=result.simulation_start_ms is not None,
            simulation_start_ms=result.simulation_start_ms,
            simulation_end_ms=result.simulation_end_ms,
            simulation_progress_ms=result.simulation_progress_ms,
            clock_samples=window.clock_calls,
            samples=window.samples,
            stop_reason=stop_reason,
            outcome=classify_extension_stop_reason(stop_reason).value,
            failure_reason=result.failure_reason,
            converged=converged,
        )

    def _deadline_cause(
        self,
        episode: _Episode,
        auxiliary: _AuxiliaryReading,
        extension: AccessForwardingExtension,
    ) -> str:
        """Name the boundary that closed the window, most specific first.

        This sample's own lateness, then the auxiliary read's overrun, then
        the window simply ending. An episode that stopped for any other reason
        while the window was still open closes nothing. A converged
        extension's authorizing read was timely inside its own granted
        boundary, so the wall window's closing is not charged against it.
        """
        if extension.converged:
            return ""
        if episode.last is not None and episode.last.late:
            return CAUSE_SAMPLE_AFTER_DEADLINE
        if auxiliary.after_deadline:
            return CAUSE_AUXILIARY_READ_AFTER_DEADLINE
        if (
            episode.end_reason == INSUFFICIENT_DISPATCH_TIME
            or self._clock() >= episode.deadline
        ):
            return CAUSE_EPISODE_WINDOW_ENDED
        return ""

    def _conclude(
        self,
        episode: _Episode,
        auxiliary: _AuxiliaryReading,
        extension: AccessForwardingExtension,
    ) -> AccessForwardingObservation:
        """Project the last sample, the episode and the one decision."""
        bounds = episode.bounds
        last = episode.last
        show = last.show if last is not None else None
        sample = last.sample if last is not None else AccessForwardingSample()
        exhausted = last is not None and last.budget_exhausted
        deadline_cause = self._deadline_cause(episode, auxiliary, extension)
        return AccessForwardingObservation(
            switch_name=episode.device_name,
            vlan_id=episode.vlan_id,
            requested_interfaces=episode.interfaces,
            rows=sample.rows,
            executed=bool(show is not None and show.executed),
            fresh_output_observed=bool(show is not None and show.fresh_output_observed),
            output_complete=bool(show is not None and show.output_complete),
            observed_device_name=(
                show.observed_device_name if show is not None else ""
            ),
            device_identity_provenance=(
                show.device_identity_provenance if show is not None else ""
            ),
            vlan_present=sample.vlan_present,
            samples=episode.samples,
            sample_history=tuple(episode.history),
            max_samples=bounds.max_samples,
            deadline_seconds=bounds.window_seconds,
            elapsed_ms=int(max(0.0, self._clock() - episode.started) * 1000),
            deadline_reached=bool(deadline_cause),
            deadline_cause=deadline_cause,
            deadline_scope=bounds.window_scope,
            sample_call_budget=bounds.sample_calls,
            channel_calls=self._channel.calls,
            sample_budget_exhausted=exhausted,
            sample_after_deadline=last is not None and last.late,
            episode_budget_exhausted=episode.budget_exhausted,
            episode_end_reason=episode.end_reason,
            auxiliary_budget_exhausted=auxiliary.budget_exhausted,
            auxiliary_read_after_deadline=auxiliary.after_deadline,
            simulation_time=auxiliary.text,
            failure_reason=_failure_reason(episode.end_reason, last),
            extension=extension,
        )


def _failure_reason(end_reason: str, last: _BoundedSample | None) -> str:
    """Say why the last sample establishes nothing, or return nothing."""
    if end_reason == INSUFFICIENT_DISPATCH_TIME:
        return INSUFFICIENT_DISPATCH_TIME
    if last is None:
        return "no_sample_taken"
    if last.budget_exhausted and not last.sample.authoritative:
        return CAUSE_SAMPLE_BUDGET_EXHAUSTED
    if last.show.failure_reason:
        return last.show.failure_reason
    return "" if last.sample.authoritative else "stp_sample_not_authoritative"


class _ExtensionWindow:
    """The reads one granted extension makes for its simulation-time waiter."""

    def __init__(
        self,
        reader: _BoundedSampleReader,
        episode: _Episode,
        channel: BoundedTerminalChannel,
        *,
        clock: Callable[[], float],
        read_simulation_state: Callable[[], SimulationStateObservation],
        target_ms: float,
        deadline: float,
    ) -> None:
        """Bind one extension to its episode, budget and own boundary."""
        self._reader = reader
        self._episode = episode
        self._channel = channel
        self._clock = clock
        self._read_simulation_state = read_simulation_state
        self._target_ms = target_ms
        self._deadline = deadline
        self._clock_readings: list[float] = []
        self.clock_calls = 0
        self.samples = 0
        self.last: _BoundedSample | None = None
        self.episode_calls_spent = False
        #: A local refusal, which outranks the waiter's own stop reason.
        self.stop_reason = ""

    @property
    def converged(self) -> bool:
        """Whether the last read is timely and shows every port forwarding."""
        return (
            self.last is not None
            and self.last.timely
            and self.last.sample.every_row_forwarding
        )

    def _calls_spent(self) -> bool:
        return self._episode.bounds.episode_calls_spent(self._channel.calls)

    def read_clock(self) -> SimulationStateObservation:
        """Make one counted clock read on the same bounded channel.

        A spent episode ends the extension as an unreadable clock.
        """
        if self._calls_spent():
            self.episode_calls_spent = True
            raise RuntimeError(_EPISODE_CALLS_SPENT)
        self._channel.open(
            calls=1, deadline=self._deadline, access_minimum=ACCESS_CALL_SECONDS
        )
        before = self._channel.calls
        try:
            reading = self._read_simulation_state()
        finally:
            self.clock_calls += self._channel.calls - before
        value = getattr(reading, "sim_time", None)
        if (
            getattr(reading, "observed", False)
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        ):
            self._clock_readings.append(float(value))
        return reading

    def _incomplete(self, reason: str) -> dict[str, object]:
        """End on a local refusal, which is not a measured change of state."""
        self.stop_reason = reason
        return _inspection(converged=False, may_continue=False, reason=reason)

    def _refusal(self) -> dict[str, object] | None:
        """Return the inspection that replaces a read which may not start."""
        readings = self._clock_readings
        if len(readings) > 1 and readings[-1] - readings[0] >= self._target_ms:
            # The protocol budget was already spent when this round's
            # clock was read, so no read is opened; the waiter closes
            # on the spent budget.
            return _inspection(
                converged=False,
                may_continue=True,
                reason="simulation_progress_spent_before_read",
            )
        if self._calls_spent():
            self.episode_calls_spent = True
            return self._incomplete(_EPISODE_CALLS_SPENT)
        remaining = self._deadline - self._clock()
        if remaining <= 0:
            return self._incomplete("wall_clock_safety_cap")
        if remaining < self._episode.timing.seconds:
            return self._incomplete(INSUFFICIENT_DISPATCH_TIME)
        return None

    def inspect(self) -> dict[str, object]:
        """Take one extension sample and say whether another is justified."""
        refused = self._refusal()
        if refused is not None:
            return refused
        channel = self._channel
        reading = self._reader.take(
            self._episode,
            calls=self._episode.bounds.sample_grant(channel.calls),
            deadline=self._deadline,
            access_minimum=ACCESS_CALL_SECONDS,
            phase="extension",
        )
        self.last = reading
        self.samples += 1
        if channel.stopped:
            return self._incomplete(channel.stop_reason)
        if reading.budget_exhausted:
            return self._incomplete(
                _EPISODE_CALLS_SPENT
                if self._calls_spent()
                else CAUSE_SAMPLE_BUDGET_EXHAUSTED
            )
        if reading.late:
            # A read that ended at or after the boundary is the
            # observer running out of time, not a network answer, so
            # the waiter is left to close on its own wall cap.
            return _inspection(
                converged=False,
                may_continue=True,
                reason="extension_read_after_boundary",
            )
        if channel.short_grant:
            return self._incomplete(INSUFFICIENT_DISPATCH_TIME)
        return _inspection(
            converged=self.converged,
            may_continue=self.converged
            or (reading.timely and reading.sample.extension_budget is not None),
            reason=reading.show.failure_reason,
        )


def _inspection(
    *, converged: bool, may_continue: bool, reason: str
) -> dict[str, object]:
    """Shape one round's answer for the simulation-time waiter."""
    return {
        "configuration_channel": converged,
        "continuation_authorized": may_continue,
        "failure_reason": reason,
    }


def requested_interfaces(interfaces: Sequence[str]) -> tuple[str, ...]:
    """Keep each named interface once, in the caller's order."""
    return tuple(dict.fromkeys(str(item) for item in interfaces if item))
