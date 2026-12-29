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

from ...domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceObservation,
    physical_workspace_restoration_matches,
)
from ...domain.models.plans import DevicePlan, LinkPlan
from .positive_voice_causal_windows import (
    CausalWindowEvidence,
    PairedVoiceSignal,
    access_preparation_window,
    bootstrap_window,
    edge_window,
    trunk_window,
)
from .positive_voice_dhcp import (
    GatedDhcpAcquisition,
    GatedDhcpEvidence,
    PhoneDhcpClients,
)
from .positive_voice_dispatch import (
    apply_batch,
    apply_voice_bootstrap,
    mutation_applied,
)
from .positive_voice_evidence import (
    ABSENT,
    ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN,
    ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN,
    ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN,
    ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN,
    ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN,
    ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN,
    ACQUISITION_NOT_STARTED_OBSERVATIONAL_DIAGNOSTIC,
    ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN,
    ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN,
    ACQUISITION_NOT_STARTED_PRECONTROL_FOUNDATION_UNREADY,
    ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY,
    ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET,
    ACQUISITION_NOT_STARTED_SVI_DHCP_PRECONDITION_UNMET,
    ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN,
    ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY,
    APPLICATION,
    APPLIED,
    BLOCKING,
    CONTRADICTED,
    FORWARDING,
    GATE_TIMEOUT,
    NO,
    NONE,
    NOT_APPLIED,
    NOT_AVAILABLE,
    NOT_ESTABLISHED,
    NOT_REGISTERED,
    OBSERVATION,
    PORTFAST_APPLIED,
    PORTFAST_NOT_APPLIED,
    REGISTERED,
    STP_READ_AUTHORITATIVE,
    UNOBSERVABLE,
    VERIFIED,
    YES,
    LifecycleJournal,
    LifecycleMilestone,
    as_status,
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
)
from .positive_voice_phones import (
    PHONE_DHCP_LIFECYCLE_MILESTONES,
    EdgeVoiceSviObservation,
    PhoneAcquisition,
    PhoneDhcpLifecycleEvidence,
    PhonePreRetriggerEndpointState,
    PhoneSviDhcpTransitionEvidence,
    PositiveVoicePhoneOutcome,
    phone_dhcp_lifecycle_evidence,
    phone_outcome,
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
from .positive_voice_ports import (
    VoiceCallControlRuntime,
    VoiceConfigurationRuntime,
    VoiceControlPlaneRuntime,
    VoiceEndpointRuntime,
    VoiceModeRuntime,
    VoicePhysicalRuntime,
)
from .positive_voice_readbacks import (
    SliceReadbacks,
)
from .positive_voice_stp import (
    STP_FAILURE_COMPLETENESS,
    STP_FAILURE_EXECUTION,
    STP_FAILURE_FRESHNESS,
    STP_FAILURE_IDENTITY,
    STP_FAILURE_PARSING,
    STP_FAILURE_QUERY_SESSION,
    STP_FWD_GATE_INTERVAL_SECONDS,
    STP_FWD_GATE_TIMEOUT_SECONDS,
    STP_IDENTITY_CONFIRMED_UNIQUE,
    PairedStpPortGate,
    StpForwardingGate,
    StpGateTransition,
    StpReadObservation,
    WaitBound,
    await_paired_stp_forwarding,
    await_stp_forwarding,
)

#: The module's public surface.  Names owned by the collaborators above stay
#: importable from here, where every existing caller finds them.  The one
#: underscored name is what the live-read probe imports.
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
    "_classify_stp_row",
    "await_paired_stp_forwarding",
    "await_stp_forwarding",
]

#: Outcomes of the whole positive control.
SUCCESS = "SUCCESS"
SAME_FAILURE = "SAME_FAILURE"
DIFFERENT_FAILURE = "DIFFERENT_FAILURE"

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


@dataclass
class _SliceRun:
    """One disposable slice: its plan, what it owns and what it has retained.

    Ownership and retained evidence accumulate here as they happen, so cleanup
    and the published result still have them if the measurement raises.
    """

    plan: VoiceSlicePlan
    journal: LifecycleJournal = field(default_factory=LifecycleJournal)
    errors: list[str] = field(default_factory=list)
    phones: tuple[DevicePlan, ...] = ()
    created: list[DevicePlan] = field(default_factory=list)
    owned_links: list[str] = field(default_factory=list)
    phone_dhcp_lifecycle: list[PhoneDhcpLifecycleEvidence] = field(default_factory=list)
    #: The latest lifecycle observation per phone, reused by the outcome pass.
    lifecycle_observations: dict[str, object | None] = field(default_factory=dict)
    gated: GatedDhcpEvidence = field(default_factory=GatedDhcpEvidence)
    window: CausalWindowEvidence = field(default_factory=CausalWindowEvidence)
    #: The operator's mode as first read; None means there is none to restore.
    original_simulation: bool | None = None
    #: Set by the dispatch that opens the window, never inferred from a boundary.
    acquisition_started: bool = False
    #: Why no window was authorized, when an experiment decided that.
    boundary: str = ""


@dataclass(frozen=True)
class _Measurement:
    """What a measured pass returned; the defaults are a pass that did not."""

    phones: tuple[PositiveVoicePhoneOutcome, ...] = ()
    voice_bindings: tuple[str, ...] | None = None
    realtime_before: bool = False
    realtime_after: bool = False
    foundation: PositiveVoiceFoundation = field(default_factory=PositiveVoiceFoundation)
    stp_gate: StpForwardingGate | None = None


class PositiveVoiceSliceQualifier:
    """Assembles one experiment, orders its measurement and always cleans up."""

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
        self._gate_bound = WaitBound(
            timeout_seconds=gate_timeout_seconds,
            interval_seconds=gate_interval_seconds,
            clock=gate_clock,
            sleeper=gate_sleeper,
        )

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
                acquisition_started=False,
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
                acquisition_started=False,
            )

        run = _SliceRun(
            VoiceSlicePlan(
                token=self._token,
                router_model=router_model,
                switch_model=switch_model,
                phone_model=phone_model,
                phone_access_vlans=self._experiment.phone_access_vlans,
                voice_vlan_withheld=self._experiment.voice_vlan_withheld,
                unprepared_phone=self._experiment.unprepared_phone,
            )
        )
        measurement = _Measurement()
        errors = run.errors
        try:
            measurement = self._measure(run)
        except Exception as exc:
            errors.append(f"positive_voice_raised: {type(exc).__name__}: {exc}")
        finally:
            # Nested so that an interrupted mode restore still removes devices.
            try:
                realtime_restored, restore_errors = self._restore_mode(
                    run.original_simulation
                )
                errors.extend(restore_errors)
            finally:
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
        bindings = measurement.voice_bindings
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
            pre_retrigger_endpoint_states=tuple(run.gated.pre_retrigger_states),
            phone_svi_dhcp_transitions=tuple(run.gated.transitions),
            foundation=measurement.foundation,
            portfast=portfast,
            portfast_readback=worst_status(
                *(item.portfast_readback for item in measurement.phones)
            ),
            voice_binding_count=None if bindings is None else len(bindings),
            voice_binding_ipv4s=bindings,
            realtime_before=measurement.realtime_before,
            realtime_after=measurement.realtime_after,
            experiment=self._experiment.name,
            stp_gate=measurement.stp_gate,
            control_stp_gate=run.gated.retrigger_gates.get("control"),
            intervention_stp_gate=run.gated.retrigger_gates.get("intervention"),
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
            acquisition_started=run.acquisition_started,
            acquisition_boundary=run.boundary,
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
        clients = PhoneDhcpClients(self._endpoints, plan.phone_names, journal, errors)
        foundations = FoundationObserver(
            configuration=self._configuration,
            call_control=self._call_control,
            switch_name=plan.switch_name,
            router_name=plan.router_name,
            bound=self._gate_bound,
        )
        readbacks = SliceReadbacks(
            self._configuration, self._call_control, plan, errors
        )

        run.original_simulation = self._read_mode(errors)
        if not self._build_topology(run, infrastructure):
            return _Measurement()
        self._configure_slice(run, clients)

        # Realtime is the authoritative window for addressing and registration.
        realtime_before = self._realtime(errors, "before")
        self._observe_lifecycle(
            run, "AFTER_REALTIME_VERIFICATION", observable=realtime_before
        )
        stp_before = readbacks.spanning_tree()
        journal.record(
            "REALTIME_VERIFIED_BEFORE_WINDOW",
            realtime_before,
            evidence=OBSERVATION,
        )

        gate: StpForwardingGate | None = None
        signal: PairedVoiceSignal | None = None
        if self._experiment.voice_vlan_withheld:
            signal = self._paired_signal(run, clients)
            run.boundary = self._run_causal_window(signal, foundations)
        elif self._experiment.gate_enabled:
            gate, run.boundary = self._run_gated_acquisition(
                run, clients, realtime_before
            )
        registrations = self._run_acquisition_window(run, readbacks, signal)

        # The foundation is read AFTER the window, beside the STP and binding
        # reads, for two reasons: the state it observes does not change during
        # the window, and starting the window later would make the next LIVE a
        # different experiment from the one it has to reproduce.
        stp_after = readbacks.spanning_tree()
        bindings = readbacks.voice_bindings()
        foundation = foundations.read(journal, errors)
        realtime_after = self._realtime(errors, "after")
        journal.record(
            "REALTIME_VERIFIED_AFTER_WINDOW",
            realtime_after,
            evidence=OBSERVATION,
        )
        return _Measurement(
            phones=tuple(
                self._phone_outcome(
                    run,
                    readbacks,
                    clients,
                    position,
                    registrations.get(name),
                    stp_before,
                    stp_after,
                )
                for position, name in enumerate(plan.phone_names, start=1)
            ),
            voice_bindings=bindings,
            realtime_before=realtime_before,
            realtime_after=realtime_after,
            foundation=foundation,
            stp_gate=gate,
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
        if not mutation_applied(outcome):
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
        if not mutation_applied(outcome):
            message = getattr(outcome, "message", "")
            errors.append(f"link_failed:{link.device_a}->{link.device_b}: {message}")
            return False
        return True

    def _configure_slice(self, run: _SliceRun, clients: PhoneDhcpClients) -> None:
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
            apply_voice_bootstrap(self._call_control, run.plan, journal, run.errors)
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
            clients.arm()

    def _apply_network_configuration(self, run: _SliceRun) -> None:
        journal = run.journal
        applied = apply_batch(
            self._configuration.apply_actions,
            run.plan.configuration_actions(),
            run.errors,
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
        applied = apply_batch(
            self._control_plane.apply_actions,
            run.plan.edge_port_actions(ports),
            run.errors,
        )
        run.journal.record(
            "WHEN_EDGE_PORTFAST_APPLIED",
            applied,
            "portfast on, bpduguard off: " + ", ".join(ports),
        )

    # ------------------------------------------------------------------
    # The acquisition.  It opens only past an empty fail-closed boundary.
    # ------------------------------------------------------------------

    def _paired_signal(
        self, run: _SliceRun, clients: PhoneDhcpClients
    ) -> PairedVoiceSignal:
        control_port, intervention_port = self._experiment.control_and_intervention(
            run.plan.phone_ports
        )
        return PairedVoiceSignal(
            configuration=self._configuration,
            plan=run.plan,
            clients=clients,
            bound=self._gate_bound,
            evidence=run.window,
            control_port=control_port,
            intervention_port=intervention_port,
        )

    def _run_causal_window(
        self, signal: PairedVoiceSignal, foundations: FoundationObserver
    ) -> str:
        """Run the one selected window; return the boundary it stopped at."""
        experiment = self._experiment
        if experiment.access_preparation_before_voice_vlan:
            return access_preparation_window(signal, foundations)
        if experiment.bootstrap_before_voice_vlan:
            return bootstrap_window(signal, foundations, self._call_control)
        if experiment.trunk_before_voice_vlan:
            return trunk_window(signal, foundations)
        return edge_window(signal, foundations, self._control_plane)

    def _run_gated_acquisition(
        self, run: _SliceRun, clients: PhoneDhcpClients, realtime_before: bool
    ) -> tuple[StpForwardingGate, str]:
        """Run the one selected gated mode; return its gate and boundary."""
        experiment = self._experiment
        acquisition = GatedDhcpAcquisition(
            configuration=self._configuration,
            plan=run.plan,
            clients=clients,
            bound=self._gate_bound,
            evidence=run.gated,
        )
        if experiment.phone_svi_dhcp_retrigger:
            return acquisition.retrigger()

        self._observe_lifecycle(
            run, "IMMEDIATELY_BEFORE_STP_FWD_GATE", observable=realtime_before
        )
        watched = experiment.phone_access_vlans.index(VOICE_VLAN_ID)
        gate = acquisition.await_port("intervention", run.plan.phone_ports[watched])
        self._observe_lifecycle(
            run,
            "IMMEDIATELY_AFTER_AUTHORITATIVE_FWD",
            observable=gate.forwarding_observed,
        )
        if not gate.forwarding_observed:
            return gate, ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
        if experiment.phone_dhcp_lifecycle:
            return gate, ACQUISITION_NOT_STARTED_OBSERVATIONAL_DIAGNOSTIC
        return gate, acquisition.arm_fresh()

    def _run_acquisition_window(
        self,
        run: _SliceRun,
        readbacks: SliceReadbacks,
        signal: PairedVoiceSignal | None,
    ) -> dict[str, object]:
        if run.boundary:
            # Fail closed: the causal acquisition was not authorized, so no
            # window opens.  A partially accepted batch must not read as
            # phones that failed inside an experiment that never started.
            run.journal.record(
                "ACQUISITION_WINDOW_RUN", False, run.boundary, OBSERVATION
            )
            return {}
        run.acquisition_started = True
        registrations = readbacks.registrations()
        run.journal.record(
            "ACQUISITION_WINDOW_RUN",
            True,
            "registration convergence",
            OBSERVATION,
        )
        if signal is not None:
            # The last of run 15's four milestones.  It is taken only when the
            # window actually ran: a milestone named after a window that never
            # opened would be evidence of nothing.
            signal.retain_svi("END_OF_ACQUISITION_WINDOW")
        return registrations

    def _phone_outcome(
        self,
        run: _SliceRun,
        readbacks: SliceReadbacks,
        clients: PhoneDhcpClients,
        position: int,
        registration: object | None,
        stp_before: list | None,
        stp_after: list | None,
    ) -> PositiveVoicePhoneOutcome:
        """Take one phone's closing reads and combine them into its outcome."""
        name = run.plan.phone_names[position - 1]
        access_port = readbacks.access_port(position)
        acquisition = PhoneAcquisition.from_registration(registration)
        if not acquisition.ipv4:
            # The lifecycle diagnostic bounds its endpoint reads, so it reuses
            # the last one it took instead of adding another here.
            acquisition = acquisition.completed_by(
                run.lifecycle_observations.get(name)
                if self._experiment.phone_dhcp_lifecycle
                else clients.read_svi(name, "endpoint_address_unreadable")
            )
        return phone_outcome(
            phone_name=name,
            extension=run.plan.extension(position),
            interface=run.plan.phone_ports[position - 1],
            expected_access_vlan=run.plan.phone_access_vlans[position - 1],
            access_port=access_port,
            acquisition=acquisition,
            trigger=run.gated.trigger_for(name),
            stp_before=stp_before,
            stp_after=stp_after,
        )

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
