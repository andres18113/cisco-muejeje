"""Catalog inputs for compiling the selected enterprise workload."""

from typing import Protocol

from ...domain.enterprise.models.capabilities import DeviceCapabilities
from ...domain.enterprise.models.compilation import PhysicalCompilationProfile
from ...domain.enterprise.models.discovery import CapabilitySnapshot
from ...domain.enterprise.models.hardware import HardwareCandidate


class EnterpriseHardwareCatalog(Protocol):
    """Resolve candidates and device evidence for the caller's selected build."""

    def hardware_candidates(
        self, category: str, packet_tracer_version: str | None = None
    ) -> list[HardwareCandidate]:
        """List the hardware eligible for planning in this category."""

    def capabilities_for(
        self, model_name: str, packet_tracer_version: str | None = None
    ) -> DeviceCapabilities | None:
        """Return the catalog reading or None for an unrecognized model."""


class ExecutionCatalog(EnterpriseHardwareCatalog, Protocol):
    """Provide stable evidence across planning and deployment within one run."""

    def execution_snapshot(self) -> EnterpriseHardwareCatalog:
        """Freeze the first complete resolution of each model and build."""


class CapabilitySnapshotReader(Protocol):
    """Read evidence without granting discovery, write or publication authority."""

    def list_runtime(
        self, packet_tracer_version: str | None = None
    ) -> list[CapabilitySnapshot]:
        """Read runtime observations for the selected build."""

    def list_verified(
        self, packet_tracer_version: str | None = None
    ) -> list[CapabilitySnapshot]:
        """Read independently verified observations for the selected build."""


class EnterpriseCatalogFactory(Protocol):
    """Acquire the default evidence source at the caller's admission boundary."""

    def __call__(
        self,
        packet_tracer_version: str | None = None,
        *,
        capability_store: CapabilitySnapshotReader | None = None,
    ) -> ExecutionCatalog:
        """Bind one exact version, or a provider-free catalog for no version."""
        ...


class PhysicalTopologyCatalog(Protocol):
    """Supply one consistent physical compilation profile and cable policy."""

    def compilation_profile(self) -> PhysicalCompilationProfile:
        """Resolve the exact device profile for E4."""

    def cable_for(self, category_a: str, category_b: str) -> str:
        """Choose the cable type for a pair of device categories."""
