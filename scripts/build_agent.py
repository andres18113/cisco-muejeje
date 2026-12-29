"""Prepare deterministic inputs for the Cisco PT Script Module authoring UI."""

import argparse
import hashlib
import json
from pathlib import Path

from packet_tracer_mcp.shared.utils import resolve_within

SOURCE = Path(__file__).resolve().parents[1] / "EXTENSION" / "agent"
PANEL = SOURCE.parent / "panel"
PANEL_FILES = ("index.html", "engine.js")
INTERFACE = "Interface0.htm"
_PIN = b"var CM_PANEL_SHA256 = "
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


def assemble(
    output: Path,
    source: Path = SOURCE,
    *,
    panel: bool = False,
    panel_resource: bool = False,
) -> dict:
    """Build one script without importing any browser or third-party globals."""
    if panel and panel_resource:
        raise ValueError("Choose one panel format")
    if {p.name for p in source.iterdir() if p.name != "README.md"} != set(FILES):
        raise ValueError("Unexpected agent import set")
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Use an output directory outside the source tree")
    if (panel or panel_resource) and (
        output.resolve().is_relative_to(PANEL.resolve())
        or {p.name for p in PANEL.iterdir()} != set(PANEL_FILES)
    ):
        raise ValueError("Unexpected panel input or output path")
    # Prevent a stale interface from being shipped alongside a different build.
    has_interface = (output / INTERFACE).exists()
    if has_interface != panel_resource and (
        has_interface or (output / "main.js").exists()
    ):
        raise ValueError("Use a separate output directory for the custom interface")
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
    interface = None
    if panel or panel_resource:
        for name in PANEL_FILES:
            path = resolve_within(PANEL, name)
            if path != PANEL.resolve() / name or not path.is_file():
                raise ValueError("Invalid panel entry")
            data = path.read_text(encoding="utf-8").encode()
            if not data.strip():
                raise ValueError("Empty panel input")
            inputs.append({"file": "panel/" + name, "sha256": _digest(data)})
            if name == "index.html" and panel_resource:
                interface = data
                # Bind the separate HTML to the same build identity as the engine.
                parts.append(_PIN + json.dumps(_digest(data)).encode("ascii") + b";")
            elif name == "index.html":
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
    assets = {"main.js": bundle}
    if interface is not None:
        manifest["interface"] = {"file": INTERFACE, "sha256": _digest(interface)}
        assets[INTERFACE] = interface
    assets["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    output.mkdir(parents=True, exist_ok=True)
    for filename, payload in assets.items():
        destination = resolve_within(output, filename)
        if destination != output.resolve() / filename:
            raise ValueError("Refusing redirected output")
        destination.write_bytes(payload)
    return manifest


def _editor_matches(export: Path, trusted: bytes) -> bool:
    """Compare Windows editor output without rewriting the evidence."""
    data = export.read_bytes().replace(b"\r\n", b"\n")
    return b"\r" not in data and data == trusted


def verify_loaded(output: Path, loaded: Path, *, interface: Path | None = None) -> bool:
    """Compare independently exported inputs with the trusted local manifest."""
    expected = json.loads(resolve_within(output, "manifest.json").read_bytes())
    main = resolve_within(output, "main.js")
    script = main.read_bytes()
    if expected["source_sha256"] != _digest(script):
        return False
    if _PIN not in script:
        return (
            loaded.read_bytes() == script
            and "interface" not in expected
            and interface is None
            and not (output / INTERFACE).exists()
        )
    staged = resolve_within(output, INTERFACE)
    if interface is None or not interface.is_file() or not staged.is_file():
        return False
    page = staged.read_bytes()
    digest = _digest(page)
    header, _, body = script.partition(b"\n")
    build = _digest(body)
    inputs = expected.get("inputs")
    if not isinstance(inputs, list) or not all(isinstance(row, dict) for row in inputs):
        return False
    pages = [row for row in inputs if row.get("file") == "panel/index.html"]
    return (
        expected.get("build") == build
        and header == b'var CM_BUILD = "' + build.encode("ascii") + b'";'
        and pages == [{"file": "panel/index.html", "sha256": digest}]
        and expected.get("interface") == {"file": INTERFACE, "sha256": digest}
        and _PIN + json.dumps(digest).encode("ascii") + b";" in script
        and not loaded.samefile(main)
        and not interface.samefile(staged)
        and _editor_matches(loaded, script)
        and _editor_matches(interface, page)
    )


def panel_options(parser: argparse.ArgumentParser) -> None:
    """Keep both CLI tools on the same mutually exclusive panel modes."""
    choices = parser.add_mutually_exclusive_group()
    choices.add_argument(
        "--panel", action="store_true", help="Embed the local view in main.js"
    )
    choices.add_argument(
        "--panel-resource",
        action="store_true",
        help="Stage a separate Custom Interface named Interface0.htm",
    )


def main() -> None:
    """Stage authoring inputs, or check a separately obtained source readback."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    panel_options(parser)
    parser.add_argument("--verify-loaded", type=Path)
    parser.add_argument("--verify-interface", type=Path)
    args = parser.parse_args()
    output = args.output or Path("dist") / (
        "agent-resource" if args.panel_resource else "agent"
    )
    if args.verify_interface is not None and args.verify_loaded is None:
        parser.error("--verify-interface requires --verify-loaded")
    if args.verify_loaded is not None:
        if args.panel_resource and args.verify_interface is None:
            parser.error("A resource build requires --verify-interface")
        if not verify_loaded(
            output, args.verify_loaded, interface=args.verify_interface
        ):
            raise SystemExit("Source readback differs from the build manifest")
        if args.verify_interface is not None:
            print("Both inputs match under the CRLF-to-LF editor policy")
        else:
            print("Source readback matches the staged bytes")
        return
    manifest = assemble(output, panel=args.panel, panel_resource=args.panel_resource)
    inputs = "main.js and Interface0.htm" if args.panel_resource else "main.js"
    print("Prepared", inputs, "for manual Cisco import. Build", manifest["build"])


if __name__ == "__main__":
    main()
