"""Physical operations and readbacks shared by E4 and the CP-SCALE session."""

from typing import Protocol

from ...domain.enterprise.models.physical_deployment import (
    PhysicalDeviceObservation,
    PhysicalLinkObservation,
    PhysicalModuleEffectCapability,
    PhysicalModuleObservation,
    PhysicalMutationResult,
    PhysicalWorkspaceObservation,
)
from ...domain.models.plans import DevicePlan, LinkPlan, ModulePlan


class PhysicalTopologyRuntime(Protocol):
    """Minimal structured runtime required by E4 physical deployment."""

    def ensure_device(self, device: DevicePlan) -> PhysicalMutationResult:
        """Ensure one planned device."""

    def observe_device(self, device: DevicePlan) -> PhysicalDeviceObservation:
        """Read one device and its inventory."""

    def module_effect_capability(
        self,
        module: ModulePlan,
        device: DevicePlan,
    ) -> PhysicalModuleEffectCapability:
        """Describe the available evidence for this module and device."""

    def ensure_module(self, module: ModulePlan) -> PhysicalMutationResult:
        """Ensure one planned module."""

    def observe_module_effect(self, module: ModulePlan) -> PhysicalModuleObservation:
        """Observe the module effect independently."""

    def ensure_link(self, link: LinkPlan) -> PhysicalMutationResult:
        """Ensure one planned link."""

    def observe_link(self, link: LinkPlan) -> PhysicalLinkObservation:
        """Read back one planned link."""

    def observe_workspace(self) -> PhysicalWorkspaceObservation:
        """Observe the complete workspace."""
