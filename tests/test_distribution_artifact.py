"""Prove that the wheel gate detects independent changes to package and exposure."""

import tomllib
from pathlib import Path
from zipfile import ZipFile

import pytest
from packaging.requirements import Requirement

from scripts import check_wheel, wheel_smoke

_WORKER = "packet_tracer_mcp/adapters/cli/mail_lab/worker.py"
_COHORT = "packet_tracer_mcp/infrastructure/execution/mail_lab/Cohort.ps1"
_REGISTRY = "packet_tracer_mcp/adapters/mcp/tool_registry.py"


def _build(
    workspace,
    *,
    omit="",
    wrong_version=False,
    replace="",
    extra="",
    wrong_script=False,
    missing_deps=False,
    wrong_python=False,
    missing_notice=False,
):
    project = tomllib.loads((check_wheel.ROOT / "pyproject.toml").read_text())[
        "project"
    ]
    version = project["version"] + (".post1" if wrong_version else "")
    dist = f"packet_tracer_mcp-{version}"
    files = {
        _WORKER: "process()",
        _COHORT: "Measure",
        _REGISTRY: "register_project_tools(mcp)",
    }
    for name, value in files.items():
        path = workspace / "src" / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(value.encode())
    if omit:
        del files[omit]
    if replace:
        files[replace] = ""
    if extra:
        files[extra] = "unexpected"
    scripts = project["scripts"]
    if wrong_script:
        scripts["pt-mcp-mail"] = scripts["pt-mcp"]
    target = workspace / f"{dist}-py3-none-any.whl"
    headers = [f"Name: {project['name']}", f"Version: {version}"]
    python = "<3.10" if wrong_python else project["requires-python"]
    headers.append(f"Requires-Python: {python}")
    if not missing_deps:
        headers.extend(
            f"Requires-Dist: {Requirement(req)}" for req in project["dependencies"]
        )
    for group, requirements in project["optional-dependencies"].items():
        headers.append(f"Provides-Extra: {group}")
        headers.extend(
            f"Requires-Dist: {str(Requirement(req)).lower()}; extra == '{group}'"
            for req in requirements
        )
    with ZipFile(target, "w") as artifact:
        for filename in ("LICENSE", "NOTICE.md"):
            if missing_notice and filename == "NOTICE.md":
                continue
            artifact.write(
                workspace / filename, f"{dist}.dist-info/licenses/{filename}"
            )
        for name, data in files.items():
            artifact.writestr(name, data)
        artifact.writestr(
            f"{dist}.dist-info/METADATA",
            "\n".join(headers) + "\n",
        )
        artifact.writestr(
            f"{dist}.dist-info/entry_points.txt",
            "[console_scripts]\n" + "".join(f"{k} = {v}\n" for k, v in scripts.items()),
        )
    return target


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """Use a private copy of the actual version and entry point declarations."""
    for filename in ("pyproject.toml", "NOTICE.md", "LICENSE"):
        (tmp_path / filename).write_bytes((check_wheel.ROOT / filename).read_bytes())
    monkeypatch.setattr(check_wheel, "ROOT", tmp_path)
    return tmp_path


def test_distribution_matches_the_full_package_including_native_resources(workspace):
    """Byte identity includes code that the offline launcher never executes."""
    target = _build(workspace)
    cache = workspace / "src" / "packet_tracer_mcp" / "__pycache__"
    cache.mkdir()
    (cache / "test.pyc").touch()
    check_wheel._verify_artifact(target)


@pytest.mark.parametrize(
    "variant, reason",
    [
        ({"omit": _WORKER}, "worker.py"),
        ({"omit": _COHORT}, "Cohort.ps1"),
        ({"replace": _REGISTRY}, "tool_registry.py"),
        ({"extra": "packet_tracer_mcp/unexpected.py"}, "unexpected.py"),
        ({"wrong_version": True}, "version"),
        ({"wrong_script": True}, "entry points"),
        ({"missing_deps": True}, "Requires-Dist"),
        ({"wrong_python": True}, "Requires-Python"),
        ({"missing_notice": True}, "NOTICE.md"),
    ],
)
def test_distribution_rejects_drift_before_install(workspace, variant, reason):
    """An internally consistent wheel can still differ from the current project."""
    with pytest.raises(ValueError, match=reason):
        check_wheel._verify_artifact(_build(workspace, **variant))


@pytest.mark.parametrize("name", [_WORKER, _COHORT])
def test_source_and_wheel_cannot_both_drop_a_deferred_prerequisite(workspace, name):
    """Detect a missing execution dependency even if the two inventories match."""
    target = _build(workspace, omit=name)
    (workspace / "src" / name).unlink()
    with pytest.raises(ValueError, match="missing mail prerequisite"):
        check_wheel._verify_artifact(target)


def test_public_tool_review_is_independent_of_server_discovery():
    """Removing project tools from both dynamic sources must fail."""
    names = (
        (Path(__file__).parents[1] / "scripts/enterprise_tools.txt")
        .read_text()
        .splitlines()
    )
    removed = {"pt_deploy", "pt_export", "pt_list_projects", "pt_load_project"}
    reduced = sorted(set(names) - removed)
    assert len(names) == 64 and len(reduced) == 60
    wheel_smoke._check_enterprise_names(names)
    for wrong in (reduced, [*reduced, "pt_send_raw"], [*names, names[0]]):
        with pytest.raises(RuntimeError, match="enterprise"):
            wheel_smoke._check_enterprise_names(wrong)


def test_equal_support_does_not_qualify_a_misplaced_operation(monkeypatch):
    """A gateway observation cannot prove a name lookup in the installed catalog."""
    original = wheel_smoke.packet_tracer_service_capabilities

    def misplaced(*args, **kwargs):
        records = dict(original(*args, **kwargs))
        records["PC-PT:nslookup"] = records["PC-PT:client_gateway"]
        return records

    monkeypatch.setattr(wheel_smoke, "packet_tracer_service_capabilities", misplaced)
    with pytest.raises(RuntimeError, match="PC-PT:nslookup"):
        wheel_smoke._service_intent()
