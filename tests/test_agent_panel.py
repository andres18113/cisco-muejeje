"""Verify optional single-script panel inputs and local view isolation."""

import hashlib
import json
import shutil
import subprocess
from zipfile import ZipFile

import pytest

from scripts.build_agent import PANEL, assemble
from scripts.package_agent import package


def test_panel_bound_to_single_script(tmp_path):
    """Embed normalized HTML in the source pin and package only declared inputs."""
    staged = tmp_path / "panel"
    default = assemble(tmp_path / "engine")
    result = assemble(staged, panel=True)
    assert default["build"] != result["build"]
    source = (staged / "main.js").read_bytes()
    assert hashlib.sha256(source).hexdigest() == result["source_sha256"]
    html = (PANEL / "index.html").read_text(encoding="utf-8")
    assert json.dumps(html).encode() in source
    assert html.count("$se(") == 1 and '$se("cmPanelStatus")' in html
    for token in ("$seev", "fetch(", "ipc.", "http:", "https:", "innerHTML"):
        assert token not in html
    assert "default-src 'none'" in html
    first = package(tmp_path / "first", panel=True)
    assert first.read_bytes() == package(tmp_path / "second", panel=True).read_bytes()
    with ZipFile(first) as archive:
        assert archive.read("main.js") == source
        assert archive.read("source/panel/index.html") == html.encode()
        assert json.loads(archive.read("manifest.json")) == result


def test_local_panel_lifecycle(tmp_path):
    """Render only counters, never data or request identifiers."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for web view lifecycle")
    assemble(tmp_path, panel=True)
    subprocess.run(
        [node, "tests/agent_panel.js", tmp_path / "main.js"],
        check=True,
        timeout=10,
    )
