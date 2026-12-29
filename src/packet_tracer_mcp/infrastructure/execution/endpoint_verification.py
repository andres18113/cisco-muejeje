"""Verify endpoint addressing and DHCP mode through structured getters."""

from __future__ import annotations

import json
from typing import Protocol

from ...domain.enterprise.models.configuration import VerificationExpectation
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConvergenceReport,
    FieldVerificationStatus,
    RuntimeVerification,
)
from ...domain.enterprise.models.discovery import DeviceInitializationState
from ...domain.enterprise.models.forwarding import ForwardingAddressObservation
from .endpoint_addressing_decision import (
    EndpointAddressHistory,
    decide_endpoint_addressing,
    endpoint_address_matches,
    endpoint_facts,
)
from .endpoint_dhcp_mode_observer import PacketTracerEndpointDhcpModeObserver
from .verification_outcomes import ConvergenceWait, unobservable_verification


class EndpointAddressReader(Protocol):
    """Read the address of one exact endpoint interface."""

    def observe(self, device_name: str, interface: str) -> ForwardingAddressObservation:
        """Return what the structured getters exposed."""


def verify_endpoint_addressing(
    addresses: EndpointAddressReader,
    expectation: VerificationExpectation,
    *,
    wait: ConvergenceWait,
    timeout_seconds: float,
) -> RuntimeVerification:
    """Read back the exact interface the action addressed.

    Walking the port list and taking the first one exposing `getIpAddress`
    only ever agreed with the plan by accident: on a single-port endpoint the
    addressed port IS the first port. On a 7960 (`Switch`, `PC`, logical
    `Vlan1`) or an AccessPoint-PT it is not, and the mismatch was reported as
    a contradiction -- an observation about a port nobody configured, which
    is a strictly stronger claim than the evidence supported.

    A named interface that cannot be found or cannot expose an address is
    UNOBSERVABLE, never FAILED: not having looked at the right thing is not
    the same as having looked and seen the opposite.
    """
    expected = expectation.expected
    interface = str(expected.get("interface") or "")
    if not interface:
        return unobservable_verification(
            expectation,
            message="The expectation names no addressed interface to read.",
        )
    history = EndpointAddressHistory()

    def inspect() -> dict:
        history.sample_round += 1
        facts = endpoint_facts(addresses.observe(expectation.device_name, interface))
        history.record(facts)
        return {
            "found": facts["device_found"],
            "configuration_channel": endpoint_address_matches(expected, facts),
            "failure_reason": facts["failure_reason"],
        }

    convergence = wait(inspect, timeout_seconds=timeout_seconds)
    observed = history.last
    if not observed.get("port_found"):
        return unobservable_verification(
            expectation,
            message=(
                f"{interface} was not exposed by {expectation.device_name}, so "
                "its addressing was never read."
            ),
        )
    if not observed.get("address_channel"):
        # The port exists and carries traffic; it just has no address to
        # read. An AccessPoint-PT is the measured case on build 9.0.1.0858:
        # both its ports come up powered and neither exposes `getIpAddress`,
        # because it bridges rather than hosts. Treating the empty string
        # that comes back as a wrong address states more than was seen.
        return unobservable_verification(
            expectation,
            # Distinct from a generic observability limit and from an
            # interface that was not found: this port is present, and the
            # device model has no address getter to ask. A governed ceiling
            # can admit that exact case without also admitting a missing
            # interface, which would hide a real topology error.
            evidence_method="structured_endpoint_getters_absent",
            message=(
                f"{interface} on {expectation.device_name} exposes no address "
                "channel, so nothing about its addressing was read."
            ),
        )
    status, fields = decide_endpoint_addressing(
        expected,
        observed,
        converged=(convergence.state is DeviceInitializationState.CONFIGURATION_READY),
    )
    return RuntimeVerification(
        expectation_id=expectation.id,
        status=status,
        evidence_method="structured_endpoint_getters",
        fresh_evidence=True,
        fields=fields,
        convergence=ConvergenceReport(
            attempts=convergence.attempts,
            elapsed_ms=convergence.elapsed_ms,
            final_status=status,
            last_observable_state=json.dumps(
                {
                    "found" if key == "device_found" else key: value
                    for key, value in observed.items()
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            details={
                "kind": "endpoint_addressing",
                "device_name": expectation.device_name,
                "interface": interface,
                "sample_rounds": history.sample_round,
                "transitions": history.transitions,
                "last_observation": observed,
            },
        ),
    )


def verify_endpoint_dhcp_mode(
    modes: PacketTracerEndpointDhcpModeObserver,
    expectation: VerificationExpectation,
) -> RuntimeVerification:
    """Read DHCP mode without waiting for an address acquisition."""
    interface = str(expectation.expected.get("interface") or "")
    if not interface:
        return unobservable_verification(
            expectation,
            message="The DHCP-mode expectation names no interface.",
            evidence_method="structured_endpoint_dhcp_mode",
        )
    observed = modes.observe(
        expectation.device_name,
        interface,
    )
    exact_subject = (
        observed.runtime_device_name == expectation.device_name
        and observed.interface == interface
    )
    if not (
        exact_subject
        and observed.device_found
        and observed.port_found
        and observed.mode_channel
        and observed.fresh_evidence
        and isinstance(observed.dhcp_mode, bool)
    ):
        return unobservable_verification(
            expectation,
            message=(
                observed.failure_reason
                or "The exact endpoint DHCP-mode getter was unavailable."
            ),
            evidence_method="structured_endpoint_dhcp_mode",
        )
    status = (
        ActionExecutionStatus.VERIFIED
        if observed.dhcp_mode
        else ActionExecutionStatus.FAILED
    )
    return RuntimeVerification(
        expectation_id=expectation.id,
        status=status,
        evidence_method="structured_endpoint_dhcp_mode",
        fresh_evidence=True,
        fields={
            "dhcp_mode": (
                FieldVerificationStatus.VERIFIED
                if observed.dhcp_mode
                else FieldVerificationStatus.FAILED
            )
        },
        convergence=ConvergenceReport(
            attempts=1,
            elapsed_ms=0,
            final_status=status,
            last_observable_state=(
                "dhcp_mode_enabled" if observed.dhcp_mode else "dhcp_mode_disabled"
            ),
            details={
                "kind": "endpoint_dhcp_mode",
                "device_name": expectation.device_name,
                "interface": interface,
                "last_observation": {
                    "device_found": observed.device_found,
                    "port_found": observed.port_found,
                    "mode_channel": observed.mode_channel,
                    "interface": observed.interface,
                    "dhcp_mode": observed.dhcp_mode,
                    "fresh_evidence": observed.fresh_evidence,
                    "failure_reason": observed.failure_reason,
                },
            },
        ),
    )
