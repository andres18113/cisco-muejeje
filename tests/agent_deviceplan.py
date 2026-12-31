"""Audit canonical CP-SCALE requirements against the assembled agent offline.

Run python -m tests.agent_deviceplan from the checkout. The report separates
model admission, link prerequisites, module guards and action requirements.
Stock model admission leaves 123/314 devices and 28/219 links outside
coverage. AccessPoint-PT would clear the model prerequisite for 17 more
pairs. Three serial links still need NM-4A/S. All 69 phones still require
independent PoE and voice qualification. These probes do not exercise
authorization, cumulative limits, transport or native effects.
"""

import json
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from packet_tracer_mcp.application.ports.packet_tracer_agent import AgentRequest
from packet_tracer_mcp.domain.catalog.agent_devices import agent_device_type
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from packet_tracer_mcp.infrastructure.agent.protocol import arguments
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
)
from packet_tracer_mcp.shared.constants import PT_CONNECT_TYPE, PT_DEVICE_TYPE
from scripts.build_agent import assemble
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)

# Candidate operations only. For example, setting a data VLAN does not
# satisfy the separate voice VLAN requirement. Reads never count as writes.
_CANDIDATES = {
    "configuration.ConfigureHostname": ("ios.hostname",),
    "configuration.CreateVlan": ("ios.vlan",),
    "configuration.ConfigureTrunk": ("ios.trunk",),
    "configuration.ConfigureAccessPort": ("ios.access",),
    "configuration.ConfigureAccessPort.voice": ("ios.access",),
    "configuration.ConfigureRoutedInterface": ("ios.address", "ios.interface"),
    "configuration.SetEndpointDhcp": ("endpoint.dhcp",),
    "configuration.SetEndpointStaticAddress": ("endpoint.static",),
}


def _device(name: str, model: str, x: int, y: int, *, explicit: bool = True) -> dict:
    catalog = resolve_model(model)
    if catalog is None or catalog.pt_type != model:
        raise ValueError("No exact catalog model")
    # Exercise the same type resolution as pt_add_device. Compare against
    # category-only inference separately to expose catalog differences.
    native_type = (
        agent_device_type(catalog) if explicit else PT_DEVICE_TYPE[catalog.category]
    )
    if native_type is None:
        raise ValueError("No native type for catalog model")
    return arguments(
        AgentRequest(
            "lab.create",
            dict(name=name, type=native_type, model=model, x=x, y=y),
        )
    )


def _probe(data: dict) -> dict:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("This offline audit requires Node")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        manifest = assemble(root)
        run = subprocess.run(
            [node, Path(__file__).with_suffix(".js"), root / "main.js"],
            input=json.dumps(data),
            text=True,
            capture_output=True,
            check=True,
            timeout=15,
        )
    return dict(json.loads(run.stdout), build=manifest["build"])


def coverage() -> dict:
    """Count model blockers and requirements using the actual canonical plan."""
    plan = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    if not plan.valid:
        raise ValueError("Invalid CP-SCALE fixture")
    topology = plan.topology
    devices = {d.name: _device(d.name, d.model, d.x, d.y) for d in topology.devices}
    if len(devices) != len(topology.devices):
        raise ValueError("Duplicate device name")
    category_devices = [
        _device(d.name, d.model, d.x, d.y, explicit=False) for d in topology.devices
    ]
    modules = [
        dict(
            target=devices[m.device],
            args=arguments(
                AgentRequest(
                    "module.install",
                    dict(name=m.device, slot=m.slot, model=m.module, power_cycle=True),
                )
            ),
        )
        for m in topology.modules
    ]
    links = [
        arguments(
            AgentRequest(
                "lab.connect",
                dict(
                    device_a=link.device_a,
                    port_a=link.port_a,
                    device_b=link.device_b,
                    port_b=link.port_b,
                    cable=PT_CONNECT_TYPE[link.cable],
                ),
            )
        )
        for link in topology.links
    ]
    result = _probe(
        dict(
            devices=[*devices.values(), *category_devices],
            modules=modules,
            links=links,
            pt=MEASURED_BACKEND_VERSION,
        )
    )
    native_types = {row["model"]: row["type"] for row in devices.values()}
    creation: dict[str, Counter] = defaultdict(Counter)
    admitted = set()
    category_admitted = set()
    codes = result["creation"]
    for device, code, category_code in zip(
        topology.devices, codes[: len(devices)], codes[len(devices) :], strict=True
    ):
        if category_code == "REACHED_ENTRY":
            category_admitted.add(device.name)
        creation[device.model][code] += 1
        if code == "REACHED_ENTRY":
            admitted.add(device.name)
    effects = Counter(
        (row["target"]["model"], row["args"]["slot"], row["args"]["model"], code)
        for row, code in zip(modules, result["modules"], strict=True)
    )
    dependencies = Counter()
    potential = Counter()
    for link, valid in zip(topology.links, result["linkShapes"], strict=True):
        ends = [link.device_a, link.device_b]
        missing = {devices[n]["model"] for n in ends if n not in admitted}
        if valid and len(missing) == 1:
            potential[next(iter(missing))] += 1
        pair = tuple(sorted(devices[n]["model"] for n in ends))
        dependencies[pair, link.cable, valid, not missing] += 1
    actions: dict[str, Counter] = defaultdict(Counter)
    for layer in ("configuration", "control_plane", "voice"):
        for action in getattr(plan, layer).actions:
            target = action.host_device_name if layer == "voice" else action.device_name
            kind = type(action).__name__
            if getattr(action, "voice_vlan_id", None) is not None:
                kind += ".voice"
            actions[devices[target]["model"]][f"{layer}.{kind}"] += 1
    totals = Counter()
    for counts in actions.values():
        totals.update(counts)
    return {
        "offline": True,
        "scope": "Synthetic admission and requirements only. No deployment or execution.",
        "build": result["build"],
        "pt": MEASURED_BACKEND_VERSION,
        "devices": len(devices),
        "operation": "lab.create",
        "explicit_native_types": {
            spec["model"]: spec["type"]
            for spec, category in zip(devices.values(), category_devices, strict=True)
            if spec["type"] != category["type"]
        },
        "category_only_comparison": {
            "creation_entry": len(category_admitted),
            "links_blocked_by_model": sum(
                link.device_a not in category_admitted
                or link.device_b not in category_admitted
                for link in topology.links
            ),
        },
        "creation_entry": len(admitted),
        "creation_blocked": len(devices) - len(admitted),
        "by_model": {
            model: {
                "native_type": native_types[model],
                "creation": dict(codes),
                "requirements": dict(actions[model]),
                "poe": sum(
                    d.requires_poe for d in topology.devices if d.model == model
                ),
                "wireless": sum(
                    d.wireless for d in topology.devices if d.model == model
                ),
            }
            for model, codes in sorted(creation.items())
        },
        "links": len(links),
        "links_blocked_by_model": sum(
            n for (*_, ready), n in dependencies.items() if not ready
        ),
        "link_requirements": [
            dict(
                models=pair,
                cable=cable,
                valid_shape=valid,
                models_admitted=ready,
                count=n,
            )
            for (pair, cable, valid, ready), n in sorted(dependencies.items())
        ],
        "new_pairs_if_model_admitted": dict(potential.most_common()),
        "module_requirements": [
            dict(device=target, slot=slot, module=module, guard=code, count=n)
            for (target, slot, module, code), n in sorted(effects.items())
        ],
        "actions": {
            key: {
                "required": count,
                "candidate_writers": [
                    op for op in _CANDIDATES.get(key, ()) if op in result["operations"]
                ],
            }
            for key, count in sorted(totals.items())
        },
        "agent_operations": result["operations"],
    }


if __name__ == "__main__":
    print(json.dumps(coverage(), indent=2))
