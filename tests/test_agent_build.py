"""Offline proof of the source boundary. No native Packet Tracer dependency."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.build_agent import assemble, verify_loaded


def test_import_set_is_deterministic_and_independent(tmp_path):
    """Rebuild without third-party script globals and pin the exact bytes."""
    first = assemble(tmp_path / "one")
    second = assemble(tmp_path / "two")
    assert first == second
    code = (tmp_path / "one" / "main.js").read_bytes()
    assert code == (tmp_path / "two" / "main.js").read_bytes()
    assert hashlib.sha256(code).hexdigest() == first["source_sha256"]
    assert json.loads((tmp_path / "one" / "manifest.json").read_bytes()) == first
    assert [row["file"] for row in first["inputs"]] == [
        "operations.js",
        "lab.js",
        "ios.js",
        "services.js",
        "scale.js",
        "protocol.js",
        "main.js",
    ]
    for forbidden in (
        b"PTBuilder",
        b"lwAddDevice",
        b"new Function",
        b"eval(",
        b"#include",
    ):
        assert forbidden not in code
    loaded = tmp_path / "loaded.txt"
    loaded.write_bytes(code)
    assert verify_loaded(tmp_path / "one", loaded)
    loaded.write_bytes(code + b" ")
    assert not verify_loaded(tmp_path / "one", loaded)


def test_missing_or_undeclared_build_input_fails(tmp_path):
    """Reject missing or unexpected inputs."""
    source = tmp_path / "source"
    source.mkdir()
    with pytest.raises(ValueError):
        assemble(tmp_path / "out", source)
    for name in ("operations.js", "main.js", "protocol.js", "hidden.js"):
        (source / name).write_text("function example() {}", encoding="utf-8")
    with pytest.raises(ValueError):
        assemble(tmp_path / "out", source)


@pytest.mark.parametrize(
    "suite",
    ["agent_operations.js", "agent_engine.js", "agent_bundle.js", "agent_lab.js"],
)
def test_native_sources_under_node(suite, tmp_path):
    """Run the production engine, operation handlers and assembled script."""
    node = shutil.which("node")
    if not node:
        pytest.skip("The JavaScript harness requires Node")
    assemble(tmp_path)
    subprocess.run(
        [
            node,
            str(Path("tests") / suite),
            *([str(tmp_path / "main.js")] if suite != "agent_operations.js" else []),
        ],
        check=True,
        timeout=40,
        capture_output=True,
        text=True,
    )
