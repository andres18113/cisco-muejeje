"""Runtime boundary for a capability discovery session."""

from __future__ import annotations

from typing import Protocol

from ...domain.enterprise.models.discovery import (
    CapabilityProbeResult,
    ProbeDefinition,
    ProbeEnvironment,
    RuntimeDeviceDescriptor,
    RuntimeDeviceObservation,
)


class PacketTracerProbeRuntime(Protocol):
    """Expose observations and temporary devices to capability discovery."""

    def packet_tracer_version(self) -> str | None:
        """Return the configured build if known."""
        ...

    def probe_environment(self) -> ProbeEnvironment:
        """Describe the backend and channel of the current session."""
        ...

    def inventory_fingerprint(self) -> str:
        """Read the workspace identity for restoration checks."""
        ...

    def discover_models(self) -> list[RuntimeDeviceDescriptor] | None:
        """Enumerate runtime models if the backend exposes them."""
        ...

    def create_temporary_device(
        self, runtime_model: str, temporary_name: str
    ) -> RuntimeDeviceObservation:
        """Create and observe one named probe device."""
        ...

    def delete_temporary_device(self, temporary_name: str) -> bool:
        """Request removal of the named probe device."""
        ...

    def probe_capability(
        self, temporary_name: str, capability: str, definition: ProbeDefinition
    ) -> CapabilityProbeResult:
        """Run the specified probe against its temporary device."""
        ...
