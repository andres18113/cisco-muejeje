"""Resolve native device types for first-party agent requests."""

from ...shared.constants import PT_DEVICE_TYPE
from .devices import DeviceModel


def agent_device_type(device: DeviceModel) -> int | None:
    """Map a resolved model to its native type without granting admission."""
    # The planning catalog groups these multilayer models with switches.
    # Other models, including 7960 (ip_phone), use their catalog category.
    if device.pt_type in ("3560-24PS", "3650-24PS"):
        return PT_DEVICE_TYPE["multilayer_switch"]
    return PT_DEVICE_TYPE.get(device.category)
