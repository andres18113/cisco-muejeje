"""Install one built wheel in a disposable runtime and test both entry points."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tomllib
from email.message import Message
from email.parser import BytesHeaderParser
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def _check_requirements(metadata: Message, project: dict) -> None:
    """Match the pinned builder's headers before the lock can mask omissions."""
    if metadata.get_all("Requires-Python") != [project["requires-python"]]:
        raise ValueError("Requires-Python differs from the project")
    extras = project["optional-dependencies"]
    if sorted(metadata.get_all("Provides-Extra", [])) != sorted(extras):
        raise ValueError("Provides-Extra differs from the project")

    def header(requirement: str) -> str:
        # The project uses only named packages with simple version bounds.
        # Hatchling emits normalized names and lexically ordered bounds.
        name, bounds = re.split(r"(?=[<=>!~])", requirement, maxsplit=1)
        return name.lower() + ",".join(sorted(bounds.split(",")))

    required = [header(req) for req in project["dependencies"]]
    for group, requirements in extras.items():
        required.extend(f"{header(req)}; extra == '{group}'" for req in requirements)
    if sorted(metadata.get_all("Requires-Dist", [])) != sorted(required):
        raise ValueError("Requires-Dist differs from the project")


def _verify_artifact(wheel: Path) -> None:
    """Compare the build with the checkout before any installed code runs."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    package = project["name"].replace("-", "_")
    info = f"{package}-{project['version']}.dist-info/"
    source = ROOT / "src"
    files = {
        file.relative_to(source).as_posix(): file
        for file in (source / package).rglob("*")
        if file.is_file() and "__pycache__" not in file.parts
    }
    for required in (
        "adapters/cli/mail_lab/worker.py",
        "infrastructure/execution/mail_lab/Cohort.ps1",
    ):
        if f"{package}/{required}" not in files:
            raise ValueError(f"missing mail prerequisite in source: {required}")
    with ZipFile(wheel) as archive:
        entries = [item.filename for item in archive.infolist() if not item.is_dir()]
        if len(entries) != len(set(entries)):
            raise ValueError("duplicate wheel entry")
        if info + "METADATA" not in entries:
            raise ValueError("unexpected distribution name or version")
        metadata = BytesHeaderParser().parsebytes(archive.read(info + "METADATA"))
        if metadata.get_all("Name") != [project["name"]] or metadata.get_all(
            "Version"
        ) != [project["version"]]:
            raise ValueError("distribution name or version differs from the checkout")
        _check_requirements(metadata, project)
        for filename in ("LICENSE", "NOTICE.md"):
            key = info + "licenses/" + filename
            if (
                key not in entries
                or archive.read(key) != (ROOT / filename).read_bytes()
            ):
                raise ValueError(f"missing or changed {filename}")
        if info + "entry_points.txt" not in entries:
            raise ValueError("missing entry points")
        lines = archive.read(info + "entry_points.txt").decode("utf-8").splitlines()
        commands = [f"{name} = {call}" for name, call in project["scripts"].items()]
        if lines[:1] != ["[console_scripts]"] or sorted(lines[1:]) != sorted(commands):
            raise ValueError("installed entry points differ from the project")
        payload = {name for name in entries if not name.startswith(info)}
        different = payload.symmetric_difference(files)
        if different:
            raise ValueError(f"wheel inventory differs at {min(different)}")
        for name, file in files.items():
            if archive.read(name) != file.read_bytes():
                raise ValueError(f"wheel bytes differ at {name}")


def check_wheel(directory: Path) -> None:
    """Check the only wheel in a build directory against this checkout's lock."""
    wheels = list(directory.resolve(strict=True).glob("*.whl"))
    if len(wheels) != 1:
        raise ValueError("expected exactly one wheel in the build directory")
    [artifact] = wheels

    with TemporaryDirectory(prefix="pt-wheel-") as folder:
        work = Path(folder).resolve()
        if work.is_relative_to(ROOT):
            raise ValueError("set the system temporary directory outside the checkout")
        wheel = work / artifact.name
        shutil.copyfile(artifact, wheel)
        _verify_artifact(wheel)
        with wheel.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        print(f"{digest}  {wheel.name}", flush=True)

        runtime = work / "runtime"
        env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(runtime)}
        for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "PT_MCP_PUBLIC_SURFACE"):
            env.pop(key, None)

        def run(*args: str | Path, cwd: Path = work) -> None:
            subprocess.run(args, cwd=cwd, env=env, check=True, timeout=180)

        run(
            "uv",
            "sync",
            "--locked",
            "--no-install-project",
            "--no-default-groups",
            "--python",
            sys.executable,
            cwd=ROOT,
        )
        binary = runtime / ("Scripts" if os.name == "nt" else "bin")
        suffix = ".exe" if os.name == "nt" else ""
        python = binary / ("python" + suffix)
        run("uv", "pip", "install", "--no-deps", "--python", python, wheel)
        run("uv", "pip", "check", "--python", python)

        profile = work / "profile"
        profile.mkdir()
        for key in ("HOME", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "XDG_STATE_HOME"):
            env[key] = str(profile)
        env["PT_MCP_BRIDGE_TOKEN"] = "wheel-test-only-0123456789-0123456789"
        env["PYTHONNOUSERSITE"] = "1"
        run(python, "-I", "-m", "packet_tracer_mcp", "--help")
        for name in ("pt-mcp", "pt-mcp-mail"):
            run(binary / (name + suffix), "--help")
        run(python, "-I", ROOT / "scripts" / "wheel_smoke.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="fresh wheel output directory")
    check_wheel(parser.parse_args().directory)
