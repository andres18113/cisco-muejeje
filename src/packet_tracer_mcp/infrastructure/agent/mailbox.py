"""Single-controller JSON mailbox with explicit uncertainty after publication."""

import hashlib
import json
import math
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from ...application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    DispatchResult,
    RequestKey,
)
from ..execution.import_isolation_preflight import ImportIsolationPreflight
from .installation import ControlledInstall
from .protocol import BUILD, READS, arguments, read_object, receipt
from .session import checked, discover, mailbox_root, persist


@dataclass
class _Pending:
    identity: AgentIdentity
    key: RequestKey
    name: str
    body: str
    terminal: DispatchResult | None = None


class MailboxAgent:
    """Pin one engine and serialize requests through a single durable controller."""

    def __init__(
        self,
        expected_build: str,
        root: Path | None = None,
        *,
        source_sha256: str | None = None,
        installation: ControlledInstall | None = None,
        timeout: float = 5.0,
        poll: float = 0.02,
    ):
        """Require an explicit pinned build and finite polling intervals."""
        if not isinstance(expected_build, str) or not BUILD.fullmatch(expected_build):
            raise AgentError("INVALID_BUILD")
        if not all(math.isfinite(v) and v > 0 for v in (timeout, poll)):
            raise AgentError("INVALID_TIMEOUT")
        if source_sha256 is not None and (
            not isinstance(source_sha256, str) or not BUILD.fullmatch(source_sha256)
        ):
            raise AgentError("INVALID_SOURCE_PIN")
        self._installation = installation
        self._source = source_sha256
        self._build = expected_build
        self._root = mailbox_root(root)
        self._timeout = timeout
        self._poll = poll
        self._guard = Lock()
        self._agent: AgentIdentity | None = None
        self._seq = 0
        self._active: _Pending | None = None
        self._ready = False
        self._owner = secrets.token_hex(16)

    @property
    def pending(self) -> RequestKey | None:
        """Return the current settlement key without polling or sending work."""
        active = self._active
        return active.key if active else None

    def identity(self) -> AgentIdentity:
        """Start the handshake once and verify that the same engine remains live."""
        with self._guard:
            return self._connect(mutation=False)

    def _connect(self, *, mutation: bool) -> AgentIdentity:
        identity, last = discover(self._root, self._build, mutation=mutation)
        if self._installation and self._installation.session != identity.session:
            raise AgentError("INSTALL_IDENTITY_MISMATCH")
        owner = checked(self._root, identity.session, "controller")
        if self._agent is None:
            if last != 0:
                raise AgentError("FRESH_SESSION_REQUIRED")
            try:
                persist(owner, self._owner)
            except FileExistsError as exc:
                raise AgentError("CONTROLLER_EXISTS") from exc
            except OSError as exc:
                raise AgentError("CONTROLLER_UNAVAILABLE") from exc
            self._agent = identity
            result = self._send(identity, "hello", {})
            if result.outcome != "COMPLETED":
                raise AgentError(result.code)
        if not self._ready or identity != self._agent or last > self._seq:
            raise AgentError("SESSION_CHANGED")
        try:
            with owner.open("rb") as stream:
                if stream.read(33) != self._owner.encode():
                    raise AgentError("CONTROLLER_CHANGED")
        except OSError as exc:
            raise AgentError("CONTROLLER_UNAVAILABLE") from exc
        return identity

    def dispatch(self, request: AgentRequest) -> DispatchResult:
        """Send one validated request. Any ambiguous publication stays pending."""
        args = arguments(request)
        with self._guard:
            if self._active:
                raise AgentError("SETTLEMENT_REQUIRED")
            mutation = request.name not in READS
            if mutation:
                self._require_process_isolation()
            identity = self._connect(mutation=mutation)
            if request.name not in identity.capabilities:
                raise AgentError("UNSUPPORTED_OPERATION")
            if mutation:
                self._require_loaded_source(identity)
            return self._send(identity, request.name, args)

    @staticmethod
    def _require_process_isolation() -> None:
        root = Path(__file__).resolve().parents[4]
        gate = ImportIsolationPreflight(root).ensure_isolated()
        if not gate.isolated:
            raise AgentError(gate.state.value)

    def _require_loaded_source(self, identity: AgentIdentity) -> None:
        controlled = identity.version == "1.1.0"
        if controlled and self._installation is None:
            raise AgentError("INSTALL_REQUIRED")
        if self._installation is not None and not controlled:
            raise AgentError("INSTALL_IDENTITY_MISMATCH")
        if not self._source:
            raise AgentError("SOURCE_PIN_REQUIRED")
        if self._installation is not None:
            self._installation.verify(identity, self._source)
        try:
            path = checked(self._root, identity.session, "loaded.txt")
            with path.open("rb") as stream:
                data = stream.read((1 << 20) + 1)
        except FileNotFoundError as exc:
            if controlled and self._installation is not None:
                return
            raise AgentError("LOADED_SOURCE_UNAVAILABLE") from exc
        except OSError as exc:
            raise AgentError("LOADED_SOURCE_UNAVAILABLE") from exc
        if (
            not data
            or len(data) > 1 << 20
            or hashlib.sha256(data).hexdigest() != self._source
        ):
            raise AgentError("LOADED_SOURCE_MISMATCH")

    def _send(self, identity: AgentIdentity, name: str, args: dict) -> DispatchResult:
        if self._seq >= 10000:
            raise AgentError("SESSION_EXHAUSTED")
        key = RequestKey(identity.session, self._seq + 1, secrets.token_hex(16))
        body = json.dumps(
            dict(
                v=1,
                session=key.session,
                seq=key.seq,
                op=key.op,
                name=name,
                args=args,
                **(
                    {"install": self._installation.artifact_sha256}
                    if self._installation is not None and name not in READS
                    else {}
                ),
                deadline_ms=int((time.time() + self._timeout) * 1000),
            ),
            ensure_ascii=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        if len(body) > 256 * 1024:
            raise AgentError("REQUEST_TOO_LARGE")
        deadline = time.monotonic() + self._timeout
        path = checked(self._root, key.session, "in", f"{key.op}.json")
        stage = checked(self._root, key.session, f"{key.op}.tmp")
        marker = self._journal(key, name)
        try:
            persist(stage, body)
            persist(marker, body)
        except OSError as exc:
            raise AgentError("PREPARE_FAILED") from exc
        self._active = _Pending(identity, key, name, body)
        self._seq = key.seq
        try:
            stage.rename(path)
        except OSError:
            return self._unknown(self._active, "PUBLICATION_UNKNOWN")
        while True:
            result = self._observe(self._active)
            remaining = deadline - time.monotonic()
            if not self._active or remaining <= 0:
                return result
            time.sleep(min(self._poll, remaining))

    def _journal(self, key: RequestKey, name: str) -> Path:
        kind = "read" if name in READS else "mutation"
        return checked(self._root, key.session, f"{kind}-{key.op}.pending")

    @staticmethod
    def _unknown(active: _Pending, code: str) -> DispatchResult:
        return DispatchResult(active.key, "UNKNOWN", None, code, None, active.identity)

    def _observe(self, active: _Pending) -> DispatchResult:
        key = active.key
        file = f"{key.op}.json"
        # Pin the first complete, matching receipt across cleanup retries.
        # A handler failure ends polling even when its native effects are unknown.
        if active.terminal is None:
            try:
                reply = read_object(checked(self._root, key.session, "out", file))
                active.terminal = receipt(
                    reply, key, active.name, active.body, active.identity
                )
            except FileNotFoundError:
                return self._unknown(active, "RECEIPT_MISSING")
            except OSError:
                return self._unknown(active, "RECEIPT_UNREADABLE")
            except AgentError as exc:
                return self._unknown(active, exc.code)
        result = active.terminal
        try:
            checked(self._root, key.session, "in", file).unlink(missing_ok=True)
            checked(self._root, key.session, "mark", file).unlink(missing_ok=True)
            if active.name in READS or result.outcome != "UNKNOWN":
                self._journal(key, active.name).unlink()
        except (AgentError, OSError):
            return self._unknown(active, "CLEANUP_PENDING")
        self._active = None
        if active.name == "hello":
            self._ready = result.outcome == "COMPLETED"
        return result

    def settle(self, key: RequestKey) -> DispatchResult:
        """Observe a late reply to the same dispatch without creating a new one."""
        with self._guard:
            if not self._active or self._active.key != key:
                raise AgentError("NO_MATCHING_DISPATCH")
            return self._observe(self._active)
