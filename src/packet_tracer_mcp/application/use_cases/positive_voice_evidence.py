"""Evidence vocabulary shared by the positive Voice slice's collaborators.

The words every reading is reported in, the ordered lifecycle journal, and the
rules that combine readings.  Nothing here performs I/O.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: What a milestone's claim RESTS on, which is what bounds the status it may
#: reach.  A typed mutation answering `applied=True` states that the runtime
#: channel accepted the dispatch; it states nothing about what the backend now
#: holds.  Only a read of that backend can.
APPLICATION = "APPLICATION"
OBSERVATION = "OBSERVATION"

#: Statuses.  Absence is never spelled as a negative result.
#: APPLIED and VERIFIED are NOT the same claim and never collapse into one:
#: the run 3 evidence published the router's DHCP pool, its subinterfaces,
#: option 150 and CME as VERIFIED on nothing but their mutations having been
#: accepted, and none of those four had been read back at all.
APPLIED = "APPLIED"
VERIFIED = "VERIFIED"
CONTRADICTED = "CONTRADICTED"
UNOBSERVABLE = "UNOBSERVABLE"

#: A dimension no governed read on this build can reach at all.  It is a fact
#: about the observer, never about the network, and it must never be shortened
#: to "absent": `show telephony-service` does not exist on `9.0.1.0858`, no
#: registered query exposes a DHCP pool DEFINITION or option 150, and
#: `VerificationKind.DHCP_POOL` is pinned UNOBSERVABLE by its own ceiling.
NOT_AVAILABLE = "NOT_AVAILABLE_WITH_CURRENT_GOVERNED_READBACKS"
YES = "YES"
NO = "NO"
REGISTERED = "REGISTERED"
NOT_REGISTERED = "NOT_REGISTERED"

#: STP phone-row classification.  ABSENT is its own answer: CP-SCALE's VLAN20
#: phone rows were absent, and an absent row is not a blocked one.
FORWARDING = "FORWARDING"
BLOCKING = "BLOCKING"
ABSENT = "ABSENT"

#: The FWD gate's terminal statuses.  FORWARDING and UNOBSERVABLE reuse the
#: row classifications above; TIMEOUT is the bounded wait expiring while the
#: port was still read in a non-forwarding state, which is NOT evidence the
#: port never forwards -- two snapshots taught that lesson in run 9.
GATE_TIMEOUT = "TIMEOUT"

NOT_ESTABLISHED = "NOT_ESTABLISHED"
NONE = "NONE"

#: Authority is a property of the one registered IOS result, never of a later
#: retry or a second observer.  Failure dimensions stay orthogonal so an
#: incomplete capture cannot be mislabeled as an identity failure (or vice
#: versa), and simultaneous failures remain visible.
STP_READ_AUTHORITATIVE = "AUTHORITATIVE"

#: Phone-facing edge PortFast: the ONE variable the causal A/B changes.
#: `edge_portfast=False` is run 4's behaviour exactly and stays the default, so
#: the baseline half of the comparison cannot drift away from the experiment it
#: is the control for.  BPDU Guard is deliberately NOT turned on with it --
#: `ConfigureStpEdgePort.bpduguard` defaults to True, and taking that default
#: would change two things at once and answer neither question.
PORTFAST_APPLIED = "APPLIED"
NOT_APPLIED = "NOT_APPLIED"
PORTFAST_NOT_APPLIED = NOT_APPLIED

#: Run-10 fail-closed boundaries.  Each names the precondition that was NOT
#: met, so the run can never read as another ambiguous SAME_FAILURE: a window
#: that never opened is a different fact from phones that failed inside one.
ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET = (
    "ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET"
)
ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN"
)
ACQUISITION_NOT_STARTED_OBSERVATIONAL_DIAGNOSTIC = (
    "ACQUISITION_NOT_STARTED_OBSERVATIONAL_DIAGNOSTIC"
)
ACQUISITION_NOT_STARTED_SVI_DHCP_PRECONDITION_UNMET = (
    "ACQUISITION_NOT_STARTED_SVI_DHCP_PRECONDITION_UNMET"
)
ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN"
)
ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN"
)
ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN"
)
#: Run 15 refuses to present the voice VLAN to a phone until the upstream
#: foundation it will need is VERIFIED.  Presenting it first would test a
#: network that was not ready instead of the hypothesis.
ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY = (
    "ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY"
)
ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN"
)
ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY = (
    "ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY"
)
ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN"
)
ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN"
)
ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN"
)
ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY = (
    "ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY"
)
ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN = (
    "ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN"
)


@dataclass(frozen=True)
class LifecycleMilestone:
    """One ordered fact about WHEN something happened, and on what evidence.

    `observed` is what separates this journal from a plan: a milestone the
    backend never published stays `observed=False` and reads UNOBSERVABLE, which
    is the honest answer for phone boot state on this build.

    `evidence` is what separates the journal from a claim it has not earned.
    An APPLICATION milestone rests on a typed mutation whose runtime answered
    `applied=True`, and the strongest thing that supports is APPLIED: the
    dispatch was accepted.  Whether the backend now holds the intended state is
    a different question asked on a different surface, and only an OBSERVATION
    milestone -- one that read something back -- may answer it VERIFIED.

    The default is deliberately the weaker one.  A milestone added later that
    forgets to say what it rests on claims APPLIED, never VERIFIED.
    """

    sequence: int
    name: str
    observed: bool = False
    detail: str = ""
    evidence: str = APPLICATION

    @property
    def status(self) -> str:
        """Return the strongest status this milestone's evidence supports."""
        if not self.observed:
            return UNOBSERVABLE
        return VERIFIED if self.evidence == OBSERVATION else APPLIED

    def as_evidence(self) -> dict:
        """Return the retained shape, published here so it cannot drift.

        The runner used to rebuild this dict by hand, which is how a field that
        exists in the model can go missing from the artefact the investigation
        is actually read from.
        """
        return {
            "sequence": self.sequence,
            "name": self.name,
            "observed": self.observed,
            "evidence": self.evidence,
            "status": self.status,
            "detail": self.detail,
        }


@dataclass
class LifecycleJournal:
    """Monotonic lifecycle recorder.  Order is the evidence."""

    entries: list[LifecycleMilestone] = field(default_factory=list)

    def record(
        self,
        name: str,
        observed: bool = False,
        detail: str = "",
        evidence: str = APPLICATION,
    ) -> None:
        """Append one milestone in the order it happened."""
        self.entries.append(
            LifecycleMilestone(
                sequence=len(self.entries) + 1,
                name=name,
                observed=observed,
                detail=detail,
                evidence=evidence,
            )
        )

    def frozen(self) -> tuple[LifecycleMilestone, ...]:
        """Return the milestones recorded so far, in order."""
        return tuple(self.entries)


def flag_status(value: object) -> str:
    """Map an exact boolean; anything else is an unread flag."""
    if value is True:
        return YES
    if value is False:
        return NO
    return UNOBSERVABLE


def worst_status(*statuses: str) -> str:
    """Return the worst status: CONTRADICTED, then UNOBSERVABLE, then VERIFIED.

    Nothing is VERIFIED by omission: an empty set of dimensions has established
    nothing.
    """
    values = [item for item in statuses]
    if CONTRADICTED in values:
        return CONTRADICTED
    if values and all(item == VERIFIED for item in values):
        return VERIFIED
    return UNOBSERVABLE


def as_status(value: str, positive: str, negative: str) -> str:
    """Map one already-measured field onto the three-way ladder vocabulary."""
    if value == positive:
        return VERIFIED
    if value == negative:
        return CONTRADICTED
    return UNOBSERVABLE


def flag_value_status(value: object) -> str:
    """Map a runtime's own flag by truth value, keeping an unread one apart.

    `flag_status` accepts only the two booleans.  This one serves surfaces that
    may answer with an equivalent value; None is still never NO.
    """
    if value is None:
        return UNOBSERVABLE
    return YES if value else NO
