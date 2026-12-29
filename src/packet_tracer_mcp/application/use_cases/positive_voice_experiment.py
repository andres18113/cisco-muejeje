"""Which one-variable positive Voice experiment a run performs.

Selecting an experiment is a decision about the request alone.  It is made and
refused before any runtime is touched.
"""

from __future__ import annotations

from dataclasses import dataclass

from .positive_voice_plan import DATA_VLAN_ID, VOICE_VLAN_ID

#: Which experiment a result belongs to.  The uniform slice and the paired
#: access-VLAN slice answer different questions, and the FWD-gated slice is a
#: third: it withholds the acquisition trigger until forwarding was OBSERVED.
EXPERIMENT_UNIFORM_BASELINE = "UNIFORM_BASELINE"
EXPERIMENT_PAIRED_ACCESS_VLAN = "PAIRED_ACCESS_VLAN"
EXPERIMENT_PAIRED_ACCESS_VLAN_FWD_GATED = "PAIRED_ACCESS_VLAN_FWD_GATED"
EXPERIMENT_PHONE_DHCP_LIFECYCLE = "PHONE_DHCP_LIFECYCLE"
EXPERIMENT_PHONE_SVI_DHCP_RETRIGGER = "PHONE_SVI_DHCP_RETRIGGER"
#: Run 15.  The one variable is a typed edge policy dispatched BEFORE the
#: voice VLAN reaches either phone-facing port, so the shared voice-VLAN
#: batch becomes a causal clock boundary both ports are measured from.
EXPERIMENT_EDGE_BEFORE_VOICE_VLAN = "EDGE_BEFORE_VOICE_VLAN"
#: The one-variable follow-up to run 16.  Both phones share a prepared router,
#: pool and CME.  The control is signalled while the same authoritative trunk
#: read says VLAN930 is not forwarding; the intervention is signalled only
#: after that trunk transitions to forwarding.
EXPERIMENT_TRUNK_FORWARDING_BEFORE_VOICE = "TRUNK_FORWARDING_BEFORE_VOICE"
#: Both phones share one prepared L2/L3/DHCP network.  The control receives
#: its voice VLAN before Option150/CME/ephone/cnf dispatch; the intervention
#: receives it after that same typed bootstrap batch has been applied.
EXPERIMENT_VOICE_BOOTSTRAP_BEFORE_SIGNAL = "VOICE_BOOTSTRAP_BEFORE_SIGNAL"
#: Both phones are signalled in one late batch against one prepared foundation.
#: Only the intervention port had received the same data-only access policy
#: earlier; the control receives data and Voice together for the first time.
EXPERIMENT_DATA_ACCESS_PREPARATION_BEFORE_VOICE = "DATA_ACCESS_PREPARATION_BEFORE_VOICE"


def access_vlan_mapping(
    phone_count: int, requested: tuple[int, ...] | None
) -> tuple[int, ...]:
    """Return one access VLAN per phone port, in port order.

    The default keeps every port on the data VLAN, which is byte-for-byte the
    run-8 experiment.  A mapping may only use the two VLANs this slice creates
    -- anything else would ride on a VLAN that does not exist and turn the A/B
    into a different topology.
    """
    if requested is None:
        return (DATA_VLAN_ID,) * phone_count
    if len(requested) != phone_count:
        raise ValueError(
            "The paired experiment names one access VLAN per phone: "
            f"got {len(requested)} for {phone_count} phones."
        )
    for vlan_id in requested:
        if vlan_id not in (DATA_VLAN_ID, VOICE_VLAN_ID):
            raise ValueError(
                f"Access VLAN {vlan_id} does not exist in this slice; "
                f"only {DATA_VLAN_ID} and {VOICE_VLAN_ID} are created."
            )
    return tuple(requested)


@dataclass(frozen=True)
class VoiceExperiment:
    """One validated experiment selection: exactly one causal variable.

    The gated modes change when the phones are asked to acquire.  The causal
    modes withhold the voice VLAN and change what precedes its signal.  Neither
    kind combines with another, nor with the uniform edge PortFast intervention.
    """

    phone_access_vlans: tuple[int, ...]
    control_plane_available: bool = False
    edge_portfast: bool = False
    fwd_gated_fresh_dhcp: bool = False
    phone_dhcp_lifecycle: bool = False
    phone_svi_dhcp_retrigger: bool = False
    edge_before_voice_vlan: bool = False
    trunk_before_voice_vlan: bool = False
    trunk_roles_reversed: bool = False
    bootstrap_before_voice_vlan: bool = False
    bootstrap_roles_reversed: bool = False
    access_preparation_before_voice_vlan: bool = False
    access_preparation_roles_reversed: bool = False

    def __post_init__(self) -> None:
        """Refuse any selection that could not answer a single question."""
        self._refuse_combined_gated_modes()
        self._refuse_reversal_without_its_experiment()
        self._refuse_combined_causal_modes()
        self._validate_access_preparation()
        self._validate_edge_before_voice_vlan()
        self._validate_trunk_before_voice_vlan()
        self._validate_bootstrap_before_voice_vlan()
        self._validate_gated_mode()

    @property
    def gate_enabled(self) -> bool:
        """Return whether acquisition waits behind the STP forwarding gate."""
        return (
            self.fwd_gated_fresh_dhcp
            or self.phone_dhcp_lifecycle
            or self.phone_svi_dhcp_retrigger
        )

    @property
    def voice_vlan_withheld(self) -> bool:
        """Return whether the voice VLAN is signalled in a later, own batch."""
        return (
            self.edge_before_voice_vlan
            or self.trunk_before_voice_vlan
            or self.bootstrap_before_voice_vlan
            or self.access_preparation_before_voice_vlan
        )

    @property
    def unprepared_phone(self) -> int | None:
        """Return the 1-based phone whose port gets no early access policy."""
        if not self.access_preparation_before_voice_vlan:
            return None
        return 2 if self.access_preparation_roles_reversed else 1

    @property
    def name(self) -> str:
        """Return the experiment name a result publishes."""
        if self.access_preparation_before_voice_vlan:
            return EXPERIMENT_DATA_ACCESS_PREPARATION_BEFORE_VOICE
        if self.bootstrap_before_voice_vlan:
            return EXPERIMENT_VOICE_BOOTSTRAP_BEFORE_SIGNAL
        if self.trunk_before_voice_vlan:
            return EXPERIMENT_TRUNK_FORWARDING_BEFORE_VOICE
        if self.edge_before_voice_vlan:
            return EXPERIMENT_EDGE_BEFORE_VOICE_VLAN
        if self.phone_dhcp_lifecycle:
            return EXPERIMENT_PHONE_DHCP_LIFECYCLE
        if self.phone_svi_dhcp_retrigger:
            return EXPERIMENT_PHONE_SVI_DHCP_RETRIGGER
        if self.fwd_gated_fresh_dhcp:
            return EXPERIMENT_PAIRED_ACCESS_VLAN_FWD_GATED
        if VOICE_VLAN_ID in self.phone_access_vlans:
            return EXPERIMENT_PAIRED_ACCESS_VLAN
        return EXPERIMENT_UNIFORM_BASELINE

    def control_and_intervention(self, phone_ports: tuple[str, ...]) -> tuple[str, str]:
        """Return the control port, then the intervention port."""
        first, second = phone_ports
        if (
            self.trunk_roles_reversed
            or self.bootstrap_roles_reversed
            or self.access_preparation_roles_reversed
        ):
            return second, first
        return first, second

    def _two_phones_on_the_data_vlan(self) -> bool:
        return (
            len(self.phone_access_vlans) == 2
            and VOICE_VLAN_ID not in self.phone_access_vlans
        )

    def _refuse_combined_gated_modes(self) -> None:
        if (
            sum(
                (
                    self.fwd_gated_fresh_dhcp,
                    self.phone_dhcp_lifecycle,
                    self.phone_svi_dhcp_retrigger,
                )
            )
            > 1
        ):
            raise ValueError(
                "the FWD-gated DHCP experiments and the observational phone "
                "DHCP lifecycle diagnostic are separate modes"
            )

    def _refuse_reversal_without_its_experiment(self) -> None:
        if self.trunk_roles_reversed and not self.trunk_before_voice_vlan:
            raise ValueError(
                "reversed trunk roles require the trunk-before-voice-VLAN experiment"
            )
        if self.bootstrap_roles_reversed and not self.bootstrap_before_voice_vlan:
            raise ValueError(
                "reversed bootstrap roles require the "
                "bootstrap-before-voice-VLAN experiment"
            )
        if (
            self.access_preparation_roles_reversed
            and not self.access_preparation_before_voice_vlan
        ):
            raise ValueError(
                "reversed access-preparation roles require the "
                "access-preparation-before-voice-VLAN experiment"
            )

    def _refuse_combined_causal_modes(self) -> None:
        if (
            sum(
                (
                    self.edge_before_voice_vlan,
                    self.trunk_before_voice_vlan,
                    self.bootstrap_before_voice_vlan,
                    self.access_preparation_before_voice_vlan,
                )
            )
            > 1
        ):
            raise ValueError(
                "one causal variable per run: edge, trunk, bootstrap and "
                "access-preparation experiments cannot be combined"
            )

    def _validate_access_preparation(self) -> None:
        if not self.access_preparation_before_voice_vlan:
            return
        if self.gate_enabled or self.edge_portfast:
            raise ValueError(
                "one causal variable per run: access preparation cannot "
                "be combined with another gated experiment or PortFast"
            )
        if not self._two_phones_on_the_data_vlan():
            raise ValueError(
                "access preparation requires exactly two phones that "
                "share the data access VLAN"
            )

    def _validate_edge_before_voice_vlan(self) -> None:
        if not self.edge_before_voice_vlan:
            return
        if self.gate_enabled or self.edge_portfast:
            raise ValueError(
                "one causal variable per run: edge-before-voice-VLAN "
                "cannot be combined with another gated experiment or with "
                "the uniform edge PortFast intervention"
            )
        if not self.control_plane_available:
            raise ValueError(
                "edge-before-voice-VLAN needs a typed control-plane "
                "runtime to dispatch its one edge action"
            )
        if not self._two_phones_on_the_data_vlan():
            raise ValueError(
                "edge-before-voice-VLAN requires exactly two phones that "
                "share the data access VLAN: the access VLAN is not this "
                "experiment's variable"
            )

    def _validate_trunk_before_voice_vlan(self) -> None:
        if not self.trunk_before_voice_vlan:
            return
        if self.gate_enabled or self.edge_portfast:
            raise ValueError(
                "one causal variable per run: trunk-before-voice-VLAN "
                "cannot be combined with another gated experiment or "
                "PortFast"
            )
        if not self._two_phones_on_the_data_vlan():
            raise ValueError(
                "trunk-before-voice-VLAN requires exactly two phones that "
                "share the data access VLAN"
            )

    def _validate_bootstrap_before_voice_vlan(self) -> None:
        if not self.bootstrap_before_voice_vlan:
            return
        if self.gate_enabled or self.edge_portfast:
            raise ValueError(
                "one causal variable per run: bootstrap-before-voice-VLAN "
                "cannot be combined with another gated experiment or "
                "PortFast"
            )
        if not self._two_phones_on_the_data_vlan():
            raise ValueError(
                "bootstrap-before-voice-VLAN requires exactly two phones "
                "that share the data access VLAN"
            )

    def _validate_gated_mode(self) -> None:
        # The gate watches THE port whose access VLAN is the voice VLAN, and it
        # changes exactly one lifecycle fact: when the phones are asked to
        # acquire.  PortFast beside it would be a second variable.
        if not self.gate_enabled:
            return
        if self.phone_svi_dhcp_retrigger:
            if self.phone_access_vlans != (VOICE_VLAN_ID, VOICE_VLAN_ID):
                raise ValueError(
                    "the phone-SVI DHCP retrigger requires exactly two phones "
                    "with symmetric access 930 / voice 930 network shape"
                )
        elif self.phone_access_vlans.count(VOICE_VLAN_ID) != 1:
            raise ValueError(
                "The gated experiment or diagnostic needs the paired "
                "mapping: "
                "exactly one phone port carries the voice VLAN as its "
                "access VLAN, and that port is what the gate watches."
            )
        if self.edge_portfast:
            raise ValueError(
                "one causal variable per run: the FWD gate and edge "
                "PortFast cannot be combined"
            )
