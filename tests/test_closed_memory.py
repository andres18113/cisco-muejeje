"""Exercise memory control with synthetic process and job observations only."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("fixture", ["ClosedMemoryPolicy", "ClosedMemorySampler"])
def test_memory_controls(fixture: str, tmp_path: Path) -> None:
    """Use real PowerShell for the policy, sampler, and filesystem protocol."""
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        pytest.skip("PowerShell required for the offline job sampler")
    path = Path(__file__).parent / "fixtures" / f"{fixture}.ps1"
    args = ["-Scratch", str(tmp_path)] if fixture == "ClosedMemorySampler" else []
    subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-File", str(path), *args],
        check=True,
        timeout=30,
    )
