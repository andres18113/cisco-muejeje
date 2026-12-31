"""Prepare a Cisco Script Module kit or compare independent editor exports."""

import argparse
import hashlib
import json
import os
import stat
from codecs import BOM_UTF8
from pathlib import Path

from packet_tracer_mcp.shared.utils import resolve_within

SOURCE = Path(__file__).resolve().parents[1] / "EXTENSION" / "agent"
PANEL = SOURCE.parent / "panel"
PANEL_FILES = ("index.html", "engine.js")
INTERFACE = "Interface0.htm"
_PIN = b"var CM_PANEL_SHA256 = "
_READ_LIMIT = 1 << 20
_UNUSABLE = (
    "A required file is missing or unusable. "
    "Check the original checkout, kit and independent exports."
)
_DIFFERENT = "Source readback differs from the expected build or staged files."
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
    manifest, assets = _render(source, panel=panel, panel_resource=panel_resource)
    assets["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    output.mkdir(parents=True, exist_ok=True)
    for filename, payload in assets.items():
        destination = resolve_within(output, filename)
        if destination != output.resolve() / filename:
            raise ValueError("Refusing redirected output")
        destination.write_bytes(payload)
    return manifest


def _render(
    source: Path, *, panel: bool, panel_resource: bool
) -> tuple[dict, dict[str, bytes]]:
    """Calculate the kit from the checkout without writing to the staging area."""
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
    return manifest, assets


def _single_file(path: Path) -> bytes:
    entry = path.lstat()
    if (
        not stat.S_ISREG(entry.st_mode)
        or entry.st_nlink != 1
        or getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("Expected a single regular file")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(entry, opened) or opened.st_nlink != 1:
            raise ValueError("File identity changed")
        data = stream.read(_READ_LIMIT + 1)
    if not data or len(data) > _READ_LIMIT or data.startswith(BOM_UTF8):
        raise ValueError("Invalid readback")
    return data


def _unique(pairs: list[tuple[str, object]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate manifest key")
    return fields


def _export(path: Path, staged: Path) -> bytes:
    if path.samefile(staged):
        raise ValueError("Expected an independent export")
    return _single_file(path)


def _editor_matches(export: bytes, trusted: bytes) -> bool:
    """Compare Windows editor output without rewriting the evidence."""
    data = export.replace(b"\r\n", b"\n")
    return b"\r" not in data and data == trusted


def _readback_error(output: Path, loaded: Path, interface: Path | None) -> str | None:
    try:
        raw = _single_file(output / "manifest.json")
        expected = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if not isinstance(expected, dict):
            return _UNUSABLE
        main = output / "main.js"
        script = _single_file(main)
        exported = _export(loaded, main)
        if interface is None:
            matches = (
                _PIN not in script
                and "interface" not in expected
                and not (output / INTERFACE).exists()
                and expected.get("source_sha256") == _digest(script)
                and exported == script
            )
        else:
            identity, assets = _render(SOURCE, panel=False, panel_resource=True)
            staged = output / INTERFACE
            page = _single_file(staged)
            exported_page = _export(interface, staged)
            # Dict equality alone equates JSON true and 1.0 with protocol 1.
            matches = (
                type(expected.get("protocol")) is int
                and expected == identity
                and script == assets["main.js"]
                and page == assets[INTERFACE]
                and _editor_matches(exported, script)
                and _editor_matches(exported_page, page)
            )
    except (OSError, ValueError, RecursionError):
        return _UNUSABLE
    return None if matches else _DIFFERENT


def verify_loaded(output: Path, loaded: Path, *, interface: Path | None = None) -> bool:
    """Check independent editor exports, returning False for any unusable input.

    Single-script kits require byte equality with the staged script. A separate
    interface also requires the original build checkout and allows CRLF to LF
    conversion in both exports. Neither check attests the running module.
    """
    return _readback_error(output, loaded, interface) is None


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
        if args.panel and args.verify_interface is not None:
            parser.error("An embedded panel has no separate interface")
        if args.panel_resource and args.verify_interface is None:
            parser.error("A resource build requires --verify-interface")
        error = _readback_error(output, args.verify_loaded, args.verify_interface)
        if error:
            parser.exit(1, error + "\n")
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
