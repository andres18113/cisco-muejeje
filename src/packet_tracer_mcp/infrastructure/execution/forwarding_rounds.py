"""Observe trunk and routed forwarding in rounds that share one budget.

Both observers read a fixed list of devices per round until a caller accepts a
complete round or a bound ends the episode. The round loop, the per-read grant
and the end reasons live here once; each observer supplies only the registered
queries of one device and the reading they produce.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

from ...domain.enterprise.models.routed_forwarding import (
    DeviceForwardingReading,
    RoutedForwardingObservation,
    RoutedForwardingRound,
)
from ...domain.enterprise.services.trunk_continuity import (
    TrunkContinuityObservation,
    TrunkContinuityRound,
    TrunkSwitchReading,
)
from .bounded_terminal_channel import (
    ACCESS_CALL_SECONDS,
    ACCESS_SAMPLE_SECONDS,
    INSUFFICIENT_DISPATCH_TIME,
    AccessSampleTiming,
    BoundedTerminalChannel,
    RegisteredIosReader,
)
from .forwarding_evidence import attributed_read, routed_reading, trunk_port_reading
from .ios_terminal import (
    IosCommandResult,
    OperationalQueryId,
    parse_show_interfaces_trunk,
)

SubjectT = TypeVar("SubjectT")
ReadingT = TypeVar("ReadingT")
RoundT = TypeVar("RoundT", TrunkContinuityRound, RoutedForwardingRound)

_EPISODE_CALLS_SPENT = "episode_call_budget_exhausted"
_ROUTED_QUERIES = (
    OperationalQueryId.SHOW_IP_INTERFACE_BRIEF,
    OperationalQueryId.SHOW_IP_ROUTE,
)


@dataclass(frozen=True)
class RoundBounds:
    """The validated round, time and call limits of one episode."""

    max_rounds: int
    window_seconds: float
    interval_seconds: float
    sample_calls: int
    episode_calls: int | None
    #: The caller's own window is shorter than one ordinary sample, so its
    #: first round keeps a bounded observation without the timing floor.
    short_window: bool

    @classmethod
    def resolve(
        cls,
        label: str,
        *,
        max_rounds: int,
        deadline_seconds: float,
        remaining_seconds: float,
        interval_seconds: float,
        sample_calls: int,
        episode_calls: int | None,
    ) -> RoundBounds:
        """Refuse malformed limits, then apply the shorter of the two windows."""
        if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
            raise ValueError(f"{label} max_rounds must be an int")
        if sample_calls < 1:
            raise ValueError(f"{label} sample_calls must be positive")
        if episode_calls is not None and (
            isinstance(episode_calls, bool)
            or not isinstance(episode_calls, int)
            or episode_calls < 1
        ):
            raise ValueError(f"{label} episode_calls must be a positive int")
        window = min(float(deadline_seconds), float(remaining_seconds))
        return cls(
            max_rounds=max_rounds,
            window_seconds=window,
            interval_seconds=interval_seconds,
            sample_calls=sample_calls,
            episode_calls=episode_calls,
            short_window=window < min(float(deadline_seconds), ACCESS_SAMPLE_SECONDS),
        )

    def sample_grant(self, spent: int) -> int:
        """Return the calls one read may make; zero once none are left."""
        if self.episode_calls is None:
            return self.sample_calls
        return max(0, min(self.sample_calls, self.episode_calls - spent))


class BoundedForwardingReader:
    """Admit single registered reads against an absolute deadline."""

    def __init__(
        self,
        channel: BoundedTerminalChannel,
        ios: RegisteredIosReader,
        *,
        clock: Callable[[], float],
        sleeper: Callable[[float], None],
    ) -> None:
        """Bind the bounded channel, the executor above it and one clock."""
        self.channel = channel
        self.clock = clock
        self.sleeper = sleeper
        self._ios = ios

    def read(
        self,
        name: str,
        query: OperationalQueryId,
        *,
        calls: int,
        deadline: float,
        timing: AccessSampleTiming | None,
        in_progress: bool,
    ) -> tuple[IosCommandResult, int, str]:
        """Admit one trunk or routed query and retain any local or channel stop.

        Only an explicitly shorter caller window can omit the timing floor
        for its first round. Every dispatch still observes the absolute cap.
        """
        channel = self.channel
        channel.open(
            calls=calls,
            deadline=deadline,
            access_minimum=ACCESS_CALL_SECONDS if timing is not None else 0.0,
            timing=timing,
        )
        remaining = deadline - self.clock()
        if timing is not None and remaining < timing.seconds:
            # Keep an in-progress window's actual deadline verdict without
            # opening a terminal session merely to run out its last fraction.
            if in_progress and remaining > 0:
                self.sleeper(remaining)
            denied = IosCommandResult(
                name, query, executed=False, failure_reason=INSUFFICIENT_DISPATCH_TIME
            )
            reason = (
                "deadline" if self.clock() >= deadline else INSUFFICIENT_DISPATCH_TIME
            )
            return denied, 0, reason
        before = channel.calls
        show = self._ios.execute(name, query)
        spent = channel.calls - before
        finished = self.clock()
        if channel.stopped:
            return show, spent, channel.stop_reason
        if finished >= deadline:
            return show, spent, "deadline"
        if channel.short_grant:
            return show, spent, INSUFFICIENT_DISPATCH_TIME
        if timing is not None and not channel.exhausted and attributed_read(show, name):
            timing.completed(finished)
        return show, spent, ""


class RoundEpisode(Generic[SubjectT, ReadingT, RoundT]):
    """Run rounds over fixed subjects until one bound or the caller ends them.

    `read_subject` returns one device's reading, or None when nothing about the
    device may be recorded. It draws every query from `query`, which owns the
    shared call allowance and the reason that ends the episode.
    """

    def __init__(
        self,
        reader: BoundedForwardingReader,
        bounds: RoundBounds,
        subjects: Sequence[SubjectT],
        *,
        read_subject: Callable[
            [RoundEpisode[SubjectT, ReadingT, RoundT], SubjectT, bool], ReadingT | None
        ],
        build_round: Callable[[int, int, tuple[ReadingT, ...], bool], RoundT],
        settled: Callable[[RoundT], bool],
        settled_reason: str,
    ) -> None:
        """Start the episode's clock and bind what one round reads."""
        self._reader = reader
        self._bounds = bounds
        self._subjects = subjects
        self._read_subject: Callable[
            [RoundEpisode[SubjectT, ReadingT, RoundT], SubjectT, bool], ReadingT | None
        ] = read_subject
        self._build_round: Callable[[int, int, tuple[ReadingT, ...], bool], RoundT] = (
            build_round
        )
        self._settled: Callable[[RoundT], bool] = settled
        self._settled_reason = settled_reason
        self._started = reader.clock()
        self._deadline = self._started + bounds.window_seconds
        self._allowance_spent = False
        self.calls = 0
        self.end_reason = ""
        self.rounds: list[RoundT] = []

    @property
    def closed(self) -> bool:
        """Read the clock and say whether the window has ended."""
        return self._reader.clock() >= self._deadline

    @property
    def elapsed_ms(self) -> int:
        """Read the clock and return the episode's whole milliseconds."""
        return int(max(0.0, self._reader.clock() - self._started) * 1000)

    @property
    def read_exhausted(self) -> bool:
        """Whether the read that just ended ran out of its own calls."""
        return self._reader.channel.exhausted

    def query(
        self, name: str, query: OperationalQueryId, timing: AccessSampleTiming
    ) -> tuple[IosCommandResult, int] | None:
        """Run one read inside the shared allowance, or None once it is spent."""
        granted = self._bounds.sample_grant(self.calls)
        if granted <= 0:
            self._allowance_spent = True
            return None
        show, spent, self.end_reason = self._reader.read(
            name,
            query,
            calls=granted,
            deadline=self._deadline,
            timing=None if self._bounds.short_window and not self.rounds else timing,
            in_progress=self.calls > 0,
        )
        self.calls += spent
        return show, spent

    def _read_round(self) -> tuple[ReadingT, ...]:
        """Read each subject once, stopping at the first one that cannot be."""
        readings: list[ReadingT] = []
        for subject in self._subjects:
            if self._reader.channel.stopped or self.closed:
                break
            reading = self._read_subject(self, subject, bool(readings))
            if reading is None:
                break
            readings.append(reading)
            if self.end_reason:
                break
        return tuple(readings)

    def _after_round(self, round_: RoundT) -> str:
        """Return why no further round follows this one, or nothing."""
        if self.end_reason:
            return self.end_reason
        if round_.complete and self._settled(round_):
            return self._settled_reason
        episode_calls = self._bounds.episode_calls
        if self._allowance_spent or (
            episode_calls is not None and self.calls >= episode_calls
        ):
            return _EPISODE_CALLS_SPENT
        remaining = self._deadline - self._reader.clock()
        if remaining <= 0:
            return "deadline"
        if len(self.rounds) < self._bounds.max_rounds:
            self._reader.sleeper(min(float(self._bounds.interval_seconds), remaining))
        return ""

    def run(self) -> None:
        """Run rounds until a bound, a refusal or an accepted round."""
        while len(self.rounds) < self._bounds.max_rounds:
            if self._reader.channel.stopped:
                self.end_reason = self._reader.channel.stop_reason
                return
            if self.closed:
                self.end_reason = "deadline"
                return
            self._allowance_spent = False
            readings = self._read_round()
            if self.end_reason and not readings:
                return
            round_ = self._build_round(
                len(self.rounds),
                self.elapsed_ms,
                readings,
                not self.end_reason and len(readings) == len(self._subjects),
            )
            self.rounds.append(round_)
            self.end_reason = self._after_round(round_)
            if self.end_reason:
                return
        self.end_reason = "max_rounds_reached"


def observe_trunk_rounds(
    reader: BoundedForwardingReader,
    switches: Sequence[tuple[str, tuple[str, ...]]],
    vlan_id: int,
    bounds: RoundBounds,
    settled: Callable[[TrunkContinuityRound], bool],
) -> TrunkContinuityObservation:
    """Read the registered trunk table of every listed switch, per round."""
    timing = AccessSampleTiming()

    def read_switch(
        episode: RoundEpisode[
            tuple[str, tuple[str, ...]], TrunkSwitchReading, TrunkContinuityRound
        ],
        subject: tuple[str, tuple[str, ...]],
        round_started: bool,
    ) -> TrunkSwitchReading | None:
        name, ports = subject
        answer = episode.query(name, OperationalQueryId.SHOW_INTERFACES_TRUNK, timing)
        if answer is None:
            return None
        show, spent = answer
        if episode.end_reason and not spent and not round_started:
            return None
        rows = (
            parse_show_interfaces_trunk(show.output)
            if show.executed and show.output_complete
            else []
        )
        return TrunkSwitchReading(
            switch_name=name,
            executed=show.executed,
            fresh_output_observed=show.fresh_output_observed,
            output_complete=show.output_complete,
            observed_device_name=show.observed_device_name,
            device_identity_provenance=show.device_identity_provenance,
            ports=tuple(trunk_port_reading(rows, port) for port in ports),
            channel_calls=spent,
            call_budget_exhausted=episode.read_exhausted,
            after_deadline=episode.closed,
            failure_reason=show.failure_reason,
        )

    episode = RoundEpisode(
        reader,
        bounds,
        switches,
        read_subject=read_switch,
        build_round=lambda index, elapsed_ms, readings, complete: TrunkContinuityRound(
            index=index, elapsed_ms=elapsed_ms, readings=readings, complete=complete
        ),
        settled=settled,
        settled_reason="required_pairs_joined",
    )
    episode.run()
    closed = episode.closed
    return TrunkContinuityObservation(
        vlan_id=vlan_id,
        switch_names=tuple(name for name, _ in switches),
        rounds=tuple(episode.rounds),
        deadline_seconds=bounds.window_seconds,
        elapsed_ms=episode.elapsed_ms,
        deadline_reached=closed,
        deadline_cause="continuity_window_ended" if closed else "",
        episode_end_reason=episode.end_reason,
        channel_calls=episode.calls,
    )


def observe_routed_rounds(
    reader: BoundedForwardingReader,
    devices: tuple[str, ...],
    bounds: RoundBounds,
    settled: Callable[[RoutedForwardingRound], bool],
) -> RoutedForwardingObservation:
    """Read every listed router's interfaces and routing table, per round."""
    timings = {query: AccessSampleTiming() for query in _ROUTED_QUERIES}

    def read_router(
        episode: RoundEpisode[str, DeviceForwardingReading, RoutedForwardingRound],
        name: str,
        _round_started: bool,
    ) -> DeviceForwardingReading | None:
        shows: list[IosCommandResult] = []
        spent_here = 0
        exhausted = False
        for query in _ROUTED_QUERIES:
            answer = episode.query(name, query, timings[query])
            if answer is None:
                break
            show, spent = answer
            shows.append(show)
            spent_here += spent
            exhausted = exhausted or episode.read_exhausted
            if episode.end_reason:
                break
        if episode.end_reason and not spent_here:
            return None
        if episode.end_reason and len(shows) == 1:
            shows.append(
                IosCommandResult(
                    name,
                    OperationalQueryId.SHOW_IP_ROUTE,
                    executed=False,
                    failure_reason=episode.end_reason,
                )
            )
        if len(shows) != len(_ROUTED_QUERIES):
            return None
        return routed_reading(
            name,
            shows[0],
            shows[1],
            channel_calls=spent_here,
            exhausted=exhausted,
            after_deadline=episode.closed,
        )

    episode = RoundEpisode(
        reader,
        bounds,
        devices,
        read_subject=read_router,
        build_round=lambda index, elapsed_ms, readings, complete: RoutedForwardingRound(
            index=index, elapsed_ms=elapsed_ms, readings=readings, complete=complete
        ),
        settled=settled,
        settled_reason="required_paths_forwarding",
    )
    episode.run()
    closed = episode.closed
    return RoutedForwardingObservation(
        device_names=devices,
        rounds=tuple(episode.rounds),
        deadline_seconds=bounds.window_seconds,
        elapsed_ms=episode.elapsed_ms,
        deadline_reached=closed,
        deadline_cause="routed_window_ended" if closed else "",
        episode_end_reason=episode.end_reason,
        channel_calls=episode.calls,
    )
