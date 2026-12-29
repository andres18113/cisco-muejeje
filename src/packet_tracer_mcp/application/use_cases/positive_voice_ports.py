"""The typed runtimes a positive Voice slice is built and read through."""

from __future__ import annotations

from typing import Protocol

from ...domain.enterprise.models.configuration_runtime import RuntimeActionMutation
from ...domain.enterprise.models.physical_deployment import (
    PhysicalMutationResult,
    PhysicalWorkspaceObservation,
)
from ...domain.models.plans import DevicePlan, LinkPlan
from .positive_voice_stp import StpReadObservation


class VoicePhysicalRuntime(Protocol):
    """Typed physical runtime that owns devices, links and the inventory."""

    def observe_workspace(self) -> PhysicalWorkspaceObservation:
        """Read the whole workspace inventory."""

    def ensure_device(self, device: DevicePlan) -> PhysicalMutationResult:
        """Create one planned device."""

    def observe_device(self, device: DevicePlan):
        """Read one planned device."""

    def remove_device(self, device: DevicePlan) -> PhysicalMutationResult:
        """Remove one planned device."""

    def ensure_link(self, link: LinkPlan) -> PhysicalMutationResult:
        """Create one planned link."""


class VoiceConfigurationRuntime(Protocol):
    """Typed configuration runtime and the readbacks every slice needs."""

    def apply_actions(self, actions) -> list[RuntimeActionMutation]:
        """Apply one typed batch and report one mutation per action."""

    def read_access_port(
        self,
        device_name: str,
        interface: str,
        expected_access_vlan: int,
    ):
        """Read one access port's data and voice VLANs."""

    def read_spanning_tree(self, device_name: str):
        """Read the parsed STP instances, or None when unread."""

    def read_spanning_tree_observation(
        self,
        device_name: str,
    ) -> StpReadObservation:
        """Read the STP instances with the authority of that read."""

    def read_dhcp_bindings(self, device_name: str):
        """Read the DHCP binding rows, or None when unread."""


class VoiceCallControlRuntime(Protocol):
    """Typed call-control runtime."""

    def apply_actions(self, actions) -> list[RuntimeActionMutation]:
        """Apply one typed batch and report one mutation per action."""

    def observe_registrations(self, expectations) -> list:
        """Observe one registration per verification expectation."""


class VoiceControlPlaneRuntime(Protocol):
    """OPTIONAL typed control-plane runtime.  Only the intervention needs it.

    The baseline half of the A/B never calls this, and asking for the
    intervention without it is refused rather than silently downgraded: a run
    that reported PortFast while quietly applying none would poison the only
    comparison this experiment exists to make.
    """

    def apply_actions(self, actions) -> list[RuntimeActionMutation]:
        """Apply one typed batch and report one mutation per action."""


class VoiceEndpointRuntime(Protocol):
    """Typed endpoint runtime for the phone's DHCP client and address."""

    def configure_endpoint_dhcp(self, device_name: str, interface: str) -> bool:
        """Ask one endpoint to acquire; only True is acceptance."""

    def read_endpoint_address(self, device_name: str, interface: str):
        """Read one endpoint interface's address evidence."""

    def set_endpoint_dhcp_client_state(
        self,
        device_name: str,
        interface: str,
        enabled: bool,
    ):
        """Set one endpoint interface's DHCP client state."""


class VoiceModeRuntime(Protocol):
    """Typed access to the Realtime/Simulation mode."""

    def read_simulation_state(self):
        """Read the current mode."""

    def set_simulation_mode(self, on: bool):
        """Select Simulation (True) or Realtime (False)."""
