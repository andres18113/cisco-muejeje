"""Decide what one switch-port object reading establishes about an access port."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

from ...domain.enterprise.models.configuration import VerificationExpectation
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    FieldVerificationStatus,
)
from ...shared.utils import same_interface_name

ReadableT = TypeVar("ReadableT")

#: `SwitchPort.getAdminOpMode()` for `switchport mode access`. MEASURED, not
#: assumed: live qualification on PT `9.0.1.0858` / `2950T-24`, three ports in
#: one pass, each code corroborated by the independent IOS reading
#: `show interfaces <if> switchport` of that same session.
#:
#: The CODE is measured, not a name. A code outside this table is not an
#: unknown mode that may be treated as non-access: nobody measured it, so the
#: field is UNOBSERVABLE.
#:
#: `isAccessPort()` exists on the same object and does NOT serve here: it
#: returns True for both `static access` and `dynamic desirable`. Using it as
#: the mode's gate would turn an unconfigured port into a verified access port.
ADMIN_OP_MODE_ACCESS = 3
MEASURED_ADMIN_OP_MODES = {
    0: "dynamic desirable",
    2: "trunk",
    ADMIN_OP_MODE_ACCESS: "static access",
}

_REQUIRED_KEYS = ("owner_device_name", "interface", "admin_op_mode", "access_vlan")


@dataclass(frozen=True)
class AccessPortDecision:
    """The independent fields of one port reading and what they add up to."""

    status: ActionExecutionStatus
    fields: dict[str, FieldVerificationStatus]
    message: str


@dataclass(frozen=True)
class AccessPortClaim:
    """What one expectation says about one switch port."""

    device_name: str
    interface: str
    vlan_id: int
    voice_vlan_id: Any = None

    @classmethod
    def of(cls, expectation: VerificationExpectation) -> AccessPortClaim:
        """Read the claim before any dispatch, so a malformed one sends nothing."""
        expected: Mapping[str, Any] = expectation.expected
        return cls(
            device_name=expectation.device_name,
            interface=str(expected["interface"]),
            vlan_id=int(expected["vlan_id"]),
            voice_vlan_id=expected.get("voice_vlan_id"),
        )


def access_port_read_js(claim: AccessPortClaim) -> str:
    """Render the read of one named port, with the voice getter only if claimed.

    `getVoipVlanId` is the getter measured on this build: it is a function on
    the physical ports of a PT 9.0.1.0858 switch and undefined on an SVI or an
    access point's port.
    """
    return "".join(
        (
            "try{var __d=ipc.network().getDevice(",
            json.dumps(claim.device_name),
            ");",
            "if(!__d){reportResult(JSON.stringify({device_found:false,port_found:false}));}",
            "else{var __p=(typeof __d.getPort===",
            json.dumps("function"),
            ")?__d.getPort(",
            json.dumps(claim.interface),
            "):null;",
            "if(!__p){reportResult(JSON.stringify({device_found:true,port_found:false}));}",
            "else{var __r={device_found:true,port_found:true,complete:true};",
            "try{__r.owner_device_name=String(__p.getOwnerDevice().getName());}catch(__oe){__r.complete=false;}",
            "try{__r.interface=String(__p.getName());}catch(__ne){__r.complete=false;}",
            "try{__r.admin_op_mode=__p.getAdminOpMode();}catch(__me){__r.complete=false;}",
            "try{__r.access_vlan=__p.getAccessVlan();}catch(__ve){__r.complete=false;}",
            # The voice getter's error is kept apart and does NOT lower
            # `complete`: a port without that getter does not invalidate what
            # the other four did establish.
            (
                "try{__r.voice_vlan=__p.getVoipVlanId();}"
                "catch(__vve){__r.voice_vlan_error=String(__vve);}"
                if claim.voice_vlan_id is not None
                else ""
            ),
            "reportResult(JSON.stringify(__r));}}}",
            "catch(__e){reportResult(",
            json.dumps("ERROR:"),
            "+__e);}",
        )
    )


def switchport_mode_field(value: object) -> FieldVerificationStatus:
    """Let a measured code decide; one that nobody measured claims nothing."""
    if not isinstance(value, int) or isinstance(value, bool):
        return FieldVerificationStatus.UNOBSERVABLE
    if value == ADMIN_OP_MODE_ACCESS:
        return FieldVerificationStatus.VERIFIED
    if value in MEASURED_ADMIN_OP_MODES:
        return FieldVerificationStatus.FAILED
    return FieldVerificationStatus.UNOBSERVABLE


def field_status(
    value: object,
    read: Callable[[object], ReadableT | None],
    matches: Callable[[ReadableT], bool],
) -> FieldVerificationStatus:
    """Contradict only a readable value; absent or unreadable is unobservable.

    `getAccessVlan()` comes back unwrapped, so a return that `JSON.stringify`
    renders as `"742"` or `{}` reaches this point without establishing
    anything. `read` returns the normalized value, or None when its type is not
    the one the getter promises.
    """
    readable = None if value is None else read(value)
    if readable is None:
        return FieldVerificationStatus.UNOBSERVABLE
    return (
        FieldVerificationStatus.VERIFIED
        if matches(readable)
        else FieldVerificationStatus.FAILED
    )


def as_text(value: object) -> str | None:
    """Read only a non-empty string as a name."""
    return value if isinstance(value, str) and value else None


def as_vlan_id(value: object) -> int | None:
    """Read only an integer-valued number as a VLAN id."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _voice_vlan_evidence(observation: Mapping[str, Any], expected: int) -> str:
    """Describe the voice evidence in a typed and bounded form.

    A readable number is kept to diagnose a contradiction. A getter error or a
    structured value contributes only its class of evidence; neither the error
    nor the object Packet Tracer returned is ever interpolated.
    """
    if "voice_vlan" not in observation:
        observed = (
            "getter unavailable" if "voice_vlan_error" in observation else "unavailable"
        )
    else:
        raw = observation["voice_vlan"]
        readable = as_vlan_id(raw)
        observed = (
            f"observed {readable}"
            if readable is not None
            else f"unreadable {type(raw).__name__[:32]}"
        )
    return f" Voice VLAN evidence: {observed} (expected {expected})."


def decide_access_port(
    claim: AccessPortClaim, observation: Mapping[str, Any]
) -> AccessPortDecision:
    """Decide each field on its own evidence, then the whole.

    A partial observation never verifies the whole: `vlan_id` VERIFIED beside
    `voice_vlan_id` UNOBSERVABLE is a valid, narrower result. Complete means
    that no getter failed AND that every contracted key is present, because a
    getter returning `undefined` raises nothing and `JSON.stringify` only
    drops its key.
    """
    voice = claim.voice_vlan_id
    complete = observation.get("complete") is True and all(
        key in observation
        for key in (*_REQUIRED_KEYS, *(("voice_vlan",) if voice is not None else ()))
    )
    fields = {
        "device_identity": field_status(
            observation.get("owner_device_name"),
            as_text,
            lambda value: value == claim.device_name,
        ),
        "interface": field_status(
            observation.get("interface"),
            as_text,
            lambda value: same_interface_name(value, claim.interface),
        ),
        "switchport_mode": switchport_mode_field(observation.get("admin_op_mode")),
        "vlan_id": field_status(
            observation.get("access_vlan"),
            as_vlan_id,
            lambda value: value == claim.vlan_id,
        ),
    }
    if voice is not None:
        fields["voice_vlan_id"] = field_status(
            observation.get("voice_vlan"),
            as_vlan_id,
            lambda value: value == int(voice),
        )
    statuses = set(fields.values())
    if FieldVerificationStatus.FAILED in statuses:
        status = ActionExecutionStatus.FAILED
    elif statuses == {FieldVerificationStatus.VERIFIED} and complete:
        status = ActionExecutionStatus.VERIFIED
    else:
        status = ActionExecutionStatus.PARTIAL
    message = ""
    if status is not ActionExecutionStatus.VERIFIED:
        message = "The access-port observation did not establish every field."
        if voice is not None:
            message += _voice_vlan_evidence(observation, int(voice))
    return AccessPortDecision(status, fields, message)
