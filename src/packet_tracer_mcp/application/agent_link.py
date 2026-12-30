"""Verify exact link endpoints and validate serial media against the catalog."""

from collections import Counter
from ipaddress import IPv4Address, IPv4Network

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
        names = [_port_name(item) for item in device["ports"]]
        if names.count(port) != 1:
            raise AgentError("PORT_MISSING")
    for link in links:
        if any(
            (link[f"device_{side}"], link[f"port_{side}"]) in (first, second)
            for side in ("a", "b")
        ):
            raise AgentError("PORT_NOT_FREE")


def _port_name(raw: str) -> str:
    """Strip only the optional IPv4/netmask suffix emitted by describePort."""
    name, separator, suffix = raw.partition("=")
    if not name.strip():
        raise AgentError("INVALID_PORT_BINDING")
    if separator:
        address, _, mask = suffix.partition("/")
        try:
            ip = IPv4Address(address)
            network = IPv4Network((ip, mask), strict=False)
        except ValueError as exc:
            raise AgentError("INVALID_PORT_BINDING") from exc
        if ip.is_unspecified or str(network.netmask) != mask:
            raise AgentError("INVALID_PORT_BINDING")
    return name


def observed_topology(value: object) -> tuple[dict, list, dict[tuple[str, str], str]]:
    """Validate a read-only snapshot and index its optional IPv4 suffixes."""
    devices, links = _inventory(value, read_only=True)
    available = set()
    addressed = {}
    for name, device in devices.items():
        for raw in device["ports"]:
            label = _port_name(raw)
            if (name, label) in available:
                raise AgentError("INVALID_PORT_BINDING")
            available.add((name, label))
            # _port_name validated the complete suffix, if describePort emitted it.
            if "=" in raw:
                addressed[name, label] = raw.partition("=")[2]
    # Signals are optional. Consume each observed endpoint exactly once,
    # whether it belongs to a cable or a one-ended antenna.
    for link in links:
        if link.keys() != {"device_a", "port_a", "device_b", "port_b"}:
            raise AgentError("INVALID_LINK")
        ends = ("a",) if link["device_b"] is None else ("a", "b")
        for end in ends:
            key = link[f"device_{end}"], link[f"port_{end}"]
            if key not in available:
                raise AgentError("INVALID_PORT_BINDING")
            available.remove(key)
    return devices, links, addressed


def link_matches(inventory: dict, args: dict) -> bool:
    """Compare a pair, raising AgentError if a relevant port cannot be bound."""
    devices, links = _inventory(inventory)
    requested = {(args["device_a"], args["port_a"]), (args["device_b"], args["port_b"])}
    if len(requested) != 2:
        raise AgentError("INVALID_PORT_BINDING")

    relevant = requested.copy()
    uses: Counter[tuple[str, str]] = Counter()
    matched = False
    for item in links:
        peers = [(item["device_a"], item["port_a"])]
        if item["device_b"] is not None:
            peers.append((item["device_b"], item["port_b"]))
        uses.update(peers)
        if not requested.isdisjoint(peers):
            # An alternate peer can disprove the pair only if it too is unique.
            relevant.update(peers)
            if set(peers) == requested:
                matched = True

    for name, port in relevant:
        if name not in devices or uses[name, port] > 1:
            raise AgentError("INVALID_PORT_BINDING")
        ports = [_port_name(raw) for raw in devices[name]["ports"]]
        if ports.count(port) != 1:
            raise AgentError("INVALID_PORT_BINDING")
    return matched
