"""Read a single committed A1 operation using its native file identities."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict
from enum import IntEnum
from pathlib import Path
from typing import TYPE_CHECKING

from packet_tracer_mcp.adapters.mcp.mail_envelope import unique_fields
from packet_tracer_mcp.application.use_cases.record_mail_receipt import ReceiptApproval
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import is_digest
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
    _regular,
)
from packet_tracer_mcp.shared.utils import resolve_within, safe_name_component

from . import receipt_status as status
from .receipt_session import canonical_report
from .receipt_session_binding import require

if TYPE_CHECKING:
    from .receipt_authority import ReceiptOrder


class _Pinned:
    """The supervisor checks the remote history on both sides of the native read."""

    def __init__(self, identity: str, head: bytes):
        require(type(head) is bytes and len(head) == 32)
        self.identity, self.head = identity, head

    def current(self, identity: str) -> bytes:
        require(identity == self.identity)
        return self.head

    def initialize(self, identity: str, head: bytes) -> bool:
        raise ValueError("Read-only receipt")

    def advance(self, identity: str, previous: bytes, head: bytes) -> bool:
        raise ValueError("Read-only receipt")


class _View(MailReceiptStore):
    """Keep the store's seal, history and decoding while denying SQLite recovery."""

    @contextmanager
    def _transaction(self, *, initial: bool = False) -> Iterator[sqlite3.Connection]:
        require(not initial and self.guarded)
        db, pin = self._paths(self._db.parent)
        require(db == self._db and pin == self._pin)

        def closed() -> None:
            require(
                not any(
                    os.path.lexists(db.with_suffix(suffix))
                    for suffix in (".sqlite3-journal", ".sqlite3-wal", ".sqlite3-shm")
                )
            )
            _regular(db)
            require(_regular(pin).st_size == 32)

        closed()
        with closing(
            sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, isolation_level=None)
        ) as conn:
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            size = conn.execute("PRAGMA page_size").fetchone()[0]
            pages = conn.execute("PRAGMA page_count").fetchone()[0]
            require(
                conn.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",)
                and conn.execute("SELECT count(*) FROM operations").fetchone() == (1,)
            )

            def confirmed() -> None:
                closed()
                head = self._seal(conn)
                require(db.stat().st_size == size * pages and pin.read_bytes() == head)
                self._verify_witness(head)

            confirmed()
            yield conn
            confirmed()


def read_native(
    storage: Path, order: ReceiptOrder, head: bytes, observation: str = ""
) -> str:
    """Return a verified projection to the independent parent on the original OS."""
    require(storage.resolve(strict=True) == storage)
    approval = order.approval
    require(MailGrantStore(storage).load(order.pin) == approval.grant)
    ledger = _View.open_guarded(
        storage, approval.ledger, _Pinned(approval.ledger, head)
    )
    return canonical_report(ledger, approval.grant, observation)


class _Stage(IntEnum):
    HOST = 20
    FRAME = 21
    SOURCE = 22
    GRANT = 23
    ORDER = 24
    EXPIRED = 25
    LEDGER = 26
    ANSWER = 27
    PROCESS = 28
    TIMEOUT = 29


class NativeReadError(ValueError):
    """Expose a bounded verifier stage without child output, paths or input."""

    def __init__(self, stage: _Stage):
        """Preserve only a known diagnostic code."""
        self.code = "A1_NATIVE_" + stage.name
        super().__init__(self.code)


def _request(
    order: ReceiptOrder, head: bytes, observation: str, nonce: str | None = None
) -> bytes:
    grant = order.approval.grant
    approval = asdict(order.approval)
    approval["grant"] = order.pin
    require(
        type(head) is bytes
        and len(head) == 32
        and head != order.head
        and (observation == "" or is_digest(observation))
        and (nonce is None or is_digest(nonce))
    )
    row = dict(
        scope=grant.request.deployment_id.removeprefix("qualification/"),
        approval=approval,
        sha=order.sha,
        tree=order.tree,
        subject=order.subject,
        root=order.head.hex(),
        seal=order.seal,
        head=head.hex(),
        observation=observation,
        nonce=nonce if nonce is not None else secrets.token_hex(32),
    )
    return status._canonical(row).encode("ascii") + b"\n"


def _storage(scope: str) -> Path:
    require(type(scope) is str and bool(re.fullmatch(r"sp3c-a1-[0-9]{2,6}", scope)))
    base = Path(os.environ["LOCALAPPDATA"]) / "SP2-qualification"
    component = safe_name_component(scope.upper() + "-private")
    root = resolve_within(base, component)
    require(
        base.resolve(strict=True) == base
        and status.ROOT == base / "cisco-muejeje"
        and root == base / component
        and root.is_dir()
    )
    return root


_ENVIRONMENT = (
    "SYSTEMROOT",
    "WINDIR",
    "LOCALAPPDATA",
    "USERPROFILE",
    "TEMP",
    "TMP",
    "COMSPEC",
    "PATHEXT",
    "SYSTEMDRIVE",
)


def _host() -> None:
    require(
        sys.platform == "win32"
        and len(sys.argv) == 1
        and Path(sys.argv[0]).resolve(strict=True)
        == Path(__file__).resolve(strict=True)
        and sys.flags.ignore_environment == 1
        and sys.flags.no_user_site == 1
        and sys.dont_write_bytecode
        and sys.pycache_prefix is None
        and not sys.stdin.isatty()
        and not sys.stdout.isatty()
        and {name.upper() for name in os.environ} <= {*_ENVIRONMENT, "PATH"}
    )


def _answer(message: bytes, raw: str) -> bytes:
    report = raw.encode("ascii")
    return (
        hashlib.sha256(message + report).hexdigest().encode("ascii")
        + b" "
        + report
        + b"\n"
    )


def _verify(message: bytes) -> tuple[int, bytes]:
    """One native read. Resolve every path locally and refuse unpinned reconstruction."""
    from . import receipt_authority as auth

    stage = _Stage.HOST
    try:
        _host()
        stage = _Stage.FRAME
        require(
            len(message) <= 4096
            and message.endswith(b"\n")
            and message.count(b"\n") == 1
        )
        row = json.loads(message.decode("ascii"), object_pairs_hook=unique_fields)
        require(
            type(row) is dict and is_digest(row["nonce"]) and is_digest(row["seal"])
        )
        stage = _Stage.SOURCE
        status.check_source(row["sha"])
        require(auth._native_subject() == row["subject"])
        stage = _Stage.EXPIRED
        fields = row["approval"].copy()
        expires = fields["expires_at"]
        require(type(expires) is int and 0 < expires - time.time() <= 600)
        stage = _Stage.GRANT
        storage = _storage(row["scope"])
        grant = MailGrantStore(storage).load(fields.pop("grant"))
        if grant is None:
            raise ValueError
        stage = _Stage.ORDER
        order = auth.ReceiptOrder(
            ReceiptApproval(grant=grant, **fields),
            row["sha"],
            row["tree"],
            row["subject"],
            bytes.fromhex(row["root"]),
        )
        head = bytes.fromhex(row["head"])
        observation = row["observation"]
        require(_request(order, head, observation, row["nonce"]) == message)
        order.check()
        stage = _Stage.LEDGER
        raw = auth.read_native(storage, order, head, observation)
        stage = _Stage.EXPIRED
        require(0 <= time.time() < expires)
        stage = _Stage.ANSWER
        require(0 < len(raw) <= 12288)
        return 0, _answer(message, raw)
    except Exception:
        return int(stage), b""


def _command(sha: str) -> list[str]:
    require(type(sha) is str and bool(re.fullmatch("[a-f0-9]{40}", sha)))
    script = (
        "$ErrorActionPreference='Stop';"
        "$keep='" + "','".join(_ENVIRONMENT) + "';"
        "@(Get-ChildItem Env:) | Where-Object {$_.Name -notin $keep} | "
        "ForEach-Object {[Environment]::SetEnvironmentVariable($_.Name,$null,'Process')};"
        "$base=Join-Path $env:LOCALAPPDATA 'SP2-qualification';"
        "$env:Path=(Join-Path $base 'mingit-2.56.1\\cmd')+';'+(Join-Path $env:SystemRoot 'System32');"
        "Set-Location -LiteralPath (Join-Path $base 'cisco-muejeje');"
        "if ((git rev-parse HEAD) -ne '" + sha + "' -or $LASTEXITCODE -ne 0) {exit 22};"
        "if (@(git status --porcelain).Count -or $LASTEXITCODE -ne 0) {exit 22};"
        "& .\\.venv\\Scripts\\python.exe -E -s -B -m scripts.sp3_mail_operator.receipt_native;"
        "exit $LASTEXITCODE"
    )
    return [
        "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        script,
    ]


def _invoke(order: ReceiptOrder, head: bytes, observation: str) -> str:
    """Run the fixed verifier only from the checked supervisor after revocation."""
    stage = _Stage.ORDER
    try:
        order.check()
        message = _request(order, head, observation)
        require(len(message) <= 4096)
        stage = _Stage.EXPIRED
        remaining = min(45.0, order.approval.expires_at - time.time())
        require(remaining > 0)
        deadline = time.monotonic() + remaining
        stage = _Stage.PROCESS
        result = subprocess.run(
            _command(order.sha),
            cwd="/mnt/c/Windows",
            input=message,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            env={k: os.environ[k] for k in ("WSL_INTEROP",) if k in os.environ},
            timeout=remaining,
        )
        if result.returncode:
            stage = _Stage(result.returncode)
            raise ValueError
        stage = _Stage.EXPIRED
        require(
            time.monotonic() < deadline and 0 <= time.time() < order.approval.expires_at
        )
        stage = _Stage.ANSWER
        data = result.stdout
        require(
            type(data) is bytes and 65 < len(data) <= 12355 and data.count(b"\n") == 1
        )
        raw = data[65:].removesuffix(b"\n").removesuffix(b"\r").decode("ascii")
        answer = _answer(message, raw)
        require(data in (answer, answer[:-1] + b"\r\n"))
        facts = json.loads(raw, object_pairs_hook=unique_fields)
        require(type(facts) is dict and raw == status._canonical(facts))
        digest = facts.pop("evidence_sha256")
        require(
            digest
            == hashlib.sha256(status._canonical(facts).encode("ascii")).hexdigest()
        )
        return raw
    except subprocess.TimeoutExpired:
        stage = _Stage.TIMEOUT
    except Exception:
        pass
    raise NativeReadError(stage)


def _main() -> int:
    try:
        _host()
        code, answer = _verify(sys.stdin.buffer.read(4097))
        if not code:
            sys.stdout.buffer.write(answer)
            sys.stdout.buffer.flush()
        return code
    except BaseException:
        return int(_Stage.HOST)


if __name__ == "__main__":
    sys.exit(_main())
