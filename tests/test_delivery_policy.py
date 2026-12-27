"""Installation and continuous integration contract for this checkout."""

import json
import re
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
