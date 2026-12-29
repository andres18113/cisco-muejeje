"""Prepare deterministic inputs for the Cisco PT Script Module authoring UI."""

import argparse
import hashlib
import json
from pathlib import Path

from packet_tracer_mcp.shared.utils import resolve_within

SOURCE = Path(__file__).resolve().parents[1] / "EXTENSION" / "agent"
PANEL = SOURCE.parent / "panel"
PANEL_FILES = ("index.html", "engine.js")
FILES = (
    "operations.js",
    "lab.js",
    "ios.js",
    "services.js",
    "scale.js",
    "protocol.js",
    "main.js",
)


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def assemble(output: Path, source: Path = SOURCE, *, panel: bool = False) -> dict:
    """Build one script without importing any browser or third-party globals."""
    if {p.name for p in source.iterdir() if p.name != "README.md"} != set(FILES):
        raise ValueError("Unexpected agent import set")
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Use an output directory outside the source tree")
    if panel and (
        output.resolve().is_relative_to(PANEL.resolve())
        or {p.name for p in PANEL.iterdir()} != set(PANEL_FILES)
    ):
        raise ValueError("Unexpected panel input or output path")
    parts = []
    inputs = []
    for name in FILES:
        path = resolve_within(source, name)
        if path != source.resolve() / name or not path.is_file():
            raise ValueError("Invalid source entry")
        data = path.read_text(encoding="utf-8").encode()
        if not data.strip():
            raise ValueError("Empty source")
        inputs.append({"file": name, "sha256": _digest(data)})
        parts.append(data)
    if panel:
        for name in PANEL_FILES:
            path = resolve_within(PANEL, name)
            if path != PANEL.resolve() / name or not path.is_file():
                raise ValueError("Invalid panel entry")
            data = path.read_text(encoding="utf-8").encode()
            if not data.strip():
                raise ValueError("Empty panel input")
            inputs.append({"file": "panel/" + name, "sha256": _digest(data)})
            if name == "index.html":
                quoted = json.dumps(data.decode(), ensure_ascii=True).encode("ascii")
                parts.append(b"var CM_PANEL_HTML = " + quoted + b";")
            else:
                parts.append(data)
    body = b"\n".join(parts)
    build = _digest(body)
    bundle = b"var CM_BUILD = " + json.dumps(build).encode("ascii") + b";\n" + body
    manifest = {
        "module": "org.ciscomuejeje.agent",
        "version": "1.1.0",
        "protocol": 1,
        "pt": "9.0.1.0858",
        "build": build,
        "source_sha256": _digest(bundle),
        "inputs": inputs,
    }
    output.mkdir(parents=True, exist_ok=True)
    for filename, payload in (
        ("main.js", bundle),
        ("manifest.json", (json.dumps(manifest, indent=2) + "\n").encode()),
    ):
        destination = resolve_within(output, filename)
        if destination != output.resolve() / filename:
            raise ValueError("Refusing redirected output")
        destination.write_bytes(payload)
    return manifest


def verify_loaded(output: Path, loaded: Path) -> bool:
    """Compare exact bytes independently of the agent's reported build."""
    expected = json.loads(resolve_within(output, "manifest.json").read_bytes())
    return (
        _digest(loaded.read_bytes())
        == expected["source_sha256"]
        == _digest(resolve_within(output, "main.js").read_bytes())
    )


def main() -> None:
    """Stage authoring inputs, or check a separately obtained source readback."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist") / "agent")
    parser.add_argument("--panel", action="store_true")
    parser.add_argument("--verify-loaded", type=Path)
    args = parser.parse_args()
    if args.verify_loaded is not None:
        if not verify_loaded(args.output, args.verify_loaded):
            raise SystemExit("Source readback differs from the build manifest")
        print("Source readback matches the staged bytes")
        return
    manifest = assemble(args.output, panel=args.panel)
    print("Prepared main.js for manual Cisco import. Build", manifest["build"])


if __name__ == "__main__":
    main()
