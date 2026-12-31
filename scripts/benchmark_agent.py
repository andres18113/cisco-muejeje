"""Replay offline fault schedules and time the agent's simulated scheduler tick."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .build_agent import assemble
else:
    from build_agent import assemble


def main() -> None:
    """Run only the locally assembled agent against the in-memory Node harness."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sequences", type=int, default=100_000)
    parser.add_argument("--samples", type=int, default=1_000)
    parser.add_argument("--seed", type=int, default=20261226)
    args = parser.parse_args()
    if not 0 < args.samples <= 9_000 or not 0 < args.sequences <= 100_000:
        parser.error("workload out of range (samples 1..9000, sequences 1..100000)")
    if not 0 <= args.seed <= 0xFFFFFFFF:
        parser.error("seed out of range (0..4294967295)")
    node = shutil.which("node")
    if not node:
        parser.error("Node required for the offline benchmark")
    with TemporaryDirectory(prefix="agent-benchmark-") as stage:
        manifest = assemble(Path(stage))
        result = subprocess.run(
            [
                node,
                str(Path(__file__).with_suffix(".js")),
                str(Path(stage) / "main.js"),
                str(args.sequences),
                str(args.samples),
                str(args.seed),
            ],
            check=True,
            timeout=300,
            stdout=subprocess.PIPE,
            text=True,
        )
        report = json.loads(result.stdout)
        if report["build"] != manifest["build"]:
            raise RuntimeError("Benchmark build mismatch")
        print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
