"""The foundation both sides of the positive Voice A/B share, read and judged.

Four read-only surfaces -- the switch trunk, the router's interfaces, its DHCP
pool and the call-control table -- become one `PositiveVoiceFoundation`.  The
observer reads and waits; it holds no mutation surface.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Generic, Protocol, TypeVar

from ...shared.utils import same_interface_name
from .positive_voice_evidence import (
    CONTRADICTED,
    GATE_TIMEOUT,
    NOT_AVAILABLE,
    NOT_ESTABLISHED,
    OBSERVATION,
    STP_READ_AUTHORITATIVE,
    UNOBSERVABLE,
    VERIFIED,
    LifecycleJournal,
    flag_status,
    worst_status,
)
from .positive_voice_plan import (
    ROUTER_VOICE_SUBINTERFACE,
    SWITCH_UPLINK_INTERFACE,
    TRUNK_NATIVE_VLAN_ID,
    VOICE_GATEWAY,
    VOICE_LEASE_END,
    VOICE_LEASE_START,
    VOICE_POOL_NAME,
    VOICE_VLAN_ID,
)
from .positive_voice_stp import WaitBound


@dataclass(frozen=True)
class PositiveVoiceFoundation:
    """What the slice READ about the foundation both sides of the A/B share.

    Every field is a fact about a read, never a substitute for one.  The three
    trunk VLAN dimensions stay apart because IOS prints them as three separate
    sections and they mean three different things: a VLAN may be permitted on a
    trunk, active on it, and still not forwarding.  The router side stays apart
    for the same reason -- a subinterface that exists, one that carries the
    intended address, and one whose line is up are three answers.

    `NOT_AVAILABLE` is not a fourth status: it says no governed read on this
    build reaches that dimension at all, which is a property of the observer.
    """

    trunk_operational: str = UNOBSERVABLE
    trunk_allowed_voice: str = UNOBSERVABLE
    trunk_active_voice: str = UNOBSERVABLE
    trunk_forwarding_voice: str = UNOBSERVABLE
    trunk_native: str = UNOBSERVABLE
    #: Exact values from the same ``show interfaces trunk`` row and its three
    #: IOS sections.  Verdicts answer membership of VLAN 930; these fields keep
    #: the measured sets so VLAN 931 or an empty section does not disappear.
    trunk_interface: str = ""
    trunk_status: str = ""
    #: The native VLAN as read, kept beside its verdict.  Reported, never
    #: gating: VLAN 930 crosses this trunk tagged, so the native VLAN cannot
    #: explain a voice failure and must not be allowed to mask one.
    trunk_native_vlan: int | None = None
    trunk_allowed_vlans: tuple[int, ...] | None = None
    trunk_active_vlans: tuple[int, ...] | None = None
    trunk_forwarding_vlans: tuple[int, ...] | None = None
    trunk_read_authority: str = UNOBSERVABLE
    trunk_executed: str = UNOBSERVABLE
    trunk_fresh: str = UNOBSERVABLE
    trunk_complete: str = UNOBSERVABLE
    trunk_identity_provenance: str = ""
    trunk_failure_reason: str = ""
    router_subinterface_present: str = UNOBSERVABLE
    router_subinterface_ipv4: str = UNOBSERVABLE
    router_subinterface_state: str = UNOBSERVABLE
    #: The raw `status/protocol` pair, so a CONTRADICTED line says which one.
    router_subinterface_state_detail: str = ""
    #: The measured global pool table exposes these three dimensions. They stay
    #: independent because presence does not prove the intended range and a
    #: matching range does not prove that any address remains available.
    dhcp_pool_existence: str = UNOBSERVABLE
    dhcp_pool_range: str = UNOBSERVABLE
    dhcp_pool_available_space: str = UNOBSERVABLE
    dhcp_pool_name: str = ""
    dhcp_pool_range_start: str = ""
    dhcp_pool_range_end: str = ""
    dhcp_pool_total_addresses: int | None = None
    dhcp_pool_leased_addresses: int | None = None
    dhcp_pool_excluded_address_count: int | None = None
    dhcp_pool_available_addresses: int | None = None
    #: The table reports only an excluded COUNT. It does not reveal the
    #: configured default-router or excluded ranges, so neither is verified.
    dhcp_pool_default_router: str = NOT_AVAILABLE
    dhcp_pool_exclusions: str = NOT_AVAILABLE
    option150: str = NOT_AVAILABLE
    #: `show telephony-service` does not exist on this build, so the call
    #: control foundation is observed through the one table PT does publish.
    telephony_service: str = NOT_AVAILABLE
    call_control_table: str = UNOBSERVABLE
    call_control_ephone_rows: int | None = None
    #: A late sample retains its measurements but cannot authorize a signal.
    deadline_exceeded: bool = False

    @property
    def dhcp_pool_table_readback(self) -> str:
        """The worst of ONLY the three dimensions `show ip dhcp pool` prints.

        This is not "the DHCP pool is configured correctly".  The measured
        table carries no default-router, no excluded RANGES (only a count) and
        no option 150, so VERIFIED here means the pool exists, its range covers
        the intended lease window and addresses remain -- and nothing more.
        """
        return worst_status(
            self.dhcp_pool_existence,
            self.dhcp_pool_range,
            self.dhcp_pool_available_space,
        )

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "trunk_operational": self.trunk_operational,
            "trunk_allowed_voice": self.trunk_allowed_voice,
            "trunk_active_voice": self.trunk_active_voice,
            "trunk_forwarding_voice": self.trunk_forwarding_voice,
            "trunk_native": self.trunk_native,
            "trunk_interface": self.trunk_interface,
            "trunk_status": self.trunk_status,
            "trunk_native_vlan": self.trunk_native_vlan,
            "trunk_allowed_vlans": (
                list(self.trunk_allowed_vlans)
                if self.trunk_allowed_vlans is not None
                else None
            ),
            "trunk_active_vlans": (
                list(self.trunk_active_vlans)
                if self.trunk_active_vlans is not None
                else None
            ),
            "trunk_forwarding_vlans": (
                list(self.trunk_forwarding_vlans)
                if self.trunk_forwarding_vlans is not None
                else None
            ),
            "trunk_read_authority": self.trunk_read_authority,
            "trunk_executed": self.trunk_executed,
            "trunk_fresh": self.trunk_fresh,
            "trunk_complete": self.trunk_complete,
            "trunk_identity_provenance": self.trunk_identity_provenance,
            "trunk_failure_reason": self.trunk_failure_reason,
            "router_subinterface_present": self.router_subinterface_present,
            "router_subinterface_ipv4": self.router_subinterface_ipv4,
            "router_subinterface_state": self.router_subinterface_state,
            "router_subinterface_state_detail": self.router_subinterface_state_detail,
            "dhcp_pool_existence": self.dhcp_pool_existence,
            "dhcp_pool_range": self.dhcp_pool_range,
            "dhcp_pool_available_space": self.dhcp_pool_available_space,
            "dhcp_pool_table_readback": self.dhcp_pool_table_readback,
            "dhcp_pool_name": self.dhcp_pool_name,
            "dhcp_pool_range_start": self.dhcp_pool_range_start,
            "dhcp_pool_range_end": self.dhcp_pool_range_end,
            "dhcp_pool_total_addresses": self.dhcp_pool_total_addresses,
            "dhcp_pool_leased_addresses": self.dhcp_pool_leased_addresses,
            "dhcp_pool_excluded_address_count": (self.dhcp_pool_excluded_address_count),
            "dhcp_pool_available_addresses": self.dhcp_pool_available_addresses,
            "dhcp_pool_default_router": self.dhcp_pool_default_router,
            "dhcp_pool_exclusions": self.dhcp_pool_exclusions,
            "option150": self.option150,
            "telephony_service": self.telephony_service,
            "call_control_table": self.call_control_table,
            "call_control_ephone_rows": self.call_control_ephone_rows,
            **({"deadline_exceeded": True} if self.deadline_exceeded else {}),
        }


@dataclass(frozen=True)
class BootstrapFoundationTransition:
    """One state change in the bounded wait that follows the voice bootstrap."""

    sample: int = 0
    elapsed_ms: int = 0
    status: str = UNOBSERVABLE
    failure_dimensions: tuple[str, ...] = ()

    @property
    def state_signature(self) -> tuple:
        """Return the fields that make two samples the same state."""
        return self.status, self.failure_dimensions

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "sample": self.sample,
            "elapsed_ms": self.elapsed_ms,
            "status": self.status,
            "failure_dimensions": list(self.failure_dimensions),
        }


@dataclass(frozen=True)
class BootstrapFoundationWait:
    """How the bounded post-bootstrap foundation wait ended."""

    status: str = UNOBSERVABLE
    samples: int = 0
    duration_ms: int = 0
    first_verified_ms: int | None = None
    terminal_failure_dimensions: tuple[str, ...] = ()
    transitions: tuple[BootstrapFoundationTransition, ...] = ()

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "status": self.status,
            "samples": self.samples,
            "duration_ms": self.duration_ms,
            "first_verified_ms": self.first_verified_ms,
            "terminal_failure_dimensions": list(self.terminal_failure_dimensions),
            "transitions": [item.as_evidence() for item in self.transitions],
        }


@dataclass(frozen=True)
class SharedFoundationTransition:
    """One meaningful state change in the bounded pre-signal wait.

    Repeated identical samples are collapsed, while ``sample`` and
    ``elapsed_ms`` retain when each new state was first seen.  Exact trunk
    forwarding sets travel with the classification because an empty IOS
    section and an unread section are materially different evidence.
    """

    sample: int = 0
    elapsed_ms: int = 0
    status: str = UNOBSERVABLE
    failure_dimensions: tuple[str, ...] = ()
    trunk_forwarding_voice: str = UNOBSERVABLE
    trunk_forwarding_vlans: tuple[int, ...] | None = None
    trunk_read_authority: str = UNOBSERVABLE

    @property
    def state_signature(self) -> tuple:
        """Return the fields that make two samples the same state."""
        return (
            self.status,
            self.failure_dimensions,
            self.trunk_forwarding_voice,
            self.trunk_forwarding_vlans,
            self.trunk_read_authority,
        )

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "sample": self.sample,
            "elapsed_ms": self.elapsed_ms,
            "status": self.status,
            "failure_dimensions": list(self.failure_dimensions),
            "trunk_forwarding_voice": self.trunk_forwarding_voice,
            "trunk_forwarding_vlans": (
                list(self.trunk_forwarding_vlans)
                if self.trunk_forwarding_vlans is not None
                else None
            ),
            "trunk_read_authority": self.trunk_read_authority,
        }


@dataclass(frozen=True)
class SharedFoundationWait:
    """Bounded authority for mutation before either phone sees VLAN930."""

    status: str = UNOBSERVABLE
    terminal_foundation_status: str = UNOBSERVABLE
    samples: int = 0
    duration_ms: int = 0
    first_verified_ms: int | None = None
    terminal_read_authority: str = UNOBSERVABLE
    terminal_failure_dimensions: tuple[str, ...] = ()
    terminal_failure_reason: str = ""
    transitions: tuple[SharedFoundationTransition, ...] = ()

    @property
    def trunk_forwarding_transition(self) -> str:
        """Return the not-forwarding to forwarding change, if it was read."""
        observed_not_forwarding = False
        for item in self.transitions:
            if item.trunk_forwarding_voice == CONTRADICTED:
                observed_not_forwarding = True
            elif observed_not_forwarding and item.trunk_forwarding_voice == VERIFIED:
                return "NOT_FORWARDING -> FORWARDING"
        return NOT_ESTABLISHED

    @property
    def trunk_forwarding_convergence(self) -> str:
        """Return whether the trunk change was directly observed."""
        return (
            "DIRECTLY_OBSERVED"
            if self.trunk_forwarding_transition == "NOT_FORWARDING -> FORWARDING"
            else NOT_ESTABLISHED
        )

    def as_evidence(self) -> dict:
        """Return the retained evidence shape for this record."""
        return {
            "status": self.status,
            "terminal_foundation_status": self.terminal_foundation_status,
            "samples": self.samples,
            "duration_ms": self.duration_ms,
            "first_verified_ms": self.first_verified_ms,
            "terminal_read_authority": self.terminal_read_authority,
            "terminal_failure_dimensions": list(self.terminal_failure_dimensions),
            "terminal_failure_reason": self.terminal_failure_reason,
            "transitions": [item.as_evidence() for item in self.transitions],
            "trunk_forwarding_transition": (self.trunk_forwarding_transition),
            "trunk_forwarding_convergence": (self.trunk_forwarding_convergence),
        }


class VoiceFoundationConfigurationRuntime(Protocol):
    """OPTIONAL read-only extension of `VoiceConfigurationRuntime`.

    Separate on purpose: a runtime that does not publish these has not failed,
    it simply exposes no such surface, and every dimension behind it reads
    UNOBSERVABLE without an error being invented for it.
    """

    def read_trunk(self, device_name: str, interface: str):
        """Read one trunk's operational evidence."""

    def read_interface_addresses(self, device_name: str) -> list | None:
        """Read the interface address table, or None when unread."""

    def read_dhcp_pool(
        self,
        device_name: str,
        pool_name: str,
        lease_start: str,
        lease_end: str,
    ):
        """Read one DHCP pool against its intended lease window."""


class VoiceFoundationCallControlRuntime(Protocol):
    """OPTIONAL read-only extension of `VoiceCallControlRuntime`."""

    def inspect_call_control(self, device_name: str) -> dict:
        """Read the published call-control table."""


def _vlan_section(section, vlan_id: int) -> str:
    """`None` is the IOS section never printing; `()` is it printing nothing.

    Only the second is a statement about the trunk.  Collapsing them would turn
    a capture that stopped short into a VLAN that is not carried, which is the
    exact shape of finding this A/B is trying to locate honestly.
    """
    if section is None:
        return UNOBSERVABLE
    return VERIFIED if vlan_id in tuple(section) else CONTRADICTED


_SHARED_FOUNDATION_DIMENSIONS = (
    "trunk_operational",
    "trunk_allowed_voice",
    "trunk_active_voice",
    "trunk_forwarding_voice",
    "router_subinterface_present",
    "router_subinterface_ipv4",
    "router_subinterface_state",
    "dhcp_pool_table_readback",
    "call_control_table",
)


def _shared_foundation_statuses(
    foundation: PositiveVoiceFoundation,
) -> tuple[tuple[str, str], ...]:
    statuses = tuple(
        (name, str(getattr(foundation, name))) for name in _SHARED_FOUNDATION_DIMENSIONS
    )
    if foundation.deadline_exceeded:
        return (*statuses, ("sample_deadline", UNOBSERVABLE))
    return statuses


def shared_foundation_failures(
    foundation: PositiveVoiceFoundation,
) -> tuple[str, ...]:
    """Name every upstream dimension that is not VERIFIED."""
    return tuple(
        name
        for name, status in _shared_foundation_statuses(foundation)
        if status != VERIFIED
    )


def shared_foundation_status(foundation: PositiveVoiceFoundation) -> str:
    """Return the worst upstream dimension run 15 needs BEFORE VLAN930.

    Every one of these belongs to the network the phone will need the moment
    its access port signals a voice VLAN: the VLAN can cross the trunk and is
    forwarding on it, the router answers on the voice subinterface, the pool
    exists with space, and the call control answered.  Dimensions this build
    cannot read at all -- option 150, the pool's default-router and its
    excluded ranges -- are NOT_AVAILABLE and are deliberately not gated on:
    failing closed on an observer's limit would stop every run forever.
    """
    return worst_status(
        *(status for _, status in _shared_foundation_statuses(foundation))
    )


def pre_control_contrast_status(
    foundation: PositiveVoiceFoundation,
) -> str:
    """Require one authoritative not-forwarding contrast and nothing else."""
    other = worst_status(
        *(
            status
            for name, status in _shared_foundation_statuses(foundation)
            if name != "trunk_forwarding_voice"
        )
    )
    if other != VERIFIED:
        return other
    if foundation.trunk_forwarding_voice == CONTRADICTED:
        return VERIFIED
    if foundation.trunk_forwarding_voice == VERIFIED:
        return CONTRADICTED
    return UNOBSERVABLE


def network_foundation_status(
    foundation: PositiveVoiceFoundation,
) -> str:
    """Return the worst dimension that needs no forwarding VLAN and no CME."""
    return worst_status(
        *(
            status
            for name, status in _shared_foundation_statuses(foundation)
            if name not in {"trunk_forwarding_voice", "call_control_table"}
        )
    )


def bootstrap_foundation_status(
    foundation: PositiveVoiceFoundation,
) -> str:
    """Return the worst dimension the voice bootstrap must have established."""
    return worst_status(
        network_foundation_status(foundation),
        foundation.call_control_table,
    )


def bootstrap_foundation_failures(
    foundation: PositiveVoiceFoundation,
) -> tuple[str, ...]:
    """Name every post-bootstrap dimension that is not VERIFIED."""
    return tuple(
        name
        for name, status in _shared_foundation_statuses(foundation)
        if name != "trunk_forwarding_voice" and status != VERIFIED
    )


def _classify_trunk(observation) -> dict:
    """Five independent answers from ONE fresh and complete trunk read."""
    unread = {
        "trunk_operational": UNOBSERVABLE,
        "trunk_allowed_voice": UNOBSERVABLE,
        "trunk_active_voice": UNOBSERVABLE,
        "trunk_forwarding_voice": UNOBSERVABLE,
        "trunk_native": UNOBSERVABLE,
        "trunk_interface": "",
        "trunk_status": "",
        "trunk_native_vlan": None,
        "trunk_allowed_vlans": None,
        "trunk_active_vlans": None,
        "trunk_forwarding_vlans": None,
        "trunk_read_authority": UNOBSERVABLE,
        "trunk_executed": UNOBSERVABLE,
        "trunk_fresh": UNOBSERVABLE,
        "trunk_complete": UNOBSERVABLE,
        "trunk_identity_provenance": "",
        "trunk_failure_reason": "",
    }
    if observation is None:
        return unread

    executed_value = getattr(observation, "executed", None)
    fresh_value = getattr(observation, "fresh_output_observed", None)
    if fresh_value is None and hasattr(observation, "fresh_evidence"):
        fresh_value = bool(observation.fresh_evidence)
    complete_value = getattr(observation, "output_complete", None)
    identity = str(getattr(observation, "device_identity_provenance", "") or "")
    exact = {
        "trunk_interface": str(getattr(observation, "interface", "") or ""),
        "trunk_status": str(getattr(observation, "status", "") or ""),
        "trunk_native_vlan": getattr(observation, "native_vlan", None),
        "trunk_allowed_vlans": getattr(observation, "allowed_vlans", None),
        "trunk_active_vlans": getattr(observation, "active_vlans", None),
        "trunk_forwarding_vlans": getattr(
            observation,
            "forwarding_vlans",
            None,
        ),
        "trunk_executed": flag_status(executed_value),
        "trunk_fresh": flag_status(fresh_value),
        "trunk_complete": flag_status(complete_value),
        "trunk_identity_provenance": identity,
        "trunk_failure_reason": str(getattr(observation, "failure_reason", "") or "")[
            :240
        ],
    }
    unread.update(exact)
    authoritative = bool(
        executed_value is True
        and fresh_value is True
        and complete_value is True
        and identity == "confirmed_unique"
    )
    if not authoritative:
        return unread
    native = getattr(observation, "native_vlan", None)
    try:
        native_status = (
            UNOBSERVABLE
            if native is None
            else (VERIFIED if int(native) == TRUNK_NATIVE_VLAN_ID else CONTRADICTED)
        )
    except (TypeError, ValueError):
        native, native_status = None, UNOBSERVABLE
    return {
        # A fresh complete table that did not carry the uplink row states that
        # the uplink is not trunking; the row's absence IS the answer here.
        "trunk_operational": (
            VERIFIED
            if str(getattr(observation, "status", "") or "").casefold() == "trunking"
            else CONTRADICTED
        ),
        "trunk_allowed_voice": _vlan_section(
            getattr(observation, "allowed_vlans", None),
            VOICE_VLAN_ID,
        ),
        "trunk_active_voice": _vlan_section(
            getattr(observation, "active_vlans", None),
            VOICE_VLAN_ID,
        ),
        "trunk_forwarding_voice": _vlan_section(
            getattr(observation, "forwarding_vlans", None),
            VOICE_VLAN_ID,
        ),
        "trunk_native": native_status,
        **exact,
        "trunk_native_vlan": native,
        "trunk_read_authority": STP_READ_AUTHORITATIVE,
    }


def _classify_router_subinterface(rows) -> dict:
    """`None` rows mean the table was never read -- never that it was empty."""
    if rows is None:
        return {
            "router_subinterface_present": UNOBSERVABLE,
            "router_subinterface_ipv4": UNOBSERVABLE,
            "router_subinterface_state": UNOBSERVABLE,
            "router_subinterface_state_detail": "",
        }
    row = next(
        (
            item
            for item in rows
            if same_interface_name(
                str(getattr(item, "interface", "") or ""),
                ROUTER_VOICE_SUBINTERFACE,
            )
        ),
        None,
    )
    if row is None:
        # The table WAS read and the subinterface was not in it.  That is a
        # finding about the router, and it is the only way to reach one here.
        return {
            "router_subinterface_present": CONTRADICTED,
            "router_subinterface_ipv4": UNOBSERVABLE,
            "router_subinterface_state": UNOBSERVABLE,
            "router_subinterface_state_detail": "",
        }
    address = str(getattr(row, "ip_address", "") or "").strip()
    status = str(getattr(row, "status", "") or "").strip()
    protocol = str(getattr(row, "protocol", "") or "").strip()
    detail = f"{status}/{protocol}" if status or protocol else ""
    return {
        "router_subinterface_present": VERIFIED,
        # An empty address column is a column nobody read, not an interface
        # without an address; `show ip interface brief` prints `unassigned`.
        "router_subinterface_ipv4": (
            UNOBSERVABLE
            if not address
            else (VERIFIED if address == VOICE_GATEWAY else CONTRADICTED)
        ),
        "router_subinterface_state": (
            UNOBSERVABLE
            if not detail
            else (
                VERIFIED
                if status.casefold() == "up" and protocol.casefold() == "up"
                else CONTRADICTED
            )
        ),
        "router_subinterface_state_detail": detail,
    }


def _classify_dhcp_pool(observation) -> dict:
    """Map only the three dimensions the measured pool table exposes."""
    unread = {
        "dhcp_pool_existence": UNOBSERVABLE,
        "dhcp_pool_range": UNOBSERVABLE,
        "dhcp_pool_available_space": UNOBSERVABLE,
        "dhcp_pool_name": "",
        "dhcp_pool_range_start": "",
        "dhcp_pool_range_end": "",
        "dhcp_pool_total_addresses": None,
        "dhcp_pool_leased_addresses": None,
        "dhcp_pool_excluded_address_count": None,
        "dhcp_pool_available_addresses": None,
    }
    if observation is None or not (
        getattr(observation, "fresh_evidence", False)
        and getattr(observation, "output_complete", False)
        and getattr(observation, "identity_confirmed", False)
    ):
        return unread
    present = getattr(observation, "pool_present", None)
    if present is False:
        return {
            **unread,
            "dhcp_pool_existence": CONTRADICTED,
            "dhcp_pool_name": str(
                getattr(observation, "requested_pool_name", "") or ""
            ),
        }
    if present is not True:
        return unread

    range_covered = getattr(observation, "requested_range_covered", None)
    available = getattr(observation, "available_addresses", None)
    if isinstance(available, bool):
        available = None
    return {
        "dhcp_pool_existence": VERIFIED,
        "dhcp_pool_range": (
            VERIFIED
            if range_covered is True
            else CONTRADICTED
            if range_covered is False
            else UNOBSERVABLE
        ),
        "dhcp_pool_available_space": (
            VERIFIED
            if isinstance(available, int) and available > 0
            else CONTRADICTED
            if isinstance(available, int) and available == 0
            else UNOBSERVABLE
        ),
        "dhcp_pool_name": str(getattr(observation, "requested_pool_name", "") or ""),
        "dhcp_pool_range_start": str(getattr(observation, "range_start", "") or ""),
        "dhcp_pool_range_end": str(getattr(observation, "range_end", "") or ""),
        "dhcp_pool_total_addresses": getattr(
            observation,
            "total_addresses",
            None,
        ),
        "dhcp_pool_leased_addresses": getattr(
            observation,
            "leased_addresses",
            None,
        ),
        "dhcp_pool_excluded_address_count": getattr(
            observation,
            "excluded_addresses",
            None,
        ),
        "dhcp_pool_available_addresses": available,
    }


def _classify_call_control(table) -> tuple[str, int | None]:
    """Judge the one call-control surface PT 9.0.1 publishes, as a read.

    VERIFIED here says the table exists and was read whole -- the foundation
    answered.  It deliberately does NOT say a phone registered: that is a
    per-phone fact with its own field.  An empty row list is reported as a
    count, not promoted into "CME is absent": what an unregistered ephone block
    looks like on this build has not been measured.
    """
    if not isinstance(table, dict):
        return UNOBSERVABLE, None
    if not (
        table.get("executed")
        and table.get("fresh_output_observed")
        and table.get("output_complete")
    ):
        return UNOBSERVABLE, None
    rows = table.get("ephones")
    if not isinstance(rows, (list, tuple)):
        return UNOBSERVABLE, None
    return VERIFIED, len(rows)


def _optional_read(
    runtime: object, name: str, errors: list[str], label: str, *arguments: str
):
    """Call a read-only surface the runtime MAY publish.

    A runtime without it has not failed -- there is nothing to record as an
    error, and every dimension behind it simply stays unread.  A surface that
    exists and raises IS an error, and still yields nothing.
    """
    reader = getattr(runtime, name, None)
    if reader is None:
        return None
    try:
        return reader(*arguments)
    except Exception as exc:
        errors.append(f"{label}_unreadable: {exc}")
        return None


class _Transition(Protocol):
    @property
    def state_signature(self) -> tuple: ...


_TransitionT = TypeVar("_TransitionT", bound=_Transition)


@dataclass(frozen=True)
class _Convergence(Generic[_TransitionT]):
    """Where one bounded foundation wait stopped."""

    foundation: PositiveVoiceFoundation
    status: str
    samples: int
    duration_ms: int
    transitions: tuple[_TransitionT, ...]


@dataclass(frozen=True)
class FoundationObserver:
    """Read one slice's foundation, once or until it is VERIFIED.

    `configuration` and `call_control` publish the optional read-only surfaces
    described by `VoiceFoundationConfigurationRuntime` and
    `VoiceFoundationCallControlRuntime`; either may publish none of them.
    """

    configuration: object
    call_control: object
    switch_name: str
    router_name: str
    bound: WaitBound

    def read(
        self, journal: LifecycleJournal, errors: list[str], prefix: str = ""
    ) -> PositiveVoiceFoundation:
        """Read the foundation both sides of the A/B share.  Reads only."""
        return self._sample(journal, errors, prefix, deadline=None)

    def _sample(
        self,
        journal: LifecycleJournal,
        errors: list[str],
        prefix: str,
        deadline: float | None,
    ) -> PositiveVoiceFoundation:
        """Start the admitted sample and recheck time before each further read."""

        def next_read(runtime: object, name: str, label: str, *arguments: str):
            if deadline is not None and self.bound.clock() > deadline:
                return None
            return _optional_read(runtime, name, errors, label, *arguments)

        trunk = _optional_read(
            self.configuration,
            "read_trunk",
            errors,
            "switch_trunk",
            self.switch_name,
            SWITCH_UPLINK_INTERFACE,
        )
        rows = next_read(
            self.configuration,
            "read_interface_addresses",
            "router_interfaces",
            self.router_name,
        )
        pool = next_read(
            self.configuration,
            "read_dhcp_pool",
            "dhcp_pool",
            self.router_name,
            VOICE_POOL_NAME,
            VOICE_LEASE_START,
            VOICE_LEASE_END,
        )
        table = next_read(
            self.call_control,
            "inspect_call_control",
            "call_control_table",
            self.router_name,
        )

        call_control, ephone_rows = _classify_call_control(table)
        foundation = PositiveVoiceFoundation(
            call_control_table=call_control,
            call_control_ephone_rows=ephone_rows,
            **_classify_trunk(trunk),
            **_classify_router_subinterface(rows),
            **_classify_dhcp_pool(pool),
        )
        journal.record(
            prefix + "SWITCH_TRUNK_OBSERVED",
            foundation.trunk_operational != UNOBSERVABLE,
            f"{self.switch_name} {SWITCH_UPLINK_INTERFACE}",
            OBSERVATION,
        )
        journal.record(
            prefix + "ROUTER_VOICE_SUBINTERFACE_OBSERVED",
            foundation.router_subinterface_present != UNOBSERVABLE,
            ROUTER_VOICE_SUBINTERFACE,
            OBSERVATION,
        )
        journal.record(
            prefix + "DHCP_POOL_OBSERVED",
            foundation.dhcp_pool_existence != UNOBSERVABLE,
            VOICE_POOL_NAME,
            OBSERVATION,
        )
        journal.record(
            prefix + "CALL_CONTROL_TABLE_OBSERVED",
            call_control != UNOBSERVABLE,
            self.router_name,
            OBSERVATION,
        )
        return foundation

    def await_shared(
        self, journal: LifecycleJournal, errors: list[str]
    ) -> tuple[PositiveVoiceFoundation, SharedFoundationWait]:
        """Wait boundedly for the whole governed pre-signal foundation.

        There is no grace sleep and no remembered-good authorization.  Every
        sample reuses the same four existing read surfaces, and the mutation
        boundary opens only on the sample whose complete aggregate is
        VERIFIED.  Timeout retains the terminal failure dimensions and never
        signals VLAN930.
        """
        reached = self._converge(
            journal,
            errors,
            "PRE_VOICE_VLAN",
            shared_foundation_status,
            _shared_transition,
        )
        terminal = reached.foundation
        if reached.status == VERIFIED:
            return terminal, SharedFoundationWait(
                status=VERIFIED,
                terminal_foundation_status=VERIFIED,
                samples=reached.samples,
                duration_ms=reached.duration_ms,
                first_verified_ms=reached.duration_ms,
                terminal_read_authority=terminal.trunk_read_authority,
                transitions=reached.transitions,
            )
        failures = shared_foundation_failures(terminal)
        trunk_failure = any(item.startswith("trunk_") for item in failures)
        return terminal, SharedFoundationWait(
            status=GATE_TIMEOUT,
            terminal_foundation_status=reached.status,
            samples=reached.samples,
            duration_ms=reached.duration_ms,
            terminal_read_authority=(
                terminal.trunk_read_authority if trunk_failure else UNOBSERVABLE
            ),
            terminal_failure_dimensions=failures,
            terminal_failure_reason=(
                terminal.trunk_failure_reason
                if trunk_failure and terminal.trunk_failure_reason
                else ",".join(failures)
            )[:240],
            transitions=reached.transitions,
        )

    def await_bootstrap(
        self, journal: LifecycleJournal, errors: list[str]
    ) -> tuple[PositiveVoiceFoundation, BootstrapFoundationWait]:
        """Wait boundedly for the readable post-bootstrap foundation."""
        reached = self._converge(
            journal,
            errors,
            "POST_BOOTSTRAP",
            bootstrap_foundation_status,
            _bootstrap_transition,
        )
        verified = reached.status == VERIFIED
        return reached.foundation, BootstrapFoundationWait(
            status=VERIFIED if verified else GATE_TIMEOUT,
            samples=reached.samples,
            duration_ms=reached.duration_ms,
            first_verified_ms=reached.duration_ms if verified else None,
            terminal_failure_dimensions=bootstrap_foundation_failures(
                reached.foundation
            ),
            transitions=reached.transitions,
        )

    def _converge(
        self,
        journal: LifecycleJournal,
        errors: list[str],
        label: str,
        judge: Callable[[PositiveVoiceFoundation], str],
        describe: Callable[[int, int, str, PositiveVoiceFoundation], _TransitionT],
    ) -> _Convergence[_TransitionT]:
        """Sample until `judge` answers VERIFIED or the bound expires."""
        started = self.bound.clock()
        deadline = started + self.bound.timeout_seconds
        samples = 0
        transitions: list[_TransitionT] = []
        while True:
            samples += 1
            foundation = self._sample(
                journal, errors, f"{label}_SAMPLE_{samples}_", deadline
            )
            completed = self.bound.clock()
            if completed > deadline:
                # The caller also judges the returned foundation independently.
                foundation = replace(foundation, deadline_exceeded=True)
            status = judge(foundation)
            elapsed_ms = max(0, int((completed - started) * 1000))
            transition = describe(samples, elapsed_ms, status, foundation)
            if (
                not transitions
                or transitions[-1].state_signature != transition.state_signature
            ):
                transitions.append(transition)
            if status == VERIFIED or completed >= deadline:
                return _Convergence(
                    foundation, status, samples, elapsed_ms, tuple(transitions)
                )
            # The foundation takes one final sample at the deadline even
            # when the last interval is shorter than the regular cadence.
            now = self.bound.clock()
            if now < deadline:
                self.bound.sleeper(min(self.bound.interval_seconds, deadline - now))
                now = self.bound.clock()
                if now <= deadline:
                    continue
            duration_ms = max(0, int((now - started) * 1000))
            return _Convergence(
                foundation, status, samples, duration_ms, tuple(transitions)
            )


def _shared_transition(
    sample: int, elapsed_ms: int, status: str, foundation: PositiveVoiceFoundation
) -> SharedFoundationTransition:
    return SharedFoundationTransition(
        sample=sample,
        elapsed_ms=elapsed_ms,
        status=status,
        failure_dimensions=shared_foundation_failures(foundation),
        trunk_forwarding_voice=foundation.trunk_forwarding_voice,
        trunk_forwarding_vlans=foundation.trunk_forwarding_vlans,
        trunk_read_authority=foundation.trunk_read_authority,
    )


def _bootstrap_transition(
    sample: int, elapsed_ms: int, status: str, foundation: PositiveVoiceFoundation
) -> BootstrapFoundationTransition:
    return BootstrapFoundationTransition(
        sample=sample,
        elapsed_ms=elapsed_ms,
        status=status,
        failure_dimensions=bootstrap_foundation_failures(foundation),
    )
