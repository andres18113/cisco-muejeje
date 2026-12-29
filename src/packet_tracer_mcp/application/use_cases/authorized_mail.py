"""Intersect a verified caller, current host policy and a pinned mail grant."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailLedger,
    MailRequest,
    MailResult,
    MailSubmission,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    is_digest,
)
from packet_tracer_mcp.domain.enterprise.models.mail_trace import MailTrace

_DENIED = MailResult("BLOCKED", "UNKNOWN", "UNKNOWN")


@dataclass(frozen=True)
class MailIdentity:
    """Current validated caller. Never pass a raw credential to the application."""

    owner: str
    scopes: frozenset[str]


@dataclass(frozen=True)
class MailPolicy:
    """Host decision for this principal, deployment and operation only.

    The pin covers all grant fields. The current policy source must be
    independent of the stored record and apply revocation and expiration.
    """

    pin: str
    dispatch: str | None
    baseline: frozenset[str]
    observe: frozenset[str]
    status: bool

    def allows(
        self, grant: AccountGrant, caller: MailIdentity, *, lookup: bool
    ) -> bool:
        """Status, submission, baseline and observation are separate rights."""
        if lookup:
            return self.status is True and "mail:status" in caller.scopes
        accounts = {grant.sender_account, grant.recipient_account}
        return (
            type(self.dispatch) is str
            and self.dispatch == grant.sender_account
            and {"mail:dispatch", "mail:baseline"} <= caller.scopes
            and type(self.baseline) is frozenset
            and accounts <= self.baseline
            and (
                grant.request.mode == "dispatch_only"
                or (
                    "mail:observe" in caller.scopes
                    and type(self.observe) is frozenset
                    and accounts <= self.observe
                )
            )
        )


class GuardedLedger(MailLedger, Protocol):
    """An independently witnessed ledger required for this integration."""

    @property
    def guarded(self) -> bool:
        """Whether rollback protection is mandatory for every transaction."""
        ...


class AuthorizedMail:
    """Prepare a fresh authorization decision on every call and every guard.

    The host alone supplies these ports. The setup check must confirm
    original account mapping, configuration and session before execution.
    The handler must call its guard before each read or effect.
    """

    def __init__(
        self,
        ledger: GuardedLedger,
        *,
        identify: Callable[[], MailIdentity | None],
        policy: Callable[[str, str, str], MailPolicy | None],
        recover: Callable[[str], AccountGrant | None],
        current_setup: Callable[[AccountGrant], bool],
        perform: Callable[
            [AccountGrant, Callable[[], bool]], tuple[str, str] | MailTrace
        ],
    ) -> None:
        """Bind server-controlled dependencies without opening a live connection."""
        self._ledger = ledger
        self._identify = identify
        self._policy = policy
        self._recover = recover
        self._setup = current_setup
        self._perform = perform

    def _grant(
        self, deployment: str, operation: str, *, lookup: bool
    ) -> AccountGrant | None:
        caller = self._identify()
        if (
            self._ledger.guarded is not True
            or type(caller) is not MailIdentity
            or not is_digest(caller.owner)
            or type(caller.scopes) is not frozenset
        ):
            return None
        rights = self._policy(caller.owner, deployment, operation)
        if type(rights) is not MailPolicy or not is_digest(rights.pin):
            return None
        grant = self._recover(rights.pin)
        if (
            type(grant) is AccountGrant
            and grant.valid()
            and grant.owner == caller.owner
            and grant.request.deployment_id == deployment
            and grant.request.operation_id == operation
            and rights.allows(grant, caller, lookup=lookup)
        ):
            return grant
        return None

    def _run(
        self, deployment: str, operation: str, request: MailRequest | None
    ) -> MailResult:
        def resolve() -> AccountGrant | None:
            return self._grant(deployment, operation, lookup=request is None)

        try:
            if not all(
                type(x) is str and 0 < len(x) <= 256 for x in (deployment, operation)
            ):
                return _DENIED
            grant = resolve()
            if grant is None or (request is not None and request != grant.request):
                return _DENIED
            service = MailSubmission(
                self._ledger,
                grant,
                authenticated_owner=lambda: grant.owner if resolve() == grant else None,
                current_setup=lambda: self._setup(grant),
                allow_replay=lambda: (
                    self._grant(deployment, operation, lookup=True) == grant
                ),
                perform=lambda guard: self._perform(grant, guard),
            )
            if request is None:
                return service.status(deployment, operation)
            return service.execute(request)
        except Exception:
            # Request, identity, policy and recovery failures share one refusal.
            return _DENIED

    def execute(self, request: MailRequest) -> MailResult:
        """Authorize the exact operation including its two account bindings."""
        if type(request) is not MailRequest:
            return _DENIED
        return self._run(request.deployment_id, request.operation_id, request)

    def status(self, deployment_id: str, operation_id: str) -> MailResult:
        """Recover authorized local outcomes without live access."""
        return self._run(deployment_id, operation_id, None)
