"""Count assembled JS calls against synthetic IPC without starting Packet Tracer.

Run python -m tests.benchmark_agent_ipc from this checkout with Node on PATH.
The ledger includes models beyond stock admission. Port inventory is partial.
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    CPScaleCanonicalStage as Stage,
)
from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    project_cp_scale_canonical_stage,
)
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
)
from packet_tracer_mcp.shared.constants import PT_CONNECT_TYPE
from scripts.build_agent import assemble
from tests.agent_deviceplan import _device
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)


def _fixtures() -> list[dict]:
    composition = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    if not composition.valid:
        raise ValueError("Invalid CP-SCALE plan")
    fixtures = []
    core = set()
    for stage, size, links in (
        (Stage.ROUTER4_SWITCH10, 4, 4),
        (Stage.FLOOR1, 32, 32),
        (Stage.FLOOR2, 132, 96),
        (Stage.REMAINING, 314, 219),
    ):
        plan = project_cp_scale_canonical_stage(composition, stage).topology
        names = {d.name for d in plan.devices}
        if stage == Stage.ROUTER4_SWITCH10:
            core = names
        if stage == Stage.FLOOR1:
            # No canonical stage has 32 devices. Grow the connected core
            # in plan order, then include every edge within the selection.
            names = core.copy()
            while len(names) < size:
                for edge in plan.links:
                    ends = {edge.device_a, edge.device_b}
                    if len(ends & names) == 1:
                        names.update(ends)
                        break
                else:
                    raise ValueError("No connected 32-device sample")
        devices = [
            _device(d.name, d.model, d.x, d.y) for d in plan.devices if d.name in names
        ]
        edges = [
            dict(
                device_a=e.device_a,
                port_a=e.port_a,
                device_b=e.device_b,
                port_b=e.port_b,
                cable=PT_CONNECT_TYPE[e.cable],
            )
            for e in plan.links
            if e.device_a in names and e.device_b in names
        ]
        if (len(devices), len(edges)) != (size, links):
            raise ValueError("CP-SCALE sample changed")
        extra = dict(
            device_a="Router3",
            port_a="FastEthernet0/1",
            device_b="Switch10",
            port_b="FastEthernet0/24",
            cable=PT_CONNECT_TYPE["straight"],
        )
        models = {d["name"]: d["model"] for d in devices}
        for side in ("a", "b"):
            model = resolve_model(models[extra[f"device_{side}"]])
            if not model or extra[f"port_{side}"] not in {
                p.full_name for p in model.ports
            }:
                raise ValueError("Unknown synthetic link port")
        fixtures.append(
            dict(
                source=stage.name,
                subset=stage == Stage.FLOOR1,
                devices=devices,
                links=edges,
                extra=extra,
            )
        )
    return fixtures


def benchmark() -> dict:
    """Measure validated handler calls only. Abort on drift or failed controls."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node required for the offline benchmark")
    data = json.dumps(_fixtures(), separators=(",", ":"))
    with TemporaryDirectory() as folder:
        root = Path(folder)
        manifest = assemble(root)
        run = subprocess.run(
            [node, Path(__file__).with_suffix(".js"), root / "main.js"],
            input=data,
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            timeout=120,
        )
    return {
        "offline": True,
        "scope": "Handler API calls on synthetic objects, excluding protocol and transport",
        "incomplete_fixture": True,
        "omissions": [
            "unused ports except two",
            "IP getters",
            "power objects",
            "antennas",
        ],
        "seeding": "Synthetic device creation, including unsupported models",
        "build": manifest["build"],
        "source_sha256": manifest["source_sha256"],
        "fixture_sha256": hashlib.sha256(data.encode()).hexdigest(),
        "runs": json.loads(run.stdout),
    }


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
