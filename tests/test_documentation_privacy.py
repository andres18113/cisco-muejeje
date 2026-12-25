"""Maintained documents name no local account (S26)."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = re.compile(
    r"(?:[A-Za-z]:|/mnt/[a-z])[\\/]+Users[\\/]+(?P<windows>[\w.-]+)"
    r"|/home/(?P<linux>[\w.-]+)",
    re.IGNORECASE,
)
PLACEHOLDERS = {"you", "user", "username"}
#: Evidence and work orders are pinned by hash; changing them would break the proof.
EVIDENCE = ("docs/reference/",)


def _accounts(text):
    found = {item["windows"] or item["linux"] for item in ACCOUNT.finditer(text)}
    return {name for name in found if name.lower() not in PLACEHOLDERS}


@pytest.mark.parametrize(
    ("text", "accounts"),
    [
        (r"C:\Users\someone\file", {"someone"}),
        (r"C:\\Users\\someone\\file", {"someone"}),
        ("C:/Users/someone/file", {"someone"}),
        ("/mnt/c/Users/someone", {"someone"}),
        ("/home/someone/checkout", {"someone"}),
        (r"C:\Users\you and %USERPROFILE%\file and C:/Users/<user>", set()),
    ],
)
def test_the_scan_reads_every_form_of_an_account_path(text, accounts):
    """The accepted and the refused forms."""
    assert _accounts(text) == accounts


def test_no_maintained_document_names_an_account():
    """Read every tracked document outside the pinned evidence."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.md"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode()
    paths = [
        path for path in listed.split("\0") if path and not path.startswith(EVIDENCE)
    ]
    assert paths
    named = {
        path: len(accounts)
        for path in paths
        if (accounts := _accounts((ROOT / path).read_text(encoding="utf-8")))
    }
    assert named == {}
