"""The phones' DHCP clients: arming them, cycling one, and gating both.

`PhoneDhcpClients` performs the typed endpoint effects and the reads beside
them.  `GatedDhcpAcquisition` decides whether an acquisition may start once a
port was observed forwarding, and retains why when it may not.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .positive_voice_evidence import (
    ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN,
    ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN,
    ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN,
    ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET,
    ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN,
    NO,
    OBSERVATION,
    UNOBSERVABLE,
    YES,
    LifecycleJournal,
    flag_value_status,
)
from .positive_voice_phones import (
    PhoneDhcpTrigger,
    PhonePreRetriggerEndpointState,
    PhoneSviDhcpTransitionEvidence,
    pre_retrigger_endpoint_state,
)
from .positive_voice_plan import (
    PHONE_ADDRESSING_INTERFACE,
    VOICE_VLAN_ID,
    VoiceSlicePlan,
)
from .positive_voice_ports import VoiceConfigurationRuntime, VoiceEndpointRuntime
from .positive_voice_stp import StpForwardingGate, WaitBound, await_stp_forwarding


@dataclass(frozen=True)
class PhoneDhcpClients:
    """The DHCP clients of the named phones, on the SVI the plan addresses."""

    endpoints: VoiceEndpointRuntime
    phone_names: tuple[str, ...]
    journal: LifecycleJournal
    errors: list[str]

    def read_svi(self, phone: str, label: str):
        """Read one phone's voice SVI; None is a read that never answered."""
        try:
            return self.endpoints.read_endpoint_address(
                phone, PHONE_ADDRESSING_INTERFACE
            )
        except Exception as exc:
            self.errors.append(f"{label}:{phone}: {exc}")
            return None

    def read_flag(self, phone: str) -> str:
        """Read the phone's own DHCP flag, on the SVI this plan addresses it on.

        Read through the SAME endpoint surface the outcome pass uses -- no new
        observer -- at a moment it was never read before.  None anywhere in
        the chain is an unread channel, and an unread channel is never NO.
        """
        observation = self.read_svi(phone, "endpoint_dhcp_flag_unreadable")
        return flag_value_status(getattr(observation, "dhcp_enabled", None))

    def read_flags(self, flags: dict[str, str], milestone: str) -> None:
        """Retain every phone's flag in `flags`, then journal the milestone."""
        for phone in self.phone_names:
            flags[phone] = self.read_flag(phone)
        self.journal.record(
            milestone,
            all(value != UNOBSERVABLE for value in flags.values()),
            ", ".join(f"{name}:{value}" for name, value in flags.items()),
            OBSERVATION,
        )

    def arm(self, acceptance: dict[str, str] | None = None) -> bool:
        """Ask every phone to acquire, through the typed endpoint runtime.

        The runtime answers with a bool, and only True is its acceptance.  An
        exception-only check would journal a milestone for a refusal it never
        looked at, and the milestone would then be evidence of nothing.  What
        it claims even so is acceptance, not that the phone is now soliciting:
        whether DHCP is on is read on its own surface.
        """
        armed = True
        for phone in self.phone_names:
            accepted = self._arm_phone(phone)
            if acceptance is not None:
                acceptance[phone] = YES if accepted else NO
            armed = armed and accepted
        self.journal.record(
            "WHEN_ENDPOINT_DHCP_ARMED",
            armed,
            "typed endpoint runtime accepted every phone",
        )
        return armed

    def _arm_phone(self, phone: str) -> bool:
        try:
            answer = self.endpoints.configure_endpoint_dhcp(
                phone, PHONE_ADDRESSING_INTERFACE
            )
        except Exception as exc:
            self.errors.append(f"endpoint_dhcp_failed:{phone}: {exc}")
            return False
        if answer is not True:
            self.errors.append(f"endpoint_dhcp_not_accepted:{phone}")
            return False
        return True

    def cycle(
        self, control: str, intervention: str, pre_enabled: dict[str, str]
    ) -> PhoneSviDhcpTransitionEvidence:
        """Perform one explicit YES -> NO -> YES intervention, fail closed."""
        disable_before, disable_accepted, disabled = self._set_client(
            intervention, False
        )
        self.journal.record(
            "WHEN_INTERVENTION_SVI_DHCP_DISABLED",
            disable_accepted == YES and disabled == NO,
            f"{intervention}:accepted={disable_accepted},readback={disabled}",
            OBSERVATION,
        )
        enable_before = enable_accepted = reenabled = UNOBSERVABLE
        if (disable_before, disable_accepted, disabled) == (YES, YES, NO):
            enable_before, enable_accepted, reenabled = self._set_client(
                intervention, True
            )
        self.journal.record(
            "WHEN_INTERVENTION_SVI_DHCP_REENABLED",
            enable_accepted == YES and reenabled == YES,
            f"{intervention}:accepted={enable_accepted},readback={reenabled}",
            OBSERVATION,
        )
        control_post_enabled = UNOBSERVABLE
        # The re-enable was only dispatched if the whole disable half held.
        if (enable_before, enable_accepted, reenabled) == (NO, YES, YES):
            control_post_enabled = self.read_flag(control)
        self.journal.record(
            "WHEN_CONTROL_SVI_DHCP_POST_INTERVENTION_READ",
            control_post_enabled == YES,
            f"{control}:{control_post_enabled}",
            OBSERVATION,
        )
        return PhoneSviDhcpTransitionEvidence(
            phone=intervention,
            control_phone=control,
            control_pre_enabled=pre_enabled[control],
            control_post_enabled=control_post_enabled,
            pre_enabled=pre_enabled[intervention],
            disable_before=disable_before,
            disable_accepted=disable_accepted,
            disabled_readback=disabled,
            enable_before=enable_before,
            enable_accepted=enable_accepted,
            reenabled_readback=reenabled,
        )

    def _set_client(self, phone: str, enabled: bool) -> tuple[str, str, str]:
        """Dispatch one client-state change; return before, accepted, after.

        What the mutation already stated stays retained if reading the rest of
        it raises, and a call that raised is never an accepted one.
        """
        before = after = UNOBSERVABLE
        try:
            mutation = self.endpoints.set_endpoint_dhcp_client_state(
                phone, PHONE_ADDRESSING_INTERFACE, enabled
            )
            before = flag_value_status(getattr(mutation, "before_enabled", None))
            accepted = YES if mutation.accepted is True else NO
            after = flag_value_status(getattr(mutation, "after_enabled", None))
        except Exception as exc:
            action = "enable" if enabled else "disable"
            self.errors.append(f"endpoint_svi_dhcp_{action}_failed:{phone}: {exc}")
            accepted = NO
        return before, accepted, after


@dataclass
class GatedDhcpEvidence:
    """What a gated acquisition retained, including when it later raised."""

    #: The gate that decided whether to go on.  A paired mode sets it only once
    #: decided: its control gate alone never stands in for an unfinished second.
    gate: StpForwardingGate | None = None
    pre_arm: dict[str, str] = field(default_factory=dict)
    arm_acceptance: dict[str, str] = field(default_factory=dict)
    post_arm: dict[str, str] = field(default_factory=dict)
    pre_retrigger_states: list[PhonePreRetriggerEndpointState] = field(
        default_factory=list
    )
    transitions: list[PhoneSviDhcpTransitionEvidence] = field(default_factory=list)
    retrigger_gates: dict[str, StpForwardingGate] = field(default_factory=dict)

    def trigger_for(self, phone: str) -> PhoneDhcpTrigger:
        """Return one phone's trigger facts; an ungated arm leaves none."""
        return PhoneDhcpTrigger(
            pre_arm=self.pre_arm.get(phone, UNOBSERVABLE),
            call_accepted=self.arm_acceptance.get(phone, UNOBSERVABLE),
            post_arm=self.post_arm.get(phone, UNOBSERVABLE),
        )


@dataclass(frozen=True)
class GatedDhcpAcquisition:
    """Start DHCP only behind an authoritative forwarding observation.

    Each decision returns the fail-closed boundary it stopped at, or the empty
    string when the acquisition window may open.
    """

    configuration: VoiceConfigurationRuntime
    plan: VoiceSlicePlan
    clients: PhoneDhcpClients
    bound: WaitBound
    evidence: GatedDhcpEvidence

    def await_port(
        self, role: str, interface: str, *, control_interface: str | None = None
    ) -> StpForwardingGate:
        """Wait for one role's port to forward in the voice VLAN."""
        gate = await_stp_forwarding(
            self.configuration,
            self.plan.switch_name,
            VOICE_VLAN_ID,
            interface,
            timeout_seconds=self.bound.timeout_seconds,
            interval_seconds=self.bound.interval_seconds,
            clock=self.bound.clock,
            sleeper=self.bound.sleeper,
            errors=self.clients.errors,
            control_interface=control_interface,
        )
        self.clients.journal.record(
            f"WHEN_{role.upper()}_STP_FWD_OBSERVED",
            gate.forwarding_observed,
            " -> ".join(gate.observed_states),
            OBSERVATION,
        )
        return gate

    def arm_fresh(self) -> str:
        """Require PRE NO, an accepted arm and POST YES on every phone."""
        evidence = self.evidence
        self.clients.read_flags(evidence.pre_arm, "WHEN_ENDPOINT_DHCP_PRE_ARM_READ")
        # This experiment needs a PRE-NO state because its device-level
        # configurePcIp path only asks for ON.
        if any(value != NO for value in evidence.pre_arm.values()):
            return ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN
        armed = self.clients.arm(evidence.arm_acceptance)
        self.clients.read_flags(evidence.post_arm, "WHEN_ENDPOINT_DHCP_POST_ARM_READ")
        transition_valid = armed and all(
            value == YES for value in evidence.post_arm.values()
        )
        self.clients.journal.record(
            "WHEN_ENDPOINT_DHCP_FLAG_TRANSITION_VALID",
            transition_valid,
            "PRE NO + ARM_ACCEPTED + POST YES for every phone",
            OBSERVATION,
        )
        if not transition_valid:
            return ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN
        return ""

    def retrigger(self) -> tuple[StpForwardingGate, str]:
        """Cycle the intervention phone once BOTH ports forward, control first."""
        gates = self.evidence.retrigger_gates
        for role, interface in zip(
            ("control", "intervention"), self.plan.phone_ports, strict=True
        ):
            # Retain the independent control gate for diagnosis. The later
            # intervention read must still show both ports forwarding.
            gate = gates[role] = self.await_port(
                role,
                interface,
                control_interface=self.plan.phone_ports[0]
                if role == "intervention"
                else None,
            )
            if not gate.forwarding_observed:
                self.evidence.gate = gate
                return gate, ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
        self.evidence.gate = gate
        return gate, self._retrigger_intervention_phone()

    def _retrigger_intervention_phone(self) -> str:
        # One existing endpoint observation per phone supplies BOTH the DHCP
        # and address baseline.  A second read here would reintroduce the
        # temporal confound this gate closes.
        states = self.evidence.pre_retrigger_states
        for phone in self.clients.phone_names:
            observation = self.clients.read_svi(
                phone, "pre_retrigger_endpoint_unreadable"
            )
            states.append(pre_retrigger_endpoint_state(phone, observation))
        self.evidence.pre_arm.update({item.phone: item.dhcp_enabled for item in states})
        authorized = all(item.valid for item in states)
        self.clients.journal.record(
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

        control, intervention = self.clients.phone_names
        transition = self.clients.cycle(control, intervention, self.evidence.pre_arm)
        self.evidence.transitions.append(transition)
        if transition.p2_transition_valid and transition.control_post_enabled != YES:
            return ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN
        if not transition.valid:
            return ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN
        return ""
