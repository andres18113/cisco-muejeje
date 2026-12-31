"""Closed argument schemas for the agent's fixed IOS operations."""

import ipaddress
import re

IOS_FIELDS = {
    "ios.interface": {"name", "port", "enabled"},
    "ios.address": {"name", "port", "address", "mask"},
    "ios.vlan": {"name", "vlan"},
    "ios.access": {"name", "port", "vlan"},
    "ios.trunk": {"name", "port"},
    "ios.route": {"name", "network", "prefix", "next_hop"},
}
_PORT = re.compile(
    r"(?:Ethernet|FastEthernet|GigabitEthernet|TenGigabitEthernet|Serial)"
    r"(?:0|[1-9][0-9]?)(?:/(?:0|[1-9][0-9]?)){1,2}"
)


def _ip(value: object) -> int:
    if not isinstance(value, str):
        raise ValueError("IP must be dotted decimal")
    return int(ipaddress.IPv4Address(value))


def _unicast(value: int) -> bool:
    octet = value >> 24
    return 0 < octet < 224 and octet != 127


def validate_ios(name: str, args: dict) -> bool:
    """Check typed CLI inputs, including canonical routes and usable addresses."""
    if (
        not isinstance(name, str)
        or type(args) is not dict
        or IOS_FIELDS.get(name) != args.keys()
    ):
        return False
    try:
        device = args["name"]
        if (
            not isinstance(device, str)
            or not device.strip()
            or len(device.encode("utf-16-le")) > 256
            or re.search(r"[\x00-\x1f\x7f]", device)
        ):
            return False
        if "port" in args:
            port = args["port"]
            if not isinstance(port, str) or not _PORT.fullmatch(port):
                return False
            if name in {"ios.access", "ios.trunk"} and port.startswith("Serial"):
                return False
        if "vlan" in args:
            return type(args["vlan"]) is int and 2 <= args["vlan"] <= 1001
        if name == "ios.interface":
            return type(args["enabled"]) is bool
        if name == "ios.address":
            address = _ip(args["address"])
            inverse = _ip(args["mask"]) ^ 0xFFFFFFFF
            return (
                _unicast(address)
                and 3 <= inverse < 0xFFFFFFFF
                and inverse & (inverse + 1) == 0
                and 0 < (address & inverse) < inverse
            )
        if name == "ios.route":
            network = _ip(args["network"])
            prefix = args["prefix"]
            return (
                type(prefix) is int
                and 0 <= prefix <= 32
                and (prefix == 0 or _unicast(network))
                and network % (1 << (32 - prefix)) == 0
                and _unicast(_ip(args["next_hop"]))
            )
        return name == "ios.trunk"
    except ValueError:
        return False
