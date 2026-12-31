"""Exercise the ES5 hardware adapter against the canonical plan without Packet Tracer."""

import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from packet_tracer_mcp.domain.catalog.agent_devices import agent_device_type
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from packet_tracer_mcp.measurements.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
    MEASURED_PORT_INVENTORIES,
)
from packet_tracer_mcp.shared.constants import PT_CONNECT_TYPE
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)


def test_closed_physical() -> None:
    """Compare all 314 simulated devices and 219 cable endpoints after reopening."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the closed plan hardware fixture")
    canonical = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    assert canonical.valid
    topology = canonical.topology
    devices = []
    for d in topology.devices:
        model = resolve_model(d.model)
        assert model is not None
        devices.append(
            dict(
                name=d.name, model=d.model, type=agent_device_type(model), x=d.x, y=d.y
            )
        )
    modules = [
        dict(name=m.device, slot=m.slot, model=m.module) for m in topology.modules
    ] + [
        dict(name=d.name, slot="2/4", model="AC-POWER-SUPPLY")
        for d in topology.devices
        if d.model == "3650-24PS"
    ]
    links = [
        dict(
            a=e.device_a,
            b=e.device_b,
            pa=e.port_a,
            pb=e.port_b,
            type=PT_CONNECT_TYPE[e.cable],
        )
        for e in topology.links
    ]
    assert Counter(m["model"] for m in modules) == {"NM-4A/S": 3, "AC-POWER-SUPPLY": 3}
    inventory = {
        m.model: m.ports for m in MEASURED_PORT_INVENTORIES if not m.installed_modules
    }
    source = Path("EXTENSION/deployment/physical.js")
    script = source.read_text(encoding="ascii")
    for banned in (
        "hardwareFactory",
        ".getDescriptor(",
        "skipBoot(",
        "eval(",
        "new Function",
    ):
        assert banned not in script
    result = subprocess.run(
        [node, Path(__file__).with_name("closed_physical.js"), source],
        input=json.dumps(
            dict(
                plan=dict(devices=devices, modules=modules, links=links),
                inventory=inventory,
            )
        ),
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "devices": 314,
        "models": 14,
        "modules": 6,
        "links": 219,
        "serial": 3,
    }
