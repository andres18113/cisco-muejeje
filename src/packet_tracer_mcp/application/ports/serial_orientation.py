"""Serial controller readings for an exact deployed endpoint."""

from __future__ import annotations

from typing import Protocol

from ...domain.enterprise.models.deployment import DeploymentManifest
from ...domain.enterprise.models.serial_orientation import (
    SerialControllerObservation,
    SerialOrientationResult,
)
from ...domain.enterprise.services.serial_orientation import assess_serial_orientation
from ...domain.models.plans import TopologyPlan


class SerialOrientationRuntime(Protocol):
    """Read one registered serial controller on the selected transport."""

    def observe_serial_controller(
        self,
        device_name: str,
        interface: str,
    ) -> SerialControllerObservation:
        """Return all evidence dimensions for one device and interface."""
        ...


class SerialOrientationObserver:
    """Orient every serial link or return no usable manifest.

    The input topology and manifest are never mutated.  A successful result
    contains a deep-copied manifest whose semantic hash covers the observed
    orientations while its physical topology hash remains the E4 identity.
    """

    def __init__(self, runtime: SerialOrientationRuntime) -> None:
        """Bind a controller reader for this observation."""
        self._runtime = runtime

    def observe(
        self,
        topology: TopologyPlan,
        manifest: DeploymentManifest,
    ) -> SerialOrientationResult:
        """Read all bound serial endpoints and verify their paired orientations."""
        assessment = assess_serial_orientation(topology, manifest)
        try:
            device_name, interface = next(assessment)
            while True:
                reading = self._read(device_name, interface)
                device_name, interface = assessment.send(reading)
        except StopIteration as finished:
            return finished.value

    def _read(self, device_name: str, interface: str) -> SerialControllerObservation:
        try:
            return self._runtime.observe_serial_controller(device_name, interface)
        except Exception as exc:
            return SerialControllerObservation(
                device_name=device_name,
                interface=interface,
                message=(
                    f"Serial controller observation raised {type(exc).__name__}: {exc}"
                ),
            )
