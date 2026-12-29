"""Validate serial media against the port catalog and a fresh topology."""

from ..domain.catalog.modules import ALL_MODULES
from ..shared.constants import PT_DEVICE_TYPE
from .agent_device import _inventory
from .ports.packet_tracer_agent import AgentError

# A default module is not the only possible expansion. Require an explicit
# model binding in the catalog and the exact port in the current inventory.
_SERIAL_BINDINGS = frozenset(
    (model, port)
    for module in ALL_MODULES.values()
    for model in module.compatible_with
    for port in module.ports_added
    if port.startswith("Serial")
)
_SERIAL_PORTS = frozenset(port for _, port in _SERIAL_BINDINGS)


def serial_pair(port_a: str, port_b: str, cable: str) -> bool:
    """Reject mixed or malformed serial requests before any agent dispatch."""
    ports = (port_a, port_b)
    if cable != "serial" and not any(
        port.lstrip().casefold().startswith("serial") for port in ports
    ):
        return False
    if cable not in ("", "serial") or not all(port in _SERIAL_PORTS for port in ports):
        raise AgentError("INCOMPATIBLE_CABLE")
    return True


def check_serial_ports(
    inventory: dict, first: tuple[str, str], second: tuple[str, str]
) -> None:
    """Require unambiguous free ports on the observed models without inferring DCE."""
    devices, links = _inventory(inventory)
    for name, port in (first, second):
        device = devices.get(name)
        if not device or device["type"] != PT_DEVICE_TYPE["router"]:
            raise AgentError("UNKNOWN_PEER_MODEL")
        if (device["model"], port) not in _SERIAL_BINDINGS:
            raise AgentError("INCOMPATIBLE_CABLE")
        names = [item.partition("=")[0] for item in device["ports"]]
        if names.count(port) != 1:
            raise AgentError("PORT_MISSING")
    for link in links:
        if any(
            (link[f"device_{side}"], link[f"port_{side}"]) in (first, second)
            for side in ("a", "b")
        ):
            raise AgentError("PORT_NOT_FREE")
