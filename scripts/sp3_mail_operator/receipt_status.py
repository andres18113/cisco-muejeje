"""Read one closed A1 receipt over the isolated status-only SDK host."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

from mcp import ClientSession
from mcp.types import TextContent

import packet_tracer_mcp
from packet_tracer_mcp.adapters.cli.mail_setup_authority import (
    account_binding,
    mail_clients,
)
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.mcp.mail_envelope import unique_fields
from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.adapters.mcp.mail_operator import ReceiptOperatorMail
from packet_tracer_mcp.application.use_cases.mail_submission import mail_operation_keys
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
    is_digest,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore

from . import endpoint, link

ROOT = Path(__file__).resolve().parents[2]
_SCOPE = "SP3C-A1-29"
_SUMMARY = ROOT / "docs/reference/server-pt/evidence/sp3c/a1-29.json"
_PUBLIC_SHA256 = "90d637ff0cb4a20d4776c74c45bb3da55e062a9e6f3a246455e4a099b34d420b"
LEDGER = hashlib.sha256(b"cisco-muejeje/SP3C-A1-29").hexdigest()
ISSUER = "https://localhost/sp3/operator/"
CLIENT = "muejeje-mail"
RESOURCE = "https://127.0.0.1:44961/mcp"
LIFETIME = 180
_STATUS = "pt_mail_status"
_ERROR = "Stored client receipt unavailable"


def require(ok: object) -> None:
    """Refuse without disclosing a local path, identity or SDK response."""
    if not ok:
        raise ValueError(_ERROR)


def check_source(sha: str) -> None:
    """Require both local operator processes to use the same pinned, clean commit."""
    executable = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    require(
        Path.cwd() == ROOT
        and Path(sys.executable).absolute() == ROOT / ".venv" / executable
        and Path(packet_tracer_mcp.__file__).resolve()
        == ROOT / "src/packet_tracer_mcp/__init__.py"
        and re.fullmatch("[a-f0-9]{40}", sha)
        and subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, timeout=10
        ).strip()
        == sha
        and not subprocess.check_output(["git", "status", "--porcelain"], timeout=15)
    )


def principal(whoami: Path) -> str:
    """Reconstruct the ledger's original Windows subject from the process SID."""
    output = subprocess.check_output(
        [str(whoami), "/user", "/fo", "csv", "/nh"], timeout=10
    )
    match = re.fullmatch(rb'"[^"]+","(S-1-[0-9]+(?:-[0-9]+)+)"', output.strip())
    if match is None:
        raise ValueError(_ERROR)
    return hashlib.sha256(b"SP3B6C-operator/" + match[1]).hexdigest()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True, repr=False)
class Receipt:
    """The exact operation, grant reference and observations from one public row."""

    request: MailRequest
    record: str
    reference: str
    digest: str
    observation: str
    seal: str

    def check_head(self, head: bytes) -> None:
        """Verify the published digest of the raw 32-byte witness value."""
        require(
            type(head) is bytes
            and len(head) == 32
            and hashlib.sha256(head).hexdigest() == self.seal
        )

    def check_grant(self, grant: AccountGrant, pin: str, subject: str) -> None:
        """Check ownership, both setup accounts and both historical grant encodings."""
        require(
            type(grant) is AccountGrant
            and grant.valid()
            and grant.request == self.request
            and is_digest(subject)
            and grant.owner == mail_owner(ISSUER, RESOURCE, subject, CLIENT)
            and grant.record == self.record
            and hashlib.sha256(_canonical(asdict(grant)).encode()).hexdigest() == pin
        )
        binding = mail_operation_keys(grant)[2]
        reference = json.dumps(["mail-reference", binding]).encode()
        require(hashlib.sha256(reference).hexdigest() == self.reference)
        fixture = sp3a_fixture(1, "9.0.1.0858", _SCOPE.lower(), private_a1=True)
        sender, recipient = mail_clients(fixture, self.request)
        require(
            sender.host_device_name == "HQ-DEFAULT-PC-01"
            and recipient.host_device_name == "HQ-DEFAULT-PC-02"
            and account_binding(sender, recipient)
            == (grant.sender_name, grant.sender_account, grant.recipient_account)
        )

    def check_result(self, raw: str) -> None:
        """Compare canonical bytes, receipt provenance and the published evidence digest."""
        facts = json.loads(raw, object_pairs_hook=unique_fields)
        require(type(facts) is dict and raw == _canonical(facts))
        digest = facts.pop("evidence_sha256", None)
        require(
            digest
            == self.digest
            == hashlib.sha256(_canonical(facts).encode()).hexdigest()
        )
        receipt = facts["client_receipt"]
        require(
            all(facts.get(k) == v for k, v in asdict(self.request).items())
            and facts["message_ref"] == self.reference
            and facts["authentication"]["status"] == "UNKNOWN"
            and facts["delivery"]["status"] == "VERIFIED"
            and receipt["status"] == "VERIFIED"
            and receipt["depends_on"] == ["delivery"]
            and receipt["provenance"]
            == dict(
                record_sha256=self.record,
                build="9.0.1.0858",
                transport="http",
                observation_sha256=self.observation,
            )
            and facts["cleanup"]["transport_unresolved"] is False
        )


def load_receipt() -> Receipt:
    """Load only the immutable closed A1-29 summary from this checkout."""
    raw = _SUMMARY.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == _PUBLIC_SHA256)
    row = json.loads(raw, object_pairs_hook=unique_fields)
    setup, request, final = row["configuration"], row["request"], row["status"]
    require(
        row["campaign"] == _SCOPE
        and row["source"]["commit"] == "04f72a8bf67b193b3a705a80b41b89b65c2468c4"
        and row["source"]["tree"] == "e39f50dd15b2e7e03fc1bcd476fcdeaf3210b824"
        and request["sender"] == "HQ-DEFAULT-PC-01"
        and request["recipient"] == "HQ-DEFAULT-PC-02"
        and request["mode"] == "dispatch_and_observe"
        and final["tool"] == _STATUS
        and final["after_private_retrieval"] == "VERIFIED"
        and row["authorization"]["distinct_witness_heads"] == 5
        and row["authorization"]["local_seal_matched"] is True
        and row["cleanup"]["lock_present"] is False
        and not row["cleanup"]["pending"]
    )
    return Receipt(
        MailRequest(
            "qualification/sp3c-a1-29",
            setup["run_id"],
            request["operation_id"],
            "endpoint/hq/default/user_pc/001",
            "endpoint/hq/default/user_pc/002",
            request["mode"],
        ),
        setup["record_sha256"],
        request["message_ref"],
        final["after_evidence_sha256"],
        final["observation_sha256"],
        row["authorization"]["last_seal_sha256"],
    )


class _ReadHead:
    def __init__(self, target: Receipt):
        self._target = target

    def current(self, identity: str) -> bytes:
        """Revalidate the independent head on every guarded transaction."""
        require(identity == LEDGER)
        raw = link.ask("current", identity=identity)["head"]
        require(is_digest(raw))
        head = bytes.fromhex(raw)
        self._target.check_head(head)
        return head

    def initialize(self, identity: str, head: bytes) -> bool:
        """Deny creation locally without sending a request."""
        raise ValueError(_ERROR)

    def advance(self, identity: str, previous: bytes, head: bytes) -> bool:
        """Deny movement locally without sending a request."""
        raise ValueError(_ERROR)


def _stored(storage: Path, target: Receipt, subject: str) -> tuple[str, AccountGrant]:
    require(storage.is_absolute() and storage.resolve(strict=True) == storage)
    db = storage / "mail-operations.sqlite3"
    # SQLite's normal recovery can change a hot journal. A closed campaign has none.
    require(
        not any(
            os.path.lexists(db.with_suffix(suffix))
            for suffix in (".sqlite3-journal", ".sqlite3-wal", ".sqlite3-shm")
        )
    )
    pin_path = storage / "mail-operations.pin"
    for file in (db, pin_path):
        info = file.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and file.resolve(strict=True) == file
        )
    # A valid logical seal alone cannot detect bytes beyond the last database page.
    with closing(
        sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as conn:
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        require(db.stat().st_size == pages * page_size)
    require(pin_path.stat().st_size == 32)
    target.check_head(pin_path.read_bytes())
    (file,) = storage.glob("*.json")
    pin = file.stem
    grant = MailGrantStore(storage).load(pin)
    if grant is None:
        raise ValueError(_ERROR)
    target.check_grant(grant, pin, subject)
    return pin, grant


async def _reads(sdk: ClientSession, target: Receipt) -> str:
    catalog = await sdk.list_tools()
    require(catalog.nextCursor is None and [t.name for t in catalog.tools] == [_STATUS])
    keys = dict(
        deployment_id=target.request.deployment_id,
        operation_id=target.request.operation_id,
    )
    previous = None
    for _ in range(2):
        result = await sdk.call_tool(_STATUS, keys)
        require(
            result.isError is False
            and result.structuredContent is None
            and len(result.content) == 1
        )
        block = result.content[0]
        if type(block) is not TextContent:
            raise ValueError(_ERROR)
        target.check_result(block.text)
        require(previous is None or previous == block.text)
        previous = block.text
    return target.digest


def read_status(sha: str, subject: str, storage: Path) -> str:
    """Return only a public digest after revocation, endpoint drain and fresh checks."""
    target = load_receipt()
    binding = link.connect(subject, sha)
    require(binding["identity"] == LEDGER and binding["subject"] == subject)
    authority = Path(binding["authority"])
    pin, grant = _stored(storage, target, subject)
    head = _ReadHead(target)
    host = ReceiptOperatorMail(
        issuer=ISSUER,
        resource=RESOURCE,
        subject=subject,
        client_id=CLIENT,
        storage=storage,
        authority=authority,
        ledger_id=LEDGER,
        witness=head,
    )
    require(host._ledger.has_unresolved() is False)
    token = None
    try:
        token = link.ask(
            "status", identity=LEDGER, resource=RESOURCE, pin=pin, grant=asdict(grant)
        )["token"]
        access = host._access(token)
        require(
            access is not None
            and access.grant == pin
            and access.scopes == ["mail:status"]
            and access.permissions == ["status"]
            and access.expires_at <= time.time() + LIFETIME
        )
        with (
            tempfile.TemporaryDirectory() as temp,
            endpoint.endpoint(Path(temp), host.host, 44961) as trust,
        ):
            result = asyncio.run(
                endpoint.invoke(RESOURCE, trust, token, lambda sdk: _reads(sdk, target))
            )
        require(access == host._access(token) and result == target.digest)
    finally:
        link.ask("revoke", identity=LEDGER)
        if token is not None:
            require(asyncio.run(host.verify_token(token)) is None)
    require(
        _stored(storage, target, subject) == (pin, grant)
        and host._ledger.has_unresolved() is False
    )
    link.ask("complete", identity=LEDGER, digest=result)
    return result


def main() -> None:
    """Windows child. The authenticated parent owns the inherited pipes."""
    (sha,) = sys.argv[1:]
    require(os.name == "nt" and not sys.stdin.isatty() and not sys.stdout.isatty())
    check_source(sha)
    subject = principal(Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe")
    storage = (
        Path(os.environ["LOCALAPPDATA"]) / "SP2-qualification" / "SP3C-A1-29-private"
    )
    read_status(sha, subject, storage)
    check_source(sha)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        sys.exit(_ERROR)
