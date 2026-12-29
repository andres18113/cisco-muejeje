"""Resolve native device types for first-party agent requests."""

from ...shared.constants import PT_DEVICE_TYPE
from .devices import DeviceModel


def agent_device_type(device: DeviceModel) -> int | None:
    """Map a resolved model to its native type without granting admission."""
    # The catalog groups the 3560 with switches for planning. The native
    # creation API distinguishes this exact model as a multilayer switch.
    if device.pt_type == "3560-24PS":
        return PT_DEVICE_TYPE["multilayer_switch"]
    return PT_DEVICE_TYPE.get(device.category)
