"""Single-operator composition for an externally provisioned mail deployment.

The trusted operator supplies the actual issuer's token digest and claims,
an approved grant pin and a separately administered ledger witness. This
host cannot issue credentials or bootstrap or replace missing history.
"""

import hashlib
import hmac
import json
import os
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken

from packet_tracer_mcp.adapters.cli.mail_execution import MailExecution
from packet_tracer_mcp.adapters.mcp.mail_envelope import unique_fields
from packet_tracer_mcp.adapters.mcp.mail_host import MailHost
from packet_tracer_mcp.adapters.mcp.mail_identity import MAIL_SCOPES, mail_owner
from packet_tracer_mcp.adapters.mcp.mail_tools import MailSession, _bind_mail_tools
from packet_tracer_mcp.application.use_cases.authorized_mail import MailPolicy
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    SERVER_PT_BUILD,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    is_digest,
)
from packet_tracer_mcp.infrastructure.catalog.mail_capabilities import mail_capabilities
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    CampaignClaim,
    FileCampaignCoordinator,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    MailHeadWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
    MailReportStore,
)
from packet_tracer_mcp.shared.utils import resolve_within

_ERROR = "Mail operator deployment unavailable"


@dataclass(frozen=True, repr=False)
class _Access:
    """External issuer metadata and explicit operator approval of one pinned grant."""

    owner: str
    ledger: str
    grant: str
    expires_at: int
    token_sha256: str
    scopes: list[str]
    permissions: list[str]


def _subset(values: object, allowed: frozenset[str]) -> bool:
    return (
        type(values) is list
        and 0 < len(values) <= len(allowed)
        and all(type(item) is str and item in allowed for item in values)
        and len(set(values)) == len(values)
    )


class OperatorMail:
    """Bind an existing witnessed deployment to one trusted FastMCP caller."""

    # The deployed host always uses the default catalog. A reviewed lab can
    # specialize this boundary without changing process-wide capability state.
    _admission = staticmethod(mail_capabilities)
    _store = MailReportStore

    def __init__(
        self,
        *,
        issuer: str,
        resource: str,
        subject: str,
        client_id: str,
        authority: Path,
        storage: Path,
        ledger_id: str,
        witness: MailHeadWitness,
        execution: MailExecution | None = None,
        session: MailSession | None = None,
        claim: CampaignClaim | None = None,
    ) -> None:
        """Open existing state only. Supply either all three live bindings or none."""
        self._owner = mail_owner(issuer, resource, subject, client_id)
        self._issuer, self._resource = issuer, resource
        self._subject, self._client = subject, client_id
        self._authority = authority.absolute()
        self._identity = ledger_id
        if (
            self._authority.is_relative_to(storage.absolute())
            or storage.absolute().is_relative_to(self._authority)
            or self._authority.resolve(strict=True) != self._authority
        ):
            raise ValueError(_ERROR)
        self._ledger = self._store.open_guarded(storage, ledger_id, witness)
        self._grants = MailGrantStore(storage)
        self._stopped = Event()
        self._claim = claim
        if any(item is not None for item in (execution, session, claim)):
            if not (
                type(session) is MailSession
                and type(execution) is MailExecution
                and type(claim) is CampaignClaim
                and execution.transport_name == "http"
            ):
                raise ValueError(_ERROR)
            self._coordinator = FileCampaignCoordinator(claim.scope)
            if not self._held(claim):
                raise ValueError(_ERROR)

            def observe() -> str:
                if self._stopped.is_set() or not self._held(claim):
                    raise ValueError(_ERROR)
                return session.observe_session()

            bound = replace(session, observe_session=observe)
            execution = replace(execution, handoff=self._handoff)
        else:
            bound = None
        self.host = MailHost(issuer=issuer, resource=resource, verifier=self)
        _bind_mail_tools(
            self.host,
            admission=self._admission,
            ledger=self._ledger,
            build=SERVER_PT_BUILD,
            policy=self._policy,
            recover=self._grants.load,
            execution=execution,
            session=bound,
        )

    def _held(self, claim: CampaignClaim) -> bool:
        """Verify both the live writer lock and its original attempt marker."""
        return self._coordinator.recover(
            attempt_id=claim.attempt_id, holder=claim.holder
        ) == claim and not self._coordinator.verify(claim)

    def _access(self, token: str) -> _Access | None:
        """Read current policy on every authorization, including inside a call."""
        if (
            type(token) is not str
            or not 32 <= len(token) <= 2048
            or not token.isascii()
            or not token.isprintable()
            or " " in token
        ):
            return None
        return self._record(hashlib.sha256(token.encode()).hexdigest())

    def _record(self, digest: str) -> _Access | None:
        try:
            root = self._authority
            path = root / "mail-access.json"
            if (
                self._stopped.is_set()
                or root.resolve(strict=True) != root
                or resolve_within(root, path.name) != path
            ):
                return None
            info = path.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > 8192
                or (os.name == "posix" and (info.st_mode | root.stat().st_mode) & 0o077)
            ):
                return None
            with path.open("rb") as stream:
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    return None
                raw = stream.read(8193)
            if len(raw) > 8192:
                return None
            access = _Access(
                **json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
            )
            if (
                access.owner == self._owner
                and access.ledger == self._identity
                and type(access.expires_at) is int
                and access.expires_at > time.time()
                and is_digest(access.grant)
                and is_digest(access.token_sha256)
                and hmac.compare_digest(access.token_sha256, digest)
                and _subset(access.scopes, MAIL_SCOPES)
                and _subset(access.permissions, frozenset({"request", "status"}))
            ):
                return access
        except (ValueError, TypeError, OSError, RecursionError):
            pass
        return None

    async def verify_token(self, token: str) -> AccessToken | None:
        """Implement the SDK verifier for a currently provisioned opaque token."""
        access = self._access(token)
        if access is None:
            return None
        return AccessToken(
            token=token,
            client_id=self._client,
            subject=self._subject,
            resource=self._resource,
            claims={"iss": self._issuer},
            scopes=access.scopes,
            expires_at=access.expires_at,
        )

    def _policy(self, owner: str, deployment: str, operation: str) -> MailPolicy | None:
        token = get_access_token()
        if token is None or owner != self._owner:
            return None
        access = self._access(token.token)
        if (
            access is None
            or access.scopes != token.scopes
            or access.expires_at != token.expires_at
        ):
            return None
        grant = self._grants.load(access.grant)
        if (
            grant is None
            or grant.owner != owner
            or grant.request.deployment_id != deployment
            or grant.request.operation_id != operation
        ):
            return None
        request = "request" in access.permissions
        accounts = (
            frozenset([grant.sender_account, grant.recipient_account])
            if request
            else frozenset()
        )
        return MailPolicy(
            access.grant,
            grant.sender_account if request else None,
            accounts,
            accounts if grant.request.mode == "dispatch_and_observe" else frozenset(),
            "status" in access.permissions,
        )

    def _handoff(self, grant: AccountGrant) -> tuple[int, Callable[[], bool]]:
        """Bind the queue to the same approval without retaining a bearer in the slot."""
        token = get_access_token()
        access = self._access(token.token) if token is not None else None
        claim = self._claim
        if (
            claim is None
            or access is None
            or "request" not in access.permissions
            or token is None
            or access.expires_at != token.expires_at
            or access.scopes != token.scopes
            or self._grants.load(access.grant) != grant
        ):
            raise ValueError(_ERROR)

        def allowed() -> bool:
            return self._held(claim) and self._record(access.token_sha256) == access

        return access.expires_at, allowed

    def stop_for_supervised_release(self, confirm_cleanup: Callable[[], bool]) -> bool:
        """Disable the drained host while the supervisor retains its original lock.

        First close intake and join every in-flight request. This check cannot
        fence a worker that already passed admission. Before releasing the lock,
        the parent must recheck the ledger after observing worker exit.
        """
        self._stopped.set()
        claim = self._claim
        try:
            return (
                claim is not None
                and self._held(claim)
                and self._ledger.has_unresolved() is False
                and confirm_cleanup() is True
                and self._ledger.has_unresolved() is False
                and self._held(claim)
            )
        except Exception:
            return False

    def release_after_shutdown(self, confirm_cleanup: Callable[[], bool]) -> str:
        """After draining the host, retain the original lock unless cleanup is confirmed."""
        claim = self._claim
        try:
            if (
                self.stop_for_supervised_release(confirm_cleanup)
                and claim is not None
                and self._coordinator.release(claim) == ()
            ):
                return "VERIFIED"
        except Exception:
            pass
        return "BLOCKED"


class ReceiptOperatorMail(OperatorMail):
    """Open only a separately provisioned receipt ledger with the default catalog."""

    _store = MailReceiptStore
