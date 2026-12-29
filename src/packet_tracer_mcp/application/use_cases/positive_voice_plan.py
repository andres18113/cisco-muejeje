"""The disposable positive Voice slice as a plan: names, devices and actions.

Everything here is derived from the plan's own fields.  Every action is a typed
production action; this module adds no primitive of its own and performs no
effect.  Ordering and dispatching the batches belongs to the qualifier.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...domain.enterprise.models.configuration import (
    AddressRange,
    ConfigurationPhase,
    ConfigureAccessPort,
    ConfigureDhcpPool,
    ConfigureSubinterface,
    ConfigureTrunk,
    CreateVlan,
)
from ...domain.enterprise.models.control_plane import (
    ConfigureStpEdgePort,
    ControlPlaneCapabilityDimension,
    ControlPlanePhase,
)
from ...domain.enterprise.models.voice_plan import (
    BindPhoneToExtension,
    ConfigureCallControlSource,
    ConfigureVoiceDhcpOption,
    CreateExtension,
    EnableCallControl,
    GeneratePhoneConfigurationFiles,
    VoiceCapabilityDimension,
    VoicePhase,
    VoiceVerificationExpectation,
    VoiceVerificationKind,
)
from ...domain.models.plans import DevicePlan, LinkPlan

#: Reserved prefix, same intent as the other disposables: every object this
#: qualification creates is recognisable as its own and nothing else is touched.
#:
#: It lives in the TYPED namespace (`MCP-...`), not the discovery one
#: (`__MCP_...`), and that is TD-RUNTIME-004 rather than taste.  The trusted
#: control-plane renderer's allowlist requires an alphanumeric first character,
#: and the resolution on record for that conflict is a compatible namespace and
#: never a relaxed validator.  This slice renders edge-port actions through that
#: renderer, so it has to be reachable by it.  The first intervention LIVE is
#: what proved the point: both edge mutations came back `Invalid compiled device
#: name`, PortFast read NOT_APPLIED, and the run was a baseline wearing an
#: experiment's name.  Cleanup was never affected either way -- it tracks the
#: objects it created, not a string.
POSITIVE_VOICE_PREFIX = "MCP-VOICEAB-"

#: The documented historical E7 shape.  930 is a non-default VLAN, so a row that
#: appears for it was created by this slice and not inherited from VLAN 1.
VOICE_VLAN_ID = 930
DATA_VLAN_ID = 931
EXTENSIONS = ("3101", "3102")

#: The call control this slice creates, and the id of the binding action that a
#: registration expectation verifies.  Both live here so the expectation names
#: the action that was actually applied instead of a string that merely looks
#: like it.
CALL_CONTROL_ID = "voiceab/cme"

#: The physical port a phone link lands on, and the interface a phone actually
#: holds an address on.  They are NOT the same port, and the first LIVE proved
#: what happens when one is used for the other: `Switch` is the RJ45 the cable
#: attaches to, while the address lives on the SVI the phone creates for its
#: voice VLAN -- which is the interface the production compiler names for every
#: phone it arms and reads back (`_phone_addressing_interface`).  Arming and
#: reading the physical port answers nothing at all, and nothing at all is
#: indistinguishable from "no address" exactly where this A/B cannot afford the
#: confusion.
PHONE_LINK_PORT = "Switch"
PHONE_ADDRESSING_INTERFACE = f"Vlan{VOICE_VLAN_ID}"

#: The uplink this slice builds, named ONCE.  Every foundation read below is
#: about the objects these names create, so an observation cannot drift from the
#: configuration that produced it by editing one string and not the other.
SWITCH_UPLINK_INTERFACE = "GigabitEthernet0/1"
ROUTER_UPLINK_INTERFACE = "FastEthernet0/0"
ROUTER_VOICE_SUBINTERFACE = f"{ROUTER_UPLINK_INTERFACE}.{VOICE_VLAN_ID}"
ROUTER_DATA_SUBINTERFACE = f"{ROUTER_UPLINK_INTERFACE}.{DATA_VLAN_ID}"
TRUNK_NATIVE_VLAN_ID = 1

VOICE_NETWORK = "10.93.0.0"
VOICE_PREFIX = 24
VOICE_NETMASK = "255.255.255.0"
VOICE_GATEWAY = "10.93.0.1"
#: The pool identity and lease window are written ONCE: the readback is
#: only about the intent if it names the same pool and the same window,
#: and drift between two literals would surface as a WRONG absence rather
#: than as an error.
VOICE_POOL_NAME = "VOICEAB_VOICE"
VOICE_LEASE_START = "10.93.0.10"
VOICE_LEASE_END = "10.93.0.254"
DATA_NETWORK = "10.94.0.0"
DATA_GATEWAY = "10.94.0.1"


def bind_action_id(extension: str) -> str:
    """Name the action that binds one phone to its extension."""
    return f"{CALL_CONTROL_ID}/bind/{extension}"


_SITE_ID = "voiceab"
_ROUTER_ID = "voiceab/r"
_SWITCH_ID = "voiceab/sw"


@dataclass(frozen=True)
class VoiceSlicePlan:
    """One router, one PoE switch and one phone per named access VLAN.

    `voice_vlan_withheld` keeps the voice VLAN out of the initial access batch,
    so signalling it becomes a separate, later event.  `unprepared_phone` is
    the 1-based phone whose port that batch leaves out altogether.
    """

    token: str
    router_model: str
    switch_model: str
    phone_model: str
    phone_access_vlans: tuple[int, ...]
    voice_vlan_withheld: bool = False
    unprepared_phone: int | None = None

    @property
    def router_name(self) -> str:
        """Return the router's reserved name."""
        return self._name("R")

    @property
    def switch_name(self) -> str:
        """Return the switch's reserved name."""
        return self._name("SW")

    @property
    def phone_count(self) -> int:
        """Return how many phones the slice builds."""
        return len(self.phone_access_vlans)

    @property
    def phone_ports(self) -> tuple[str, ...]:
        """Return the phone-facing switch ports, in phone order."""
        return tuple(
            f"FastEthernet0/{position}" for position in range(1, self.phone_count + 1)
        )

    @property
    def phone_names(self) -> tuple[str, ...]:
        """Return the phones' reserved names, in phone order."""
        return tuple(
            self._phone_name(position) for position in range(1, self.phone_count + 1)
        )

    def _name(self, suffix: str) -> str:
        return f"{POSITIVE_VOICE_PREFIX}{self.token}_{suffix}"

    def _phone_name(self, position: int) -> str:
        return self._name(f"P{position}")

    @staticmethod
    def extension(position: int) -> str:
        """Return a 1-based phone's extension, or "" when none is planned."""
        return EXTENSIONS[position - 1] if position <= len(EXTENSIONS) else ""

    def router(self) -> DevicePlan:
        """Plan the router."""
        return DevicePlan(
            id=_ROUTER_ID,
            name=self.router_name,
            model=self.router_model,
            category="",
            x=9000,
            y=9000,
        )

    def switch(self) -> DevicePlan:
        """Plan the PoE switch."""
        return DevicePlan(
            id=_SWITCH_ID,
            name=self.switch_name,
            model=self.switch_model,
            category="",
            x=9000,
            y=9400,
        )

    def phones(self) -> tuple[DevicePlan, ...]:
        """Plan every phone."""
        return tuple(
            DevicePlan(
                id=f"voiceab/p{position}",
                name=self._phone_name(position),
                model=self.phone_model,
                category="",
                x=8800 + 300 * position,
                y=9800,
            )
            for position in range(1, self.phone_count + 1)
        )

    def links(self) -> tuple[LinkPlan, ...]:
        """Plan the uplink first, then one link per phone."""
        uplink = LinkPlan(
            device_a=self.router_name,
            port_a=ROUTER_UPLINK_INTERFACE,
            device_b=self.switch_name,
            port_b=SWITCH_UPLINK_INTERFACE,
            cable="straight",
        )
        return (
            uplink,
            *(
                LinkPlan(
                    device_a=self.switch_name,
                    port_a=port,
                    device_b=self._phone_name(position),
                    port_b=PHONE_LINK_PORT,
                    cable="straight",
                )
                for position, port in enumerate(self.phone_ports, start=1)
            ),
        )

    def configuration_actions(self) -> list:
        """Build the initial network batch: L2, then L3, then the voice pool."""
        return [
            *self._layer_two_definitions(),
            *self._initial_access_ports(),
            *self._router_services(),
        ]

    def _layer_two_definitions(self) -> list:
        switch: dict[str, Any] = {
            "device_id": _SWITCH_ID,
            "device_name": self.switch_name,
            "site_id": _SITE_ID,
        }
        return [
            CreateVlan(
                id="voiceab/vlan/data",
                phase=ConfigurationPhase.L2_DEFINITIONS,
                vlan_id=DATA_VLAN_ID,
                name="VOICEAB_DATA",
                **switch,
            ),
            CreateVlan(
                id="voiceab/vlan/voice",
                phase=ConfigurationPhase.L2_DEFINITIONS,
                vlan_id=VOICE_VLAN_ID,
                name="VOICEAB_VOICE",
                **switch,
            ),
            ConfigureTrunk(
                id="voiceab/trunk/uplink",
                phase=ConfigurationPhase.L2_INTERFACES,
                interface=SWITCH_UPLINK_INTERFACE,
                allowed_vlans=[DATA_VLAN_ID, VOICE_VLAN_ID],
                native_vlan_id=TRUNK_NATIVE_VLAN_ID,
                **switch,
            ),
        ]

    def _initial_access_ports(self) -> list:
        # A 7960 creates its voice SVI when its access port SIGNALS a voice
        # VLAN, so signalling it in this batch would start the phone's one DHCP
        # attempt before the foundation it needs had been verified -- which is
        # the confound the withholding experiments exist to remove.
        voice_vlan_id = None if self.voice_vlan_withheld else VOICE_VLAN_ID
        return [
            self._access_port(
                f"voiceab/access/{position}", position, interface, voice_vlan_id
            )
            for position, interface in enumerate(self.phone_ports, start=1)
            if position != self.unprepared_phone
        ]

    def _access_port(
        self, action_id: str, position: int, interface: str, voice_vlan_id: int | None
    ) -> ConfigureAccessPort:
        return ConfigureAccessPort(
            id=action_id,
            phase=ConfigurationPhase.L2_INTERFACES,
            device_id=_SWITCH_ID,
            device_name=self.switch_name,
            site_id=_SITE_ID,
            interface=interface,
            data_vlan_id=self.phone_access_vlans[position - 1],
            voice_vlan_id=voice_vlan_id,
        )

    def _router_services(self) -> list:
        router: dict[str, Any] = {
            "device_id": _ROUTER_ID,
            "device_name": self.router_name,
            "site_id": _SITE_ID,
        }
        return [
            ConfigureSubinterface(
                id="voiceab/sub/data",
                phase=ConfigurationPhase.L3_INTERFACES,
                parent_interface=ROUTER_UPLINK_INTERFACE,
                vlan_id=DATA_VLAN_ID,
                ipv4=DATA_GATEWAY,
                prefix=VOICE_PREFIX,
                netmask=VOICE_NETMASK,
                segment_id="voiceab/seg/data",
                **router,
            ),
            ConfigureSubinterface(
                id="voiceab/sub/voice",
                phase=ConfigurationPhase.L3_INTERFACES,
                parent_interface=ROUTER_UPLINK_INTERFACE,
                vlan_id=VOICE_VLAN_ID,
                ipv4=VOICE_GATEWAY,
                prefix=VOICE_PREFIX,
                netmask=VOICE_NETMASK,
                segment_id="voiceab/seg/voice",
                **router,
            ),
            ConfigureDhcpPool(
                id="voiceab/pool/voice",
                phase=ConfigurationPhase.SERVICES,
                pool_name=VOICE_POOL_NAME,
                segment_id="voiceab/seg/voice",
                network=VOICE_NETWORK,
                prefix=VOICE_PREFIX,
                netmask=VOICE_NETMASK,
                gateway=VOICE_GATEWAY,
                excluded_ranges=[AddressRange(start=VOICE_GATEWAY, end="10.93.0.9")],
                lease_start=VOICE_LEASE_START,
                lease_end=VOICE_LEASE_END,
                **router,
            ),
        ]

    def voice_signal_actions(self, ports: tuple[str, ...]) -> list:
        """Build the causal clock boundary: the voice VLAN on the named ports.

        Nothing else rides in this batch.  A pool or a subinterface here would
        cross the boundary with it and the measurement would no longer be of
        one event.
        """
        return [
            self._access_port(
                f"voiceab/access/voice/{position}", position, interface, VOICE_VLAN_ID
            )
            for position, interface in enumerate(self.phone_ports, start=1)
            if interface in ports
        ]

    def call_control_actions(self) -> list:
        """Build the voice bootstrap batch, from option 150 to the CNF files."""
        common: dict[str, Any] = {
            "call_control_id": CALL_CONTROL_ID,
            "host_device_id": _ROUTER_ID,
            "host_device_name": self.router_name,
            "host_model": self.router_model,
            "site_id": _SITE_ID,
        }
        extensions = EXTENSIONS[: self.phone_count]
        return [
            # Option 150 is a DHCP-pool attribute, so it is named against the
            # pool the configuration stage already created.
            ConfigureVoiceDhcpOption(
                id="voiceab/option150",
                phase=VoicePhase.CALL_CONTROL,
                required_capability=VoiceCapabilityDimension.VOICE_DHCP_OPTIONS,
                pool_name=VOICE_POOL_NAME,
                tftp_address=VOICE_GATEWAY,
                source_configuration_action_id="voiceab/sub/voice",
                **common,
            ),
            ConfigureCallControlSource(
                id="voiceab/cme/source",
                phase=VoicePhase.CALL_CONTROL,
                required_capability=VoiceCapabilityDimension.CALL_CONTROL_CONFIG,
                source_address=VOICE_GATEWAY,
                signaling_port=2000,
                source_configuration_action_id="voiceab/sub/voice",
                **common,
            ),
            EnableCallControl(
                id="voiceab/cme/enable",
                phase=VoicePhase.CALL_CONTROL,
                required_capability=VoiceCapabilityDimension.CALL_CONTROL_CONFIG,
                max_phones=self.phone_count,
                max_extensions=self.phone_count,
                **common,
            ),
            *(
                CreateExtension(
                    id=f"voiceab/cme/ext/{extension}",
                    phase=VoicePhase.EXTENSIONS,
                    required_capability=(
                        VoiceCapabilityDimension.PHONE_EXTENSION_CONFIG
                    ),
                    extension=extension,
                    directory_index=position,
                    **common,
                )
                for position, extension in enumerate(extensions, start=1)
            ),
            *(
                BindPhoneToExtension(
                    id=bind_action_id(extension),
                    phase=VoicePhase.PHONE_BINDINGS,
                    required_capability=(
                        VoiceCapabilityDimension.PHONE_EXTENSION_CONFIG
                    ),
                    phone_id=f"voiceab/p{position}",
                    physical_device_name=self._phone_name(position),
                    phone_model=self.phone_model,
                    extension=extension,
                    directory_index=position,
                    **common,
                )
                for position, extension in enumerate(extensions, start=1)
            ),
            GeneratePhoneConfigurationFiles(
                id="voiceab/cme/cnf",
                phase=VoicePhase.PHONE_BOOTSTRAP,
                required_capability=VoiceCapabilityDimension.TFTP_PHONE_BOOTSTRAP,
                **common,
            ),
        ]

    def edge_port_actions(self, ports: tuple[str, ...]) -> list:
        """Build one typed edge action per named port.  No new primitive.

        No global `ConfigureSpanningTree` accompanies these.  The 3560 already
        runs PVST+ by default, so one would change a second variable -- mode
        and priority -- in an experiment whose whole value is that it changes
        one.  `depends_on` stays empty for the same kind of reason: this slice
        calls the typed runtime directly, exactly as it does for configuration
        and voice, and nothing here reorders an applicator that is not running.

        `id` numbers the actions of this batch; the source follows the port's
        own place in the plan, so an intervention on the second port alone
        still names the access action that configured that port.  A port the
        plan never configured has no such action and raises `ValueError`.
        """
        return [
            ConfigureStpEdgePort(
                id=f"voiceab/stp/edge/{index}",
                phase=ControlPlanePhase.L2_RESILIENCY,
                device_id=_SWITCH_ID,
                device_name=self.switch_name,
                model=self.switch_model,
                site_id=_SITE_ID,
                required_capability=ControlPlaneCapabilityDimension.STP_EDGE_CONFIG,
                interface=interface,
                portfast=True,
                bpduguard=False,
                source_access_action_id=(
                    f"voiceab/access/{self.phone_ports.index(interface) + 1}"
                ),
            )
            for index, interface in enumerate(ports, start=1)
        ]

    def registration_expectations(self) -> list[VoiceVerificationExpectation]:
        """Name each phone in the production registration runtime's contract.

        `observe_registrations` reads more of an expectation than its id:
        `endpoint_device_name` is the phone whose own SVI the runtime
        interrogates for the address, independently of what the call control
        remembers.  An expectation that omits that field makes every phone
        report no address -- which is precisely the CP-SCALE signature this A/B
        exists to tell apart from a real one.
        """
        return [
            VoiceVerificationExpectation(
                id=f"voiceab/reg/{position}",
                kind=VoiceVerificationKind.PHONE_REGISTRATION,
                phone_id=f"voiceab/p{position}",
                extension=self.extension(position),
                call_control_id=CALL_CONTROL_ID,
                action_id=bind_action_id(self.extension(position)),
                endpoint_device_name=self._phone_name(position),
                endpoint_interface=PHONE_ADDRESSING_INTERFACE,
            )
            for position in range(1, self.phone_count + 1)
        ]
