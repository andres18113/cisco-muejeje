"""Serial controller readings for an exact deployed endpoint."""

from __future__ import annotations

from typing import Protocol

from ...domain.enterprise.models.serial_orientation import SerialControllerObservation


class SerialOrientationRuntime(Protocol):
    """Read one registered serial controller on the selected transport."""

    def observe_serial_controller(
        self,
        device_name: str,
        interface: str,
    ) -> SerialControllerObservation:
        """Return all evidence dimensions for one device and interface."""
        ...
