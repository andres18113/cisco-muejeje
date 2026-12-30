"""Resolve native device types for first-party agent requests."""

from types import MappingProxyType

from ...shared.constants import PT_DEVICE_TYPE
from .devices import DeviceModel

# Exact stock pairs understood by qualifiedDevice on the supported build.
# Only for detecting contradictory readings, never to admit a mutation.
QUALIFIED_AGENT_TYPES = MappingProxyType(
    {
        "2811": 0,
        "2911": 0,
        "2960-24TT": 1,
        "3560-24PS": 16,
        "3650-24PS": 16,
        "7960": 12,
        "PC-PT": 8,
        "Server-PT": 9,
    }
)


def agent_device_type(device: DeviceModel) -> int | None:
    """Map a resolved model to its native type without granting admission."""
    # The planning catalog groups these multilayer models with switches.
    # Other models, including 7960 (ip_phone), use their catalog category.
    if device.pt_type in ("3560-24PS", "3650-24PS"):
        return PT_DEVICE_TYPE["multilayer_switch"]
    return PT_DEVICE_TYPE.get(device.category)
