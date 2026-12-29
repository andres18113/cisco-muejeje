"""Decide what one endpoint address reading establishes about its plan."""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    FieldVerificationStatus,
)
from ...domain.enterprise.models.forwarding import ForwardingAddressObservation


def ipv4_matches(expected: Mapping[str, Any], value: str) -> bool:
    """Match a static address exactly and a leased one by usable network."""
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if expected.get("mode") == "static":
        return value == expected.get("ipv4")
    try:
        network = ipaddress.ip_network(
            f"{expected.get('network')}/{expected.get('prefix')}",
            strict=True,
        )
    except ValueError:
        return False
    return address in network and address not in {
        network.network_address,
        network.broadcast_address,
    }


def netmask_matches(expected: Mapping[str, Any], value: str) -> bool:
    """Require the planned mask as it was written."""
    return value == str(expected.get("netmask") or "")


def endpoint_address_matches(
    expected: Mapping[str, Any], facts: Mapping[str, object]
) -> bool:
    """Whether one reading shows both the planned address and mask."""
    return ipv4_matches(expected, str(facts.get("ipv4") or "")) and netmask_matches(
        expected, str(facts.get("netmask") or "")
    )


def endpoint_facts(read: ForwardingAddressObservation) -> dict[str, object]:
    """Name the facts one structured read establishes, and nothing more."""
    return {
        "device_found": read.device_found,
        "port_found": read.port_found,
        "address_channel": read.address_channel,
        "interface": read.interface,
        "ipv4": read.ipv4,
        "netmask": read.netmask,
        "fresh_evidence": read.fresh_evidence,
        "failure_reason": read.failure_reason,
    }


@dataclass
class EndpointAddressHistory:
    """Keep the last reading and one transition per change of its facts.

    The caller counts a round before it reads, so a read that raised still has
    a round and leaves the previous reading in place.
    """

    sample_round: int = 0
    last: dict[str, object] = field(default_factory=dict)
    transitions: list[dict[str, object]] = field(default_factory=list)

    def record(self, facts: dict[str, object]) -> None:
        """Keep the current round's reading in the order it was taken."""
        if facts != self.last:
            self.transitions.append({"sample_round": self.sample_round, **facts})
        self.last = facts


def decide_endpoint_addressing(
    expected: Mapping[str, Any], facts: Mapping[str, object], *, converged: bool
) -> tuple[ActionExecutionStatus, dict[str, FieldVerificationStatus]]:
    """Decide address and mask; gateway and DNS have no getter to observe.

    PT 9.0.1 evidence confirms only IP and mask getters. The two unread fields
    stay UNOBSERVABLE, so a matching address is PARTIAL and never VERIFIED.
    """
    ipv4_ok = ipv4_matches(expected, str(facts.get("ipv4") or ""))
    mask_ok = netmask_matches(expected, str(facts.get("netmask") or ""))
    fields = {
        "ipv4": (
            FieldVerificationStatus.VERIFIED
            if ipv4_ok
            else FieldVerificationStatus.FAILED
        ),
        "netmask": (
            FieldVerificationStatus.VERIFIED
            if mask_ok
            else FieldVerificationStatus.FAILED
        ),
        "gateway": FieldVerificationStatus.UNOBSERVABLE,
        "dns": FieldVerificationStatus.UNOBSERVABLE,
    }
    status = (
        ActionExecutionStatus.PARTIAL
        if converged and ipv4_ok and mask_ok
        else ActionExecutionStatus.FAILED
    )
    return status, fields
