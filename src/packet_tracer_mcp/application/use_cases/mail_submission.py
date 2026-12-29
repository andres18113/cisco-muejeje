"""One authorized mail operation. No public registration or transport selection."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Protocol

from packet_tracer_mcp.application.use_cases.apply_services import ServiceRuntime
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    RuntimeActionMutation,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    MailGrant as MailGrant,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    MailRequest as MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.mail_client_receipt import (
    ReceiptObservation,
    ReceiptRow,
    ReportRow,
)
from packet_tracer_mcp.domain.enterprise.models.mail_trace import MailTrace
from packet_tracer_mcp.domain.enterprise.models.service_plan import SendMailMessage


class MailLedger(Protocol):
    """Protected write-once storage with globally unique operation and sender keys."""

    @property
    def guarded(self) -> bool:
        """Whether this ledger enforces witnessed session exclusion."""
        ...

    def has_unresolved(self) -> bool:
        """Check for a prior session hold without attempting a reservation."""
        ...

    def lookup(
        self, owner: str, operation: str
    ) -> tuple[str, str, str, str] | ReportRow | ReceiptRow | None:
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
        *,
        trace: MailTrace | None = None,
    ) -> bool:
        """Record one terminal outcome for the matching reservation."""
        ...


@dataclass(frozen=True)
class MailResult:
    """Independent, non-secret outcomes for the authorized operation."""

    dispatch: str
    copy: str
    delivery: str


@dataclass(frozen=True)
class MailReport(MailResult):
    """A single authorized snapshot, with no owner credentials or message nonce."""

    request: MailRequest
    reference: str
    setup_digest: str
    trace: MailTrace | None
    receipt: ReceiptObservation | None = None


_DENIED = MailResult("BLOCKED", "UNKNOWN", "UNKNOWN")
_UNCERTAIN = MailResult("UNKNOWN", "UNKNOWN", "UNKNOWN")


def _hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def mail_operation_keys(grant: MailGrant) -> tuple[str, str, str]:
    """Bind both the SMTP and private retrieval records to the same immutable grant."""
    return grant.owner, _hash(grant.request.operation_id), _hash(asdict(grant))


def reserved_mail_sender(
    runtime: ServiceRuntime, expected: SendMailMessage
) -> Callable[[SendMailMessage], list[RuntimeActionMutation]]:
    """Bind the single runtime invocation to the original pre-reservation action."""
    planned = expected.model_copy(deep=True)

    def submit(action: SendMailMessage) -> list[RuntimeActionMutation]:
        if type(action) is not SendMailMessage or action != planned:
            raise ValueError("Mail request changed after reservation")
        return runtime.apply_actions([planned])

    return submit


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
        perform: Callable[[Callable[[], bool]], tuple[str, str] | MailTrace],
        allow_replay: Callable[[], bool] | None = None,
    ) -> None:
        """Bind the host authentication, verified setup and private execution ports."""
        self._ledger = ledger
        self._grant = grant
        self._owner = authenticated_owner
        self._setup = current_setup
        self._perform = perform
        self._allow_replay = allow_replay
        _, self._operation, self._binding = mail_operation_keys(grant)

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
        if type(row) is not tuple or len(row) not in (4, 5, 6):
            return _DENIED
        binding, dispatch, copy, delivery = row[:4]
        if binding != self._binding or not self._authorized():
            return _DENIED
        if len(row) == 5 or len(row) == 6:
            trace = row[4]
            receipt: ReceiptObservation | None = None
            if len(row) == 6:
                receipt = row[5]
                if not (
                    type(receipt) is ReceiptObservation
                    and receipt.valid()
                    and type(trace) is MailTrace
                    and self._grant.request.mode == "dispatch_and_observe"
                    and trace.dispatch
                    == trace.copy
                    == dispatch
                    == copy
                    == delivery
                    == "VERIFIED"
                ):
                    return _DENIED
            grant = self._grant
            if trace is not None and not trace.valid(grant.request.mode):
                return _DENIED
            return MailReport(
                dispatch,
                copy,
                delivery,
                grant.request,
                _hash(["mail-reference", self._binding]),
                grant.record,
                trace,
                receipt,
            )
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

    def _replay(self, result: MailResult) -> MailResult:
        # Private B5 grants use one right. A public host must separately
        # authorize reading a previously recorded result, including race losers.
        if self._allow_replay is not None and self._allow_replay() is not True:
            return _DENIED
        return result

    def _unsettled(self) -> MailResult:
        """Return the winner's own pending evidence, never infer settlement on loss."""
        if not self._authorized():
            return _DENIED
        request = self._grant.request
        result = self.status(request.deployment_id, request.operation_id)
        if isinstance(result, MailReport) and result.trace is None:
            return result
        return _UNCERTAIN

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
                return self._replay(known)
            # Setup may inspect the transport. Respect an existing hold first.
            # The atomic reservation still excludes a writer racing this read.
            guarded = self._ledger.guarded
            if type(guarded) is not bool:
                return _DENIED
            if guarded:
                held = self._ledger.has_unresolved()
                if type(held) is not bool:
                    return _DENIED
                if held:
                    return self._replay(
                        self.status(request.deployment_id, request.operation_id)
                    )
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
                return self._replay(
                    self.status(request.deployment_id, request.operation_id)
                )
        except Exception:
            return _DENIED
        if not self._current():
            return _DENIED
        try:
            observation = self._perform(self._current)
            extra = {}
            if isinstance(observation, MailTrace):
                if not observation.valid(request.mode):
                    return self._unsettled()
                dispatch, copy = observation.dispatch, observation.copy
                extra["trace"] = observation
            else:
                dispatch, copy = observation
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
                    **extra,
                )
                is not True
            ):
                return self._unsettled()
        except Exception:
            return self._unsettled()
        return self.status(request.deployment_id, request.operation_id)
