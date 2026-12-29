"""Positive disposable Voice slice: the A side of the Configuring-IP A/B.

CP-SCALE Floor 1 leaves DHCP enabled on 21/21 phones and addressed on 0/21.
Nothing in that failure says whether Voice works AT ALL on this build, so the
failure cannot yet be called scale-specific.  This qualification builds the
smallest Voice slice that could succeed -- one router, one PoE switch, two
phones -- and reads the same surfaces the canonical run reads.

What it deliberately does NOT do:

* It applies no edge STP policy.  PortFast is emitted by the control-plane
  stage, not by the configuration or voice paths, so a slice built from those
  paths carries none.  Adding one to make the slice succeed would answer a
  question nobody asked; a slice that registers WITHOUT PortFast is exactly the
  evidence that weakens PortFast as the explanation.
* It promotes nothing.  Voice VLAN read back, DHCP enabled, an address, a
  binding and a registration are five independent facts, and each is observed
  on its own surface.  COMPILED != APPLIED != ADDRESSED != REGISTERED.
* It creates no mutation primitive.  Every mutation goes through a typed
  production runtime; this module only orders them and journals when each one
  happened.

The lifecycle journal exists because lifecycle is still a live hypothesis:
historical E7 never retained its ordering, so "it worked once" cannot be
compared against anything.  Here the order is recorded as it happens, and a
milestone nobody could observe is written UNOBSERVABLE rather than assumed.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from time import monotonic, sleep
from typing import Protocol

from ...domain.enterprise.models.configuration_runtime import RuntimeActionMutation
from ...domain.enterprise.models.physical_deployment import (
    PhysicalMutationResult,
    PhysicalWorkspaceObservation,
    physical_workspace_restoration_matches,
)
from ...domain.models.plans import DevicePlan, LinkPlan
from .positive_voice_evidence import (
    ABSENT,
    APPLICATION,
    APPLIED,
    BLOCKING,
    CONTRADICTED,
    FORWARDING,
    GATE_TIMEOUT,
    NO,
    NONE,
    NOT_AVAILABLE,
    NOT_ESTABLISHED,
    NOT_REGISTERED,
    OBSERVATION,
    REGISTERED,
    STP_READ_AUTHORITATIVE,
    UNOBSERVABLE,
    VERIFIED,
    YES,
    LifecycleJournal,
    LifecycleMilestone,
    as_status,
    flag_status,
    flag_value_status,
    worst_status,
)
from .positive_voice_experiment import (
    EXPERIMENT_DATA_ACCESS_PREPARATION_BEFORE_VOICE,
    EXPERIMENT_EDGE_BEFORE_VOICE_VLAN,
    EXPERIMENT_PAIRED_ACCESS_VLAN,
    EXPERIMENT_PAIRED_ACCESS_VLAN_FWD_GATED,
    EXPERIMENT_PHONE_DHCP_LIFECYCLE,
    EXPERIMENT_PHONE_SVI_DHCP_RETRIGGER,
    EXPERIMENT_TRUNK_FORWARDING_BEFORE_VOICE,
    EXPERIMENT_UNIFORM_BASELINE,
    EXPERIMENT_VOICE_BOOTSTRAP_BEFORE_SIGNAL,
    VoiceExperiment,
    access_vlan_mapping,
)
from .positive_voice_foundation import (
    BootstrapFoundationTransition,
    BootstrapFoundationWait,
    FoundationObserver,
    PositiveVoiceFoundation,
    SharedFoundationTransition,
    SharedFoundationWait,
    VoiceFoundationCallControlRuntime,
    VoiceFoundationConfigurationRuntime,
    bootstrap_foundation_status,
    network_foundation_status,
    pre_control_contrast_status,
    shared_foundation_status,
)
from .positive_voice_phones import (
    PHONE_DHCP_LIFECYCLE_MILESTONES,
    AccessPortReadback,
    EdgeVoiceSviObservation,
    PhoneAcquisition,
    PhoneDhcpLifecycleEvidence,
    PhoneDhcpTrigger,
    PhonePreRetriggerEndpointState,
    PhoneSviDhcpTransitionEvidence,
    PositiveVoicePhoneOutcome,
    compare_vlan,
    edge_voice_svi_observation,
    phone_dhcp_lifecycle_evidence,
    phone_outcome,
    pre_retrigger_endpoint_state,
)
from .positive_voice_phones import (
    classify_stp_row as _classify_stp_row,
)
from .positive_voice_plan import (
    CALL_CONTROL_ID,
    DATA_GATEWAY,
    DATA_NETWORK,
    DATA_VLAN_ID,
    EXTENSIONS,
    PHONE_ADDRESSING_INTERFACE,
    PHONE_LINK_PORT,
    POSITIVE_VOICE_PREFIX,
    ROUTER_DATA_SUBINTERFACE,
    ROUTER_UPLINK_INTERFACE,
    ROUTER_VOICE_SUBINTERFACE,
    SWITCH_UPLINK_INTERFACE,
    TRUNK_NATIVE_VLAN_ID,
    VOICE_GATEWAY,
    VOICE_LEASE_END,
    VOICE_LEASE_START,
    VOICE_NETMASK,
    VOICE_NETWORK,
    VOICE_POOL_NAME,
    VOICE_PREFIX,
    VOICE_VLAN_ID,
    VoiceSlicePlan,
)

#: The module's public surface.  Names owned by the collaborators above stay
#: importable from here, where every existing caller finds them.
__all__ = [
    "ABSENT",
    "ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN",
    "ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN",
    "ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN",
    "ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN",
    "ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN",
    "ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN",
    "ACQUISITION_NOT_STARTED_OBSERVATIONAL_DIAGNOSTIC",
    "ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN",
    "ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY",
    "ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN",
    "ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY",
    "ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET",
    "ACQUISITION_NOT_STARTED_SVI_DHCP_PRECONDITION_UNMET",
    "ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN",
    "ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY",
    "APPLICATION",
    "APPLIED",
    "BLOCKING",
    "CALL_CONTROL_ID",
    "CONTRADICTED",
    "DATA_ACCESS_PREPARATION_CAUSAL_EFFECT_OBSERVED",
    "DATA_ACCESS_PREPARATION_INSUFFICIENT",
    "DATA_ACCESS_PREPARATION_NO_EFFECT",
    "DATA_ACCESS_PREPARATION_REVERSED",
    "DATA_GATEWAY",
    "DATA_NETWORK",
    "DATA_VLAN_ID",
    "DHCP_FLAG_TRANSITION_NOT_OBSERVED",
    "DHCP_FLAG_TRANSITION_OBSERVED_OFF_TO_ON",
    "DIFFERENT_FAILURE",
    "EDGE_BEFORE_VOICE_VLAN_CAUSAL_EFFECT_OBSERVED",
    "EDGE_BEFORE_VOICE_VLAN_MILESTONES",
    "EDGE_POLICY_EFFECT_NOT_ESTABLISHED",
    "EDGE_STP_EFFECT_OBSERVED_WITHOUT_DHCP_EFFECT",
    "EXPERIMENT_DATA_ACCESS_PREPARATION_BEFORE_VOICE",
    "EXPERIMENT_EDGE_BEFORE_VOICE_VLAN",
    "EXPERIMENT_PAIRED_ACCESS_VLAN",
    "EXPERIMENT_PAIRED_ACCESS_VLAN_FWD_GATED",
    "EXPERIMENT_PHONE_DHCP_LIFECYCLE",
    "EXPERIMENT_PHONE_SVI_DHCP_RETRIGGER",
    "EXPERIMENT_TRUNK_FORWARDING_BEFORE_VOICE",
    "EXPERIMENT_UNIFORM_BASELINE",
    "EXPERIMENT_VOICE_BOOTSTRAP_BEFORE_SIGNAL",
    "EXTENSIONS",
    "FORWARDING",
    "FOUNDATION_STAGES",
    "FRESH_7960_DHCP_TRANSACTION_NOT_INDEPENDENTLY_ESTABLISHED",
    "GATE_TIMEOUT",
    "NO",
    "NONE",
    "NOT_APPLIED",
    "NOT_AVAILABLE",
    "NOT_ESTABLISHED",
    "NOT_REGISTERED",
    "OBSERVATION",
    "PHONE_ADDRESSING_INTERFACE",
    "PHONE_DHCP_LIFECYCLE_MILESTONES",
    "PHONE_LINK_PORT",
    "PORTFAST_APPLIED",
    "PORTFAST_NOT_APPLIED",
    "POSITIVE_VOICE_PREFIX",
    "REGISTERED",
    "ROUTER_DATA_SUBINTERFACE",
    "ROUTER_UPLINK_INTERFACE",
    "ROUTER_VOICE_SUBINTERFACE",
    "SAME_FAILURE",
    "SHARED_PREPARED_FOUNDATION_ACQUISITION",
    "STP_FAILURE_COMPLETENESS",
    "STP_FAILURE_EXECUTION",
    "STP_FAILURE_FRESHNESS",
    "STP_FAILURE_IDENTITY",
    "STP_FAILURE_PARSING",
    "STP_FAILURE_QUERY_SESSION",
    "STP_FWD_GATE_INTERVAL_SECONDS",
    "STP_FWD_GATE_TIMEOUT_SECONDS",
    "STP_IDENTITY_CONFIRMED_UNIQUE",
    "STP_READ_AUTHORITATIVE",
    "SUCCESS",
    "SWITCH_UPLINK_INTERFACE",
    "TRUNK_FORWARDING_BEFORE_VOICE_CAUSAL_EFFECT_OBSERVED",
    "TRUNK_FORWARDING_BEFORE_VOICE_INSUFFICIENT",
    "TRUNK_FORWARDING_BEFORE_VOICE_NO_EFFECT",
    "TRUNK_FORWARDING_BEFORE_VOICE_REVERSED",
    "TRUNK_NATIVE_VLAN_ID",
    "UNOBSERVABLE",
    "VERIFIED",
    "VOICE_BOOTSTRAP_BEFORE_SIGNAL_CAUSAL_EFFECT_OBSERVED",
    "VOICE_BOOTSTRAP_BEFORE_SIGNAL_INSUFFICIENT",
    "VOICE_BOOTSTRAP_BEFORE_SIGNAL_NO_EFFECT",
    "VOICE_BOOTSTRAP_BEFORE_SIGNAL_REVERSED",
    "VOICE_GATEWAY",
    "VOICE_LEASE_END",
    "VOICE_LEASE_START",
    "VOICE_NETMASK",
    "VOICE_NETWORK",
    "VOICE_POOL_NAME",
    "VOICE_PREFIX",
    "VOICE_VLAN_ID",
    "YES",
    "BootstrapFoundationTransition",
    "BootstrapFoundationWait",
    "EdgeVoiceSviObservation",
    "LifecycleMilestone",
    "PairedStpPortGate",
    "PhoneDhcpLifecycleEvidence",
    "PhonePreRetriggerEndpointState",
    "PhoneSviDhcpTransitionEvidence",
    "PositiveVoiceFoundation",
    "PositiveVoicePhoneOutcome",
    "PositiveVoiceSliceQualifier",
    "PositiveVoiceSliceResult",
    "SharedFoundationTransition",
    "SharedFoundationWait",
    "StpForwardingGate",
    "StpGateTransition",
    "StpReadObservation",
    "VoiceCallControlRuntime",
    "VoiceConfigurationRuntime",
    "VoiceControlPlaneRuntime",
    "VoiceEndpointRuntime",
    "VoiceFoundationCallControlRuntime",
    "VoiceFoundationConfigurationRuntime",
    "VoiceModeRuntime",
    "VoicePhysicalRuntime",
    "await_paired_stp_forwarding",
    "await_stp_forwarding",
]

#: Phone-facing edge PortFast: the ONE variable the causal A/B changes.
#: `edge_portfast=False` is run 4's behaviour exactly and stays the default, so
#: the baseline half of the comparison cannot drift away from the experiment it
#: is the control for.  BPDU Guard is deliberately NOT turned on with it --
#: `ConfigureStpEdgePort.bpduguard` defaults to True, and taking that default
#: would change two things at once and answer neither question.
PORTFAST_APPLIED = "APPLIED"
NOT_APPLIED = "NOT_APPLIED"
PORTFAST_NOT_APPLIED = NOT_APPLIED

#: Outcomes of the whole positive control.
SUCCESS = "SUCCESS"
SAME_FAILURE = "SAME_FAILURE"
DIFFERENT_FAILURE = "DIFFERENT_FAILURE"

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

#: The four verdicts run 15 can reach, kept apart because they license
#: different next steps.  Only the first credits the edge policy.
EDGE_BEFORE_VOICE_VLAN_CAUSAL_EFFECT_OBSERVED = (
    "EDGE_BEFORE_VOICE_VLAN_CAUSAL_EFFECT_OBSERVED"
)
SHARED_PREPARED_FOUNDATION_ACQUISITION = "SHARED_PREPARED_FOUNDATION_ACQUISITION"
EDGE_STP_EFFECT_OBSERVED_WITHOUT_DHCP_EFFECT = (
    "EDGE_STP_EFFECT_OBSERVED_WITHOUT_DHCP_EFFECT"
)
EDGE_POLICY_EFFECT_NOT_ESTABLISHED = "EDGE_POLICY_EFFECT_NOT_ESTABLISHED"
TRUNK_FORWARDING_BEFORE_VOICE_CAUSAL_EFFECT_OBSERVED = (
    "TRUNK_FORWARDING_BEFORE_VOICE_CAUSAL_EFFECT_OBSERVED"
)
TRUNK_FORWARDING_BEFORE_VOICE_NO_EFFECT = "TRUNK_FORWARDING_BEFORE_VOICE_NO_EFFECT"
TRUNK_FORWARDING_BEFORE_VOICE_INSUFFICIENT = (
    "TRUNK_FORWARDING_BEFORE_VOICE_INSUFFICIENT"
)
TRUNK_FORWARDING_BEFORE_VOICE_REVERSED = "TRUNK_FORWARDING_BEFORE_VOICE_REVERSED"
VOICE_BOOTSTRAP_BEFORE_SIGNAL_CAUSAL_EFFECT_OBSERVED = (
    "VOICE_BOOTSTRAP_BEFORE_SIGNAL_CAUSAL_EFFECT_OBSERVED"
)
VOICE_BOOTSTRAP_BEFORE_SIGNAL_NO_EFFECT = "VOICE_BOOTSTRAP_BEFORE_SIGNAL_NO_EFFECT"
VOICE_BOOTSTRAP_BEFORE_SIGNAL_INSUFFICIENT = (
    "VOICE_BOOTSTRAP_BEFORE_SIGNAL_INSUFFICIENT"
)
VOICE_BOOTSTRAP_BEFORE_SIGNAL_REVERSED = "VOICE_BOOTSTRAP_BEFORE_SIGNAL_REVERSED"
DATA_ACCESS_PREPARATION_CAUSAL_EFFECT_OBSERVED = (
    "DATA_ACCESS_PREPARATION_CAUSAL_EFFECT_OBSERVED"
)
DATA_ACCESS_PREPARATION_NO_EFFECT = "DATA_ACCESS_PREPARATION_NO_EFFECT"
DATA_ACCESS_PREPARATION_INSUFFICIENT = "DATA_ACCESS_PREPARATION_INSUFFICIENT"
DATA_ACCESS_PREPARATION_REVERSED = "DATA_ACCESS_PREPARATION_REVERSED"

#: The bounded milestones run 15 observes the phone SVI at.  Four, not a
#: polling matrix: each one is a moment the causal question turns on.
EDGE_BEFORE_VOICE_VLAN_MILESTONES = (
    "IMMEDIATELY_AFTER_VOICE_VLAN",
    "FIRST_AUTHORITATIVE_STP_SAMPLE",
    "AUTHORITATIVE_FWD",
    "END_OF_ACQUISITION_WINDOW",
)
DHCP_FLAG_TRANSITION_OBSERVED_OFF_TO_ON = "OBSERVED_OFF_TO_ON"
DHCP_FLAG_TRANSITION_NOT_OBSERVED = "NOT_OBSERVED"
FRESH_7960_DHCP_TRANSACTION_NOT_INDEPENDENTLY_ESTABLISHED = (
    "NOT_INDEPENDENTLY_ESTABLISHED"
)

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
        """Return whether an authoritative sample saw the port forwarding."""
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
) -> StpForwardingGate:
    """Poll the qualified STP read until this port forwards in this VLAN.

    Success is one thing only: a fresh+complete+uniquely-attributed capture
    whose row for this interface in this VLAN's instance reads FORWARDING.
    LIS, LRN, BLK, ABSENT and UNOBSERVABLE all keep the poll alive until the
    bound.  An unreadable sample contributes evidence but never state: only a
    NEW authoritative FWD sample can return success, so neither the last valid
    state nor a non-authoritative FWD can authorize the following mutation.
    """
    started = clock()
    observed: list[str] = []
    transitions: list[StpGateTransition] = []
    samples = 0
    while True:
        samples += 1
        try:
            diagnostic_read = getattr(
                configuration,
                "read_spanning_tree_observation",
                None,
            )
            observation = (
                diagnostic_read(switch_name)
                if callable(diagnostic_read)
                else _legacy_stp_observation(configuration, switch_name)
            )
        except Exception as exc:
            if errors is not None:
                errors.append(f"stp_gate_read_raised: {exc}")
            observation = StpReadObservation(
                failure_reason=f"{type(exc).__name__}: {exc}"[:240],
                failure_dimensions=(STP_FAILURE_QUERY_SESSION,),
            )
        classification = (
            _classify_stp_row(observation.instances, vlan_id, interface)
            if observation.authoritative
            else UNOBSERVABLE
        )
        if not observed or observed[-1] != classification:
            observed.append(classification)
        transition = StpGateTransition(
            state=classification,
            read_authority=observation.read_authority,
            failure_dimensions=observation.failure_dimensions,
        )
        if not transitions or transitions[-1] != transition:
            transitions.append(transition)
        duration_ms = int((clock() - started) * 1000)
        if classification == FORWARDING:
            return _finish_stp_gate(
                FORWARDING,
                observed,
                duration_ms,
                samples,
                observation,
                transitions,
            )
        if clock() - started >= timeout_seconds:
            return _finish_stp_gate(
                GATE_TIMEOUT,
                observed,
                duration_ms,
                samples,
                observation,
                transitions,
            )
        sleeper(interval_seconds)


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
        """Return whether an authoritative sample saw this port forwarding."""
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
    called at most twice -- once at the first sample that produced authority
    for any port, and once when the gate terminates -- so a caller can take a
    bounded endpoint reading at those two moments without a polling matrix.
    """
    # The edge-before-voice experiment supplies the voice-VLAN batch boundary
    # here.  Other callers retain the standalone gate's local origin.
    started = clock() if started_at is None else started_at
    observed: dict[str, list[str]] = {role: [] for role, _ in ports}
    transitions: dict[str, list[StpGateTransition]] = {role: [] for role, _ in ports}
    first_authoritative: dict[str, str] = {}
    first_authoritative_ms: dict[str, int] = {}
    forwarding_ms: dict[str, int] = {}
    samples = 0
    observation = StpReadObservation()
    announced_first = False

    while True:
        samples += 1
        try:
            diagnostic_read = getattr(
                configuration,
                "read_spanning_tree_observation",
                None,
            )
            observation = (
                diagnostic_read(switch_name)
                if callable(diagnostic_read)
                else _legacy_stp_observation(configuration, switch_name)
            )
        except Exception as exc:
            if errors is not None:
                errors.append(f"paired_stp_gate_read_raised: {exc}")
            observation = StpReadObservation(
                failure_reason=f"{type(exc).__name__}: {exc}"[:240],
                failure_dimensions=(STP_FAILURE_QUERY_SESSION,),
            )
        elapsed_ms = int((clock() - started) * 1000)
        authoritative_sample = False
        for role, interface in ports:
            classification = (
                _classify_stp_row(observation.instances, vlan_id, interface)
                if observation.authoritative
                else UNOBSERVABLE
            )
            if observation.authoritative:
                authoritative_sample = True
                if role not in first_authoritative:
                    first_authoritative[role] = classification
                    first_authoritative_ms[role] = elapsed_ms
                if classification == FORWARDING and role not in forwarding_ms:
                    forwarding_ms[role] = elapsed_ms
            states = observed[role]
            if not states or states[-1] != classification:
                states.append(classification)
            transition = StpGateTransition(
                state=classification,
                read_authority=observation.read_authority,
                failure_dimensions=observation.failure_dimensions,
            )
            if not transitions[role] or transitions[role][-1] != transition:
                transitions[role].append(transition)

        if authoritative_sample and not announced_first:
            announced_first = True
            if milestone_observer is not None:
                milestone_observer("FIRST_AUTHORITATIVE_STP_SAMPLE")

        every_port_forwarding = len(forwarding_ms) == len(ports)
        timed_out = clock() - started >= timeout_seconds
        if every_port_forwarding or timed_out:
            duration_ms = int((clock() - started) * 1000)
            if milestone_observer is not None:
                milestone_observer("AUTHORITATIVE_FWD")
            return {
                role: PairedStpPortGate(
                    interface=interface,
                    role=role,
                    status=(
                        FORWARDING
                        if role in forwarding_ms
                        else (GATE_TIMEOUT if timed_out else UNOBSERVABLE)
                    ),
                    first_authoritative_state=first_authoritative.get(
                        role,
                        UNOBSERVABLE,
                    ),
                    observed_states=tuple(observed[role]),
                    samples=samples,
                    duration_ms=duration_ms,
                    time_to_first_authoritative_ms=(first_authoritative_ms.get(role)),
                    time_to_forwarding_ms=forwarding_ms.get(role),
                    terminal_read_authority=observation.read_authority,
                    terminal_failure_dimensions=(observation.failure_dimensions),
                    terminal_executed=flag_status(observation.executed),
                    terminal_fresh=flag_status(observation.fresh),
                    terminal_complete=flag_status(observation.complete),
                    terminal_identity_provenance=(observation.identity_provenance),
                    terminal_failure_reason=observation.failure_reason,
                    transitions=tuple(transitions[role]),
                )
                for role, interface in ports
            }
        sleeper(interval_seconds)


#: The ordered common Voice foundation, from the phone port outwards.  The
#: walk stops at the FIRST stage that is not VERIFIED and names it; skipping to
#: the symptom furthest downstream is how a shared foundation stays unexamined.
FOUNDATION_STAGES = (
    "PHONE_ACCESS_AND_VOICE_VLAN",
    "SWITCH_TRUNK",
    "ROUTER_VOICE_SUBINTERFACE",
    "DHCP_POOL_TABLE_READBACK",
    "CALL_CONTROL_FOUNDATION",
    "ENDPOINT_DHCP",
    "ENDPOINT_ADDRESS",
    "VOICE_DHCP_BINDING",
    "SCCP_REGISTRATION",
)


@dataclass(frozen=True)
class PositiveVoiceSliceResult:
    """Everything the positive control observed, with nothing collapsed."""

    router_model: str = ""
    switch_model: str = ""
    phone_model: str = ""
    router_name: str = ""
    switch_name: str = ""
    voice_vlan_id: int = VOICE_VLAN_ID
    phones: tuple[PositiveVoicePhoneOutcome, ...] = ()
    lifecycle: tuple[LifecycleMilestone, ...] = ()
    phone_dhcp_lifecycle: tuple[PhoneDhcpLifecycleEvidence, ...] = ()
    pre_retrigger_endpoint_states: tuple[PhonePreRetriggerEndpointState, ...] = ()
    phone_svi_dhcp_transitions: tuple[PhoneSviDhcpTransitionEvidence, ...] = ()
    #: Read-only foundation evidence.  It localises the outcome; it never
    #: participates in computing it.
    foundation: PositiveVoiceFoundation = field(
        default_factory=PositiveVoiceFoundation,
    )
    #: `show ip dhcp binding` rows whose address falls in the voice pool.  None
    #: means the table was never read, which is not the same as zero rows.
    voice_binding_count: int | None = None
    #: The normalized voice-pool addresses from that SAME binding-table read.
    #: Retaining them permits an endpoint/binding match without another query.
    voice_binding_ipv4s: tuple[str, ...] | None = None
    #: Whether the phone-facing edge policy was applied.  In the baseline this
    #: is a recorded fact and never a knob turned to obtain a better outcome; in
    #: the causal A/B it is the ONE declared variable, and it is derived from
    #: the milestone rather than set beside it so the two cannot disagree.
    portfast: str = PORTFAST_NOT_APPLIED
    #: And whether anything independently SAW it.  APPLIED is the mutation
    #: being accepted; this is the switch saying so on its own surface.
    portfast_readback: str = UNOBSERVABLE
    realtime_before: bool = False
    realtime_after: bool = False
    #: Which experiment this result belongs to, and -- for the FWD-gated one --
    #: whether the acquisition was ever triggered.  A gated run that stopped at
    #: an unmet precondition reads its named boundary here instead of letting
    #: never-asked phones masquerade as another SAME_FAILURE.
    experiment: str = EXPERIMENT_UNIFORM_BASELINE
    stp_gate: StpForwardingGate | None = None
    control_stp_gate: StpForwardingGate | None = None
    intervention_stp_gate: StpForwardingGate | None = None
    #: Run 15's two shares of ONE paired gate, and the bounded SVI readings
    #: taken at its named milestones.
    control_stp_port_gate: PairedStpPortGate | None = None
    intervention_stp_port_gate: PairedStpPortGate | None = None
    edge_voice_svi_lifecycle: tuple[EdgeVoiceSviObservation, ...] = ()
    #: Dispatch and runtime state stay apart on purpose: APPLIED is what the
    #: typed runtime accepted, never what the switch is doing.
    edge_policy_dispatch: str = PORTFAST_NOT_APPLIED
    shared_foundation_ready: str = UNOBSERVABLE
    shared_foundation_wait: SharedFoundationWait | None = None
    #: The control is admissible only when every readable upstream dimension
    #: except trunk forwarding is VERIFIED and the authoritative forwarding
    #: set explicitly omits VLAN930.
    pre_control_foundation: PositiveVoiceFoundation | None = None
    pre_control_foundation_status: str = UNOBSERVABLE
    post_control_signal_foundation: PositiveVoiceFoundation | None = None
    post_control_signal_foundation_status: str = UNOBSERVABLE
    pre_intervention_foundation: PositiveVoiceFoundation | None = None
    trunk_roles_reversed: bool = False
    voice_bootstrap_dispatch: str = NOT_APPLIED
    control_voice_bootstrap_dispatch: str = UNOBSERVABLE
    bootstrap_foundation_ready: str = UNOBSERVABLE
    bootstrap_foundation_wait: BootstrapFoundationWait | None = None
    bootstrap_roles_reversed: bool = False
    control_access_preparation: str = UNOBSERVABLE
    intervention_access_preparation: str = UNOBSERVABLE
    control_access_preparation_readback: str = UNOBSERVABLE
    intervention_access_preparation_readback: str = UNOBSERVABLE
    access_preparation_roles_reversed: bool = False
    acquisition_started: bool = True
    acquisition_boundary: str = ""
    baseline_inventory: PhysicalWorkspaceObservation | None = None
    final_inventory: PhysicalWorkspaceObservation | None = None
    workspace_restored: bool = False
    realtime_restored: bool = False
    owned_links: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def trunk_forwarding_convergence(self) -> str:
        """Return the shared wait's trunk convergence evidence."""
        if self.shared_foundation_wait is None:
            return NOT_ESTABLISHED
        return self.shared_foundation_wait.trunk_forwarding_convergence

    @property
    def trunk_order_forwarding_transition(self) -> str:
        """The exact before/after pair that separates control and intervention."""
        before = self.post_control_signal_foundation
        after = self.pre_intervention_foundation
        if (
            self.pre_control_foundation_status == VERIFIED
            and self.post_control_signal_foundation_status == VERIFIED
            and before is not None
            and after is not None
            and before.trunk_interface
            and before.trunk_interface == after.trunk_interface
            and before.trunk_forwarding_voice == CONTRADICTED
            and after.trunk_forwarding_voice == VERIFIED
        ):
            return "NOT_FORWARDING -> FORWARDING"
        return NOT_ESTABLISHED

    @property
    def paired_stp_timing_comparability(self) -> str:
        """Return whether the two port gates share a comparable clock."""
        if self.experiment == EXPERIMENT_TRUNK_FORWARDING_BEFORE_VOICE:
            return "NOT_COMPARABLE_DIFFERENT_VOICE_SIGNAL_ORIGINS"
        if self.experiment == EXPERIMENT_EDGE_BEFORE_VOICE_VLAN:
            return "COMPARABLE_ONE_SHARED_VOICE_SIGNAL_ORIGIN"
        return NOT_ESTABLISHED

    @property
    def trunk_forwarding_controls_voice_acquisition(self) -> str:
        """Return the trunk-order experiment's verdict."""
        verdict = self.causal_experiment_result
        if verdict == TRUNK_FORWARDING_BEFORE_VOICE_CAUSAL_EFFECT_OBSERVED:
            return YES
        if verdict == TRUNK_FORWARDING_BEFORE_VOICE_NO_EFFECT:
            return NO
        return NOT_ESTABLISHED

    @property
    def voice_bootstrap_controls_acquisition(self) -> str:
        """Return the bootstrap-order experiment's verdict."""
        verdict = self.causal_experiment_result
        if verdict == VOICE_BOOTSTRAP_BEFORE_SIGNAL_CAUSAL_EFFECT_OBSERVED:
            return YES
        if verdict == VOICE_BOOTSTRAP_BEFORE_SIGNAL_NO_EFFECT:
            return NO
        return NOT_ESTABLISHED

    @property
    def data_access_preparation_controls_acquisition(self) -> str:
        """Return the access-preparation experiment's verdict."""
        verdict = self.causal_experiment_result
        if verdict == DATA_ACCESS_PREPARATION_CAUSAL_EFFECT_OBSERVED:
            return YES
        if verdict == DATA_ACCESS_PREPARATION_NO_EFFECT:
            return NO
        return NOT_ESTABLISHED

    @property
    def foundation_ladder(self) -> tuple[tuple[str, str], ...]:
        """Every stage from the phone port to registration, in path order.

        The whole ladder is published, not just the boundary: a stage that was
        never reached still has an answer, and hiding the downstream stages
        behind the first gap would lose the symptoms already measured.
        """
        foundation = self.foundation
        return tuple(
            zip(
                FOUNDATION_STAGES,
                (
                    worst_status(
                        *(item.data_vlan_readback for item in self.phones),
                        *(item.voice_vlan_readback for item in self.phones),
                    ),
                    worst_status(
                        foundation.trunk_operational,
                        foundation.trunk_allowed_voice,
                        foundation.trunk_active_voice,
                        foundation.trunk_forwarding_voice,
                    ),
                    worst_status(
                        foundation.router_subinterface_present,
                        foundation.router_subinterface_ipv4,
                        foundation.router_subinterface_state,
                    ),
                    foundation.dhcp_pool_table_readback,
                    foundation.call_control_table,
                    worst_status(
                        *(as_status(item.dhcp_enabled, YES, NO) for item in self.phones)
                    ),
                    worst_status(
                        *(as_status(item.addressed, YES, NO) for item in self.phones)
                    ),
                    as_status(self.voice_bindings_observed, YES, NO),
                    worst_status(
                        *(
                            as_status(item.registration, REGISTERED, NOT_REGISTERED)
                            for item in self.phones
                        )
                    ),
                ),
                strict=False,
            )
        )

    @property
    def first_boundary_stage(self) -> str:
        """The first stage that is not VERIFIED, or empty when none is."""
        for stage, status in self.foundation_ladder:
            if status != VERIFIED:
                return stage
        return ""

    @property
    def first_boundary_status(self) -> str:
        """Return the status of the first stage that is not VERIFIED."""
        for _, status in self.foundation_ladder:
            if status != VERIFIED:
                return status
        return VERIFIED

    @property
    def voice_bindings_observed(self) -> str:
        """Return whether the voice subnet has any DHCP binding."""
        if self.voice_binding_count is None:
            return UNOBSERVABLE
        return YES if self.voice_binding_count > 0 else NO

    @property
    def matching_intervention_binding(self) -> str:
        """Whether the retriggered phone's final IPv4 has a server row."""
        if (
            self.experiment != EXPERIMENT_PHONE_SVI_DHCP_RETRIGGER
            or self.voice_binding_ipv4s is None
            or len(self.phone_svi_dhcp_transitions) != 1
        ):
            return UNOBSERVABLE
        intervention_name = self.phone_svi_dhcp_transitions[0].phone
        intervention = [
            item for item in self.phones if item.phone_name == intervention_name
        ]
        if len(intervention) != 1:
            return UNOBSERVABLE
        outcome = intervention[0]
        if outcome.addressed == UNOBSERVABLE:
            return UNOBSERVABLE
        if outcome.addressed == NO:
            return NO
        return YES if outcome.ipv4.strip() in self.voice_binding_ipv4s else NO

    @property
    def edge_policy_runtime_state(self) -> str:
        """PortFast as an EXISTING read-only surface answered it, or nothing.

        The STP Type column is the only governed edge readback on this build.
        When it does not announce an edge port, this stays UNOBSERVABLE: a
        dispatch that was accepted is not a switch that is behaving.
        """
        if self.experiment != EXPERIMENT_EDGE_BEFORE_VOICE_VLAN:
            return UNOBSERVABLE
        gate = self.intervention_stp_port_gate
        if gate is None:
            return UNOBSERVABLE
        intervention = [
            item for item in self.phones if item.switch_interface == gate.interface
        ]
        if len(intervention) != 1:
            return UNOBSERVABLE
        return intervention[0].portfast_readback

    @property
    def edge_stp_effect_observed(self) -> str:
        """Whether the edge port BEHAVED differently after the same event.

        Two things count, and both are behavioural rather than configural: the
        intervention's first authoritative state is FORWARDING while the
        control's is not, or the control sat in a non-forwarding state the
        intervention never showed.  Without authority on both ports there is
        no comparison to make.
        """
        if self.experiment != EXPERIMENT_EDGE_BEFORE_VOICE_VLAN:
            return UNOBSERVABLE
        control = self.control_stp_port_gate
        intervention = self.intervention_stp_port_gate
        if control is None or intervention is None:
            return UNOBSERVABLE
        if not (control.authoritative and intervention.authoritative):
            return UNOBSERVABLE
        if (
            intervention.first_authoritative_state == FORWARDING
            and control.first_authoritative_state != FORWARDING
        ):
            return YES
        control_only = set(control.non_forwarding_states) - set(
            intervention.non_forwarding_states
        )
        return YES if control_only else NO

    def _edge_role_outcome(self, gate: PairedStpPortGate | None):
        if gate is None:
            return None
        matches = [
            item for item in self.phones if item.switch_interface == gate.interface
        ]
        return matches[0] if len(matches) == 1 else None

    def _edge_acquired(self, gate: PairedStpPortGate | None) -> str:
        """One role's full behavioural chain: address, binding and SCCP."""
        outcome = self._edge_role_outcome(gate)
        if outcome is None or self.voice_binding_ipv4s is None:
            return UNOBSERVABLE
        if outcome.addressed == UNOBSERVABLE:
            return UNOBSERVABLE
        if outcome.addressed == NO:
            return NO
        if outcome.registration != REGISTERED:
            return NO
        return YES if outcome.ipv4.strip() in self.voice_binding_ipv4s else NO

    @property
    def control_matching_binding(self) -> str:
        """Return whether a binding matches the control phone's address."""
        return self._edge_matching_binding(self.control_stp_port_gate)

    @property
    def intervention_matching_binding(self) -> str:
        """Return whether a binding matches the intervention phone's address."""
        return self._edge_matching_binding(self.intervention_stp_port_gate)

    def _edge_matching_binding(self, gate: PairedStpPortGate | None) -> str:
        outcome = self._edge_role_outcome(gate)
        if outcome is None or self.voice_binding_ipv4s is None:
            return UNOBSERVABLE
        if outcome.addressed == UNOBSERVABLE:
            return UNOBSERVABLE
        if outcome.addressed == NO:
            return NO
        return YES if outcome.ipv4.strip() in self.voice_binding_ipv4s else NO

    @property
    def stp_timing_controls_dhcp_acquisition(self) -> str:
        """Only the isolated positive says YES; only the isolated null says NO."""
        verdict = self.causal_experiment_result
        if verdict == EDGE_BEFORE_VOICE_VLAN_CAUSAL_EFFECT_OBSERVED:
            return YES
        if verdict == EDGE_STP_EFFECT_OBSERVED_WITHOUT_DHCP_EFFECT:
            return NO
        return NOT_ESTABLISHED

    def _edge_before_voice_vlan_verdict(self) -> str:
        control = self.control_stp_port_gate
        intervention = self.intervention_stp_port_gate
        if control is None or intervention is None or len(self.phones) != 2:
            return UNOBSERVABLE
        control_acquired = self._edge_acquired(control)
        intervention_acquired = self._edge_acquired(intervention)
        if control_acquired == YES and intervention_acquired == YES:
            # Both halves acquired, so the edge policy was never isolated.
            # Preparing the foundation first is what changed, and crediting
            # PortFast for it would be crediting the variable that did not
            # vary between the two phones.
            return SHARED_PREPARED_FOUNDATION_ACQUISITION
        effect = self.edge_stp_effect_observed
        if effect == UNOBSERVABLE:
            return UNOBSERVABLE
        if effect == NO:
            # No behavioural STP difference: whatever DHCP did here, it was
            # not a test of the edge policy.
            return EDGE_POLICY_EFFECT_NOT_ESTABLISHED
        if intervention_acquired == YES and control_acquired == NO:
            return EDGE_BEFORE_VOICE_VLAN_CAUSAL_EFFECT_OBSERVED
        if control_acquired == NO and intervention_acquired == NO:
            return EDGE_STP_EFFECT_OBSERVED_WITHOUT_DHCP_EFFECT
        return UNOBSERVABLE

    def _trunk_before_voice_vlan_verdict(self) -> str:
        """Judge only the paired before/after trunk-forwarding contrast."""
        if (
            self.pre_control_foundation_status != VERIFIED
            or self.pre_control_foundation is None
            or self.pre_control_foundation.trunk_forwarding_voice != CONTRADICTED
            or self.shared_foundation_ready != VERIFIED
            or self.trunk_order_forwarding_transition != "NOT_FORWARDING -> FORWARDING"
            or self.control_stp_port_gate is None
            or self.intervention_stp_port_gate is None
            or not self.control_stp_port_gate.forwarding_observed
            or not self.intervention_stp_port_gate.forwarding_observed
        ):
            return UNOBSERVABLE
        control_acquired = self._edge_acquired(self.control_stp_port_gate)
        intervention_acquired = self._edge_acquired(self.intervention_stp_port_gate)
        if control_acquired == NO and intervention_acquired == YES:
            return TRUNK_FORWARDING_BEFORE_VOICE_CAUSAL_EFFECT_OBSERVED
        if control_acquired == YES and intervention_acquired == YES:
            return TRUNK_FORWARDING_BEFORE_VOICE_NO_EFFECT
        if control_acquired == NO and intervention_acquired == NO:
            return TRUNK_FORWARDING_BEFORE_VOICE_INSUFFICIENT
        if control_acquired == YES and intervention_acquired == NO:
            return TRUNK_FORWARDING_BEFORE_VOICE_REVERSED
        return UNOBSERVABLE

    def _bootstrap_before_voice_vlan_verdict(self) -> str:
        if (
            self.pre_control_foundation_status != VERIFIED
            or self.control_voice_bootstrap_dispatch != NOT_APPLIED
            or self.voice_bootstrap_dispatch != APPLIED
            or self.bootstrap_foundation_ready != VERIFIED
            or self.control_stp_port_gate is None
            or self.intervention_stp_port_gate is None
            or not self.control_stp_port_gate.forwarding_observed
            or not self.intervention_stp_port_gate.forwarding_observed
        ):
            return UNOBSERVABLE
        control_acquired = self._edge_acquired(self.control_stp_port_gate)
        intervention_acquired = self._edge_acquired(self.intervention_stp_port_gate)
        if control_acquired == NO and intervention_acquired == YES:
            return VOICE_BOOTSTRAP_BEFORE_SIGNAL_CAUSAL_EFFECT_OBSERVED
        if control_acquired == YES and intervention_acquired == YES:
            return VOICE_BOOTSTRAP_BEFORE_SIGNAL_NO_EFFECT
        if control_acquired == NO and intervention_acquired == NO:
            return VOICE_BOOTSTRAP_BEFORE_SIGNAL_INSUFFICIENT
        if control_acquired == YES and intervention_acquired == NO:
            return VOICE_BOOTSTRAP_BEFORE_SIGNAL_REVERSED
        return UNOBSERVABLE

    def _access_preparation_before_voice_vlan_verdict(self) -> str:
        if (
            self.control_access_preparation != NOT_APPLIED
            or self.intervention_access_preparation != APPLIED
            or self.control_access_preparation_readback != CONTRADICTED
            or self.intervention_access_preparation_readback != VERIFIED
            or self.shared_foundation_ready != VERIFIED
            or self.control_stp_port_gate is None
            or self.intervention_stp_port_gate is None
            or not self.control_stp_port_gate.forwarding_observed
            or not self.intervention_stp_port_gate.forwarding_observed
        ):
            return UNOBSERVABLE
        control_acquired = self._edge_acquired(self.control_stp_port_gate)
        intervention_acquired = self._edge_acquired(self.intervention_stp_port_gate)
        if control_acquired == NO and intervention_acquired == YES:
            return DATA_ACCESS_PREPARATION_CAUSAL_EFFECT_OBSERVED
        if control_acquired == YES and intervention_acquired == YES:
            return DATA_ACCESS_PREPARATION_NO_EFFECT
        if control_acquired == NO and intervention_acquired == NO:
            return DATA_ACCESS_PREPARATION_INSUFFICIENT
        if control_acquired == YES and intervention_acquired == NO:
            return DATA_ACCESS_PREPARATION_REVERSED
        return UNOBSERVABLE

    @property
    def all_endpoint_arms_accepted(self) -> str:
        """Aggregate typed-call acceptance without hiding per-phone answers."""
        if not self.phones:
            return UNOBSERVABLE
        answers = {item.arm_call_accepted for item in self.phones}
        if answers == {YES}:
            return YES
        if NO in answers:
            return NO
        return UNOBSERVABLE

    @property
    def dhcp_flag_transition(self) -> str:
        """Observed phone-flag transition, deliberately short of DORA proof."""
        if not self.phones:
            return UNOBSERVABLE
        pairs = {
            (item.dhcp_enabled_pre_arm, item.dhcp_enabled_post_arm)
            for item in self.phones
        }
        if pairs == {(NO, YES)}:
            return DHCP_FLAG_TRANSITION_OBSERVED_OFF_TO_ON
        if any(UNOBSERVABLE in pair for pair in pairs):
            return UNOBSERVABLE
        return DHCP_FLAG_TRANSITION_NOT_OBSERVED

    @property
    def dhcp_flag_transition_valid_for_experiment(self) -> str:
        """Whether every phone established PRE NO + accepted + POST YES."""
        transition = self.dhcp_flag_transition
        accepted = self.all_endpoint_arms_accepted
        if transition == DHCP_FLAG_TRANSITION_OBSERVED_OFF_TO_ON and accepted == YES:
            return YES
        if transition == DHCP_FLAG_TRANSITION_NOT_OBSERVED or accepted == NO:
            return NO
        return UNOBSERVABLE

    @property
    def fresh_7960_dhcp_transaction(self) -> str:
        """The flag surface cannot independently establish a 7960 DORA run."""
        return FRESH_7960_DHCP_TRANSACTION_NOT_INDEPENDENTLY_ESTABLISHED

    @property
    def phone_svi_dhcp_transition_valid_for_experiment(self) -> str:
        """Whether the one intervention established YES -> NO -> YES."""
        if not self.phone_svi_dhcp_transitions:
            return UNOBSERVABLE
        if len(self.phone_svi_dhcp_transitions) != 1:
            return NO
        return YES if self.phone_svi_dhcp_transitions[0].valid else NO

    @property
    def pre_retrigger_address_baseline_valid(self) -> str:
        """Both PRE reads must prove present, readable, ON and unaddressed."""
        states = self.pre_retrigger_endpoint_states
        if len(states) != 2 or len({item.phone for item in states}) != 2:
            return UNOBSERVABLE
        if all(item.valid for item in states):
            return YES
        if any(
            UNOBSERVABLE
            in (
                item.svi_present,
                item.address_channel,
                item.dhcp_enabled,
                item.addressed,
            )
            for item in states
        ):
            return UNOBSERVABLE
        return NO

    @property
    def both_phone_ports_authoritative_fwd(self) -> str:
        """Both retrigger-role ports need independent, current FWD gates."""
        control, intervention = self.control_stp_gate, self.intervention_stp_gate
        if control is None or intervention is None:
            return UNOBSERVABLE
        both = control.forwarding_observed and intervention.forwarding_observed
        return YES if both else NO

    @property
    def first_observed_svi_dhcp_enabled_milestone(self) -> str:
        """Uniform per-phone SVI answer, or MIXED when the phones diverge."""
        return self._uniform_phone_derivation(
            self.first_observed_svi_dhcp_enabled_milestone_by_phone,
            NOT_ESTABLISHED,
        )

    @property
    def first_observed_device_dhcp_enabled_milestone(self) -> str:
        """Uniform per-phone device answer, or MIXED on divergence."""
        return self._uniform_phone_derivation(
            self.first_observed_device_dhcp_enabled_milestone_by_phone,
            NOT_ESTABLISHED,
        )

    @property
    def first_observed_svi_dhcp_enabled_milestone_by_phone(
        self,
    ) -> dict[str, str]:
        """Return each phone's first milestone with SVI DHCP enabled."""
        return self._first_enabled_milestone_by_phone("svi_dhcp_enabled")

    @property
    def first_observed_device_dhcp_enabled_milestone_by_phone(
        self,
    ) -> dict[str, str]:
        """Return each phone's first milestone with device DHCP enabled."""
        return self._first_enabled_milestone_by_phone("device_dhcp_enabled")

    @property
    def svi_dhcp_enabled_before_fwd(self) -> str:
        """Uniform per-phone SVI answer, or MIXED when the phones diverge."""
        return self._uniform_phone_derivation(
            self.svi_dhcp_enabled_before_fwd_by_phone,
            UNOBSERVABLE,
        )

    @property
    def device_dhcp_enabled_before_fwd(self) -> str:
        """Uniform per-phone device answer, or MIXED on divergence."""
        return self._uniform_phone_derivation(
            self.device_dhcp_enabled_before_fwd_by_phone,
            UNOBSERVABLE,
        )

    @property
    def svi_dhcp_enabled_before_fwd_by_phone(self) -> dict[str, str]:
        """Return, per phone, whether SVI DHCP preceded forwarding."""
        return self._enabled_before_fwd_by_phone("svi_dhcp_enabled")

    @property
    def device_dhcp_enabled_before_fwd_by_phone(self) -> dict[str, str]:
        """Return, per phone, whether device DHCP preceded forwarding."""
        return self._enabled_before_fwd_by_phone("device_dhcp_enabled")

    def _lifecycle_phones(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.phone for item in self.phone_dhcp_lifecycle))

    def _first_enabled_milestone_by_phone(
        self,
        channel: str,
    ) -> dict[str, str]:
        answers: dict[str, str] = {}
        for phone in self._lifecycle_phones():
            answers[phone] = NOT_ESTABLISHED
            for milestone in PHONE_DHCP_LIFECYCLE_MILESTONES:
                if any(
                    item.phone == phone
                    and item.milestone == milestone
                    and getattr(item, channel) == YES
                    for item in self.phone_dhcp_lifecycle
                ):
                    answers[phone] = milestone
                    break
        return answers

    def _enabled_before_fwd_by_phone(self, channel: str) -> dict[str, str]:
        """Derive each phone independently; one phone's gap taints only it."""
        phones = self._lifecycle_phones()
        answers = {phone: UNOBSERVABLE for phone in phones}
        if self.stp_gate is None or not self.stp_gate.forwarding_observed:
            return answers
        before_fwd = PHONE_DHCP_LIFECYCLE_MILESTONES[:-1]
        for phone in phones:
            rows = tuple(
                item
                for item in self.phone_dhcp_lifecycle
                if item.phone == phone and item.milestone in before_fwd
            )
            if any(getattr(item, channel) == YES for item in rows):
                answers[phone] = YES
                continue
            retained = {item.milestone for item in rows}
            if not set(before_fwd).issubset(retained):
                continue
            if all(getattr(item, channel) == NO for item in rows):
                answers[phone] = NO
        return answers

    @staticmethod
    def _uniform_phone_derivation(
        answers: dict[str, str],
        empty: str,
    ) -> str:
        values = set(answers.values())
        if not values:
            return empty
        if len(values) == 1:
            return values.pop()
        return "MIXED"

    @property
    def outcome(self) -> str:
        """The decision matrix, computed from independent facts only.

        SUCCESS demands every dimension on every phone AND a voice binding on
        the server.  A phone that reports an address while the server shows no
        binding is not a success; it is a disagreement worth seeing.
        """
        if not self.phones:
            return UNOBSERVABLE
        if not self.acquisition_started:
            # A window that never opened judged nobody: phones that were never
            # asked to acquire are not phones that failed to, and reading their
            # idle surfaces as a failure would be exactly the ambiguous
            # SAME_FAILURE the fail-closed boundaries exist to prevent.
            return UNOBSERVABLE
        if not self.realtime_before or not self.realtime_after:
            # Addressing judged outside Realtime is not judged at all.
            return UNOBSERVABLE
        # The server-side binding table is a dimension like any other: unread
        # is UNOBSERVABLE, and only a table that was actually read can confirm
        # or contradict what the phones reported.
        if all(item.succeeded for item in self.phones):
            if self.voice_binding_count is None:
                return UNOBSERVABLE
            return SUCCESS if self.voice_binding_count > 0 else DIFFERENT_FAILURE
        if all(item.matches_cp_scale_signature for item in self.phones):
            if self.voice_binding_count is None:
                return UNOBSERVABLE
            return SAME_FAILURE if self.voice_binding_count == 0 else DIFFERENT_FAILURE
        # UNKNOWN fails closed in BOTH directions.  A phone whose decisive
        # dimensions were never read has not succeeded, but it has not been
        # shown to fail either, and calling it DIFFERENT_FAILURE would invent a
        # divergence out of a missing observation.
        if any(
            item.dhcp_enabled == UNOBSERVABLE
            or item.addressed == UNOBSERVABLE
            or item.registration == UNOBSERVABLE
            for item in self.phones
        ):
            return UNOBSERVABLE
        return DIFFERENT_FAILURE

    @property
    def stp_phone_row_after(self) -> str:
        """One classification for the phone-facing rows under the voice VLAN."""
        rows = {item.stp_row_after for item in self.phones}
        if not rows:
            return UNOBSERVABLE
        if len(rows) == 1:
            return rows.pop()
        # Disagreeing rows are not averaged into a verdict.
        return "MIXED"

    @property
    def causal_experiment_result(self) -> str:
        """The CAUSAL verdict, kept apart from the endpoint outcome above.

        Run 9 is why these are two fields: its VOICE endpoint outcome was
        SAME_FAILURE while its causal result was PARTIAL_OR_DIVERGENT, and one
        name for both is how a boundary gets read as a refutation.  Only the
        FWD-gated causal experiments compute a verdict here.  The lifecycle
        mode names itself non-applicable because it is observational only;
        every other run answers NOT_FWD_GATED, because without the gate the
        trigger's freshness and forwarding state are unproven premises.
        """
        if self.experiment == EXPERIMENT_PHONE_DHCP_LIFECYCLE:
            return "NOT_APPLICABLE_OBSERVATIONAL_DIAGNOSTIC"
        if self.experiment == EXPERIMENT_EDGE_BEFORE_VOICE_VLAN:
            return self._edge_before_voice_vlan_verdict()
        if self.experiment == EXPERIMENT_TRUNK_FORWARDING_BEFORE_VOICE:
            return self._trunk_before_voice_vlan_verdict()
        if self.experiment == EXPERIMENT_VOICE_BOOTSTRAP_BEFORE_SIGNAL:
            return self._bootstrap_before_voice_vlan_verdict()
        if self.experiment == EXPERIMENT_DATA_ACCESS_PREPARATION_BEFORE_VOICE:
            return self._access_preparation_before_voice_vlan_verdict()
        if self.experiment == EXPERIMENT_PHONE_SVI_DHCP_RETRIGGER:
            if (
                self.acquisition_boundary
                == (ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET)
                or self.both_phone_ports_authoritative_fwd != YES
            ):
                return "STP_PRECONDITION_NOT_ESTABLISHED"
            if self.acquisition_boundary == (
                ACQUISITION_NOT_STARTED_SVI_DHCP_PRECONDITION_UNMET
            ):
                return "PHONE_SVI_DHCP_PRECONDITION_UNMET"
            if self.acquisition_boundary == (
                ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN
            ):
                return "CONTROL_DHCP_INVARIANT_UNPROVEN"
            if (
                self.acquisition_boundary
                == ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN
                or self.pre_retrigger_address_baseline_valid != YES
            ):
                if any(
                    item.addressed == YES for item in self.pre_retrigger_endpoint_states
                ):
                    return "PRE_RETRIGGER_ACQUISITION_ALREADY_OCCURRED"
                return "PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN"
            if (
                self.acquisition_boundary
                == ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN
                or self.phone_svi_dhcp_transition_valid_for_experiment != YES
            ):
                return "PHONE_SVI_DHCP_TRANSITION_UNPROVEN"
            (transition,) = self.phone_svi_dhcp_transitions
            control = [
                item
                for item in self.phones
                if item.phone_name == transition.control_phone
            ]
            intervention = [
                item for item in self.phones if item.phone_name == transition.phone
            ]
            if len(control) != 1 or len(intervention) != 1:
                return UNOBSERVABLE
            control_addressed = control[0].addressed
            intervention_addressed = intervention[0].addressed
            if UNOBSERVABLE in (control_addressed, intervention_addressed):
                return "PARTIAL_OR_DIVERGENT"
            if control_addressed == NO and intervention_addressed == YES:
                return "PHONE_SVI_DHCP_RETRIGGER_EFFECT_OBSERVED"
            if control_addressed == NO and intervention_addressed == NO:
                return "NO_ADDRESS_AFTER_PHONE_SVI_DHCP_RETRIGGER"
            if control_addressed == YES and intervention_addressed == YES:
                return "SHARED_LATE_ACQUISITION_NOT_ISOLATED"
            return "CONTROL_ONLY_ADDRESS_OBSERVED"
        if self.experiment != EXPERIMENT_PAIRED_ACCESS_VLAN_FWD_GATED:
            return "NOT_FWD_GATED"
        if self.acquisition_boundary == (
            ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
        ):
            return "STP_PRECONDITION_NOT_ESTABLISHED"
        if self.acquisition_boundary == (
            ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN
        ):
            return "FRESH_DHCP_TRIGGER_UNPROVEN"
        if self.stp_gate is None or not self.stp_gate.forwarding_observed:
            return "STP_PRECONDITION_NOT_ESTABLISHED"
        if self.dhcp_flag_transition_valid_for_experiment != YES:
            return "FRESH_DHCP_TRIGGER_UNPROVEN"
        control = [
            item for item in self.phones if item.access_vlan_expected == DATA_VLAN_ID
        ]
        intervention = [
            item for item in self.phones if item.access_vlan_expected == VOICE_VLAN_ID
        ]
        if not control or not intervention:
            return UNOBSERVABLE

        def addressed(group: list) -> str:
            answers = {item.addressed for item in group}
            if answers == {YES}:
                return YES
            if answers == {NO}:
                return NO
            return UNOBSERVABLE

        control_addressed = addressed(control)
        intervention_addressed = addressed(intervention)
        if UNOBSERVABLE in (control_addressed, intervention_addressed):
            return "PARTIAL_OR_DIVERGENT"
        if control_addressed == NO and intervention_addressed == YES:
            return "ACCESS_VLAN_DHCP_CAUSAL_EFFECT_OBSERVED"
        if control_addressed == NO and intervention_addressed == NO:
            return "NO_ADDRESS_AFTER_FWD_AND_DHCP_FLAG_TRANSITION"
        if control_addressed == YES and intervention_addressed == YES:
            return "RUN9_FAILURE_NOT_REPRODUCED"
        return "OBSERVED_REVERSED_ADDRESS_OUTCOME"


class VoicePhysicalRuntime(Protocol):
    """Typed physical runtime that owns devices, links and the inventory."""

    def observe_workspace(self) -> PhysicalWorkspaceObservation:
        """Read the whole workspace inventory."""

    def ensure_device(self, device: DevicePlan) -> PhysicalMutationResult:
        """Create one planned device."""

    def observe_device(self, device: DevicePlan):
        """Read one planned device."""

    def remove_device(self, device: DevicePlan) -> PhysicalMutationResult:
        """Remove one planned device."""

    def ensure_link(self, link: LinkPlan) -> PhysicalMutationResult:
        """Create one planned link."""


class VoiceConfigurationRuntime(Protocol):
    """Typed configuration runtime and the readbacks every slice needs."""

    def apply_actions(self, actions) -> list[RuntimeActionMutation]:
        """Apply one typed batch and report one mutation per action."""

    def read_access_port(
        self,
        device_name: str,
        interface: str,
        expected_access_vlan: int,
    ):
        """Read one access port's data and voice VLANs."""

    def read_spanning_tree(self, device_name: str):
        """Read the parsed STP instances, or None when unread."""

    def read_spanning_tree_observation(
        self,
        device_name: str,
    ) -> StpReadObservation:
        """Read the STP instances with the authority of that read."""

    def read_dhcp_bindings(self, device_name: str):
        """Read the DHCP binding rows, or None when unread."""


class VoiceCallControlRuntime(Protocol):
    """Typed call-control runtime."""

    def apply_actions(self, actions) -> list[RuntimeActionMutation]:
        """Apply one typed batch and report one mutation per action."""

    def observe_registrations(self, expectations) -> list:
        """Observe one registration per verification expectation."""


class VoiceControlPlaneRuntime(Protocol):
    """OPTIONAL typed control-plane runtime.  Only the intervention needs it.

    The baseline half of the A/B never calls this, and asking for the
    intervention without it is refused rather than silently downgraded: a run
    that reported PortFast while quietly applying none would poison the only
    comparison this experiment exists to make.
    """

    def apply_actions(self, actions) -> list[RuntimeActionMutation]:
        """Apply one typed batch and report one mutation per action."""


class VoiceEndpointRuntime(Protocol):
    """Typed endpoint runtime for the phone's DHCP client and address."""

    def configure_endpoint_dhcp(self, device_name: str, interface: str) -> bool:
        """Ask one endpoint to acquire; only True is acceptance."""

    def read_endpoint_address(self, device_name: str, interface: str):
        """Read one endpoint interface's address evidence."""

    def set_endpoint_dhcp_client_state(
        self,
        device_name: str,
        interface: str,
        enabled: bool,
    ):
        """Set one endpoint interface's DHCP client state."""


class VoiceModeRuntime(Protocol):
    """Typed access to the Realtime/Simulation mode."""

    def read_simulation_state(self):
        """Read the current mode."""

    def set_simulation_mode(self, on: bool):
        """Select Simulation (True) or Realtime (False)."""


def _mutation_applied(result) -> bool:
    """Return whether the typed runtime stated this mutation was applied.

    `applied` is the field `PhysicalMutationResult` and `RuntimeActionMutation`
    both publish, and it is read with NO fail-open default.  A result that does
    not carry it has stated nothing, and a result that carries some other,
    older flag has still not stated this one: only `applied` decides.
    """
    return bool(getattr(result, "applied", False))


@dataclass
class _WindowEvidence:
    """What a causal window established, field by field, as it established it.

    Every default is the value of a window that never got that far.  The
    qualifier publishes this evidence even when the measurement later raises.
    """

    edge_policy_dispatch: str = PORTFAST_NOT_APPLIED
    shared_foundation_ready: str = UNOBSERVABLE
    shared_foundation_wait: SharedFoundationWait | None = None
    pre_control_foundation: PositiveVoiceFoundation | None = None
    pre_control_foundation_status: str = UNOBSERVABLE
    post_control_signal_foundation: PositiveVoiceFoundation | None = None
    post_control_signal_foundation_status: str = UNOBSERVABLE
    pre_intervention_foundation: PositiveVoiceFoundation | None = None
    voice_bootstrap_dispatch: str = NOT_APPLIED
    control_voice_bootstrap_dispatch: str = UNOBSERVABLE
    bootstrap_foundation_ready: str = UNOBSERVABLE
    bootstrap_foundation_wait: BootstrapFoundationWait | None = None
    control_access_preparation: str = UNOBSERVABLE
    intervention_access_preparation: str = UNOBSERVABLE
    control_access_preparation_readback: str = UNOBSERVABLE
    intervention_access_preparation_readback: str = UNOBSERVABLE
    port_gates: dict[str, PairedStpPortGate] = field(default_factory=dict)
    voice_svi: list[EdgeVoiceSviObservation] = field(default_factory=list)


@dataclass
class _SliceRun:
    """One disposable slice: its plan, what it owns and what it has retained.

    Ownership and retained evidence accumulate here as they happen, so cleanup
    and the published result still have them if the measurement raises.
    """

    plan: VoiceSlicePlan
    foundations: FoundationObserver
    journal: LifecycleJournal = field(default_factory=LifecycleJournal)
    errors: list[str] = field(default_factory=list)
    phones: tuple[DevicePlan, ...] = ()
    created: list[DevicePlan] = field(default_factory=list)
    owned_links: list[str] = field(default_factory=list)
    phone_dhcp_lifecycle: list[PhoneDhcpLifecycleEvidence] = field(default_factory=list)
    #: The latest lifecycle observation per phone, reused by the outcome pass.
    lifecycle_observations: dict[str, object | None] = field(default_factory=dict)
    pre_retrigger_endpoint_states: list[PhonePreRetriggerEndpointState] = field(
        default_factory=list
    )
    phone_svi_dhcp_transitions: list[PhoneSviDhcpTransitionEvidence] = field(
        default_factory=list
    )
    retrigger_stp_gates: dict[str, StpForwardingGate] = field(default_factory=dict)
    dhcp_pre_arm: dict[str, str] = field(default_factory=dict)
    arm_acceptance: dict[str, str] = field(default_factory=dict)
    dhcp_post_arm: dict[str, str] = field(default_factory=dict)
    voice_binding_ipv4s: list[str] = field(default_factory=list)
    window: _WindowEvidence = field(default_factory=_WindowEvidence)


@dataclass(frozen=True)
class _Measurement:
    """What a measured pass returned; the defaults are a pass that did not."""

    original_simulation: bool | None = None
    phones: tuple[PositiveVoicePhoneOutcome, ...] = ()
    binding_count: int | None = None
    realtime_before: bool = False
    realtime_after: bool = False
    foundation: PositiveVoiceFoundation = field(default_factory=PositiveVoiceFoundation)
    stp_gate: StpForwardingGate | None = None
    boundary: str = ""


class PositiveVoiceSliceQualifier:
    """Builds the disposable slice, reads the five dimensions, and cleans up."""

    def __init__(
        self,
        physical: VoicePhysicalRuntime,
        configuration: VoiceConfigurationRuntime,
        call_control: VoiceCallControlRuntime,
        endpoints: VoiceEndpointRuntime,
        mode: VoiceModeRuntime,
        *,
        token: str = "",
        phone_count: int = 2,
        control_plane: VoiceControlPlaneRuntime | None = None,
        edge_portfast: bool = False,
        phone_access_vlans: tuple[int, ...] | None = None,
        fwd_gated_fresh_dhcp: bool = False,
        phone_dhcp_lifecycle: bool = False,
        phone_svi_dhcp_retrigger: bool = False,
        edge_before_voice_vlan: bool = False,
        trunk_before_voice_vlan: bool = False,
        trunk_roles_reversed: bool = False,
        bootstrap_before_voice_vlan: bool = False,
        bootstrap_roles_reversed: bool = False,
        access_preparation_before_voice_vlan: bool = False,
        access_preparation_roles_reversed: bool = False,
        gate_timeout_seconds: float = STP_FWD_GATE_TIMEOUT_SECONDS,
        gate_interval_seconds: float = STP_FWD_GATE_INTERVAL_SECONDS,
        gate_clock=monotonic,
        gate_sleeper=sleep,
    ) -> None:
        """Bind the typed runtimes and validate the one selected experiment."""
        self._physical = physical
        self._configuration = configuration
        self._call_control = call_control
        self._endpoints = endpoints
        self._mode = mode
        self._token = token or secrets.token_hex(3)
        self._control_plane = control_plane
        self._experiment = VoiceExperiment(
            phone_access_vlans=access_vlan_mapping(phone_count, phone_access_vlans),
            control_plane_available=control_plane is not None,
            edge_portfast=bool(edge_portfast),
            fwd_gated_fresh_dhcp=bool(fwd_gated_fresh_dhcp),
            phone_dhcp_lifecycle=bool(phone_dhcp_lifecycle),
            phone_svi_dhcp_retrigger=bool(phone_svi_dhcp_retrigger),
            edge_before_voice_vlan=bool(edge_before_voice_vlan),
            trunk_before_voice_vlan=bool(trunk_before_voice_vlan),
            trunk_roles_reversed=bool(trunk_roles_reversed),
            bootstrap_before_voice_vlan=bool(bootstrap_before_voice_vlan),
            bootstrap_roles_reversed=bool(bootstrap_roles_reversed),
            access_preparation_before_voice_vlan=bool(
                access_preparation_before_voice_vlan
            ),
            access_preparation_roles_reversed=bool(access_preparation_roles_reversed),
        )
        self._gate_timeout_seconds = gate_timeout_seconds
        self._gate_interval_seconds = gate_interval_seconds
        self._gate_clock = gate_clock
        self._gate_sleeper = gate_sleeper

    def qualify(
        self,
        router_model: str,
        switch_model: str,
        phone_model: str,
        *,
        require_empty_workspace: bool = True,
    ) -> PositiveVoiceSliceResult:
        """Build, measure and always clean up one disposable Voice slice."""
        try:
            baseline = self._physical.observe_workspace()
        except Exception as exc:
            return PositiveVoiceSliceResult(
                router_model=router_model,
                switch_model=switch_model,
                phone_model=phone_model,
                errors=(f"Read-only workspace inventory failed: {exc}",),
            )
        if require_empty_workspace and not baseline.safe_for_disposable_mutation:
            return PositiveVoiceSliceResult(
                router_model=router_model,
                switch_model=switch_model,
                phone_model=phone_model,
                baseline_inventory=baseline,
                errors=(
                    "The workspace inventory is not a complete empty baseline "
                    f"(observed={baseline.observed}, "
                    f"semantic_devices={len(baseline.semantic_devices)}, "
                    f"links={len(baseline.links)}); the positive Voice slice "
                    "refuses to mutate a workspace it did not find empty.",
                ),
            )

        run = self._new_run(router_model, switch_model, phone_model)
        measurement = _Measurement()
        errors: list[str] = []
        try:
            measurement = self._measure(run)
            errors.extend(run.errors)
        except Exception as exc:
            errors.append(f"positive_voice_raised: {type(exc).__name__}: {exc}")
        finally:
            realtime_restored, restore_errors = self._restore_mode(
                measurement.original_simulation
            )
            errors.extend(restore_errors)
            removed, cleanup_errors, final, restored = self._cleanup(
                run.created, baseline
            )
            errors.extend(cleanup_errors)

        return self._result(
            run,
            measurement,
            baseline_inventory=baseline,
            final_inventory=final,
            workspace_restored=restored,
            realtime_restored=realtime_restored,
            removed=tuple(removed),
            errors=tuple(errors),
        )

    def _new_run(
        self, router_model: str, switch_model: str, phone_model: str
    ) -> _SliceRun:
        plan = VoiceSlicePlan(
            token=self._token,
            router_model=router_model,
            switch_model=switch_model,
            phone_model=phone_model,
            phone_access_vlans=self._experiment.phone_access_vlans,
            voice_vlan_withheld=self._experiment.voice_vlan_withheld,
            unprepared_phone=self._experiment.unprepared_phone,
        )
        return _SliceRun(
            plan=plan,
            foundations=FoundationObserver(
                configuration=self._configuration,
                call_control=self._call_control,
                switch_name=plan.switch_name,
                router_name=plan.router_name,
                clock=self._gate_clock,
                sleeper=self._gate_sleeper,
                timeout_seconds=self._gate_timeout_seconds,
                interval_seconds=self._gate_interval_seconds,
            ),
        )

    def _result(
        self,
        run: _SliceRun,
        measurement: _Measurement,
        *,
        baseline_inventory: PhysicalWorkspaceObservation,
        final_inventory: PhysicalWorkspaceObservation | None,
        workspace_restored: bool,
        realtime_restored: bool,
        removed: tuple[str, ...],
        errors: tuple[str, ...],
    ) -> PositiveVoiceSliceResult:
        """Publish one run: what it retained, measured and restored."""
        window = run.window
        # Derived from the milestone, never set beside it: a `portfast` field
        # and a journal that disagreed would be exactly the kind of two-sourced
        # claim this qualification refuses everywhere else.
        portfast = (
            PORTFAST_APPLIED
            if any(
                item.name == "WHEN_EDGE_PORTFAST_APPLIED" and item.observed
                for item in run.journal.entries
            )
            else PORTFAST_NOT_APPLIED
        )
        return PositiveVoiceSliceResult(
            router_model=run.plan.router_model,
            switch_model=run.plan.switch_model,
            phone_model=run.plan.phone_model,
            router_name=run.plan.router_name,
            switch_name=run.plan.switch_name,
            phones=measurement.phones,
            lifecycle=run.journal.frozen(),
            phone_dhcp_lifecycle=tuple(run.phone_dhcp_lifecycle),
            pre_retrigger_endpoint_states=tuple(run.pre_retrigger_endpoint_states),
            phone_svi_dhcp_transitions=tuple(run.phone_svi_dhcp_transitions),
            foundation=measurement.foundation,
            portfast=portfast,
            portfast_readback=worst_status(
                *(item.portfast_readback for item in measurement.phones)
            ),
            voice_binding_count=measurement.binding_count,
            voice_binding_ipv4s=(
                tuple(run.voice_binding_ipv4s)
                if measurement.binding_count is not None
                else None
            ),
            realtime_before=measurement.realtime_before,
            realtime_after=measurement.realtime_after,
            experiment=self._experiment.name,
            stp_gate=measurement.stp_gate,
            control_stp_gate=run.retrigger_stp_gates.get("control"),
            intervention_stp_gate=run.retrigger_stp_gates.get("intervention"),
            control_stp_port_gate=window.port_gates.get("control"),
            intervention_stp_port_gate=window.port_gates.get("intervention"),
            edge_voice_svi_lifecycle=tuple(window.voice_svi),
            edge_policy_dispatch=window.edge_policy_dispatch,
            shared_foundation_ready=window.shared_foundation_ready,
            shared_foundation_wait=window.shared_foundation_wait,
            pre_control_foundation=window.pre_control_foundation,
            pre_control_foundation_status=window.pre_control_foundation_status,
            post_control_signal_foundation=window.post_control_signal_foundation,
            post_control_signal_foundation_status=(
                window.post_control_signal_foundation_status
            ),
            pre_intervention_foundation=window.pre_intervention_foundation,
            trunk_roles_reversed=self._experiment.trunk_roles_reversed,
            voice_bootstrap_dispatch=window.voice_bootstrap_dispatch,
            control_voice_bootstrap_dispatch=window.control_voice_bootstrap_dispatch,
            bootstrap_foundation_ready=window.bootstrap_foundation_ready,
            bootstrap_foundation_wait=window.bootstrap_foundation_wait,
            bootstrap_roles_reversed=self._experiment.bootstrap_roles_reversed,
            control_access_preparation=window.control_access_preparation,
            intervention_access_preparation=window.intervention_access_preparation,
            control_access_preparation_readback=(
                window.control_access_preparation_readback
            ),
            intervention_access_preparation_readback=(
                window.intervention_access_preparation_readback
            ),
            access_preparation_roles_reversed=(
                self._experiment.access_preparation_roles_reversed
            ),
            acquisition_started=not measurement.boundary,
            acquisition_boundary=measurement.boundary,
            baseline_inventory=baseline_inventory,
            final_inventory=final_inventory,
            workspace_restored=workspace_restored,
            realtime_restored=realtime_restored,
            owned_links=tuple(run.owned_links),
            removed=removed,
            errors=errors,
        )

    def _restore_mode(self, original: bool | None) -> tuple[bool, list[str]]:
        """Realtime is the authoritative window; leaving Simulation on is a leak."""
        if original is None:
            return True, []
        try:
            self._mode.set_simulation_mode(bool(original))
        except Exception as exc:
            return False, [f"mode_restore_failed: {exc}"]
        return True, []

    def _cleanup(self, created, baseline):
        removed: list[str] = []
        errors: list[str] = []
        for device in reversed(created):
            try:
                self._physical.remove_device(device)
                removed.append(device.name)
            except Exception as exc:
                errors.append(f"cleanup_failed:{device.name}: {exc}")
        final = None
        restored = False
        try:
            final = self._physical.observe_workspace()
            restored = physical_workspace_restoration_matches(baseline, final)
        except Exception as exc:
            errors.append(f"final_inventory_failed: {exc}")
        return removed, errors, final, restored

    # ------------------------------------------------------------------
    # The measured pass.  Order here IS the lifecycle record.
    # ------------------------------------------------------------------

    def _measure(self, run: _SliceRun) -> _Measurement:
        plan, journal, errors = run.plan, run.journal, run.errors
        infrastructure = (plan.router(), plan.switch())
        run.phones = plan.phones()
        original_simulation = self._read_mode(errors)
        if not self._build_topology(run, infrastructure):
            return _Measurement(original_simulation=original_simulation)
        self._configure_slice(run)

        # Realtime is the authoritative window for addressing and registration.
        realtime_before = self._realtime(errors, "before")
        self._observe_lifecycle(
            run, "AFTER_REALTIME_VERIFICATION", observable=realtime_before
        )
        stp_before = self._read_stp(plan.switch_name, errors)
        journal.record(
            "REALTIME_VERIFIED_BEFORE_WINDOW",
            realtime_before,
            evidence=OBSERVATION,
        )

        gate, boundary = self._authorize_acquisition(run, realtime_before)
        registrations = self._run_acquisition_window(run, boundary)

        # The foundation is read AFTER the window, beside the STP and binding
        # reads, for two reasons: the state it observes does not change during
        # the window, and starting the window later would make the next LIVE a
        # different experiment from the one it has to reproduce.
        stp_after = self._read_stp(plan.switch_name, errors)
        binding_count = self._read_bindings(
            plan.router_name, errors, run.voice_binding_ipv4s
        )
        foundation = run.foundations.read(journal, errors)
        realtime_after = self._realtime(errors, "after")
        journal.record(
            "REALTIME_VERIFIED_AFTER_WINDOW",
            realtime_after,
            evidence=OBSERVATION,
        )
        return _Measurement(
            original_simulation=original_simulation,
            phones=tuple(
                self._phone_outcome(
                    run,
                    position,
                    phone,
                    registrations.get(phone.name),
                    stp_before,
                    stp_after,
                )
                for position, phone in enumerate(run.phones, start=1)
            ),
            binding_count=binding_count,
            realtime_before=realtime_before,
            realtime_after=realtime_after,
            foundation=foundation,
            stp_gate=gate,
            boundary=boundary,
        )

    def _build_topology(
        self, run: _SliceRun, infrastructure: tuple[DevicePlan, ...]
    ) -> bool:
        """Create the devices, then the links; stop at the first refusal."""
        journal, errors = run.journal, run.errors
        for device in infrastructure:
            if not self._create(device, run.created, errors):
                return False
        journal.record("DEVICE_CREATE_ORDER", True, "router, switch, then phones")
        for device in run.phones:
            if not self._create(device, run.created, errors):
                return False
        journal.record("WHEN_PHONE_EXISTS", True, ", ".join(p.name for p in run.phones))
        self._observe_lifecycle(run, "AFTER_PHONE_CREATION")
        # PT publishes no phone power or boot state on this build.  This one is
        # an OBSERVATION milestone with nothing to observe on, which is exactly
        # what the UNOBSERVABLE status exists to say; writing a guess here, or
        # borrowing the create mutation's acceptance for it, is what it exists
        # to prevent.
        journal.record(
            "WHEN_PHONE_IS_POWERED",
            False,
            "no measured boot surface",
            OBSERVATION,
        )
        for link in run.plan.links():
            if not self._link(link, run.owned_links, errors):
                return False
        journal.record("LINK_CREATE_ORDER", True, "uplink first, then phone links")
        journal.record("WHEN_PHONE_IS_LINKED", True, ", ".join(run.plan.phone_ports))
        self._observe_lifecycle(run, "AFTER_PHYSICAL_LINK_CREATION")
        return True

    def _configure_slice(self, run: _SliceRun) -> None:
        """Apply network, edge and voice batches, then the ungated DHCP arm."""
        journal = run.journal
        self._apply_network_configuration(run)

        # Immediately after the L2 configuration and before anything else, which
        # is where a repaired canonical pipeline would emit it: the control
        # plane runs after the configuration stage, never before it.  Applying
        # it earlier would answer a question about ordering that nobody asked.
        self._apply_edge_portfast(run)

        if self._experiment.bootstrap_before_voice_vlan:
            journal.record(
                "WHEN_VOICE_BOOTSTRAP_WITHHELD",
                True,
                "no voice bootstrap action dispatched before the control signal",
                OBSERVATION,
            )
        else:
            self._apply_voice_foundation(run)
            if bool(getattr(self._configuration, "voice_signal_completed", False)):
                journal.record(
                    "WHEN_VOICE_VLAN_APPLIED_AFTER_BOOTSTRAP",
                    True,
                    f"voice vlan {VOICE_VLAN_ID}",
                    OBSERVATION,
                )
        self._observe_lifecycle(run, "AFTER_VOICE_CME_CONFIGURATION")

        # In the FWD-gated experiment the arming moves BEHIND the gate: the
        # trigger under judgement must not fire before the port it is judged on
        # was observed forwarding.
        if bool(getattr(self._configuration, "production_pipeline", False)):
            journal.record(
                "WHEN_ENDPOINT_DHCP_ACTIVATION_NOT_APPLICABLE",
                True,
                (
                    "the production compiler emits no phone activation; the "
                    "7960 creates its voice SVI with DHCP already enabled"
                ),
                OBSERVATION,
            )
        elif not (
            self._experiment.gate_enabled or self._experiment.voice_vlan_withheld
        ):
            self._arm_endpoints(run)

    def _apply_network_configuration(self, run: _SliceRun) -> None:
        journal = run.journal
        applied = self._apply(
            run, self._configuration.apply_actions, run.plan.configuration_actions()
        )
        production_voice_deferred = bool(
            getattr(self._configuration, "voice_signal_deferred", False)
        )
        journal.record(
            "WHEN_ACCESS_VLAN_APPLIED",
            applied,
            # The actual per-port intent, not a shared constant: run 9's paired
            # mapping proved a uniform "data vlan 931" here was false for the
            # intervention port the moment the experiment existed.
            ", ".join(
                f"{port}:{vlan}"
                for port, vlan in zip(
                    run.plan.phone_ports, run.plan.phone_access_vlans, strict=True
                )
            ),
        )
        if self._experiment.access_preparation_before_voice_vlan:
            withheld = (
                "initial access batch keeps every configured phone port "
                "data-only; the access-preparation control is unconfigured"
            )
        elif production_voice_deferred:
            withheld = (
                "production barrier prepared data-only access; Voice "
                "signalling is pending bootstrap"
            )
        elif self._experiment.voice_vlan_withheld:
            withheld = "initial access batch voice_vlan_id=None on both phone ports"
        else:
            withheld = ""
        if withheld:
            journal.record("WHEN_VOICE_VLAN_WITHHELD", applied, withheld)
        else:
            journal.record(
                "WHEN_VOICE_VLAN_APPLIED", applied, f"voice vlan {VOICE_VLAN_ID}"
            )
        journal.record("WHEN_DHCP_POOL_EXISTS", applied, VOICE_POOL_NAME)
        journal.record("CONFIGURATION_APPLY_ORDER", applied, "L2, L3, then services")
        self._observe_lifecycle(run, "AFTER_NETWORK_CONFIGURATION_BATCH")

    def _apply_voice_foundation(self, run: _SliceRun) -> bool:
        applied = self._apply(
            run, self._call_control.apply_actions, run.plan.call_control_actions()
        )
        journal = run.journal
        journal.record("WHEN_OPTION150_APPLIED", applied, VOICE_GATEWAY)
        journal.record("WHEN_CME_ENABLED", applied, "telephony-service")
        journal.record("WHEN_PHONE_BINDING_EXISTS", applied, ", ".join(EXTENSIONS))
        journal.record("WHEN_CNF_FILES_GENERATED", applied, "create cnf-files")
        return applied

    def _apply_edge_portfast(self, run: _SliceRun) -> None:
        """Dispatch the intervention.  Nothing happens here in the baseline."""
        if not self._experiment.edge_portfast:
            return
        if self._control_plane is None:
            run.errors.append("edge_portfast_requested_without_control_plane_runtime")
            run.journal.record(
                "WHEN_EDGE_PORTFAST_APPLIED",
                False,
                "no typed control-plane runtime was supplied",
            )
            return
        ports = run.plan.phone_ports
        applied = self._apply(
            run, self._control_plane.apply_actions, run.plan.edge_port_actions(ports)
        )
        run.journal.record(
            "WHEN_EDGE_PORTFAST_APPLIED",
            applied,
            "portfast on, bpduguard off: " + ", ".join(ports),
        )

    # ------------------------------------------------------------------
    # Authorizing the acquisition window.  Each path returns the fail-closed
    # boundary it stopped at, or the empty string when the window may open.
    # ------------------------------------------------------------------

    def _authorize_acquisition(
        self, run: _SliceRun, realtime_before: bool
    ) -> tuple[StpForwardingGate | None, str]:
        experiment = self._experiment
        if experiment.access_preparation_before_voice_vlan:
            return None, self._access_preparation_before_voice_vlan_window(run)
        if experiment.bootstrap_before_voice_vlan:
            return None, self._bootstrap_before_voice_vlan_window(run)
        if experiment.trunk_before_voice_vlan:
            return None, self._trunk_before_voice_vlan_window(run)
        if experiment.edge_before_voice_vlan:
            return None, self._edge_before_voice_vlan_window(run)
        if not experiment.gate_enabled:
            return None, ""

        self._observe_lifecycle(
            run, "IMMEDIATELY_BEFORE_STP_FWD_GATE", observable=realtime_before
        )
        if experiment.phone_svi_dhcp_retrigger:
            return self._gate_phone_svi_retrigger(run)
        watched = experiment.phone_access_vlans.index(VOICE_VLAN_ID)
        gate = self._await_phone_port(
            run, "intervention", run.plan.phone_ports[watched]
        )
        self._observe_lifecycle(
            run,
            "IMMEDIATELY_AFTER_AUTHORITATIVE_FWD",
            observable=gate.forwarding_observed,
        )
        if not gate.forwarding_observed:
            return gate, ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
        if experiment.phone_dhcp_lifecycle:
            return gate, ACQUISITION_NOT_STARTED_OBSERVATIONAL_DIAGNOSTIC
        return gate, self._arm_behind_gate(run)

    def _await_phone_port(
        self, run: _SliceRun, role: str, interface: str
    ) -> StpForwardingGate:
        gate = await_stp_forwarding(
            self._configuration,
            run.plan.switch_name,
            VOICE_VLAN_ID,
            interface,
            timeout_seconds=self._gate_timeout_seconds,
            interval_seconds=self._gate_interval_seconds,
            clock=self._gate_clock,
            sleeper=self._gate_sleeper,
            errors=run.errors,
        )
        run.journal.record(
            f"WHEN_{role.upper()}_STP_FWD_OBSERVED",
            gate.forwarding_observed,
            " -> ".join(gate.observed_states),
            OBSERVATION,
        )
        return gate

    def _gate_phone_svi_retrigger(
        self, run: _SliceRun
    ) -> tuple[StpForwardingGate, str]:
        """Require BOTH ports forwarding, control first, before the retrigger."""
        control_port, intervention_port = run.plan.phone_ports
        gate = self._await_phone_port(run, "control", control_port)
        run.retrigger_stp_gates["control"] = gate
        if not gate.forwarding_observed:
            return gate, ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
        gate = self._await_phone_port(run, "intervention", intervention_port)
        run.retrigger_stp_gates["intervention"] = gate
        if not gate.forwarding_observed:
            return gate, ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
        return gate, self._retrigger_phone_svi(run)

    def _retrigger_phone_svi(self, run: _SliceRun) -> str:
        # One existing endpoint observation per phone supplies BOTH the DHCP
        # and address baseline.  A second read here would reintroduce the
        # temporal confound this gate closes.
        states = run.pre_retrigger_endpoint_states
        for phone in run.phones:
            observation = self._read_phone_svi(
                phone.name, run.errors, "pre_retrigger_endpoint_unreadable"
            )
            states.append(pre_retrigger_endpoint_state(phone.name, observation))
        run.dhcp_pre_arm.update({item.phone: item.dhcp_enabled for item in states})
        authorized = all(item.valid for item in states)
        run.journal.record(
            "WHEN_PRE_RETRIGGER_ENDPOINT_BASELINE_OBSERVED",
            authorized,
            ", ".join(
                f"{item.phone}:svi={item.svi_present},"
                f"channel={item.address_channel},"
                f"dhcp={item.dhcp_enabled},"
                f"ipv4={item.ipv4!r},addressed={item.addressed}"
                for item in states
            ),
            OBSERVATION,
        )
        if not authorized:
            return ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN

        control_phone, intervention_phone = run.phones
        transition = self._transition_phone_svi_dhcp_client(
            run, control_phone.name, intervention_phone.name
        )
        run.phone_svi_dhcp_transitions.append(transition)
        if transition.p2_transition_valid and transition.control_post_enabled != YES:
            return ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN
        if not transition.valid:
            return ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN
        return ""

    def _arm_behind_gate(self, run: _SliceRun) -> str:
        """Require PRE NO, an accepted arm and POST YES on every phone."""
        self._read_dhcp_flags(run, run.dhcp_pre_arm, "WHEN_ENDPOINT_DHCP_PRE_ARM_READ")
        # This experiment needs a PRE-NO state because its device-level
        # configurePcIp path only asks for ON.
        if any(value != NO for value in run.dhcp_pre_arm.values()):
            return ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN
        armed = self._arm_endpoints(run, run.arm_acceptance)
        self._read_dhcp_flags(
            run, run.dhcp_post_arm, "WHEN_ENDPOINT_DHCP_POST_ARM_READ"
        )
        transition_valid = armed and all(
            value == YES for value in run.dhcp_post_arm.values()
        )
        run.journal.record(
            "WHEN_ENDPOINT_DHCP_FLAG_TRANSITION_VALID",
            transition_valid,
            "PRE NO + ARM_ACCEPTED + POST YES for every phone",
            OBSERVATION,
        )
        if not transition_valid:
            return ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN
        return ""

    def _read_dhcp_flags(
        self, run: _SliceRun, flags: dict[str, str], milestone: str
    ) -> None:
        for phone in run.phones:
            flags[phone.name] = self._read_endpoint_dhcp_flag(phone.name, run.errors)
        run.journal.record(
            milestone,
            all(value != UNOBSERVABLE for value in flags.values()),
            ", ".join(f"{name}:{value}" for name, value in flags.items()),
            OBSERVATION,
        )

    def _access_preparation_before_voice_vlan_window(self, run: _SliceRun) -> str:
        """Signal prepared and unprepared access ports in one late batch."""
        window, journal = run.window, run.journal
        if not self._await_shared_foundation(run, "WHEN_SHARED_FOUNDATION_READY"):
            return ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY

        ports = run.plan.phone_ports
        control_port, intervention_port = self._experiment.control_and_intervention(
            ports
        )
        window.control_access_preparation = NOT_APPLIED
        window.intervention_access_preparation = APPLIED
        control_readback = self._read_access_preparation_status(run, control_port)
        intervention_readback = self._read_access_preparation_status(
            run, intervention_port
        )
        window.control_access_preparation_readback = control_readback
        window.intervention_access_preparation_readback = intervention_readback
        asymmetric = (
            control_readback == CONTRADICTED and intervention_readback == VERIFIED
        )
        journal.record(
            "WHEN_ACCESS_PREPARATION_ASYMMETRY_OBSERVED",
            asymmetric,
            (
                f"control {control_port}:{control_readback}; "
                f"intervention {intervention_port}:{intervention_readback}"
            ),
            OBSERVATION,
        )
        if not asymmetric:
            return ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN

        applied = self._signal_voice_vlan(run, ports)
        boundary_started = self._gate_clock()
        journal.record(
            "WHEN_VOICE_VLAN_APPLICATION_BOUNDARY",
            applied,
            (
                f"one batch: unprepared control {control_port}; "
                f"data-prepared intervention {intervention_port}"
            ),
        )
        if not applied:
            return ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN
        self._retain_window_voice_svi(run, "IMMEDIATELY_AFTER_VOICE_VLAN")
        return self._await_paired_ports(
            run, control_port, intervention_port, boundary_started
        )

    def _bootstrap_before_voice_vlan_window(self, run: _SliceRun) -> str:
        """Signal one phone on each side of the Voice bootstrap dispatch."""
        window, journal, errors = run.window, run.journal, run.errors
        pre_control = run.foundations.read(
            journal, errors, "PRE_BOOTSTRAP_CONTROL_SIGNAL_"
        )
        network_ready = network_foundation_status(pre_control)
        window.pre_control_foundation = pre_control
        window.pre_control_foundation_status = network_ready
        journal.record(
            "WHEN_NETWORK_FOUNDATION_READY_BEFORE_CONTROL",
            network_ready == VERIFIED,
            network_ready,
            OBSERVATION,
        )
        if network_ready != VERIFIED:
            return ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY

        window.control_voice_bootstrap_dispatch = NOT_APPLIED
        control_port, intervention_port = self._experiment.control_and_intervention(
            run.plan.phone_ports
        )
        if not self._signal_control(run, control_port):
            return ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN
        self._retain_window_voice_svi(run, "CONTROL_IMMEDIATELY_AFTER_VOICE_VLAN")

        bootstrap_applied = self._apply_voice_foundation(run)
        window.voice_bootstrap_dispatch = APPLIED if bootstrap_applied else NOT_APPLIED
        if not bootstrap_applied:
            return ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY

        pre_intervention, bootstrap_wait = run.foundations.await_bootstrap(
            journal, errors
        )
        bootstrap_ready = bootstrap_foundation_status(pre_intervention)
        window.pre_intervention_foundation = pre_intervention
        window.bootstrap_foundation_ready = bootstrap_ready
        window.bootstrap_foundation_wait = bootstrap_wait
        journal.record(
            "WHEN_VOICE_BOOTSTRAP_READY_BEFORE_INTERVENTION",
            bootstrap_ready == VERIFIED,
            bootstrap_ready,
            OBSERVATION,
        )
        if bootstrap_ready != VERIFIED:
            return ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY
        return self._signal_intervention(run, control_port, intervention_port)

    def _trunk_before_voice_vlan_window(self, run: _SliceRun) -> str:
        """Signal one phone on each side of one observed trunk transition."""
        window, journal, errors = run.window, run.journal, run.errors
        pre_control = run.foundations.read(journal, errors, "PRE_CONTROL_VOICE_SIGNAL_")
        pre_status = pre_control_contrast_status(pre_control)
        window.pre_control_foundation = pre_control
        window.pre_control_foundation_status = pre_status
        journal.record(
            "WHEN_PRECONTROL_FOUNDATION_READY",
            pre_status == VERIFIED,
            pre_status,
            OBSERVATION,
        )
        if pre_status != VERIFIED:
            return ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY

        control_port, intervention_port = self._experiment.control_and_intervention(
            run.plan.phone_ports
        )
        if not self._signal_control(run, control_port):
            return ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN

        post_signal = run.foundations.read(
            journal, errors, "POST_CONTROL_VOICE_SIGNAL_"
        )
        post_signal_status = pre_control_contrast_status(post_signal)
        window.post_control_signal_foundation = post_signal
        window.post_control_signal_foundation_status = post_signal_status
        journal.record(
            "WHEN_POSTCONTROL_TRUNK_STILL_NOT_FORWARDING",
            post_signal_status == VERIFIED,
            post_signal_status,
            OBSERVATION,
        )
        if post_signal_status != VERIFIED:
            return ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN
        self._retain_window_voice_svi(run, "CONTROL_IMMEDIATELY_AFTER_VOICE_VLAN")

        if not self._await_shared_foundation(
            run,
            "WHEN_SHARED_FOUNDATION_READY_AFTER_CONTROL",
            before_intervention=True,
        ):
            return ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY
        return self._signal_intervention(run, control_port, intervention_port)

    def _edge_before_voice_vlan_window(self, run: _SliceRun) -> str:
        """Run 15, in the order the hypothesis requires.

        The foundation is verified while no phone has been told about a voice
        VLAN; the edge policy reaches ONE port; then the same voice VLAN
        reaches both ports in one batch, and that instant is the origin every
        later time is measured from.
        """
        if not self._await_shared_foundation(run, "WHEN_SHARED_FOUNDATION_READY"):
            return ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY

        ports = run.plan.phone_ports
        control_port, intervention_port = self._experiment.control_and_intervention(
            ports
        )
        dispatched = self._dispatch_edge_policy(run, (intervention_port,))
        run.window.edge_policy_dispatch = (
            PORTFAST_APPLIED if dispatched else PORTFAST_NOT_APPLIED
        )
        if not dispatched:
            return ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN

        # THE CAUSAL CLOCK BOUNDARY.
        applied = self._signal_voice_vlan(run, ports)
        boundary_started = self._gate_clock()
        run.journal.record(
            "WHEN_VOICE_VLAN_APPLICATION_BOUNDARY",
            applied,
            f"voice vlan {VOICE_VLAN_ID}: {control_port}, {intervention_port}",
        )
        if not applied:
            return ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY
        self._retain_window_voice_svi(run, "IMMEDIATELY_AFTER_VOICE_VLAN")
        return self._await_paired_ports(
            run, control_port, intervention_port, boundary_started
        )

    def _await_shared_foundation(
        self, run: _SliceRun, milestone: str, *, before_intervention: bool = False
    ) -> bool:
        """Read the upstream network repeatedly BEFORE a signal can need it.

        UNKNOWN and a real contradiction both keep the waiter closed; only one
        current VERIFIED sample can authorize the mutation behind it.
        """
        foundation, wait = run.foundations.await_shared(run.journal, run.errors)
        ready = shared_foundation_status(foundation)
        run.window.shared_foundation_ready = ready
        run.window.shared_foundation_wait = wait
        if before_intervention:
            run.window.pre_intervention_foundation = foundation
        run.journal.record(milestone, ready == VERIFIED, ready, OBSERVATION)
        return ready == VERIFIED

    def _dispatch_edge_policy(self, run: _SliceRun, ports: tuple[str, ...]) -> bool:
        """Dispatch the typed edge policy to exactly the named ports.

        Returns what the typed runtime ACCEPTED, which is dispatch and never
        runtime state.  Whether the switch is treating the port as an edge port
        is read separately, off the STP Type column, or stays UNOBSERVABLE.
        """
        if self._control_plane is None:
            # Refused at construction; nothing was dispatched here either.
            return False
        applied = self._apply(
            run, self._control_plane.apply_actions, run.plan.edge_port_actions(ports)
        )
        run.journal.record(
            "WHEN_EDGE_POLICY_DISPATCHED",
            applied,
            "portfast on, bpduguard off: " + ", ".join(ports),
        )
        return applied

    def _signal_voice_vlan(self, run: _SliceRun, ports: tuple[str, ...]) -> bool:
        return self._apply(
            run,
            self._configuration.apply_actions,
            run.plan.voice_signal_actions(ports),
        )

    def _signal_control(self, run: _SliceRun, control_port: str) -> bool:
        applied = self._signal_voice_vlan(run, (control_port,))
        run.journal.record(
            "WHEN_CONTROL_VOICE_VLAN_APPLIED",
            applied,
            f"voice vlan {VOICE_VLAN_ID}: {control_port}",
        )
        return applied

    def _signal_intervention(
        self, run: _SliceRun, control_port: str, intervention_port: str
    ) -> str:
        """Signal the second phone and measure both ports from that instant."""
        applied = self._signal_voice_vlan(run, (intervention_port,))
        boundary_started = self._gate_clock()
        run.journal.record(
            "WHEN_INTERVENTION_VOICE_VLAN_APPLIED",
            applied,
            f"voice vlan {VOICE_VLAN_ID}: {intervention_port}",
        )
        if not applied:
            return ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN
        self._retain_window_voice_svi(run, "INTERVENTION_IMMEDIATELY_AFTER_VOICE_VLAN")
        return self._await_paired_ports(
            run, control_port, intervention_port, boundary_started
        )

    def _await_paired_ports(
        self,
        run: _SliceRun,
        control_port: str,
        intervention_port: str,
        started_at: float,
    ) -> str:
        """Require both ports forwarding, timed from one shared origin."""
        gates = await_paired_stp_forwarding(
            self._configuration,
            run.plan.switch_name,
            VOICE_VLAN_ID,
            (("control", control_port), ("intervention", intervention_port)),
            timeout_seconds=self._gate_timeout_seconds,
            interval_seconds=self._gate_interval_seconds,
            clock=self._gate_clock,
            sleeper=self._gate_sleeper,
            started_at=started_at,
            errors=run.errors,
            milestone_observer=lambda name: self._retain_window_voice_svi(run, name),
        )
        run.window.port_gates.update(gates)
        for role in ("control", "intervention"):
            item = gates[role]
            run.journal.record(
                f"WHEN_{role.upper()}_STP_STATE_AFTER_VOICE_VLAN",
                item.forwarding_observed,
                f"{item.interface}:"
                f"first={item.first_authoritative_state},"
                f"states={' -> '.join(item.observed_states)},"
                f"fwd_ms={item.time_to_forwarding_ms}",
                OBSERVATION,
            )
        if not all(item.forwarding_observed for item in gates.values()):
            # Both halves must be comparable.  A control that never forwarded
            # cannot be told apart from one whose port was never read.
            return ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
        return ""

    def _run_acquisition_window(self, run: _SliceRun, boundary: str) -> dict:
        if boundary:
            # Fail closed: the causal acquisition was not authorized, so no
            # window opens.  A partially accepted batch must not read as
            # phones that failed inside an experiment that never started.
            run.journal.record("ACQUISITION_WINDOW_RUN", False, boundary, OBSERVATION)
            return {}
        registrations = self._observe_registrations(run)
        run.journal.record(
            "ACQUISITION_WINDOW_RUN",
            True,
            "registration convergence",
            OBSERVATION,
        )
        if self._experiment.voice_vlan_withheld:
            # The last of run 15's four milestones.  It is taken only when the
            # window actually ran: a milestone named after a window that never
            # opened would be evidence of nothing.
            self._retain_window_voice_svi(run, "END_OF_ACQUISITION_WINDOW")
        return registrations

    # ------------------------------------------------------------------
    # Endpoint effects and reads.
    # ------------------------------------------------------------------

    def _observe_lifecycle(
        self, run: _SliceRun, milestone: str, *, observable: bool = True
    ) -> None:
        """Take one lifecycle reading, in the lifecycle diagnostic only."""
        if self._experiment.phone_dhcp_lifecycle:
            run.lifecycle_observations = self._retain_phone_dhcp_lifecycle(
                milestone,
                run.phones,
                run.phone_dhcp_lifecycle,
                run.errors,
                observable=observable,
            )

    def _retain_phone_dhcp_lifecycle(
        self,
        milestone: str,
        phones,
        retained: list[PhoneDhcpLifecycleEvidence],
        errors: list[str],
        *,
        observable: bool = True,
    ) -> dict[str, object | None]:
        """Take one bounded existing endpoint/SVI read per phone, without retry.

        A lifecycle point whose prerequisite was not established still retains
        one UNOBSERVABLE row per phone, but performs no speculative read.  The
        method intentionally has no configuration, IOS or call-control access:
        it only reuses ``read_endpoint_address`` and never arms the endpoint.
        """
        if milestone not in PHONE_DHCP_LIFECYCLE_MILESTONES:
            raise ValueError(f"Unknown phone DHCP lifecycle milestone: {milestone}")
        observations: dict[str, object | None] = {}
        for phone in phones:
            observation = None
            if observable:
                try:
                    observation = self._endpoints.read_endpoint_address(
                        phone.name,
                        PHONE_ADDRESSING_INTERFACE,
                    )
                except Exception as exc:
                    errors.append(
                        "phone_dhcp_lifecycle_unreadable:"
                        f"{milestone}:{phone.name}: {exc}"
                    )
            observations[phone.name] = observation
            retained.append(
                phone_dhcp_lifecycle_evidence(milestone, phone.name, observation)
            )
        return observations

    def _retain_window_voice_svi(self, run: _SliceRun, milestone: str) -> None:
        """One bounded existing SVI read per phone, at one named milestone."""
        for phone in run.phones:
            observation = self._read_phone_svi(
                phone.name, run.errors, f"edge_voice_svi_unreadable:{milestone}"
            )
            run.window.voice_svi.append(
                edge_voice_svi_observation(milestone, phone.name, observation)
            )

    def _read_phone_svi(self, device_name: str, errors: list[str], label: str):
        """Read the SVI this plan addresses a phone on; None is an unread one."""
        try:
            return self._endpoints.read_endpoint_address(
                device_name, PHONE_ADDRESSING_INTERFACE
            )
        except Exception as exc:
            errors.append(f"{label}:{device_name}: {exc}")
            return None

    def _read_endpoint_dhcp_flag(self, device_name: str, errors: list[str]) -> str:
        """Read the phone's own DHCP flag, on the SVI this plan addresses it on.

        Read through the SAME endpoint surface the outcome pass uses -- no new
        observer -- at a moment it was never read before.  None anywhere in
        the chain is an unread channel, and an unread channel is never NO.
        """
        observation = self._read_phone_svi(
            device_name, errors, "endpoint_dhcp_flag_unreadable"
        )
        return flag_value_status(getattr(observation, "dhcp_enabled", None))

    def _arm_endpoints(
        self, run: _SliceRun, acceptance: dict[str, str] | None = None
    ) -> bool:
        """Ask every phone to acquire, through the typed endpoint runtime.

        The runtime answers with a bool, and only True is its acceptance.  An
        exception-only check would journal a milestone for a refusal it never
        looked at, and the milestone would then be evidence of nothing.  What
        it claims even so is acceptance, not that the phone is now soliciting:
        whether DHCP is on is read on its own surface.
        """
        armed = True
        for phone in run.phones:
            accepted = False
            try:
                accepted = (
                    self._endpoints.configure_endpoint_dhcp(
                        phone.name, PHONE_ADDRESSING_INTERFACE
                    )
                    is True
                )
                if not accepted:
                    run.errors.append(f"endpoint_dhcp_not_accepted:{phone.name}")
            except Exception as exc:
                run.errors.append(f"endpoint_dhcp_failed:{phone.name}: {exc}")
            if acceptance is not None:
                acceptance[phone.name] = YES if accepted else NO
            armed = armed and accepted
        run.journal.record(
            "WHEN_ENDPOINT_DHCP_ARMED",
            armed,
            "typed endpoint runtime accepted every phone",
        )
        return armed

    def _transition_phone_svi_dhcp_client(
        self, run: _SliceRun, control_name: str, intervention_name: str
    ) -> PhoneSviDhcpTransitionEvidence:
        """Perform one explicit YES -> NO -> YES intervention, fail closed."""
        disable_before, disable_accepted, disabled = self._set_phone_dhcp_client(
            intervention_name, False, run.errors
        )
        run.journal.record(
            "WHEN_INTERVENTION_SVI_DHCP_DISABLED",
            disable_accepted == YES and disabled == NO,
            f"{intervention_name}:accepted={disable_accepted},readback={disabled}",
            OBSERVATION,
        )
        enable_before = enable_accepted = reenabled = UNOBSERVABLE
        if (disable_before, disable_accepted, disabled) == (YES, YES, NO):
            enable_before, enable_accepted, reenabled = self._set_phone_dhcp_client(
                intervention_name, True, run.errors
            )
        run.journal.record(
            "WHEN_INTERVENTION_SVI_DHCP_REENABLED",
            enable_accepted == YES and reenabled == YES,
            f"{intervention_name}:accepted={enable_accepted},readback={reenabled}",
            OBSERVATION,
        )
        control_post_enabled = UNOBSERVABLE
        # Reaching YES/YES here already implies the disable half held.
        if (enable_before, enable_accepted, reenabled) == (NO, YES, YES):
            control_post_enabled = self._read_endpoint_dhcp_flag(
                control_name, run.errors
            )
        run.journal.record(
            "WHEN_CONTROL_SVI_DHCP_POST_INTERVENTION_READ",
            control_post_enabled == YES,
            f"{control_name}:{control_post_enabled}",
            OBSERVATION,
        )
        return PhoneSviDhcpTransitionEvidence(
            phone=intervention_name,
            control_phone=control_name,
            control_pre_enabled=run.dhcp_pre_arm[control_name],
            control_post_enabled=control_post_enabled,
            pre_enabled=run.dhcp_pre_arm[intervention_name],
            disable_before=disable_before,
            disable_accepted=disable_accepted,
            disabled_readback=disabled,
            enable_before=enable_before,
            enable_accepted=enable_accepted,
            reenabled_readback=reenabled,
        )

    def _set_phone_dhcp_client(
        self, device_name: str, enabled: bool, errors: list[str]
    ) -> tuple[str, str, str]:
        """Dispatch one client-state change; return before, accepted, after.

        What the mutation already stated stays retained if reading the rest of
        it raises, and a call that raised is never an accepted one.
        """
        before = after = UNOBSERVABLE
        try:
            mutation = self._endpoints.set_endpoint_dhcp_client_state(
                device_name, PHONE_ADDRESSING_INTERFACE, enabled
            )
            before = flag_value_status(getattr(mutation, "before_enabled", None))
            accepted = YES if mutation.accepted is True else NO
            after = flag_value_status(getattr(mutation, "after_enabled", None))
        except Exception as exc:
            action = "enable" if enabled else "disable"
            errors.append(f"endpoint_svi_dhcp_{action}_failed:{device_name}: {exc}")
            accepted = NO
        return before, accepted, after

    def _read_access_preparation_status(self, run: _SliceRun, interface: str) -> str:
        try:
            observed = self._configuration.read_access_port(
                run.plan.switch_name, interface, DATA_VLAN_ID
            )
        except Exception as exc:
            run.errors.append(f"access_preparation_unreadable:{interface}: {exc}")
            return UNOBSERVABLE
        return compare_vlan(getattr(observed, "data_vlan_id", None), DATA_VLAN_ID)

    def _read_mode(self, errors: list[str]) -> bool | None:
        try:
            state = self._mode.read_simulation_state()
        except Exception as exc:
            errors.append(f"simulation_state_unreadable: {exc}")
            return None
        return bool(getattr(state, "simulation_mode", False))

    def _realtime(self, errors: list[str], label: str) -> bool:
        """Read the mode.  Realtime is verified, never inferred from not switching."""
        try:
            state = self._mode.read_simulation_state()
        except Exception as exc:
            errors.append(f"realtime_unreadable_{label}: {exc}")
            return False
        if not bool(getattr(state, "observed", True)):
            errors.append(f"realtime_unobserved_{label}")
            return False
        return not bool(getattr(state, "simulation_mode", False))

    def _create(self, device: DevicePlan, created, errors) -> bool:
        # Ownership is recorded BEFORE the mutation is invoked, not after it
        # returns.  The moment the call is in flight the backend effect is
        # unknown, and a device created by a call that then raised still has to
        # be cleaned up.  The reserved unique name and the verified empty
        # semantic baseline are what make this target this slice's to own.
        created.append(device)
        try:
            outcome = self._physical.ensure_device(device)
        except Exception as exc:
            errors.append(f"device_create_raised:{device.name}: {exc}")
            return False
        if not _mutation_applied(outcome):
            message = getattr(outcome, "message", "")
            errors.append(f"device_not_created:{device.name}: {message}")
            return False
        return True

    def _link(self, link: LinkPlan, owned_links, errors) -> bool:
        # Owned before invoked, for the same reason as the device: a link whose
        # call raised may still exist on the backend, and an ownership journal
        # that only records the calls that returned is a journal that loses
        # exactly the objects nobody can account for.
        owned_links.append(
            f"{link.device_a}:{link.port_a}->{link.device_b}:{link.port_b}"
        )
        try:
            outcome = self._physical.ensure_link(link)
        except Exception as exc:
            errors.append(f"link_raised:{link.device_a}->{link.device_b}: {exc}")
            return False
        if not _mutation_applied(outcome):
            message = getattr(outcome, "message", "")
            errors.append(f"link_failed:{link.device_a}->{link.device_b}: {message}")
            return False
        return True

    def _apply(self, run: _SliceRun, runner, actions) -> bool:
        """Judge a typed batch by the field the runtime actually publishes.

        A batch that comes back short of one mutation per action is the same
        missing statement: the actions with no result were never judged, and
        calling the batch applied would be judging them by their absence.
        """
        try:
            results = runner(actions)
        except Exception as exc:
            run.errors.append(f"apply_raised: {type(exc).__name__}: {exc}")
            return False
        mutations = list(results or ())
        errors: list[str] = []
        if len(mutations) != len(actions):
            errors.append(
                f"apply_incomplete: {len(mutations)} mutations for "
                f"{len(actions)} actions"
            )
        for item in mutations:
            if _mutation_applied(item):
                continue
            action_id = getattr(item, "action_id", "")
            message = getattr(item, "message", "")
            errors.append(f"action_failed:{action_id}: {message}")
        run.errors.extend(errors)
        return not errors

    def _read_stp(self, switch_name: str, errors: list[str]):
        """None means the table was never read; it never means no rows."""
        try:
            return self._configuration.read_spanning_tree(switch_name)
        except Exception as exc:
            errors.append(f"stp_unreadable: {exc}")
            return None

    def _read_bindings(
        self,
        router_name: str,
        errors: list[str],
        retained: list[str],
    ) -> int | None:
        try:
            rows = self._configuration.read_dhcp_bindings(router_name)
        except Exception as exc:
            errors.append(f"dhcp_bindings_unreadable: {exc}")
            return None
        if rows is None:
            return None
        prefix = VOICE_NETWORK.rsplit(".", 1)[0] + "."
        retained.extend(
            value
            for row in rows
            if (value := str(getattr(row, "ip_address", "") or "").strip()).startswith(
                prefix
            )
        )
        return len(retained)

    def _observe_registrations(self, run: _SliceRun) -> dict:
        """Ask the production registration runtime in its own contract."""
        expectations = run.plan.registration_expectations()
        try:
            observed = self._call_control.observe_registrations(expectations)
        except Exception as exc:
            run.errors.append(f"registration_unobservable: {exc}")
            return {}
        # A runtime that answers short leaves the remaining phones unobserved.
        return {
            expectation.endpoint_device_name: item
            for expectation, item in zip(expectations, observed or (), strict=False)
        }

    def _phone_outcome(
        self,
        run: _SliceRun,
        position: int,
        phone: DevicePlan,
        registration: object | None,
        stp_before: list | None,
        stp_after: list | None,
    ) -> PositiveVoicePhoneOutcome:
        """Take one phone's closing reads and combine them into its outcome."""
        interface = run.plan.phone_ports[position - 1]
        expected_access_vlan = run.plan.phone_access_vlans[position - 1]
        try:
            port = self._configuration.read_access_port(
                run.plan.switch_name, interface, expected_access_vlan
            )
        except Exception as exc:
            run.errors.append(f"access_port_unreadable:{interface}: {exc}")
            port = None
        access_port = AccessPortReadback.of(port, expected_access_vlan)
        acquisition = PhoneAcquisition.from_registration(registration)
        if not acquisition.ipv4:
            # The lifecycle diagnostic bounds its endpoint reads, so it reuses
            # the last one it took instead of adding another here.
            acquisition = acquisition.completed_by(
                run.lifecycle_observations.get(phone.name)
                if self._experiment.phone_dhcp_lifecycle
                else self._read_phone_svi(
                    phone.name, run.errors, "endpoint_address_unreadable"
                )
            )
        return phone_outcome(
            phone_name=phone.name,
            extension=run.plan.extension(position),
            interface=interface,
            expected_access_vlan=expected_access_vlan,
            access_port=access_port,
            acquisition=acquisition,
            trigger=PhoneDhcpTrigger(
                pre_arm=run.dhcp_pre_arm.get(phone.name, UNOBSERVABLE),
                call_accepted=run.arm_acceptance.get(phone.name, UNOBSERVABLE),
                post_arm=run.dhcp_post_arm.get(phone.name, UNOBSERVABLE),
            ),
            stp_before=stp_before,
            stp_after=stp_after,
        )
