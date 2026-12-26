"""Issue one short-lived operator credential over an inherited Windows pipe."""

import hashlib
import json
import os
import pwd
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

if __package__:
    from .broker import GitHubHead
else:
    from broker import GitHubHead

from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)

ROOT = Path.cwd().resolve()
SCOPE = "SP3B6C-A1-01"
ISSUER = "https://localhost/sp3/operator/"
CLIENT = "muejeje-mail"
STAGE = Path("data/services/sp3-tools/sp3b6c/a1")
WIN = r"""$ErrorActionPreference="Stop"; $root=Join-Path $env:LOCALAPPDATA "SP2-qualification"; $env:Path="$root\mingit-2.56.1\cmd;$env:Path"; Set-Location (Join-Path $root "cisco-muejeje"); Remove-Item Env:PYTHONPATH,Env:PT_MCP_BRIDGE_TOKEN -ErrorAction SilentlyContinue; """
IDENTITY = hashlib.sha256(("cisco-muejeje/" + SCOPE).encode()).hexdigest()
BRANCH = "ops/mail-witness-" + IDENTITY[:32]


def require(condition: bool) -> None:
    """Use a fixed refusal with no sensitive input."""
    if not condition:
        raise ValueError("Operator binding refused")


def digest(data: bytes) -> str:
    """Hash exact input bytes."""
    return hashlib.sha256(data).hexdigest()


def principal() -> str:
    """Require ownership of this checkout and the interactive Windows session."""
    uid = os.getuid()
    require(
        uid == os.geteuid() == ROOT.stat().st_uid
        and uid != 0
        and pwd.getpwuid(uid).pw_name == "andres18123"
    )
    output = subprocess.check_output(
        ["whoami.exe", "/user", "/fo", "csv", "/nh"], timeout=10
    )
    sid = re.fullmatch(rb'"[^"]+","(S-1-[0-9-]+)"', output.strip())
    require(sid is not None)
    return digest(b"SP3B6C-operator/" + sid[1])


class Operator:
    """One caller, one ledger, one grant and an optional lookup-only rotation."""

    def __init__(self, root: Path, mode: str, sha: str):
        """Pin the subjects before spawning the approved host."""
        self.root = root
        self.mode = mode
        self.sha = sha
        self.subject = principal()
        self.head = GitHubHead(BRANCH)
        self.reference = None
        if mode == "status":
            receipt = (
                ROOT / "docs/reference/server-pt/evidence/sp3b6c/sp3b6c-a1-01.json"
            )
            observed = json.loads(receipt.read_bytes())["request"]
            self.operation = observed["operation_id"]
            self.reference = observed["message_ref"]
        else:
            self.operation = str(uuid4())
        self.file = root / "mail-access.json"
        self.grant = None
        self.phase = "new"
        self.started = time.monotonic()

    def revoke(self) -> None:
        """Remove volatile approval even when the child exits abnormally."""
        self.file.unlink(missing_ok=True)

    def handle(self, msg: dict) -> dict:
        """No generic git, network or filesystem operations are exposed to the child."""
        action = msg["action"]
        if action == "hello":
            require(
                self.phase == "new"
                and msg["principal"] == self.subject
                and msg["sha"] == self.sha
            )
            self.phase = "bound"
            path = subprocess.check_output(
                ["wslpath", "-w", str(self.root)], text=True
            ).strip()
            return dict(
                identity=IDENTITY,
                authority=path,
                issuer=ISSUER,
                subject=self.subject,
                client=CLIENT,
                operation=self.operation,
                branch=BRANCH,
            )
        require(self.phase != "new" and msg["identity"] == IDENTITY)
        if action == "initialize":
            require(self.mode == "provision" and self.phase == "bound")
            self.phase = "created"
            require(self.head.initialize(IDENTITY, bytes.fromhex(msg["head"])))
        elif action == "current":
            return dict(head=self.head.current(IDENTITY).hex())
        elif action == "advance":
            require(self.mode == "live" and self.phase in ("issued", "reserved"))
            self.phase = "reserved" if self.phase == "issued" else "settled"
            require(
                self.head.advance(
                    IDENTITY, bytes.fromhex(msg["previous"]), bytes.fromhex(msg["head"])
                )
            )
        elif action == "revoke":
            self.revoke()
        elif action == "issue":
            require(
                (
                    (self.mode == "live" and self.phase in ("bound", "settled"))
                    or (self.mode == "status" and self.phase == "bound")
                )
                and time.monotonic() - self.started < 1500
            )
            resource = msg["resource"]
            require(re.fullmatch(r"https://127\.0\.0\.1:[0-9]{4,5}/mcp", resource))
            fields = msg["grant"]
            raw = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
            pin = digest(raw)
            if self.mode == "status":
                binding = digest(json.dumps(fields, sort_keys=True).encode())
                require(
                    digest(json.dumps(["mail-reference", binding]).encode())
                    == self.reference
                )
            fields = fields.copy()
            request = MailRequest(**fields.pop("request"))
            grant = AccountGrant(request=request, **fields)
            owner = mail_owner(ISSUER, resource, self.subject, CLIENT)
            require(
                grant.valid()
                and grant.owner == owner
                and grant.sender_name == "HQ-DEFAULT-PC-01"
                and request.operation_id == self.operation
                and request.deployment_id == "qualification/" + SCOPE.lower()
                and request.sender_device_id == "endpoint/hq/default/user_pc/001"
                and request.recipient_device_id == "endpoint/hq/default/user_pc/002"
                and request.mode == "dispatch_and_observe"
                and pin == msg["pin"]
            )
            rotation = self.phase == "settled"
            lookup = rotation or self.mode == "status"
            require(
                (rotation and self.grant == pin)
                or (not rotation and self.grant is None)
            )
            self.grant = pin
            self.phase = "reader" if lookup else "issued"
            token = secrets.token_urlsafe(48)
            record = dict(
                owner=owner,
                ledger=IDENTITY,
                grant=pin,
                expires_at=int(time.time()) + (180 if lookup else 600),
                token_sha256=digest(token.encode()),
                scopes=["mail:status"]
                if lookup
                else ["mail:dispatch", "mail:baseline", "mail:observe", "mail:status"],
                permissions=["status"] if lookup else ["request", "status"],
            )
            self.revoke()
            with self.file.open("x", encoding="utf-8") as stream:
                json.dump(record, stream)
            self.file.chmod(0o400)
            return dict(token=token)
        else:
            raise ValueError("Unsupported action")
        return {}


def main() -> int:
    """Never echo raw child output or private protocol failures."""
    mode, sha = sys.argv[1:]
    require(
        mode in ("provision", "check", "live", "status")
        and re.fullmatch("[0-9a-f]{40}", sha)
    )
    require(
        subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == sha
        and not subprocess.check_output(["git", "status", "--porcelain"])
    )
    cmd = (
        WIN
        + f"""if ((git rev-parse HEAD) -ne '{sha}' -or @(git status --porcelain).Count -or @(Get-Process PacketTracer -ErrorAction SilentlyContinue).Count) {{throw 'deployment refused'}}; """
    )
    path = STAGE.as_posix()
    args = (
        f"{path}/awake.py {path}/run.py {path}/release.json"
        if mode == "live"
        else f"{path}/provision.py {mode} {sha}"
    )
    if mode == "status":
        args = f"-m scripts.sp3_mail_operator.status {sha}"
    cmd += r"& .\.venv\Scripts\python.exe -B " + args + "; exit $LASTEXITCODE"
    with tempfile.TemporaryDirectory(prefix="mail-authority-") as directory:
        op = Operator(Path(directory), mode, sha)
        if mode in ("live", "status"):
            tip, heads = op.head._read(IDENTITY)
            if mode == "live":
                require(len(heads) == 1)
            else:
                require(
                    len(heads) == 3
                    and tip == "156992ad90c87b6573861ea009b6a6f0f25fe137"
                )
        print("Operator authenticated", mode, sha, BRANCH, flush=True)
        proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            cwd="/mnt/c/Windows",
        )
        errors = 0
        for line in proc.stdout:
            if not line.startswith("@mail:"):
                if line.startswith("@stage:") and re.fullmatch(
                    r"@stage:[a-z_]{1,32}\s*", line
                ):
                    print(line.strip(), flush=True)
                continue
            try:
                data = json.loads(line[6:])
                reply = dict(ok=True, **op.handle(data))
                print(
                    "verified",
                    data["action"],
                    op.phase,
                    round(time.monotonic() - op.started, 2),
                    flush=True,
                )
            except Exception as exc:
                errors += 1
                print("operator refusal", type(exc).__name__, op.phase, flush=True)
                reply = dict(ok=False)
            proc.stdin.write(json.dumps(reply) + "\n")
            proc.stdin.flush()
        rc = proc.wait()
        op.revoke()
        print(
            "host exit", rc, "phase", op.phase, "operator refusals", errors, flush=True
        )
        return int(
            bool(
                rc
                or errors
                or op.phase
                != {
                    "provision": "created",
                    "check": "bound",
                    "live": "reader",
                    "status": "reader",
                }[mode]
            )
        )


if __name__ == "__main__":
    sys.exit(main())
