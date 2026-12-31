"""Compare warm CP-SCALE topology reads on two offline file transports.

Run from the source checkout with python -m tests.benchmark_v5_topology.
Measure FastMCP.call_tool through the local filesystem and a separate Node
process. Both engines see the same synthetic Cisco network. No Packet Tracer,
network server, native deployment, or stdio serialization participates.
"""

import argparse
import asyncio
import hashlib
import json
import math
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp.tool_channel import ToolChannel
from packet_tracer_mcp.adapters.mcp.topology_tools import register_topology_tools
from packet_tracer_mcp.agent_server import create_server
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
)
from packet_tracer_mcp.infrastructure.execution.file_bridge import FileBridge
from scripts.benchmark_agent_scale import _ClockedMailbox
from scripts.build_agent import assemble
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)
from tests.test_agent_enterprise import _fixture

_HERE = Path(__file__).resolve().parent
_QUERY = "pt_query_topology"


def _oracle(fixture: dict) -> bytes:
    """Construct the expected public text independently of either formatter."""
    devices = fixture["devices"]
    if (len(devices), len(fixture["links"])) != (314, 219):
        raise ValueError("Reassess the changed CP-SCALE fixture")
    lines = ["DEVICES:314|LINKS:219", ""]
    for name, device in devices.items():
        endpoint = device.get("endpoint", {})
        ports = [
            f"{p}={endpoint['address']}/{endpoint['mask']}"
            if p == endpoint.get("port") and endpoint["address"] != "0.0.0.0"
            else p
            for p in device["ports"]
        ]
        suffix = f"  ({','.join(ports)})" if ports else ""
        lines.append(f"  {name:<20} [{device['model']}]{suffix}")
    return "\n".join(lines).encode()


def _require_match(actual: str, expected: bytes) -> None:
    if actual.encode() != expected:
        raise RuntimeError("CP-SCALE topology text differs from the fixture")


class _ClockedBridge(FileBridge):
    elapsed_ns = 0
    dispatches = 0

    def send_and_wait(self, js_code: str, timeout: float = 12.0) -> str | None:
        """Measure the existing host read including file publication and polling."""
        started = time.perf_counter_ns()
        answer = super().send_and_wait(js_code, timeout)
        self.elapsed_ns += time.perf_counter_ns() - started
        self.dispatches += 1
        return answer


def _legacy(bridge: FileBridge) -> FastMCP:
    def forbid_selection(*args, **kwargs):
        raise RuntimeError("Transport switching is outside the benchmark")

    channel = ToolChannel(
        lambda: None if bridge.pt_alive() else "No synthetic heartbeat",
        bridge.send_and_wait,
        forbid_selection,
    )
    server = FastMCP("V5 offline")
    register_topology_tools(server, channel)
    return server


async def _measure(
    server: FastMCP,
    host: _ClockedMailbox | _ClockedBridge,
    expected: bytes,
    samples: int,
) -> list[dict]:
    rows = []
    for i in range(samples + 1):
        before, calls = host.elapsed_ns, host.dispatches
        start = time.perf_counter_ns()
        reply = await server.call_tool(_QUERY, {})
        total = time.perf_counter_ns() - start
        body = reply[0] if isinstance(reply, tuple) else reply
        if len(body) != 1 or body[0].type != "text" or host.dispatches != calls + 1:
            raise RuntimeError("Expected one topology response per call")
        _require_match(body[0].text, expected)
        if i:  # Discard one initial read for each independent burst.
            rows.append(
                dict(
                    end_to_end_ms=total / 1e6,
                    transport_ms=(host.elapsed_ns - before) / 1e6,
                )
            )
    return rows


def _burst(
    node: str, stage: Path, mode: str, build: str, expected: bytes, samples: int
) -> list[dict]:
    host: _ClockedBridge | _ClockedMailbox
    root = stage / "packet-tracer-mcp" / "agent" / "v1"
    if mode == "v5":
        command = [node, str(_HERE / "benchmark_v5_topology.js")]
        host = _ClockedBridge(stage / "synthetic-v5")
        server = _legacy(host)
    else:
        command = [
            node,
            str(_HERE / "agent_bundle.js"),
            str(stage / "main.js"),
            "isolated",
            "enterprise",
        ]
        host = _ClockedMailbox(build, root)
        server = create_server(host)
    with (stage / "fixture.json").open("rb") as source:
        process = subprocess.Popen(
            command, cwd=stage, stdin=source, stdout=subprocess.DEVNULL
        )
        try:
            deadline = time.monotonic() + 8
            while not (
                host.pt_alive()
                if isinstance(host, FileBridge)
                else any(root.glob("*/engine.json"))
            ):
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"{mode} fixture unavailable")
                time.sleep(0.01)
            if isinstance(host, _ClockedMailbox):
                host.identity()
            result = asyncio.run(_measure(server, host, expected, samples))
            if process.poll() is not None or (
                isinstance(host, _ClockedMailbox) and host.pending
            ):
                raise RuntimeError(f"Incomplete {mode} burst")
            return result
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)


def _summarize(rows: list[dict]) -> dict:
    def percentiles(key: str) -> dict:
        values = sorted(r[key] for r in rows)
        return {
            f"p{p}": round(values[math.ceil(len(values) * p / 100) - 1], 3)
            for p in (50, 95)
        }

    return {
        "end_to_end_ms": percentiles("end_to_end_ms"),
        "transport_ms": percentiles("transport_ms"),
        "samples": rows,
    }


def benchmark(samples: int = 10) -> dict:
    """Run balanced bursts. A single mismatch invalidates the complete comparison."""
    if type(samples) is not int or not 1 <= samples <= 20:
        raise ValueError("Require 1 to 20 measured calls per burst")
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node required for the offline benchmark")
    plan = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    if not plan.valid:
        raise RuntimeError("Invalid CP-SCALE fixture")
    # Keep the original category-based inputs for published timing comparisons.
    fixture = _fixture(plan, legacy_types=True)
    expected = _oracle(fixture)
    encoded = json.dumps(fixture, separators=(",", ":")).encode()
    timings: dict[str, list[dict]] = {"agent": [], "v5": []}
    order = ["v5", "agent", "agent", "v5"]
    with TemporaryDirectory(prefix="cm-topology-") as folder:
        base = Path(folder)
        manifest = assemble(base)
        for index, mode in enumerate(order):
            stage = base / str(index)
            stage.mkdir()
            (stage / "fixture.json").write_bytes(encoded)
            if mode == "agent":
                shutil.copyfile(base / "main.js", stage / "main.js")
            timings[mode].extend(
                _burst(node, stage, mode, manifest["build"], expected, samples)
            )
    return {
        "offline": True,
        "scope": "FastMCP.call_tool through each file transport to synthetic Node IPC",
        "operation": _QUERY,
        "devices": 314,
        "links": 219,
        "response_bytes": len(expected),
        "response_sha256": hashlib.sha256(expected).hexdigest(),
        "fixture_sha256": hashlib.sha256(encoded).hexdigest(),
        "agent_build": manifest["build"],
        "v5_source_sha256": hashlib.sha256(
            (_HERE.parent / "EXTENSION/script-engine/main.js").read_bytes()
        ).hexdigest(),
        "order": order,
        "warmups_per_burst": 1,
        "percentiles": "nearest rank across both bursts",
        "transport_scope": "included in end-to-end, from host dispatch to receipt",
        "samples_per_backend": samples * 2,
        "all_results_match": True,
        **{name: _summarize(rows) for name, rows in timings.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=10, help="Calls per burst")
    print(json.dumps(benchmark(parser.parse_args().samples), sort_keys=True))
