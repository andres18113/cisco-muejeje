"""The slice's closing reads: STP rows, bindings, registrations and phones.

Every method observes and none of them mutates.  A read that raised is an
error and stays unread; it never becomes an empty answer.
"""

from __future__ import annotations

from dataclasses import dataclass

from .positive_voice_phones import (
    AccessPortReadback,
)
from .positive_voice_plan import VOICE_NETWORK, VoiceSlicePlan
from .positive_voice_ports import VoiceCallControlRuntime, VoiceConfigurationRuntime


@dataclass(frozen=True)
class SliceReadbacks:
    """Read one slice's outcome surfaces in the names its plan created."""

    configuration: VoiceConfigurationRuntime
    call_control: VoiceCallControlRuntime
    plan: VoiceSlicePlan
    errors: list[str]

    def spanning_tree(self) -> list | None:
        """Read the STP table.  None was never read; it never means no rows."""
        try:
            return self.configuration.read_spanning_tree(self.plan.switch_name)
        except Exception as exc:
            self.errors.append(f"stp_unreadable: {exc}")
            return None

    def voice_bindings(self) -> tuple[str, ...] | None:
        """Read the voice subnet's leased addresses, or None when unread."""
        try:
            rows = self.configuration.read_dhcp_bindings(self.plan.router_name)
        except Exception as exc:
            self.errors.append(f"dhcp_bindings_unreadable: {exc}")
            return None
        if rows is None:
            return None
        prefix = VOICE_NETWORK.rsplit(".", 1)[0] + "."
        addresses = (str(getattr(row, "ip_address", "") or "").strip() for row in rows)
        return tuple(value for value in addresses if value.startswith(prefix))

    def registrations(self) -> dict[str, object]:
        """Ask the production registration runtime in its own contract."""
        expectations = self.plan.registration_expectations()
        try:
            observed = self.call_control.observe_registrations(expectations)
        except Exception as exc:
            self.errors.append(f"registration_unobservable: {exc}")
            return {}
        # A runtime that answers short leaves the remaining phones unobserved.
        return {
            expectation.endpoint_device_name: item
            for expectation, item in zip(expectations, observed or (), strict=False)
        }

    def access_port(self, position: int) -> AccessPortReadback:
        """Read one phone's port against the access VLAN it was asked to carry."""
        interface = self.plan.phone_ports[position - 1]
        expected = self.plan.phone_access_vlans[position - 1]
        try:
            port = self.configuration.read_access_port(
                self.plan.switch_name, interface, expected
            )
        except Exception as exc:
            self.errors.append(f"access_port_unreadable:{interface}: {exc}")
            port = None
        return AccessPortReadback.of(port, expected)
