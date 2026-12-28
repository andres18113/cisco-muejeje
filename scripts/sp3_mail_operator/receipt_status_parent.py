"""WSL parent for one read of the SP3C-A1-29 receipt on its original host."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from packet_tracer_mcp.adapters.mcp.mail_envelope import unique_fields
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)

from . import broker
from . import receipt_status as reader
from .receipt_status import LEDGER, require


class Authority:
    """Pin one independent history and one ephemeral, non-renewable status policy."""

    def __init__(self, directory: Path, windows_path: str, subject: str, sha: str):
        """Bind the private directory, verified identity and revision from the launcher."""
        require(
            directory.resolve(strict=True) == directory
            and directory.is_dir()
            and not any(directory.iterdir())
            and (os.name != "posix" or not directory.stat().st_mode & 0o077)
        )
        self._ticket = directory / "mail-access.json"
        self._created = False
        self._reads = 0
        self._after_revoke = False
        self._windows_path = windows_path
        self._subject, self._sha = subject, sha
        self._witness = broker.GitHubHead("ops/mail-witness-" + LEDGER[:32])
        self._history: tuple[str, tuple[bytes, ...]] | None = None
        self._target = reader.load_receipt()
        self.phase = "fresh"

    def _current(self) -> bytes:
        # The broker verifies the remote, branch, identity tree and parent chain.
        tip, heads = self._witness._read(LEDGER)
        require(
            type(tip) is str
            and re.fullmatch("[a-f0-9]{40}", tip)
            and len(heads) == 5
            and all(type(h) is bytes and len(h) == 32 for h in heads)
            and len(set(heads)) == 5
        )
        self._target.check_head(heads[0])
        history = tip, tuple(heads)
        require(self._history is None or self._history == history)
        self._history = history
        return heads[0]

    def revoke(self) -> None:
        """Forget the transient policy even when the worker loses a response."""
        if self._created:
            self._ticket.unlink(missing_ok=True)
            self._created = False

    def _status(self, message: dict[str, Any]) -> dict[str, str]:
        require(
            self.phase == "bound"
            and self._history is not None
            and set(message) == {"action", "identity", "resource", "grant", "pin"}
            and message["resource"] == reader.RESOURCE
        )
        fields = message["grant"].copy()
        grant = AccountGrant(request=MailRequest(**fields.pop("request")), **fields)
        self._target.check_grant(grant, message["pin"], self._subject)
        self._current()
        token = secrets.token_urlsafe(48)
        policy = dict(
            owner=grant.owner,
            ledger=LEDGER,
            grant=message["pin"],
            token_sha256=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=int(time.time()) + reader.LIFETIME,
            scopes=["mail:status"],
            permissions=["status"],
        )
        # The bearer never enters the filesystem. The digest lives in private tmpfs.
        with self._ticket.open("x", encoding="ascii") as stream:
            self._created = True
            json.dump(policy, stream)
        if os.name == "posix":
            self._ticket.chmod(0o400)
        self.phase = "reading"
        return {"token": token}

    def _dispatch(self, message: dict[str, Any]) -> dict[str, str]:
        action = message["action"]
        if action == "hello":
            require(
                self.phase == "fresh"
                and message
                == dict(action="hello", principal=self._subject, sha=self._sha)
            )
            self.phase = "bound"
            return dict(
                identity=LEDGER, subject=self._subject, authority=self._windows_path
            )
        require(
            self.phase in ("bound", "reading", "revoked")
            and message["identity"] == LEDGER
        )
        if action == "current":
            require(set(message) == {"action", "identity"})
            head = self._current()
            if self.phase == "reading":
                self._reads += 1
            if self.phase == "revoked":
                self._after_revoke = True
            return {"head": head.hex()}
        if action == "status":
            return self._status(message)
        if action == "revoke":
            require(self.phase == "reading" and set(message) == {"action", "identity"})
            self.revoke()
            self.phase = "revoked"
            return {}
        require(
            self.phase == "revoked"
            and not os.path.lexists(self._ticket)
            and self._reads >= 2
            and self._after_revoke
            and message
            == dict(action="complete", identity=LEDGER, digest=self._target.digest)
        )
        self._current()
        self.phase = "complete"
        return {}

    def handle(self, message: dict[str, Any]) -> dict[str, str]:
        """Accept one fixed protocol. A rejected transition spends the attempt."""
        try:
            return self._dispatch(message)
        except Exception:
            self.phase = "blocked"
            self.revoke()
            raise ValueError("Receipt authority refused") from None


def _command(sha: str) -> list[str]:
    require(re.fullmatch("[a-f0-9]{40}", sha))
    script = (
        "$ErrorActionPreference='Stop';"
        "$base=Join-Path $env:LOCALAPPDATA 'SP2-qualification';"
        "$env:Path=(Join-Path $base 'mingit-2.56.1\\cmd')+';'+$env:Path;"
        "Set-Location -LiteralPath (Join-Path $base 'cisco-muejeje');"
        "Remove-Item Env:PYTHONPATH,Env:PT_MCP_BRIDGE_TOKEN -ErrorAction SilentlyContinue;"
        "if ((git rev-parse HEAD) -ne '" + sha + "' -or $LASTEXITCODE -ne 0) {exit 1};"
        "if (@(git status --porcelain).Count -or $LASTEXITCODE -ne 0) {exit 1};"
        "& .\\.venv\\Scripts\\python.exe -B -m scripts.sp3_mail_operator.receipt_status "
        + sha
        + ";exit $LASTEXITCODE"
    )
    return [
        "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        script,
    ]


async def _supervise(sha: str, authority: Authority) -> None:
    child = await asyncio.create_subprocess_exec(
        *_command(sha),
        cwd="/mnt/c/Windows",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=16384,
    )
    try:
        if child.stdout is None or child.stdin is None:
            raise ValueError("Private pipes unavailable")
        async with asyncio.timeout(240):
            while line := await child.stdout.readline():
                require(line.startswith(b"@mail:") and line.endswith(b"\n"))
                request = json.loads(line[6:], object_pairs_hook=unique_fields)
                reply = authority.handle(request)
                child.stdin.write(
                    json.dumps(dict(ok=True, **reply)).encode("ascii") + b"\n"
                )
                await child.stdin.drain()
            require(await child.wait() == 0 and authority.phase == "complete")
    finally:
        authority.revoke()
        if child.stdin is not None:
            child.stdin.close()
        if child.returncode is None:
            await asyncio.wait_for(child.wait(), timeout=30)


def main() -> None:
    """Run under the original checkout owner with an isolated, temporary policy."""
    if sys.platform != "linux":
        raise ValueError("WSL controller required")
    import pwd

    (sha,) = sys.argv[1:]
    reader.check_source(sha)
    uid = os.getuid()
    require(
        uid != 0
        and uid == os.geteuid() == reader.ROOT.stat().st_uid
        and pwd.getpwuid(uid).pw_name == "andres18123"
    )
    subject = reader.principal(Path("/mnt/c/Windows/System32/whoami.exe"))
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="receipt-") as name:
        windows_path = subprocess.check_output(
            ["wslpath", "-w", name], text=True, timeout=10
        ).strip()
        authority = Authority(Path(name), windows_path, subject, sha)
        asyncio.run(_supervise(sha, authority))
    reader.check_source(sha)
    print("Verified stored receipt and revoked status access.")


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        sys.exit("Stored client receipt unavailable")
