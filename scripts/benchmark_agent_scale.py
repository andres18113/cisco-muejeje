"""Time identical direct CP-SCALE endpoint reads against a separate Node process.

Invoke from the source checkout with python -m scripts.benchmark_agent_scale.
The workload uses semantic endpoint IDs, canonical interface names and
synthetic address data. No simulator, legacy bridge, MCP network socket or
stdio serialization participates. Measured adapter times include dispatch.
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

from packet_tracer_mcp.agent_server import create_server
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentRequest,
    DispatchResult,
)
from packet_tracer_mcp.domain.enterprise.scenarios.cp_scale_physical import (
    cp_scale_physical_design,
)
from packet_tracer_mcp.infrastructure.agent import MailboxAgent
from scripts.build_agent import assemble


def _fixture() -> list[dict]:
    bindings = [
        b
        for site in cp_scale_physical_design().sites
        for b in site.endpoint_bindings
        if b.endpoint_model in {"PC-PT", "Laptop-PT", "Printer-PT"}
    ]
    if len(bindings) != 113 or len({b.endpoint_id for b in bindings}) != 113:
        raise ValueError("Reassess the changed CP-SCALE workload")
    return [
        {
            "name": b.endpoint_id,
            "port": b.endpoint_port,
            "address": f"192.0.2.{i + 1}",
            "mask": "255.255.255.0",
            "gateway": "192.0.2.254",
            "dns": "192.0.2.253",
            "dhcp": bool(i % 2),
        }
        for i, b in enumerate(bindings)
    ]


class _ClockedMailbox(MailboxAgent):
    elapsed_ns = 0
    dispatches = 0

    def dispatch(self, request: AgentRequest) -> DispatchResult:
        """Time transport, kernel and simulated native work together."""
        start = time.perf_counter_ns()
        result = super().dispatch(request)
        self.elapsed_ns += time.perf_counter_ns() - start
        self.dispatches += 1
        return result


def _timing(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    return {
        f"p{p}": round(ordered[math.ceil(len(samples) * p / 100) - 1], 3)
        for p in (50, 95)
    }


async def _measure(agent: _ClockedMailbox, rows: list[dict], samples: int) -> dict:
    server = create_server(agent, operations=True)
    identity = agent.identity()
    targets = [{"name": r["name"], "port": r["port"]} for r in rows]

    async def call(name: str, args: dict) -> dict:
        result = await server.call_tool(name, args)
        value = result[1] if isinstance(result, tuple) else result
        if isinstance(value, list) and len(value) == 1 and value[0].type == "text":
            value = json.loads(value[0].text)
        if not isinstance(value, dict) or value.get("outcome") != "COMPLETED":
            raise RuntimeError(f"Incomplete public read via {name}")
        return value

    report = {k: {"dispatch_ms": [], "adapter_ms": []} for k in ("single", "batch")}
    # One complete, unmeasured warm-up pair. Alternate order thereafter.
    for index in range(samples + 1):
        order = ("batch", "single") if index % 2 else ("single", "batch")
        for mode in order:
            agent.elapsed_ns = 0
            agent.dispatches = 0
            start = time.perf_counter_ns()
            if mode == "single":
                observed = [
                    (await call("pt_agent_endpoint", t))["value"] for t in targets
                ]
            else:
                observed = (await call("pt_agent_endpoints", {"targets": targets}))[
                    "results"
                ]
            elapsed = time.perf_counter_ns() - start
            if json.dumps(observed, sort_keys=True) != json.dumps(rows, sort_keys=True):
                raise RuntimeError(
                    "Endpoint results differ from the independent oracle"
                )
            count = len(rows) if mode == "single" else 1
            if agent.pending or agent.dispatches != count:
                raise RuntimeError("Unexpected dispatch count or outstanding work")
            if index:
                report[mode]["dispatch_ms"].append(agent.elapsed_ns / 1e6)
                report[mode]["adapter_ms"].append(elapsed / 1e6)
    return {
        "build": identity.build,
        "observations_per_sweep": len(rows),
        "paired_sweeps": samples,
        "all_results_match": True,
        "fixture_sha256": hashlib.sha256(
            json.dumps(rows, sort_keys=True).encode()
        ).hexdigest(),
        "offline": True,
        "units": "milliseconds per complete sweep, nearest-rank percentiles",
        "scope": "FastMCP.call_tool to Node synthetic IPC and back. Dispatch is included.",
        **{
            mode: {metric: _timing(values) for metric, values in timings.items()}
            for mode, timings in report.items()
        },
    }


def benchmark(samples: int, count: int, tick_ms: int) -> dict:
    """Run bounded paired sweeps with a private filesystem and a fresh kernel."""
    if not (1 <= samples <= 20 and 1 <= count <= 113 and tick_ms in (0, 2, 100)):
        raise ValueError(
            "Require 1..20 samples, 1..113 targets and production cadence (0) or a 2 or 100 ms tick"
        )
    if (samples + 1) * (count + 1) * tick_ms > 180_000:
        raise ValueError("Excessive tick budget, reduce samples or targets")
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node required for offline benchmark")
    rows = _fixture()[:count]
    with TemporaryDirectory(prefix="cm-offline-") as stage:
        base = Path(stage)
        manifest = assemble(base)
        (base / "fixture.json").write_text(json.dumps(rows), encoding="utf-8")
        mailbox = base / "packet-tracer-mcp" / "agent" / "v1"
        poll = 0.002 if tick_ms == 2 else 0.02
        agent = _ClockedMailbox(manifest["build"], mailbox, poll=poll)
        child = subprocess.Popen(
            [
                node,
                str(Path(__file__).with_suffix(".js")),
                str(base / "main.js"),
                str(tick_ms),
            ]
        )
        try:
            limit = time.monotonic() + 10
            while not (base / "ready").exists():
                if child.poll() is not None or time.monotonic() >= limit:
                    raise RuntimeError("Node kernel unavailable")
                time.sleep(0.01)
            result = asyncio.run(_measure(agent, rows, samples))
            result.update(tick_ms=tick_ms or None, poll_ms=int(poll * 1000))
            return result
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


def main() -> None:
    """Print a benchmark only when every single and batched row matches."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--targets", type=int, default=113)
    parser.add_argument(
        "--tick-ms",
        type=int,
        choices=(0, 2, 100),
        default=0,
        help="0 uses the production scheduler",
    )
    args = parser.parse_args()
    print(
        json.dumps(benchmark(args.samples, args.targets, args.tick_ms), sort_keys=True)
    )


if __name__ == "__main__":
    main()
