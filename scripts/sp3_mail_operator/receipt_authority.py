"""Bind the private A1 receipt session to a separate OS operator and witness."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

from packet_tracer_mcp.adapters.cli.mail_setup_authority import (
    account_binding,
    mail_clients,
)
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.mcp.mail_envelope import unique_fields
from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    SERVER_PT_BUILD,
)
from packet_tracer_mcp.application.use_cases.record_mail_receipt import ReceiptApproval
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import is_digest
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import _encode

from . import broker, link, receipt_native
from . import receipt_status as reader
from .receipt_native import read_native as _read_native
from .receipt_session import ReceiptBinding, ReceiptLab, run_a1_receipt
from .receipt_session_binding import Phase, _approved, _private_directory, require
from .receipt_status import CLIENT, ISSUER, RESOURCE

__all__ = ("ReceiptOrder", "read_native", "run_authorized_receipt", "supervise")
NativeReader = Callable[["ReceiptOrder", bytes, str], str]
_ERROR = "Independent A1 receipt authority refused"


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, repr=False)
class ReceiptOrder:
    """Trusted supervisor inputs from outside the worker and its private pipe."""

    approval: ReceiptApproval
    sha: str
    tree: str
    subject: str
    head: bytes

    @property
    def pin(self) -> str:
        """Use the same canonical grant bytes as the pre-existing grant store."""
        return _digest(_encode(self.approval.grant))

    @property
    def seal(self) -> str:
        """Bind both OS processes to all original approval fields and the root."""
        fields = [
            asdict(self.approval),
            self.sha,
            self.tree,
            self.subject,
            self.head.hex(),
        ]
        return _digest(
            json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
        )

    def check(self) -> None:
        """Exclude all other campaigns, roles, endpoints and issuer identities."""
        a = self.approval
        require(
            _approved(a, a)
            and a.grant.valid()
            and 0 < a.expires_at - time.time() <= 600
            and all(
                type(x) is str and re.fullmatch("[0-9a-f]{40}", x)
                for x in (self.sha, self.tree)
            )
            and is_digest(self.subject)
            and is_digest(a.campaign)
            and type(self.head) is bytes
            and len(self.head) == 32
        )
        grant = a.grant
        request = grant.request
        scope = request.deployment_id.removeprefix("qualification/")
        fixture = sp3a_fixture(1, SERVER_PT_BUILD, scope, private_a1=True)
        sender, recipient = mail_clients(fixture, request)
        require(
            request.deployment_id == fixture.manifest.deployment_id
            and request.mode == "dispatch_and_observe"
            and a.ledger == _digest(("cisco-muejeje/" + scope.upper()).encode())
            and grant.owner == mail_owner(ISSUER, RESOURCE, self.subject, CLIENT)
            and sender.host_device_name == "HQ-DEFAULT-PC-01"
            and recipient.host_device_name == "HQ-DEFAULT-PC-02"
            and account_binding(sender, recipient)
            == (grant.sender_name, grant.sender_account, grant.recipient_account)
        )


def _source(order: ReceiptOrder) -> None:
    require(ImportIsolationPreflight(reader.ROOT).ensure_isolated().isolated)
    reader.check_source(order.sha)
    require(
        subprocess.check_output(
            ["git", "rev-parse", "HEAD^{tree}"], text=True, timeout=10
        ).strip()
        == order.tree
    )


def _native_subject() -> str:
    require(sys.platform == "win32")
    return reader.principal(Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe")


def _native_order(order: ReceiptOrder) -> None:
    require(type(order) is ReceiptOrder)
    order.check()
    _source(order)
    require(_native_subject() == order.subject)


def read_native(
    storage: Path, order: ReceiptOrder, head: bytes, observation: str = ""
) -> str:
    """Reopen the original native storage from a separate supervisor-owned process."""
    _native_order(order)
    result = _read_native(storage, order, head, observation)
    _source(order)
    return result


class _Authority:
    """Parent-side state machine. Only the supervisor supplies the native reader."""

    def __init__(
        self,
        order: ReceiptOrder,
        directory: Path,
        windows_path: str,
        native: NativeReader,
    ):
        """Pin a fresh, empty policy directory and a single independently held root."""
        require(type(order) is ReceiptOrder)
        order.check()
        _source(order)
        self._order = order
        self._ledger = order.approval.ledger
        self._deadline = time.monotonic() + (order.approval.expires_at - time.time())
        self._native = native
        self.failure = ""
        self._policy = directory / "mail-access.json"
        self._directory = _private_directory(directory)
        require(not any(directory.iterdir()) and bool(windows_path))
        self._windows_path = windows_path
        self._owner: os.stat_result | None = None
        self._active = b""
        self._used: set[str] = set()
        self._delivery = ""
        self._evidence = ""
        self._lock = Lock()
        self.phase = "fresh"
        self._witness = broker.GitHubHead("ops/mail-witness-" + self._ledger[:32])
        self._heads = [order.head]
        self._tip: str | None = None
        self._current()

    def _current(self) -> bytes:
        tip, heads = self._witness._read(self._ledger)
        require(
            type(tip) is str
            and bool(re.fullmatch("[0-9a-f]{40}", tip))
            and (self._tip is None or self._tip == tip)
            and all(type(x) is bytes and len(x) == 32 for x in heads)
            and heads == self._heads
        )
        self._tip = tip
        return heads[0]

    def _owned(self) -> bool:
        require(
            os.path.samestat(self._directory, _private_directory(self._policy.parent))
        )
        try:
            info = self._policy.lstat()
        except FileNotFoundError:
            require(self._owner is None)
            return False
        require(
            self._owner is not None
            and info.st_nlink == 1
            and os.path.samestat(self._owner, info)
        )
        return True

    def _remove(self) -> None:
        if self._owner is not None:
            require(self._owned())
            self._policy.unlink()
            self._owner = None
            self._active = b""
        require(not self._owned())

    def close(self) -> None:
        """Revoke on EOF or interrupted handoff even if the worker never replied."""
        with self._lock:
            if self.phase != "complete":
                self.phase = "blocked"
            self._remove()

    def _guard(self) -> None:
        require(
            self.phase not in ("blocked", "complete")
            and time.monotonic() < self._deadline
            and 0 <= time.time() < self._order.approval.expires_at
        )
        if self._owned():
            info = self._policy.stat()
            require(
                (os.name != "posix" or not info.st_mode & 0o077)
                and info.st_size == len(self._active)
                and self._policy.read_bytes() == self._active
            )
            require(time.time() < json.loads(self._active)["expires_at"])

    def _advance(self, previous: str, head: str) -> None:
        phases = {
            "request": "smtp",
            "smtp": "delivered",
            "client": "reserved",
            "reserved": "observed",
        }
        require(
            self.phase in phases
            and is_digest(head)
            and previous == self._current().hex()
            and bytes.fromhex(head) not in self._heads
        )
        _source(self._order)
        self._guard()
        following = phases[self.phase]
        self.phase = "pending"
        new = bytes.fromhex(head)
        require(self._witness.advance(self._ledger, self._heads[0], new) is True)
        self._heads.insert(0, new)
        self._tip = None
        self._current()
        self._guard()
        self.phase = following

    def _read(self, observation: str = "") -> str:
        require(not self._owned())
        _source(self._order)
        head = self._current()
        self._guard()
        try:
            raw = self._native(self._order, head, observation)
        except receipt_native.NativeReadError as error:
            self.failure = error.code
            raise
        require(type(raw) is str and 0 < len(raw) <= 12288 and self._current() == head)
        self._guard()
        return raw

    def _issue(self, phase: str, evidence: str) -> dict[str, str]:
        expected = {"bound": "request", "sent": "before", "observed": "after"}
        require(
            self.phase in expected
            and expected[self.phase] == phase
            and not self._owned()
        )
        writer = phase == "request"
        if phase == "before":
            self._delivery = self._read()
            self._evidence = json.loads(
                self._delivery, object_pairs_hook=unique_fields
            )["evidence_sha256"]
        require(evidence == self._evidence and (writer or is_digest(evidence)))
        _source(self._order)
        self._current()
        self._guard()
        token = secrets.token_urlsafe(48)
        digest = _digest(token.encode())
        require(digest not in self._used)
        self._used.add(digest)
        approval = self._order.approval
        policy = dict(
            owner=approval.grant.owner,
            grant=self._order.pin,
            ledger=self._ledger,
            token_sha256=digest,
            expires_at=min(
                approval.expires_at, int(time.time()) + (240 if writer else 100)
            ),
            scopes=["mail:dispatch", "mail:baseline", "mail:observe"]
            if writer
            else ["mail:status"],
            permissions=["request"] if writer else ["status"],
        )
        self._active = json.dumps(policy, sort_keys=True).encode("ascii")
        with self._policy.open("xb") as stream:
            self._owner = os.fstat(stream.fileno())
            stream.write(self._active)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "posix":
            self._policy.chmod(0o400)
        self.phase = phase
        self._guard()
        return {"token": token}

    def _dispatch(self, msg: dict) -> dict[str, str]:
        self._guard()
        order = self._order
        action = msg.pop("action")
        if self.phase == "fresh":
            require(
                action == "hello"
                and msg == dict(principal=order.subject, sha=order.sha)
            )
            self._current()
            self.phase = "bound"
            return dict(
                identity=self._ledger, authority=self._windows_path, order=order.seal
            )
        require(msg.pop("identity") == self._ledger)
        if action == "current":
            require(not msg)
            return {"head": self._current().hex()}
        if action == "advance":
            require(set(msg) == {"previous", "head"})
            self._advance(**msg)
            return {}
        require(msg.pop("order") == order.seal)
        if action == "approval":
            require(not msg)
            return {"approval": order.seal}
        if action == "issue":
            require(set(msg) == {"phase", "evidence"})
            return self._issue(**msg)
        if action == "revoke":
            require(not msg and self._owned())
            self._remove()
            self.phase = {"delivered": "sent", "before": "read", "after": "closed"}.get(
                self.phase, "blocked"
            )
            return {}
        if action == "client":
            require(
                self.phase == "read"
                and msg == dict(report=self._delivery, head=self._current().hex())
            )
            require(self._read() == self._delivery)
            self.phase = "client"
            return {"approval": order.seal}
        require(
            action == "complete" and self.phase == "closed" and set(msg) == {"report"}
        )
        report = msg["report"]
        require(type(report) is str and len(report) <= 12288)
        result = json.loads(report, object_pairs_hook=unique_fields)
        observation = result["client_receipt"]["provenance"]["observation_sha256"]
        require(is_digest(observation) and self._read(observation) == report)
        self.phase = "complete"
        return {}

    def reply(self, line: bytes) -> bytes:
        """Return a private reply only for one complete, unambiguous pipe request."""
        try:
            require(
                type(line) is bytes
                and len(line) <= 16384
                and line.startswith(b"@mail:")
                and line.endswith(b"\n")
                and line.count(b"\n") == 1
            )
            message = json.loads(
                line[6:].decode("utf-8"), object_pairs_hook=unique_fields
            )
        except (ValueError, RecursionError):
            self.close()
            raise ValueError(_ERROR) from None
        result = self.handle(message)
        return json.dumps(dict(ok=True, **result)).encode("ascii") + b"\n"

    def handle(self, message: dict) -> dict[str, str]:
        """Process one decoded private request. A failed transition spends the order."""
        with self._lock:
            try:
                require(type(message) is dict)
                return self._dispatch(message.copy())
            except BaseException as error:
                self.phase = "blocked"
                self._remove()
                if not isinstance(error, Exception):
                    raise
        raise ValueError(self.failure or _ERROR)


@contextmanager
def supervise(
    order: ReceiptOrder, native: NativeReader | None = None
) -> Iterator[_Authority]:
    """Give the approved OS owner one handler for its existing private pipe."""
    if sys.platform != "linux":
        raise ValueError(_ERROR)
    import pwd

    uid = os.getuid()
    require(
        uid != 0
        and uid == os.geteuid() == reader.ROOT.stat().st_uid
        and pwd.getpwuid(uid).pw_name == "andres18123"
        and reader.principal(Path("/mnt/c/Windows/System32/whoami.exe"))
        == order.subject
    )
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="receipt-") as name:
        windows = subprocess.check_output(
            ["wslpath", "-w", name], text=True, timeout=10
        ).strip()
        if native is None:
            native = receipt_native._invoke
        parent = _Authority(order, Path(name), windows, native)
        try:
            yield parent
            require(parent.phase == "complete")
            _source(order)
        finally:
            parent.close()


class _Worker:
    """Request exactly the already bound permission. Never create it locally."""

    def __init__(self, order: ReceiptOrder):
        self.order = order

    def _ask(self, action: str, **data: object) -> dict:
        return link.ask(
            action, identity=self.order.approval.ledger, order=self.order.seal, **data
        )

    def approval(self) -> ReceiptApproval:
        require(self._ask("approval") == dict(ok=True, approval=self.order.seal))
        return self.order.approval

    def client_approval(self, report: str, head: bytes) -> ReceiptApproval:
        require(
            self._ask("client", report=report, head=head.hex())
            == dict(ok=True, approval=self.order.seal)
        )
        return self.order.approval

    def token(self, phase: Phase, evidence_sha256: str) -> str:
        response = self._ask("issue", phase=phase, evidence=evidence_sha256)
        require(set(response) == {"ok", "token"} and type(response["token"]) is str)
        return response["token"]

    def revoke(self) -> None:
        require(self._ask("revoke") == dict(ok=True))


def run_authorized_receipt(order: ReceiptOrder, storage: Path, lab: ReceiptLab) -> str:
    """Use the existing native supervisor's pipe, session and one provisioned grant."""
    _native_order(order)
    hello = link.connect(order.subject, order.sha)
    require(
        set(hello) == {"ok", "identity", "authority", "order"}
        and hello["identity"] == order.approval.ledger
        and hello["order"] == order.seal
    )
    binding = ReceiptBinding(
        ISSUER,
        RESOURCE,
        order.subject,
        CLIENT,
        Path(hello["authority"]),
        storage,
        order.approval.ledger,
        link.RemoteHead(),
        order.pin,
        order.approval.grant.request.operation_id,
        order.approval.campaign,
    )
    worker = _Worker(order)
    report = run_a1_receipt(binding, lab, worker)
    _source(order)
    require(worker._ask("complete", report=report) == dict(ok=True))
    return report
