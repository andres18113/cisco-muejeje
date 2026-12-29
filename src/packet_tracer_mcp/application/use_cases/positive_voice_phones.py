"""What one phone's reads say, decided apart from taking them.

Each function receives observations somebody else already took and returns the
evidence they support.  An unread channel stays UNOBSERVABLE throughout: it is
never turned into a negative answer here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ...shared.utils import same_interface_name
from .positive_voice_evidence import (
    ABSENT,
    BLOCKING,
    CONTRADICTED,
    FORWARDING,
    NO,
    NONE,
    NOT_REGISTERED,
    REGISTERED,
    UNOBSERVABLE,
    VERIFIED,
    YES,
    flag_status,
    flag_value_status,
)
from .positive_voice_plan import VOICE_VLAN_ID

#: The selected reads are deliberately explicit.  Their order is the result's
#: chronology, and every selected point gets at most one existing endpoint/SVI
#: read per phone.  No inferred phone boot milestone is inserted between them.
PHONE_DHCP_LIFECYCLE_MILESTONES = (
    "AFTER_PHONE_CREATION",
    "AFTER_PHYSICAL_LINK_CREATION",
    "AFTER_NETWORK_CONFIGURATION_BATCH",
    "AFTER_VOICE_CME_CONFIGURATION",
    "AFTER_REALTIME_VERIFICATION",
    "IMMEDIATELY_BEFORE_STP_FWD_GATE",
    "IMMEDIATELY_AFTER_AUTHORITATIVE_FWD",
)


def _ipv4_observed(ipv4: str) -> bool:
    """Apply the established endpoint-address semantics to one value."""
    value = ipv4.strip()
    if not value or value in {"0.0.0.0", "<not set>", "unassigned"}:
        return False
    return not value.startswith("169.254.")


def _addressed(ipv4: str, address_channel: bool) -> str:
    """Classify an endpoint answer without turning an unread into absence."""
    if ipv4.strip():
        return YES if _ipv4_observed(ipv4) else NO
    return NO if address_channel else UNOBSERVABLE


@dataclass(frozen=True)
class EdgeVoiceSviObservation:
    """One bounded phone-SVI reading, at one named run-15 milestone.

    The same five governed fields the pre-retrigger baseline retains, kept per
    milestone so "the SVI appeared before its port forwarded" is a measured
    ordering rather than an inference from a single late read.
    """

    milestone: str = ""
    phone: str = ""
    svi_present: str = UNOBSERVABLE
    address_channel: str = UNOBSERVABLE
    dhcp_enabled: str = UNOBSERVABLE
    ipv4: str = ""

    @property
    def addressed(self) -> str:
        """Return whether the SVI answered with a usable address."""
        return _addressed(self.ipv4, self.address_channel == YES)

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "milestone": self.milestone,
            "phone": self.phone,
            "svi_present": self.svi_present,
            "address_channel": self.address_channel,
            "dhcp_enabled": self.dhcp_enabled,
            "ipv4": self.ipv4,
            "addressed": self.addressed,
        }


@dataclass(frozen=True)
class PhoneDhcpLifecycleEvidence:
    """One phone's existing endpoint/SVI read at one lifecycle boundary.

    The observer publishes no execution/freshness/identity authority metadata,
    so production evidence keeps ``evidence_authority`` UNOBSERVABLE.  The
    field exists to retain authority only if that same observer already exposes
    it; this diagnostic does not manufacture one around the read.
    """

    milestone: str
    phone: str
    svi_present: str = UNOBSERVABLE
    svi_dhcp_enabled: str = UNOBSERVABLE
    device_dhcp_enabled: str = UNOBSERVABLE
    svi_ipv4: str = UNOBSERVABLE
    device_ipv4: str = UNOBSERVABLE
    evidence_authority: str = UNOBSERVABLE

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "milestone": self.milestone,
            "phone": self.phone,
            "svi_present": self.svi_present,
            "svi_dhcp_enabled": self.svi_dhcp_enabled,
            "device_dhcp_enabled": self.device_dhcp_enabled,
            "svi_ipv4": self.svi_ipv4,
            "device_ipv4": self.device_ipv4,
            "evidence_authority": self.evidence_authority,
        }


@dataclass(frozen=True)
class PhonePreRetriggerEndpointState:
    """One complete, single-read endpoint baseline before P2 is mutated."""

    phone: str
    svi_present: str = UNOBSERVABLE
    address_channel: str = UNOBSERVABLE
    dhcp_enabled: str = UNOBSERVABLE
    ipv4: str = ""

    @property
    def addressed(self) -> str:
        """Return whether the SVI answered with a usable address."""
        return _addressed(self.ipv4, self.address_channel == YES)

    @property
    def valid(self) -> bool:
        """Return whether this baseline authorizes the DHCP retrigger."""
        return (
            self.svi_present == YES
            and self.address_channel == YES
            and self.dhcp_enabled == YES
            and self.addressed == NO
        )

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "phone": self.phone,
            "svi_present": self.svi_present,
            "address_channel": self.address_channel,
            "dhcp_enabled": self.dhcp_enabled,
            "ipv4": self.ipv4,
            "addressed": self.addressed,
        }


@dataclass(frozen=True)
class PhoneSviDhcpTransitionEvidence:
    """The explicit intervention-phone YES -> NO -> YES flag transition."""

    phone: str
    control_phone: str = ""
    control_pre_enabled: str = UNOBSERVABLE
    control_post_enabled: str = UNOBSERVABLE
    pre_enabled: str = UNOBSERVABLE
    disable_before: str = UNOBSERVABLE
    disable_accepted: str = UNOBSERVABLE
    disabled_readback: str = UNOBSERVABLE
    enable_before: str = UNOBSERVABLE
    enable_accepted: str = UNOBSERVABLE
    reenabled_readback: str = UNOBSERVABLE

    @property
    def p2_transition_valid(self) -> bool:
        """Return whether the intervention phone went YES, NO, YES."""
        return (
            self.pre_enabled == YES
            and self.disable_before == YES
            and self.disable_accepted == YES
            and self.disabled_readback == NO
            and self.enable_before == NO
            and self.enable_accepted == YES
            and self.reenabled_readback == YES
        )

    @property
    def valid(self) -> bool:
        """Return whether the transition held and the control stayed enabled."""
        return (
            self.p2_transition_valid
            and bool(self.control_phone)
            and self.control_pre_enabled == YES
            and self.control_post_enabled == YES
        )

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "phone": self.phone,
            "control_phone": self.control_phone,
            "control_pre_enabled": self.control_pre_enabled,
            "control_post_enabled": self.control_post_enabled,
            "pre_enabled": self.pre_enabled,
            "disable_before": self.disable_before,
            "disable_accepted": self.disable_accepted,
            "disabled_readback": self.disabled_readback,
            "enable_before": self.enable_before,
            "enable_accepted": self.enable_accepted,
            "reenabled_readback": self.reenabled_readback,
        }


@dataclass(frozen=True)
class PositiveVoicePhoneOutcome:
    """The five success dimensions for one phone, each read independently."""

    phone_name: str = ""
    extension: str = ""
    switch_interface: str = ""
    #: The access VLAN this port was ASKED to carry.  Uniform slices ask for
    #: the data VLAN everywhere; the paired A/B asks the intervention port for
    #: the voice VLAN, and every readback below is judged against this value,
    #: so the evidence must carry which half of the experiment it belongs to.
    access_vlan_expected: int = 0
    data_vlan_readback: str = UNOBSERVABLE
    voice_vlan_readback: str = UNOBSERVABLE
    dhcp_enabled: str = UNOBSERVABLE
    #: The FWD-gated experiment's three-part trigger evidence: what the phone's
    #: own SVI reported immediately BEFORE the typed call, whether that call
    #: was accepted, and what the SVI reported immediately AFTER.  All three
    #: remain independent facts; an accepted call and a changed flag are not
    #: an independently observed Cisco 7960 DHCP transaction.
    dhcp_enabled_pre_arm: str = UNOBSERVABLE
    arm_call_accepted: str = UNOBSERVABLE
    dhcp_enabled_post_arm: str = UNOBSERVABLE
    ipv4: str = ""
    #: Did the phone create the SVI the plan addressed it on, and does that SVI
    #: expose an address channel at all?  Both travel with the address, because
    #: an SVI that never existed, one that exists and cannot be asked, and one
    #: that answered "none" are three different findings and all three come
    #: back as the same empty string.
    voice_svi_present: bool = False
    address_channel: bool = False
    #: What the phone itself reports, beside the SVI the plan named.  Never
    #: promoted into `ipv4`: an address the voice SVI does not report is a
    #: finding about where to read, not a phone that acquired on the voice VLAN.
    device_ipv4: str = ""
    registration: str = UNOBSERVABLE
    stp_row_before: str = UNOBSERVABLE
    stp_row_after: str = UNOBSERVABLE
    #: Whether the port announced itself as an edge port, and EVERY raw Type
    #: column that named it -- one per STP instance that printed the port.  The
    #: values are retained because whether this build prints an edge marker at
    #: all has never been measured, and the next reader needs to see what each
    #: column actually said rather than whichever one came first.
    portfast_readback: str = UNOBSERVABLE
    stp_link_types: tuple[str, ...] = ()
    failure_reason: str = ""

    @property
    def ipv4_observed(self) -> bool:
        """An address only counts when it is a real lease, not a placeholder."""
        return _ipv4_observed(self.ipv4)

    @property
    def addressed(self) -> str:
        """Return whether the phone answered with a usable address."""
        return _addressed(self.ipv4, self.address_channel)

    @property
    def succeeded(self) -> bool:
        """Return whether every success dimension was independently met."""
        return (
            self.voice_vlan_readback == VERIFIED
            and self.dhcp_enabled == YES
            and self.ipv4_observed
            and self.registration == REGISTERED
        )

    @property
    def matches_cp_scale_signature(self) -> bool:
        """DHCP enabled, no address, not registered -- the Floor-1 shape.

        Registration is allowed to be UNOBSERVABLE here: CP-SCALE never got far
        enough to read a registration either, and demanding a definite
        NOT_REGISTERED would make the signature unmatchable for the wrong
        reason.
        """
        return (
            self.dhcp_enabled == YES
            and self.addressed == NO
            and self.registration in {NOT_REGISTERED, UNOBSERVABLE}
        )


#: The Type column saying edge, as a WORD.  A longer token that merely contains
#: those four letters is not this build announcing an edge port.
_EDGE_MARKER = re.compile(r"(?i)\bedge\b")


def _classify_edge_marker(
    instances,
    interface: str,
) -> tuple[tuple[str, ...], str]:
    """Return whether ANY STP instance announced the port as an edge port.

    Being an edge port is a property of the PORT, and `show spanning-tree`
    prints one row per VLAN instance.  So EVERY instance is searched and every
    row that names this interface is kept -- not the first.  Answering from the
    first row let a data-VLAN column reading `P2p` speak for a voice-VLAN column
    reading `P2p Edge` that was never looked at.

    VERIFIED needs the marker on at least one of those rows.  Its absence from
    all of them is UNOBSERVABLE and never CONTRADICTED: nobody has measured this
    build printing an edge marker at all, so a Type column without one cannot
    separate "PortFast is off" from "this IOS does not say".  Every raw column
    value is returned beside the verdict so the next reader can judge that.
    """
    if instances is None:
        return (), UNOBSERVABLE
    observed: list[str] = []
    for instance in instances:
        for row in getattr(instance, "interfaces", ()):
            if not same_interface_name(getattr(row, "interface", ""), interface):
                continue
            observed.append(str(getattr(row, "link_type", "") or ""))
    if not observed:
        return (), UNOBSERVABLE
    verified = any(_EDGE_MARKER.search(item) for item in observed)
    return tuple(observed), (VERIFIED if verified else UNOBSERVABLE)


def classify_stp_row(instances, vlan_id: int, interface: str) -> str:
    """Classify one phone port as FORWARDING, BLOCKING, ABSENT or UNOBSERVABLE.

    An instance that was never read is UNOBSERVABLE.  An instance that was read
    and simply has no row for this port is ABSENT.  Those are different facts,
    and collapsing them is exactly how CP-SCALE's missing VLAN20 rows would turn
    into an STP block that nobody measured.
    """
    state, _ = stp_row_evidence(instances, vlan_id, interface)
    return state


def stp_row_evidence(instances, vlan_id: int, interface: str) -> tuple[str, str]:
    """Require one VLAN instance and one matching IOS port, including aliases."""
    if instances is None:
        return UNOBSERVABLE, ""
    matching = [
        instance
        for instance in instances
        if getattr(instance, "vlan_id", None) == vlan_id
    ]
    if not matching:
        return ABSENT, ""
    if len(matching) != 1:
        return UNOBSERVABLE, "Multiple STP instances for the requested VLAN."
    rows = [
        row
        for row in getattr(matching[0], "interfaces", ())
        if same_interface_name(getattr(row, "interface", ""), interface)
    ]
    if not rows:
        return ABSENT, ""
    if len(rows) != 1:
        return UNOBSERVABLE, "Multiple STP rows for the requested port and VLAN."
    state = str(getattr(rows[0], "state", "")).upper()
    if state in {"FWD", FORWARDING}:
        return FORWARDING, ""
    if state in {"BLK", BLOCKING}:
        return BLOCKING, ""
    if state in {
        "LIS",
        "LISTENING",
        "LRN",
        "LEARNING",
        "DIS",
        "DISABLED",
        "BKN",
        "BROKEN",
    }:
        return state, ""
    return UNOBSERVABLE, "Unrecognized STP state for the requested port and VLAN."


def compare_vlan(observed, expected: int) -> str:
    """Compare one VLAN readback, with absence kept separate."""
    if observed is None:
        return UNOBSERVABLE
    try:
        return VERIFIED if int(observed) == expected else CONTRADICTED
    except (TypeError, ValueError):
        return UNOBSERVABLE


@dataclass(frozen=True)
class _SviReading:
    """The governed fields of one endpoint observation on the voice SVI."""

    svi_present: str = UNOBSERVABLE
    address_channel: str = UNOBSERVABLE
    dhcp_enabled: str = UNOBSERVABLE
    ipv4: str = ""

    @classmethod
    def of(cls, observation: object | None) -> _SviReading:
        if observation is None:
            return cls()
        ipv4 = str(getattr(observation, "ipv4", "") or "").strip()
        channel = getattr(observation, "address_channel", None)
        address_channel = flag_value_status(channel)
        if channel is None and ipv4:
            # Existing outcome semantics: a returned value proves the address
            # channel answered; an empty value proves nothing.
            address_channel = YES
        return cls(
            svi_present=flag_status(getattr(observation, "present", None)),
            address_channel=address_channel,
            dhcp_enabled=flag_status(getattr(observation, "dhcp_enabled", None)),
            ipv4=ipv4,
        )


def pre_retrigger_endpoint_state(
    phone: str, observation: object | None
) -> PhonePreRetriggerEndpointState:
    """Judge the one PRE observation that must authorize the retrigger."""
    reading = _SviReading.of(observation)
    return PhonePreRetriggerEndpointState(
        phone=phone,
        svi_present=reading.svi_present,
        address_channel=reading.address_channel,
        dhcp_enabled=reading.dhcp_enabled,
        ipv4=reading.ipv4,
    )


def edge_voice_svi_observation(
    milestone: str, phone: str, observation: object | None
) -> EdgeVoiceSviObservation:
    """Judge one phone's SVI at one named causal-window milestone."""
    reading = _SviReading.of(observation)
    return EdgeVoiceSviObservation(
        milestone=milestone,
        phone=phone,
        svi_present=reading.svi_present,
        address_channel=reading.address_channel,
        dhcp_enabled=reading.dhcp_enabled,
        ipv4=reading.ipv4,
    )


def phone_dhcp_lifecycle_evidence(
    milestone: str, phone: str, observation: object | None
) -> PhoneDhcpLifecycleEvidence:
    """Judge one phone's SVI and device channels at one lifecycle point."""
    if observation is None:
        return PhoneDhcpLifecycleEvidence(milestone=milestone, phone=phone)
    ipv4 = str(getattr(observation, "ipv4", "") or "").strip()
    channel = getattr(observation, "address_channel", None)
    svi_ipv4 = UNOBSERVABLE
    if channel is True:
        svi_ipv4 = ipv4 or NONE
    elif channel is None and ipv4:
        # As in the existing outcome read: a returned address proves a channel
        # existed, while an empty value proves nothing.
        svi_ipv4 = ipv4
    return PhoneDhcpLifecycleEvidence(
        milestone=milestone,
        phone=phone,
        svi_present=flag_status(getattr(observation, "present", None)),
        svi_dhcp_enabled=flag_status(getattr(observation, "dhcp_enabled", None)),
        device_dhcp_enabled=flag_status(
            getattr(observation, "device_dhcp_enabled", None)
        ),
        svi_ipv4=svi_ipv4,
        # The existing observation does not retain whether the device-level
        # address getter answered an empty value, so only a value can be
        # retained; empty stays UNOBSERVABLE.
        device_ipv4=(
            str(getattr(observation, "device_ipv4", "") or "").strip() or UNOBSERVABLE
        ),
        evidence_authority=str(
            getattr(observation, "evidence_authority", None) or UNOBSERVABLE
        ),
    )


@dataclass(frozen=True)
class AccessPortReadback:
    """One phone port's VLANs, each judged against what the port was asked."""

    data_vlan: str = UNOBSERVABLE
    voice_vlan: str = UNOBSERVABLE

    @classmethod
    def of(cls, port: object | None, expected_access_vlan: int) -> AccessPortReadback:
        """Judge one access-port read; None is a port nobody read."""
        if port is None:
            return cls()
        return cls(
            data_vlan=compare_vlan(
                getattr(port, "data_vlan_id", None), expected_access_vlan
            ),
            voice_vlan=compare_vlan(
                getattr(port, "voice_vlan_id", None), VOICE_VLAN_ID
            ),
        )


@dataclass(frozen=True)
class PhoneAcquisition:
    """One phone's DHCP, address and registration, from up to two surfaces."""

    ipv4: str = ""
    device_ipv4: str = ""
    svi_present: bool = False
    address_channel: bool = False
    dhcp_enabled: str = UNOBSERVABLE
    registration: str = UNOBSERVABLE

    @classmethod
    def from_registration(cls, registration: object | None) -> PhoneAcquisition:
        """Read the production registration surface's answer for one phone."""
        if registration is None:
            return cls()
        status = str(getattr(registration, "status", "") or "")
        direct = str(getattr(registration, "direct_readback", "") or "")
        registered = UNOBSERVABLE
        if "VERIFIED" in status.upper() and "VERIFIED" in direct.upper():
            registered = REGISTERED
        elif status:
            registered = NOT_REGISTERED
        return cls(
            ipv4=str(getattr(registration, "endpoint_ipv4", "") or ""),
            device_ipv4=str(getattr(registration, "device_ipv4", "") or ""),
            svi_present=bool(
                getattr(registration, "endpoint_interface_present", False)
            ),
            address_channel=bool(
                getattr(registration, "endpoint_address_channel", False)
            ),
            dhcp_enabled=flag_value_status(
                getattr(registration, "endpoint_dhcp_enabled", None)
            ),
            registration=registered,
        )

    def completed_by(self, observation: object | None) -> PhoneAcquisition:
        """Complete an absent address from a separate endpoint read.

        The registration surface carries the endpoint address, but only the
        endpoint's own answer makes an absent one distinguishable from an
        unread one.
        """
        if observation is None:
            return self
        ipv4 = str(getattr(observation, "ipv4", "") or "")
        present = getattr(observation, "present", None)
        channel = getattr(observation, "address_channel", None)
        address_channel = self.address_channel
        if channel is not None:
            address_channel = bool(channel) or address_channel
        elif ipv4:
            # An address proves there was a channel; an empty one proves
            # nothing either way, so absence is never inferred.
            address_channel = True
        dhcp_enabled = self.dhcp_enabled
        if dhcp_enabled == UNOBSERVABLE:
            dhcp_enabled = flag_value_status(getattr(observation, "dhcp_enabled", None))
        return replace(
            self,
            ipv4=ipv4,
            device_ipv4=(
                str(getattr(observation, "device_ipv4", "") or "") or self.device_ipv4
            ),
            svi_present=self.svi_present if present is None else bool(present),
            address_channel=address_channel,
            dhcp_enabled=dhcp_enabled,
        )


@dataclass(frozen=True)
class PhoneDhcpTrigger:
    """The gated trigger's three independent facts for one phone."""

    pre_arm: str = UNOBSERVABLE
    call_accepted: str = UNOBSERVABLE
    post_arm: str = UNOBSERVABLE


def phone_outcome(
    *,
    phone_name: str,
    extension: str,
    interface: str,
    expected_access_vlan: int,
    access_port: AccessPortReadback,
    acquisition: PhoneAcquisition,
    trigger: PhoneDhcpTrigger,
    stp_before: list | None,
    stp_after: list | None,
) -> PositiveVoicePhoneOutcome:
    """Combine one phone's already-judged reads into its outcome."""
    link_types, portfast_readback = _classify_edge_marker(stp_after, interface)
    return PositiveVoicePhoneOutcome(
        phone_name=phone_name,
        extension=extension,
        switch_interface=interface,
        access_vlan_expected=expected_access_vlan,
        portfast_readback=portfast_readback,
        stp_link_types=link_types,
        data_vlan_readback=access_port.data_vlan,
        voice_vlan_readback=access_port.voice_vlan,
        dhcp_enabled=acquisition.dhcp_enabled,
        dhcp_enabled_pre_arm=trigger.pre_arm,
        arm_call_accepted=trigger.call_accepted,
        dhcp_enabled_post_arm=trigger.post_arm,
        ipv4=acquisition.ipv4,
        voice_svi_present=acquisition.svi_present,
        address_channel=acquisition.address_channel,
        device_ipv4=acquisition.device_ipv4,
        registration=acquisition.registration,
        stp_row_before=classify_stp_row(stp_before, VOICE_VLAN_ID, interface),
        stp_row_after=classify_stp_row(stp_after, VOICE_VLAN_ID, interface),
    )
