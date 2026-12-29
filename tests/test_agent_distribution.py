"""Check the exact contents of the independent Packet Tracer authoring kit."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts.build_agent import FILES
from scripts.package_agent import package


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Prepare a complete input tree without installed extensions or cached state."""
    folder = tmp_path / "agent"
    folder.mkdir()
    for filename in FILES:
        (folder / filename).write_bytes(filename.encode() + b"\r\n")
    (folder / "README.md").write_bytes(b"Offline instructions\r\n")
    return folder


def test_authoring_archive_is_exact_and_reproducible(tmp_path, source):
    """Check normalized source, manifest and executable bytes against separate builds."""
    first = package(tmp_path / "one", source)
    second = package(tmp_path / "two", source)
    assert first.read_bytes() == second.read_bytes()
    assert first.suffix == ".zip"
    with ZipFile(first) as archive:
        assert archive.testzip() is None
        assert sorted(archive.namelist()) == sorted(
            ["main.js", "manifest.json", "README.md", "BUILD.md"]
            + [f"source/{item}" for item in FILES]
        )
        assert archive.read("README.md") == b"Offline instructions\n"
        manifest = json.loads(archive.read("manifest.json"))
        bundle = archive.read("main.js")
        assert hashlib.sha256(bundle).hexdigest() == manifest["source_sha256"]
        assert manifest["build"].encode() in archive.read("BUILD.md")
        for name, expected in zip(FILES, manifest["inputs"], strict=True):
            content = archive.read(f"source/{name}")
            assert hashlib.sha256(content).hexdigest() == expected["sha256"]
            assert content in bundle


def test_authoring_archive_refuses_contaminated_inputs(tmp_path, source):
    """Fail without replacing the previous kit if undeclared assets appear."""
    target = tmp_path / "dist"
    previous = package(target, source)
    original = previous.read_bytes()
    (source / "upstream.pts").write_bytes(b"unexpected")
    with pytest.raises(ValueError):
        package(target, source)
    assert previous.read_bytes() == original
    with pytest.raises(ValueError):
        package(source, source)


def test_authoring_archive_requires_instructions(tmp_path, source):
    """A kit must include its operator instructions."""
    (source / "README.md").write_text("  ", encoding="utf-8")
    with pytest.raises(ValueError):
        package(tmp_path / "dist", source)


@pytest.mark.parametrize("options", [{}, {"panel": True}, {"panel_resource": True}])
def test_readback_guidance_travels_with_the_kit(tmp_path, options):
    """Provide the comparison prerequisites in both documents for every kit."""
    with ZipFile(package(tmp_path, **options)) as kit:
        for name in ("BUILD.md", "README.md"):
            instructions = kit.read(name)
            assert b"original checkout" in instructions
            assert b"--verify-loaded" in instructions
            if options.get("panel_resource"):
                assert b"--verify-interface" in instructions
