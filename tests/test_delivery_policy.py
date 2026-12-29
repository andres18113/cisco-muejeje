"""Installation and continuous integration contract for this checkout."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest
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


def test_checks_and_matrix_install_the_wheel_without_the_checkout():
    """Every runner must qualify its distribution before reporting success."""
    workflow = yaml.load(
        (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    for job in ("checks", "pytest"):
        steps = workflow["jobs"][job]["steps"]
        commands = [s.get("run", "").strip() for s in steps if "if" not in s]
        build = commands.index("uv build --wheel")
        check = commands.index("python -I scripts/check_wheel.py dist")
        assert build < check


def test_wheel_check_isolates_the_runtime(monkeypatch, tmp_path, capsys):
    """Observe the commands, working directories and environment of a dry run."""
    from scripts import check_wheel

    wheel = tmp_path / "packet_tracer_mcp-0.8.0-py3-none-any.whl"
    wheel.write_bytes(b"distribution")
    verified = []

    def verify(path):
        assert path != wheel and path.read_bytes() == wheel.read_bytes()
        assert not path.is_relative_to(ROOT)
        verified.append(path)

    monkeypatch.setattr(check_wheel, "_verify_artifact", verify)
    calls = []

    def record(command, **kwargs):
        assert kwargs["check"] and kwargs["timeout"] > 0
        calls.append(([str(s) for s in command], kwargs["cwd"], kwargs["env"]))

    monkeypatch.setenv("PT_MCP_BRIDGE_TOKEN", "operator-value")
    monkeypatch.setenv("PT_MCP_PUBLIC_SURFACE", "developer-capability-investigation")
    monkeypatch.setattr(subprocess, "run", record)
    check_wheel.check_wheel(tmp_path)
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() in capsys.readouterr().out
    sync, install, check, module, main, mail, smoke = calls
    environment = Path(sync[2]["UV_PROJECT_ENVIRONMENT"])
    assert not environment.is_relative_to(ROOT)
    assert not environment.exists()
    assert verified == [environment.parent / wheel.name]
    assert sync[1] == ROOT
    assert sync[0] == [
        "uv",
        "sync",
        "--locked",
        "--no-install-project",
        "--no-default-groups",
        "--python",
        sys.executable,
    ]
    binary = environment / ("Scripts" if os.name == "nt" else "bin")
    suffix = ".exe" if os.name == "nt" else ""
    python = str(binary / ("python" + suffix))
    assert install[0] == [
        "uv",
        "pip",
        "install",
        "--no-deps",
        "--python",
        python,
        str(verified[0]),
    ]
    assert check[0] == ["uv", "pip", "check", "--python", python]
    assert module[0] == [python, "-I", "-m", "packet_tracer_mcp", "--help"]
    assert main[0] == [str(binary / ("pt-mcp" + suffix)), "--help"]
    assert mail[0] == [str(binary / ("pt-mcp-mail" + suffix)), "--help"]
    assert smoke[0] == [python, "-I", str(ROOT / "scripts" / "wheel_smoke.py")]
    for _, cwd, env in calls[3:]:
        assert not cwd.is_relative_to(ROOT)
        assert "PYTHONPATH" not in env and "PT_MCP_PUBLIC_SURFACE" not in env
        assert env["PT_MCP_BRIDGE_TOKEN"] != "operator-value"
        assert Path(env["LOCALAPPDATA"]).is_relative_to(cwd)


def test_wheel_check_refuses_stale_artifacts(tmp_path):
    """A previous build cannot stand in for a missing or ambiguous artifact."""
    from scripts.check_wheel import check_wheel

    for count in (0, 2):
        for n in range(count):
            (tmp_path / f"build{n}.whl").touch()
        with pytest.raises(ValueError, match="exactly one wheel"):
            check_wheel(tmp_path)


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


@pytest.mark.parametrize(
    "name",
    [
        "LICENSE",
        "NOTICE.md",
        "src/packet_tracer_mcp/__init__.py",
        "src/packet_tracer_mcp/application/README.md",
        "src/packet_tracer_mcp/infrastructure/execution/mail_lab/Cohort.ps1",
    ],
)
def test_wheel_sources_survive_platform_checkout_filters(name):
    """Compare Git's actual output under both checkout policies."""

    def checkout(automatic: str, eol: str) -> bytes:
        return subprocess.check_output(
            [
                "git",
                "-c",
                f"core.autocrlf={automatic}",
                "-c",
                f"core.eol={eol}",
                "cat-file",
                "--filters",
                f":{name}",
            ],
            cwd=ROOT,
        )

    assert checkout("true", "crlf") == checkout("false", "lf")
