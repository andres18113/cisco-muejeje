"""Install one built wheel in a disposable runtime and test both entry points."""

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def check_wheel(directory: Path) -> None:
    """Check the only wheel in a build directory against this checkout's lock."""
    wheels = list(directory.resolve(strict=True).glob("*.whl"))
    if len(wheels) != 1:
        raise ValueError("expected exactly one wheel in the build directory")
    [wheel] = wheels
    with wheel.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"{digest}  {wheel.name}", flush=True)

    with TemporaryDirectory(prefix="pt-wheel-") as folder:
        work = Path(folder).resolve()
        if work.is_relative_to(ROOT):
            raise ValueError("set the system temporary directory outside the checkout")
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
