"""Bounded STP forwarding gates over the qualified spanning-tree read.

Only a fresh, complete and uniquely attributed sample can state that a port
forwards.  The gates poll and classify; they hold no mutation surface.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from time import monotonic, sleep

from .positive_voice_evidence import (
    FORWARDING,
    GATE_TIMEOUT,
    STP_READ_AUTHORITATIVE,
    UNOBSERVABLE,
    flag_status,
)
from .positive_voice_phones import stp_row_evidence

#: Natural STP convergence on this build is the classical listening+learning
#: walk, so the bound must outlive it with margin; the interval is coarse
#: because each sample is a full qualified multi-page IOS capture, not a flag.
STP_FWD_GATE_TIMEOUT_SECONDS = 60.0
STP_FWD_GATE_INTERVAL_SECONDS = 2.0

STP_FAILURE_EXECUTION = "EXECUTION"
STP_FAILURE_FRESHNESS = "FRESHNESS"
STP_FAILURE_COMPLETENESS = "COMPLETENESS"
STP_FAILURE_IDENTITY = "IDENTITY"
STP_FAILURE_PARSING = "PARSING"
STP_FAILURE_QUERY_SESSION = "QUERY_SESSION"
STP_IDENTITY_CONFIRMED_UNIQUE = "confirmed_unique"


@dataclass(frozen=True)
class StpReadObservation:
    """Parsed STP state and authority metadata from the SAME IOS result."""

    instances: object | None = None
    executed: bool | None = None
    fresh: bool | None = None
    complete: bool | None = None
    identity_provenance: str = ""
    failure_reason: str = ""
    duration_ms: int = 0
    failure_dimensions: tuple[str, ...] = ()

    @property
    def authoritative(self) -> bool:
        """Return whether this one read may be used as state."""
        return bool(
            self.executed is True
            and self.fresh is True
            and self.complete is True
            and self.instances is not None
            and self.identity_provenance == STP_IDENTITY_CONFIRMED_UNIQUE
            and not self.failure_dimensions
        )

    @property
    def read_authority(self) -> str:
        """Return the authority label the evidence retains."""
        return STP_READ_AUTHORITATIVE if self.authoritative else UNOBSERVABLE


@dataclass(frozen=True)
class StpGateTransition:
    """One meaningful state/authority change, without retaining IOS output."""

    state: str
    read_authority: str
    failure_dimensions: tuple[str, ...] = ()

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "state": self.state,
            "read_authority": self.read_authority,
            "failure_dimensions": list(self.failure_dimensions),
        }


@dataclass(frozen=True)
class StpForwardingGate:
    """What the bounded FWD gate observed, kept compact and terminal.

    `observed_states` collapses adjacent repeats, so a port that sat in LIS
    for twenty samples and then moved reads ("LIS", "LRN", "FORWARDING") --
    the transitions survive without retaining twenty CLI transcripts.
    """

    status: str = UNOBSERVABLE
    observed_states: tuple[str, ...] = ()
    duration_ms: int = 0
    samples: int = 0
    terminal_read_authority: str = UNOBSERVABLE
    terminal_failure_dimensions: tuple[str, ...] = ()
    terminal_executed: str = UNOBSERVABLE
    terminal_fresh: str = UNOBSERVABLE
    terminal_complete: str = UNOBSERVABLE
    terminal_identity_provenance: str = ""
    terminal_failure_reason: str = ""
    terminal_read_duration_ms: int = 0
    transitions: tuple[StpGateTransition, ...] = ()

    @property
    def forwarding_observed(self) -> bool:
        """Return whether a timely sample met the required forwarding condition."""
        return self.status == FORWARDING

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "status": self.status,
            "observed_states": list(self.observed_states),
            "duration_ms": self.duration_ms,
            "samples": self.samples,
            "forwarding_observed": self.forwarding_observed,
            "terminal_read_authority": self.terminal_read_authority,
            "terminal_failure_dimensions": list(self.terminal_failure_dimensions),
            "terminal_executed": self.terminal_executed,
            "terminal_fresh": self.terminal_fresh,
            "terminal_complete": self.terminal_complete,
            "terminal_identity_provenance": (self.terminal_identity_provenance),
            "terminal_failure_reason": self.terminal_failure_reason,
            "terminal_read_duration_ms": self.terminal_read_duration_ms,
            "transitions": [item.as_evidence() for item in self.transitions],
        }


def _legacy_stp_observation(configuration, switch_name: str) -> StpReadObservation:
    """Compatibility for test/internal runtimes that only publish parsed rows.

    The governed LIVE adapter implements ``read_spanning_tree_observation``;
    this fallback preserves the existing parsed-table contract for older
    internal callers while making a legacy ``None`` explicitly
    non-authoritative.  It is not used by the governed LIVE.
    """
    instances = configuration.read_spanning_tree(switch_name)
    if instances is None:
        return StpReadObservation(
            failure_reason="The legacy STP read retained no authority metadata.",
            failure_dimensions=(STP_FAILURE_QUERY_SESSION,),
        )
    return StpReadObservation(
        instances=instances,
        executed=True,
        fresh=True,
        complete=True,
        identity_provenance="legacy_parsed_read_contract",
        failure_reason=(
            "The legacy STP read did not retain confirmed-unique identity."
        ),
        failure_dimensions=(STP_FAILURE_IDENTITY,),
    )


def _read_stp(
    configuration,
    switch_name: str,
    errors: list[str] | None,
    error_label: str,
) -> StpReadObservation:
    try:
        diagnostic_read = getattr(
            configuration,
            "read_spanning_tree_observation",
            None,
        )
        return (
            diagnostic_read(switch_name)
            if callable(diagnostic_read)
            else _legacy_stp_observation(configuration, switch_name)
        )
    except Exception as exc:
        if errors is not None:
            errors.append(f"{error_label}: {exc}")
        return StpReadObservation(
            failure_reason=f"{type(exc).__name__}: {exc}"[:240],
            failure_dimensions=(STP_FAILURE_QUERY_SESSION,),
        )


def _port_sample(
    observation: StpReadObservation, vlan_id: int, interface: str
) -> tuple[str, StpReadObservation]:
    """Keep read provenance and refuse ambiguous evidence only for this port."""
    if not observation.authoritative:
        return UNOBSERVABLE, observation
    state, ambiguity = stp_row_evidence(observation.instances, vlan_id, interface)
    if ambiguity:
        return UNOBSERVABLE, replace(
            observation,
            failure_dimensions=(STP_FAILURE_PARSING,),
            failure_reason=ambiguity,
        )
    return state, observation


def _finish_stp_gate(
    status: str,
    observed: list[str],
    duration_ms: int,
    samples: int,
    terminal: StpReadObservation,
    transitions: list[StpGateTransition],
) -> StpForwardingGate:
    return StpForwardingGate(
        status=status,
        observed_states=tuple(observed),
        duration_ms=duration_ms,
        samples=samples,
        terminal_read_authority=terminal.read_authority,
        terminal_failure_dimensions=terminal.failure_dimensions,
        terminal_executed=flag_status(terminal.executed),
        terminal_fresh=flag_status(terminal.fresh),
        terminal_complete=flag_status(terminal.complete),
        terminal_identity_provenance=terminal.identity_provenance,
        terminal_failure_reason=terminal.failure_reason[:240],
        terminal_read_duration_ms=terminal.duration_ms,
        transitions=tuple(transitions),
    )


def await_stp_forwarding(
    configuration,
    switch_name: str,
    vlan_id: int,
    interface: str,
    *,
    timeout_seconds: float = STP_FWD_GATE_TIMEOUT_SECONDS,
    interval_seconds: float = STP_FWD_GATE_INTERVAL_SECONDS,
    clock=monotonic,
    sleeper=sleep,
    errors: list[str] | None = None,
    control_interface: str | None = None,
) -> StpForwardingGate:
    """Poll the qualified STP read until this port forwards in this VLAN.

    Success is one thing only: a fresh+complete+uniquely-attributed capture
    whose row for this interface in this VLAN's instance reads FORWARDING.
    LIS, LRN, BLK, ABSENT and UNOBSERVABLE all keep the poll alive until the
    bound.  An unreadable sample contributes evidence but never state: only a
    NEW authoritative FWD sample can return success, so neither the last valid
    state nor a non-authoritative FWD can authorize the following mutation.
    A retrigger requires the control port to still forward in that same read.
    A late response remains in the diagnostic trace but cannot open the gate.
    """
    bound = WaitBound(timeout_seconds, interval_seconds, clock, sleeper)
    started = clock()
    deadline = started + timeout_seconds
    observed: list[str] = []
    transitions: list[StpGateTransition] = []
    samples = 0
    while True:
        samples += 1
        observation = _read_stp(
            configuration, switch_name, errors, "stp_gate_read_raised"
        )
        completed = clock()
        classification, observation = _port_sample(observation, vlan_id, interface)
        control_forwarding = control_interface is None
        if control_interface is not None and classification == FORWARDING:
            control, observation = _port_sample(observation, vlan_id, control_interface)
            control_forwarding = control == FORWARDING
            if not observation.authoritative:
                classification = UNOBSERVABLE
        if not observed or observed[-1] != classification:
            observed.append(classification)
        transition = StpGateTransition(
            state=classification,
            read_authority=observation.read_authority,
            failure_dimensions=observation.failure_dimensions,
        )
        if not transitions or transitions[-1] != transition:
            transitions.append(transition)
        if (
            completed <= deadline
            and classification == FORWARDING
            and control_forwarding
        ):
            return _finish_stp_gate(
                FORWARDING,
                observed,
                int((completed - started) * 1000),
                samples,
                observation,
                transitions,
            )
        if completed >= deadline or not bound.wait_for_next_sample(deadline):
            return _finish_stp_gate(
                GATE_TIMEOUT,
                observed,
                int((clock() - started) * 1000),
                samples,
                observation,
                transitions,
            )


@dataclass(frozen=True)
class PairedStpPortGate:
    """One port's share of a gate that measured several ports together.

    The paired gate exists because run 15's whole question is WHEN each port
    forwards relative to one shared event.  Two sequential single-port gates
    cannot answer it: the second would start its clock after the first already
    finished, and the difference it reported would be the harness, not the
    network.  So one `show spanning-tree` per sample answers every named port,
    and every time here is measured from the SAME origin -- the moment the
    voice VLAN was applied.
    """

    interface: str = ""
    role: str = ""
    status: str = UNOBSERVABLE
    #: The first classification this port produced from an AUTHORITATIVE read.
    #: An unreadable sample contributes evidence but never state, so this stays
    #: UNOBSERVABLE until a read with authority answered for this port.
    first_authoritative_state: str = UNOBSERVABLE
    observed_states: tuple[str, ...] = ()
    samples: int = 0
    duration_ms: int = 0
    #: Milliseconds from the shared origin.  `None` is "never observed", which
    #: is a different fact from zero and must not collapse into it.
    time_to_first_authoritative_ms: int | None = None
    time_to_forwarding_ms: int | None = None
    terminal_read_authority: str = UNOBSERVABLE
    terminal_failure_dimensions: tuple[str, ...] = ()
    terminal_executed: str = UNOBSERVABLE
    terminal_fresh: str = UNOBSERVABLE
    terminal_complete: str = UNOBSERVABLE
    terminal_identity_provenance: str = ""
    terminal_failure_reason: str = ""
    transitions: tuple[StpGateTransition, ...] = ()

    @property
    def forwarding_observed(self) -> bool:
        """Return whether the final sample saw this port forwarding on time."""
        return self.status == FORWARDING

    @property
    def authoritative(self) -> bool:
        """Whether this port was ever classified from a read with authority."""
        return self.first_authoritative_state != UNOBSERVABLE

    @property
    def non_forwarding_states(self) -> tuple[str, ...]:
        """Return the observed states that were read and were not FORWARDING."""
        return tuple(
            item
            for item in self.observed_states
            if item not in {FORWARDING, UNOBSERVABLE}
        )

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "interface": self.interface,
            "role": self.role,
            "status": self.status,
            "first_authoritative_state": self.first_authoritative_state,
            "observed_states": list(self.observed_states),
            "non_forwarding_states": list(self.non_forwarding_states),
            "samples": self.samples,
            "duration_ms": self.duration_ms,
            "time_to_first_authoritative_ms": (self.time_to_first_authoritative_ms),
            "time_to_forwarding_ms": self.time_to_forwarding_ms,
            "forwarding_observed": self.forwarding_observed,
            "authoritative": self.authoritative,
            "terminal_read_authority": self.terminal_read_authority,
            "terminal_failure_dimensions": list(self.terminal_failure_dimensions),
            "terminal_executed": self.terminal_executed,
            "terminal_fresh": self.terminal_fresh,
            "terminal_complete": self.terminal_complete,
            "terminal_identity_provenance": (self.terminal_identity_provenance),
            "terminal_failure_reason": self.terminal_failure_reason,
            "transitions": [item.as_evidence() for item in self.transitions],
        }


def await_paired_stp_forwarding(
    configuration,
    switch_name: str,
    vlan_id: int,
    ports: tuple[tuple[str, str], ...],
    *,
    timeout_seconds: float,
    interval_seconds: float,
    clock,
    sleeper,
    started_at: float | None = None,
    errors: list[str] | None = None,
    milestone_observer=None,
) -> dict[str, PairedStpPortGate]:
    """Poll ONE qualified STP read until every named port forwards, or time out.

    `ports` is ((role, interface), ...).  Every sample classifies every port
    from the same observation, so the sample count and the clock are shared and
    the per-port times are comparable by construction.  `milestone_observer` is
    called at most twice, at first authority and at joint forwarding within
    the window. First observations are independent measurements and cannot
    replace a current joint sample after a port reverts or authority is lost.
    """
    # The edge-before-voice experiment supplies the voice-VLAN batch boundary
    # here.  Other callers retain the standalone gate's local origin.
    bound = WaitBound(timeout_seconds, interval_seconds, clock, sleeper)
    started = clock() if started_at is None else started_at
    deadline = started + timeout_seconds
    observed: dict[str, list[str]] = {role: [] for role, _ in ports}
    transitions: dict[str, list[StpGateTransition]] = {role: [] for role, _ in ports}
    first_authoritative: dict[str, str] = {}
    first_authoritative_ms: dict[str, int] = {}
    forwarding_ms: dict[str, int] = {}
    samples = 0
    terminal = {role: StpReadObservation() for role, _ in ports}
    announced_first = False

    forwarding_now: set[str] = set()
    may_read = started_at is None or clock() <= deadline
    while may_read:
        samples += 1
        observation = _read_stp(
            configuration, switch_name, errors, "paired_stp_gate_read_raised"
        )
        completed = clock()
        elapsed_ms = int((completed - started) * 1000)
        forwarding_now.clear()
        for role, interface in ports:
            classification, reading = _port_sample(observation, vlan_id, interface)
            terminal[role] = reading
            if reading.authoritative:
                if role not in first_authoritative:
                    first_authoritative[role] = classification
                    first_authoritative_ms[role] = elapsed_ms
                if classification == FORWARDING:
                    forwarding_ms.setdefault(role, elapsed_ms)
                    if completed <= deadline:
                        forwarding_now.add(role)
            states = observed[role]
            if not states or states[-1] != classification:
                states.append(classification)
            transition = StpGateTransition(
                state=classification,
                read_authority=reading.read_authority,
                failure_dimensions=reading.failure_dimensions,
            )
            if not transitions[role] or transitions[role][-1] != transition:
                transitions[role].append(transition)

        if (
            not announced_first
            and completed <= deadline
            and all(reading.authoritative for reading in terminal.values())
        ):
            announced_first = True
            if milestone_observer is not None:
                milestone_observer("FIRST_AUTHORITATIVE_STP_SAMPLE")

        if len(forwarding_now) == len(ports):
            break
        may_read = completed < deadline and bound.wait_for_next_sample(deadline)

    duration_ms = int((clock() - started) * 1000)
    if (
        forwarding_now
        and len(forwarding_now) == len(ports)
        and milestone_observer is not None
    ):
        milestone_observer("AUTHORITATIVE_FWD")
    return {
        role: PairedStpPortGate(
            interface=interface,
            role=role,
            status=FORWARDING if role in forwarding_now else GATE_TIMEOUT,
            first_authoritative_state=first_authoritative.get(
                role,
                UNOBSERVABLE,
            ),
            observed_states=tuple(observed[role]),
            samples=samples,
            duration_ms=duration_ms,
            time_to_first_authoritative_ms=(first_authoritative_ms.get(role)),
            time_to_forwarding_ms=forwarding_ms.get(role),
            terminal_read_authority=terminal[role].read_authority,
            terminal_failure_dimensions=terminal[role].failure_dimensions,
            terminal_executed=flag_status(terminal[role].executed),
            terminal_fresh=flag_status(terminal[role].fresh),
            terminal_complete=flag_status(terminal[role].complete),
            terminal_identity_provenance=terminal[role].identity_provenance,
            terminal_failure_reason=terminal[role].failure_reason,
            transitions=tuple(transitions[role]),
        )
        for role, interface in ports
    }


@dataclass(frozen=True)
class WaitBound:
    """How long one bounded wait may poll, how often, and on which clock."""

    timeout_seconds: float
    interval_seconds: float
    clock: Callable[[], float]
    sleeper: Callable[[float], object]

    def wait_for_next_sample(self, deadline: float) -> bool:
        """Wait at most until the deadline, keeping the configured cadence.

        A partial final interval exhausts the window without bringing a later
        poll forward. A full interval may end exactly at the deadline. Check
        the actual wake time as a scheduler can resume us late.
        """
        remaining = deadline - self.clock()
        if remaining <= 0:
            return False
        self.sleeper(min(self.interval_seconds, remaining))
        return self.interval_seconds <= remaining and self.clock() <= deadline
