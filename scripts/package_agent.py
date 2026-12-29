"""Prepare a reproducible local authoring kit for a first-party PT Script Module."""

import argparse
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from packet_tracer_mcp.shared.utils import resolve_within

if __package__:
    from .build_agent import FILES, PANEL, PANEL_FILES, SOURCE, assemble
else:
    from build_agent import FILES, PANEL, PANEL_FILES, SOURCE, assemble

_ARCHIVE = "Cisco-Muejeje-agent-source.zip"


def _sheet(manifest: dict) -> bytes:
    return """# Cisco-Muejeje agent authoring sheet

This ZIP contains source inputs for a local build. Packet Tracer creates the
encrypted .pts file. Use a separately authorized isolated session and follow
the preflight, stop conditions and cleanup procedure in README.md.

| Setting | Value |
| --- | --- |
| Target | Windows, Packet Tracer {pt} |
| Module ID | `{module}` |
| Version | {version} |
| Protocol | {protocol} |
| Build | `{build}` |
| SHA-256 of the root main.js | `{source_sha256}` |

1. Extract into a new folder. Compare the hash of the root main.js with the
   trusted build manifest. The source directory is for review only.
2. Select **Extensions → Scripting → New PT Script Module**. Enter the module
   ID and version above. Select On Demand and only the approved privileges.
3. In the Script Engine tab, import only the root main.js. Keep its ID
   `main.js`. Ensure there are no additional scripts, templates or web assets.
4. Use **Info → 6. Saving → Export** in the Scripting Interface to create a new .pts. Record its
   SHA-256 separately from the source digest. Avoid overwriting installed modules.
5. Follow README.md to verify the loaded source, session identity and read-only
   inventory, then stop and remove the temporary module. For controlled lab writes,
   compare the external artifact digest and the registered editor source
   against separate trusted pins. See the controlled installation procedure.

Cisco installed help references for this procedure are
`scriptModules_scriptingInterface.htm` and `scriptModules_tips.htm`.
""".format(**manifest).encode("utf-8")


def _text(source: Path, filename: str) -> bytes:
    path = resolve_within(source, filename)
    if path != source.resolve() / filename or not path.is_file():
        raise ValueError("Missing or redirected agent input")
    data = path.read_text(encoding="utf-8").encode()
    if not data.strip():
        raise ValueError("Empty agent input")
    return data


def package(output: Path, source: Path = SOURCE, *, panel: bool = False) -> Path:
    """Stage only declared inputs, then atomically replace the authoring ZIP."""
    if output.resolve().is_relative_to(source.resolve()) or (
        panel and output.resolve().is_relative_to(PANEL.resolve())
    ):
        raise ValueError("Choose an output directory outside the source tree")
    destination = resolve_within(output, _ARCHIVE)
    if destination != output.resolve() / _ARCHIVE:
        raise ValueError("Refusing redirected archive output")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as work:
        stage = Path(work)
        manifest = assemble(stage, source, panel=panel)
        assets = {
            "BUILD.md": _sheet(manifest),
            "README.md": _text(source, "README.md"),
            "main.js": (stage / "main.js").read_bytes(),
            "manifest.json": (stage / "manifest.json").read_bytes(),
        }
        names = list(FILES)
        if panel:
            names.extend("panel/" + name for name in PANEL_FILES)
        for name, row in zip(names, manifest["inputs"], strict=True):
            data = (
                _text(PANEL, name[6:])
                if name.startswith("panel/")
                else _text(source, name)
            )
            if hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise ValueError("Source changed during packaging")
            assets[(Path("source") / name).as_posix()] = data
        temporary = stage / _ARCHIVE
        with ZipFile(temporary, "x") as archive:
            for name, payload in sorted(assets.items()):
                # ZipInfo fixes the DOS date. Store bytes without platform-specific compression.
                entry = ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, payload)
        temporary.replace(destination)
    return destination


def main() -> None:
    """Build the local authoring ZIP and report its digest."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist") / "agent")
    parser.add_argument("--panel", action="store_true")
    args = parser.parse_args()
    archive = package(args.output, panel=args.panel)
    print(archive)
    print("SHA-256", hashlib.sha256(archive.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
