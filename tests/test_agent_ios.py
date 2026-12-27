"""Joint admission and fault contract for typed IOS configuration."""

import ipaddress
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from packet_tracer_mcp.infrastructure.agent.ios import IOS_FIELDS, validate_ios
from scripts.build_agent import assemble


def _admission():
    port = "GigabitEthernet0/1"
    for enabled in (True, False, 1, 0, None, "true"):
        yield "ios.interface", {"port": port, "enabled": enabled}, type(enabled) is bool
    for invalid in (
        "Fa0/1",
        "Ethernet01/0",
        "Vlan5",
        "GigabitEthernet0/1.2",
        port + "\nend",
        port + "\r",
        2,
        None,
    ):
        yield "ios.trunk", {"port": invalid}, False
    for vlan in (1, 2, 3, 1001, 1002, 4094, None, True, "99", "2\nexit"):
        accept = type(vlan) is int and 2 <= vlan <= 1001
        yield "ios.vlan", {"vlan": vlan}, accept
        yield "ios.access", {"port": port, "vlan": vlan}, accept
    for prefix in range(33):
        subnet = ipaddress.IPv4Network(("192.0.2.4", prefix), strict=False)
        route = {
            "network": str(subnet.network_address),
            "prefix": prefix,
            "next_hop": "198.51.100.5",
        }
        yield "ios.route", route, True
        if prefix != 32:
            yield "ios.route", dict(route, network=str(subnet.broadcast_address)), False
    for value in (True, -1, 33, "24", None):
        yield "ios.route", dict(route, prefix=value), False
    for invalid in (
        "127.0.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "192.0.2.1\nend",
        "192.0.2.01",
        "192.0.2.255.0",
        0,
        None,
    ):
        yield "ios.route", dict(route, next_hop=invalid), False
    address = {"port": port, "address": "192.0.2.1", "mask": "255.255.255.0"}
    yield "ios.address", address, True
    for bad in ("192.0.2.0", "192.0.2.255", "192.0.2.5\nend", "224.0.0.1"):
        yield "ios.address", dict(address, address=bad), False
    for bad in (
        "0.0.0.255",
        "0.0.0.0",
        "255.255.255.255",
        "255.255.255.254",
        "255.0.255.0",
        24,
        None,
    ):
        yield "ios.address", dict(address, mask=bad), False
    yield "ios.trunk", {"port": port}, True


def test_picker_is_closed():
    """Accept only fixed operation IDs and exact keys, even before building."""
    assert not validate_ios("ios.cli", {"name": "Edge", "command": "reload"})
    for name, fields, expected in _admission():
        args = {"name": "Edge", **fields}
        assert IOS_FIELDS[name] == args.keys()
        assert validate_ios(name, args) is expected, (name, args)
        assert not validate_ios(name, dict(args, raw="other"))
        assert not validate_ios(name, dict(args, name=""))
        assert not validate_ios(name, fields)


def test_assembled_ios_admission_and_faults(tmp_path):
    """Run the real bounded operations against an independent command log."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the IOS handler harness")
    assemble(tmp_path)
    cases = [(n, {"name": "Edge", **a}, ok) for n, a, ok in _admission()]
    subprocess.run(
        [
            node,
            str(Path(__file__).with_name("agent_ios.js")),
            str(tmp_path / "main.js"),
        ],
        input=json.dumps(cases),
        text=True,
        check=True,
        timeout=20,
    )
