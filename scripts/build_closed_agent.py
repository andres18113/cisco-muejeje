"""Assemble a one-trial, fixed-plan resource module from this checkout."""

import argparse
import hashlib
import json
import re
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "EXTENSION"
PROFILES = ("hardware", "routing-core", "full")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _constant(name: str, value: object) -> bytes:
    literal = json.dumps(value, separators=(",", ":"), allow_nan=False, sort_keys=True)
    return b"var " + name.encode("ascii") + b" = " + literal.encode("ascii") + b";"


def render(
    profile: str, trial: str, *, traffic: bool = False, integrated: bool = False
) -> dict[str, bytes]:
    """Bind one specific reviewed plan and private output slot to the engine."""
    if profile not in (
        *PROFILES,
        "radio-sample",
        "radio-cross",
        "radio-discovery",
        "radio-profile-only",
        "radio-stock",
        "radio-align",
        "radio-six",
        "radio-zone",
    ) or not re.fullmatch("[0-9a-f]{32}", trial):
        raise ValueError("Invalid closed profile or trial")
    # Run as an isolated CLI too, without adding scripts or the checkout to sys.path.
    compiler = runpy.run_path(str(ROOT / "scripts" / "closed_plan.py"))
    plan = compiler["compile_plan"](ROOT, profile)
    inputs = []

    def load(name: str) -> bytes:
        path = EXT / name
        if path.resolve() != path:
            raise ValueError("Redirected module source")
        data = path.read_text(encoding="utf-8").encode()
        inputs.append({"file": name, "sha256": _sha(data)})
        return data

    # Share only the lifecycle and scalar validators. There is no generic
    # mailbox reader, operation table, user-supplied command or eval path.
    protocol = load("agent/protocol.js")
    lifecycle = load("agent/main.js")
    for data, marker in (
        (protocol, b"function cmEnvelope("),
        (lifecycle, b"function cmPoll("),
        (lifecycle, b"function main()"),
    ):
        if data.count(marker) != 1:
            raise ValueError("Review lifecycle boundaries")
    page = load("panel/index.html")
    steps = _constant("CM_PLAN", plan)
    pieces = [
        _constant("CM_TRIAL", trial),
        _constant("CM_PANEL_SHA256", _sha(page)),
        steps,
        protocol[: protocol.index(b"function cmEnvelope(")],
        lifecycle[: lifecycle.index(b"function cmPoll(")],
        lifecycle[lifecycle.index(b"function main()") :],
        load("panel/engine.js"),
        load("deployment/session.js"),
        load("deployment/physical.js"),
    ]
    if profile in (
        "radio-profile-only",
        "radio-stock",
        "radio-align",
        "radio-six",
        "radio-zone",
    ):
        pieces.append(load("deployment/configuration.js"))
    elif plan["actions"]:
        pieces.extend(
            load(f"deployment/{source}.js")
            for source in (
                "running",
                "configuration",
                "rip",
                "telemetry",
                "persistence",
                "inspection",
            )
        )
    if profile == "full":
        pieces.extend(
            [
                load("deployment/settle.js"),
                load("deployment/reopen-settle.js"),
                load("deployment/clients.js"),
                load("deployment/discovery.js"),
            ]
        )
    if profile.startswith("radio-"):
        pieces.append(load("deployment/radio-pilot.js"))
    if profile == "radio-discovery":
        pieces.append(load("deployment/radio-discovery.js"))
    if profile == "radio-profile-only":
        pieces.append(load("deployment/radio-profile-only.js"))
    if profile in ("radio-stock", "radio-align", "radio-six", "radio-zone"):
        # Share only scalar diagnostics and the DHCP parser.
        ref = load("deployment/radio-profile-only.js")
        a, b, c = (
            b"function cmRadioMac(",
            b"function cmRadioFactory(",
            b"function cmProfileOnlyRow(",
        )
        if any(ref.count(k) != 1 for k in (a, b, c)):
            raise ValueError("Review radio helper boundaries")
        pieces.extend([ref[ref.index(a) : ref.index(b)], ref[ref.index(c) :]])
        if profile == "radio-six":
            pieces.append(load("deployment/radio-align.js"))
        pieces.append(load(f"deployment/{profile}.js"))
    if integrated:
        if profile != "full":
            raise ValueError("Integrated deployment requires full")
        helpers = load("deployment/radio-profile-only.js")
        start, end, leases = (
            b"function cmRadioMac(",
            b"function cmRadioFactory(",
            b"function cmRadioLeases(",
        )
        if any(helpers.count(fn) != 1 for fn in (start, end, leases)):
            raise ValueError("Review shared radio helpers")
        pieces.extend(
            [
                helpers[helpers.index(start) : helpers.index(end)],
                helpers[helpers.index(leases) :],
                load("deployment/iot.js"),
                load("deployment/traffic-arp.js"),
            ]
        )
    if traffic or integrated:
        if profile != "full":
            raise ValueError("Traffic requires full")
        pieces.append(load("deployment/traffic.js"))
    pieces.append(load("deployment/runner.js"))
    body = b"\n".join(pieces)
    if profile in ("radio-stock", "radio-align", "radio-six", "radio-zone") and (
        b"setCurrentProfile" in body
        or b"addProfile" in body
        or body.count(b".moveByInPhysicalWS(") != 1
        or body.count(b".setSsid(") != 1
    ):
        raise ValueError("Unexpected factory radio effects")
    build = _sha(body)
    bundle = _constant("CM_BUILD", build) + b"\n" + body
    if not bundle.isascii() or len(bundle) > 950_000:
        raise ValueError("Invalid closed module size or encoding")
    manifest = {
        "module": "org.ciscomuejeje.agent",
        "version": "1.1.0",
        "pt": "9.0.1.0858",
        "protocol": 1,
        "profile": profile,
        "trial": trial,
        "plan_sha256": _sha(steps),
        "build": build,
        "source_sha256": _sha(bundle),
        "interface": {"file": "Interface0.htm", "sha256": _sha(page)},
        "inputs": inputs,
    }
    return {
        "main.js": bundle,
        "Interface0.htm": page,
        "manifest.json": (json.dumps(manifest, indent=2) + "\n").encode(),
    }


def check_exports(
    assets: dict[str, bytes], output: Path, script: Path, page: Path
) -> None:
    """Require two distinct stopped exports and an unchanged three-file kit."""
    common = runpy.run_path(str(ROOT / "scripts" / "build_agent.py"))
    single = common["_single_file"]
    if {path.name for path in output.iterdir()} != set(assets):
        raise ValueError("Unexpected staged files")
    for name, content in assets.items():
        if single(output / name) != content:
            raise ValueError("Staged kit differs from this checkout")
    if script.samefile(page):
        raise ValueError("Expected two independent exports")
    for name, path in (("main.js", script), ("Interface0.htm", page)):
        if any(path.samefile(output / filename) for filename in assets):
            raise ValueError("Export aliases staged input")
        if not common["_editor_matches"](single(path), assets[name]):
            raise ValueError("Independent export differs")


def main() -> None:
    """Write to a new directory or compare both independent editor exports."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        choices=(
            *PROFILES,
            "radio-sample",
            "radio-cross",
            "radio-discovery",
            "radio-profile-only",
            "radio-stock",
            "radio-align",
            "radio-six",
            "radio-zone",
        ),
        required=True,
    )
    parser.add_argument("--trial", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify-loaded", type=Path)
    parser.add_argument("--verify-interface", type=Path)
    parser.add_argument("--integrated", action="store_true")
    parser.add_argument("--traffic", action="store_true")
    args = parser.parse_args()
    if bool(args.verify_loaded) != bool(args.verify_interface):
        parser.error("Supply both readbacks together")
    assets = render(
        args.profile, args.trial, traffic=args.traffic, integrated=args.integrated
    )
    if args.verify_loaded:
        check_exports(assets, args.output, args.verify_loaded, args.verify_interface)
    else:
        if args.output.resolve().is_relative_to(EXT):
            parser.error("Stage outside the source tree")
        args.output.mkdir(parents=True, exist_ok=False)
        for name, content in assets.items():
            with (args.output / name).open("xb") as stream:
                stream.write(content)
    print(json.loads(assets["manifest.json"])["build"])


if __name__ == "__main__":
    main()
