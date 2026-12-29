"""Installation and continuous integration contract for this checkout."""

import json
import re
import subprocess
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

import yaml

from packet_tracer_mcp.settings import VERSION
from packet_tracer_mcp.shared.constants import CAPABILITIES

ROOT = Path(__file__).resolve().parents[1]


def test_main_runs_the_locked_suite():
    """The push trigger and pytest condition must both admit main."""
    workflow = yaml.load(
        (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert workflow["on"]["push"]["branches"] == ["main"]
    assert (
        "github.event_name == 'push' && github.run_id"
        in workflow["concurrency"]["group"]
    )
    job = workflow["jobs"]["pytest"]
    assert "github.event_name == 'push'" in job["if"]
    assert "!github.event.pull_request.draft" in job["if"]
    matrix = job["strategy"]["matrix"]["include"]
    assert "inputs.full_matrix" in matrix
    push, full, pr = [
        json.loads(row) for row in re.findall(r"'(\[.*?\])'", matrix, re.S)
    ]
    assert push == [{"os": "ubuntu-latest", "python-version": "3.11"}]
    systems = {"ubuntu-latest", "windows-latest"}
    versions = {"3.11", "3.13"}
    assert len(pr) == 2 and {r["os"] for r in pr} == systems
    assert {r["python-version"] for r in pr} == versions
    assert len(full) == 4
    assert {(r["os"], r["python-version"]) for r in full} == {
        (os, python) for os in systems for python in versions
    }
    for name, command in (("checks", "-m mypy"), ("pytest", "--cov-branch")):
        runs = "\n".join(
            step.get("run", "") for step in workflow["jobs"][name]["steps"]
        )
        assert "uv sync --locked" in runs
        assert command in runs


def test_windows_preserves_the_full_suite_under_a_fresh_compact_root():
    """Never hand pytest a shared runner directory as its disposable base."""
    workflow = yaml.load(
        (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    [command] = [
        step["run"]
        for step in workflow["jobs"]["pytest"]["steps"]
        if step.get("if") == "runner.os == 'Windows'" and "-m pytest" in step["run"]
    ]
    assert "Join-Path $env:RUNNER_TEMP" in command
    assert "[guid]::NewGuid()" in command
    assert (
        command.index("Test-Path -LiteralPath $base")
        < command.index("throw")
        < command.index("-m pytest")
    )
    assert "-n auto --dist worksteal --basetemp $base" in command
    assert command.count("--basetemp") == 1


def test_lock_and_runtime_report_the_same_release():
    """Reject drift between the distribution, resolver and advertised version."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    [project] = [p for p in lock["package"] if p["name"] == "packet-tracer-mcp"]
    assert (
        project["version"]
        == VERSION
        == CAPABILITIES["version"]
        == version("packet-tracer-mcp")
    )


def test_checks_install_the_wheel_without_the_checkout():
    """Exercise built bytes over the locked runtime, outside the editable tree."""
    workflow = yaml.load(
        (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    steps = workflow["jobs"]["checks"]["steps"]
    commands = [step.get("run", "") for step in steps]
    build = commands.index("uv build --wheel")
    [smoke] = [cmd for cmd in commands[build + 1 :] if "wheel_smoke.py" in cmd]
    assert "mktemp -d" in smoke and "RUNNER_TEMP" in smoke
    assert "export UV_PROJECT_ENVIRONMENT" in smoke
    assert "uv sync --locked --no-install-project --no-default-groups" in smoke
    assert not any(flag in smoke for flag in ("--extra", "--all-extras", "--editable"))
    assert "sha256sum dist/*.whl" in smoke
    assert "uv pip install --no-deps" in smoke and "dist/*.whl" in smoke
    for command in (
        '"$bin/python" -I -m packet_tracer_mcp --help',
        '"$bin/pt-mcp" --help',
        '"$bin/pt-mcp-mail" --help',
        '"$bin/python" -I "$GITHUB_WORKSPACE/scripts/wheel_smoke.py"',
    ):
        assert smoke.index('cd "$RUNNER_TEMP"') < smoke.index(command)


def test_wheel_check_refuses_an_editable_checkout(tmp_path):
    """The ordinary test interpreter must never qualify an installed wheel."""
    result = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts" / "wheel_smoke.py")],
        cwd=tmp_path,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert b"expected the installed wheel" in result.stderr
