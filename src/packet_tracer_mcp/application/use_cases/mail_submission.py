"""One authorized mail operation. No public registration or transport selection."""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Protocol
from uuid import UUID


class MailLedger(Protocol):
    """Protected write-once storage with globally unique operation and sender keys."""

    def lookup(self, owner: str, operation: str) -> tuple[str, str, str, str] | None:
        """Return only the matching principal's stored result."""
        ...

    def reserve(
        self, owner: str, operation: str, binding: str, sender: str, message: str
    ) -> bool:
        """Consume an unused operation, sender and message atomically."""
        ...

    def finish(
        self,
        owner: str,
        operation: str,
        binding: str,
        dispatch: str,
        copy: str,
        delivery: str,
    ) -> bool:
        """Record one terminal outcome for the matching reservation."""
        ...


@dataclass(frozen=True)
class MailRequest:
    """Only the operation intent is caller data."""

    deployment_id: str
    configuration_run_id: str
    operation_id: str
    sender_device_id: str
    recipient_device_id: str
    mode: str


@dataclass(frozen=True)
class MailGrant:
    """Trusted operator binding, kept outside the request and the bridge.

    Pin the principal, owned session, setup record and manifest by digest.
    sender_name is the physical PC name used for the retained engine claim.
    """

    request: MailRequest
    owner: str
    session: str
    record: str
    manifest: str
    sender_name: str
    message_ref: str

    def valid(self) -> bool:
        """Check the exact supported shape before any reservation or disclosure."""
        r = self.request
        return (
            type(r) is MailRequest
            and all(
                type(x) is str
                and x.isprintable()
                and x.strip() == x
                and 0 < len(x) <= 256
                for x in (*asdict(r).values(), self.sender_name)
            )
            and r.sender_device_id.casefold() != r.recipient_device_id.casefold()
            and r.mode in ("dispatch_only", "dispatch_and_observe")
            and str(UUID(r.operation_id, version=4)) == r.operation_id
            and all(
                type(x) is str and re.fullmatch("[0-9a-f]{64}", x)
                for x in (self.owner, self.session, self.record, self.manifest)
            )
            and type(self.message_ref) is str
            and re.fullmatch("msg/[0-9a-f]{32}", self.message_ref) is not None
        )


@dataclass(frozen=True)
class MailResult:
    """Independent, non-secret outcomes for the authorized operation."""

    dispatch: str
    copy: str
    delivery: str


_DENIED = MailResult("BLOCKED", "UNKNOWN", "UNKNOWN")
_UNCERTAIN = MailResult("UNKNOWN", "UNKNOWN", "UNKNOWN")


def _hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class MailSubmission:
    """Execute or replay one immutable grant from a trusted composition root.

    Only the winning reservation may enter perform. The adapter must check
    the supplied guard immediately before effects and every observation.
    Identity comes from the host on each access, never from a tool field.
    """

    def __init__(
        self,
        ledger: MailLedger,
        grant: MailGrant,
        *,
        authenticated_owner: Callable[[], str | None],
        current_setup: Callable[[], bool],
        perform: Callable[[Callable[[], bool]], tuple[str, str]],
    ) -> None:
        """Bind the host authentication, verified setup and private execution ports."""
        self._ledger = ledger
        self._grant = grant
        self._owner = authenticated_owner
        self._setup = current_setup
        self._perform = perform
        self._operation = _hash(grant.request.operation_id)
        self._binding = _hash(asdict(grant))

    def _authorized(self) -> bool:
        try:
            principal = self._owner()
            return (
                type(principal) is str
                and principal == self._grant.owner
                and self._grant.valid()
            )
        except Exception:
            return False

    def _current(self) -> bool:
        try:
            return self._authorized() and self._setup() is True and self._authorized()
        except Exception:
            return False

    def _read(self) -> MailResult | None:
        row = self._ledger.lookup(self._grant.owner, self._operation)
        if row is None:
            return None
        binding, dispatch, copy, delivery = row
        if binding != self._binding or not self._authorized():
            return _DENIED
        return MailResult(dispatch, copy, delivery)

    def status(self, deployment_id: str, operation_id: str) -> MailResult:
        """Read local authorized evidence only. Hide missing and foreign records alike."""
        r = self._grant.request
        if not self._authorized() or (deployment_id, operation_id) != (
            r.deployment_id,
            r.operation_id,
        ):
            return _DENIED
        try:
            return self._read() or _DENIED
        except Exception:
            return _DENIED

    def execute(self, request: MailRequest) -> MailResult:
        """Admit a single submission. A lost response never enables another."""
        grant = self._grant
        if (
            not self._authorized()
            or type(request) is not MailRequest
            or request != grant.request
        ):
            return _DENIED
        try:
            known = self._read()
            if known is not None:
                return known
            if not self._current():
                return _DENIED
            won = self._ledger.reserve(
                grant.owner,
                self._operation,
                self._binding,
                _hash(grant.sender_name.casefold()),
                _hash(grant.message_ref),
            )
            if won is not True:
                return self.status(request.deployment_id, request.operation_id)
        except Exception:
            return _DENIED
        if not self._current():
            return _DENIED
        try:
            dispatch, copy = self._perform(self._current)
            if request.mode == "dispatch_only":
                copy = "UNKNOWN"
            delivery = copy if dispatch == "VERIFIED" else "UNKNOWN"
            if (
                self._ledger.finish(
                    grant.owner,
                    self._operation,
                    self._binding,
                    dispatch,
                    copy,
                    delivery,
                )
                is not True
            ):
                return _UNCERTAIN
        except Exception:
            return _UNCERTAIN if self._authorized() else _DENIED
        return self.status(request.deployment_id, request.operation_id)
