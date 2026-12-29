"""Conditional FastMCP registration for independent SMTP and stored mail evidence."""

import hashlib
import json
import secrets
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from typing import Any

import anyio

from packet_tracer_mcp.adapters.cli.mail_execution import MailExecution
from packet_tracer_mcp.adapters.cli.mail_setup_authority import (
    account_binding,
    mail_clients,
    verify_mail_grant,
)
from packet_tracer_mcp.adapters.mcp.mail_envelope import check_mail_request
from packet_tracer_mcp.adapters.mcp.mail_host import MailHost
from packet_tracer_mcp.adapters.mcp.service_tools import GOVERNED_ROOT
from packet_tracer_mcp.adapters.service_session import observe_source_tree
from packet_tracer_mcp.application.use_cases.authorized_mail import (
    AuthorizedMail,
    MailPolicy,
)
from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailReport,
    MailResult,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import DeploymentManifest
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.mail_client_receipt import ReceiptState
from packet_tracer_mcp.domain.enterprise.models.mail_trace import MailTrace
from packet_tracer_mcp.infrastructure.catalog.mail_capabilities import (
    MailCapabilities,
    mail_capabilities,
)
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
    MailReportStore,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)


def _encode(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _response(result: MailResult, build: str) -> str:
    """Project one authorized ledger read. Omit internal references and raw errors."""
    if type(result) is not MailReport:
        return "UNKNOWN" if result.dispatch == "UNKNOWN" else "BLOCKED"
    trace = result.trace
    origin = {"record_sha256": result.setup_digest, "build": build, "transport": "http"}

    def fact(status: str, reason: str, *dependencies: str) -> dict[str, Any]:
        return dict(
            status=status, reason=reason, depends_on=dependencies, provenance=origin
        )

    data: dict[str, Any] = dict(
        **asdict(result.request),
        message_ref=result.reference,
        baseline=fact(
            "VERIFIED" if trace else "UNKNOWN",
            "empty" if trace else "unsettled",
            "configuration_run_id",
        ),
        dispatch=fact(
            result.dispatch,
            trace.dispatch_reason if trace else "unsettled",
            "configuration_run_id",
            "baseline",
        ),
        samples=[asdict(x) for x in trace.samples] if trace else [],
        authentication=fact("UNKNOWN", "not_observed", "dispatch"),
        client_receipt=fact("UNOBSERVABLE", "no_client_reader", "dispatch"),
        cleanup=dict(
            reader="VERIFIED" if trace else "UNKNOWN",
            reservation_retained=True,
            transport_unresolved=result.dispatch == "UNKNOWN"
            or result.copy in ("UNOBSERVABLE", "INCONCLUSIVE"),
        ),
    )
    if result.request.mode == "dispatch_and_observe":
        data["server_copy"] = fact(
            result.copy,
            trace.copy_reason if trace else "unsettled",
            "configuration_run_id",
            "baseline",
        )
        data["delivery"] = fact(
            result.delivery,
            "dispatch_unconfirmed"
            if result.dispatch != "VERIFIED"
            else "server_observation",
            "dispatch",
            "server_copy",
        )
    if result.receipt is not None:
        reason = {
            ReceiptState.PENDING: "retrieval_unsettled",
            ReceiptState.EXACT: "exact_pc_mailbox",
            ReceiptState.INCONCLUSIVE: "receipt_not_confirmed",
        }[result.receipt.state]
        client = fact(result.receipt.state.value, reason, "delivery")
        if result.receipt.digest is not None:
            client["provenance"] = dict(
                origin, observation_sha256=result.receipt.digest
            )
        data["client_receipt"] = client
        if result.receipt.state is not ReceiptState.EXACT:
            data["cleanup"].update(reader="UNKNOWN", transport_unresolved=True)
    data["evidence_sha256"] = hashlib.sha256(_encode(data).encode()).hexdigest()
    return _encode(data)


@dataclass(frozen=True)
class MailSession:
    """The trusted host supplies a continuously owned lab and setup history.

    The observer returns the session digest only while process, document,
    addresses, forwarding and session ownership remain valid. The host
    retains the lease if a submitted operation may still be in flight.
    """

    records: ServiceRunRecordStore
    manifest: DeploymentManifest
    observe_session: Callable[[], str]

    def prepare(
        self,
        request: MailRequest,
        execution: MailExecution,
        *,
        owner: str,
        record_sha256: str,
    ) -> AccountGrant:
        """Prepare once for operator approval. Tool calls only recover pinned grants."""
        try:
            name, sender, recipient = account_binding(
                *mail_clients(execution.fixture, request)
            )
            grant = AccountGrant(
                request,
                owner,
                self.observe_session(),
                record_sha256,
                self.manifest.semantic_hash,
                name,
                "msg/" + secrets.token_hex(16),
                sender,
                recipient,
            )
            if self.current(grant, execution):
                return grant
        except Exception:
            pass
        raise ValueError("Mail setup unavailable")

    def current(self, grant: AccountGrant, execution: MailExecution) -> bool:
        """Check the actual checkout and paired setup in this worker."""
        if not ImportIsolationPreflight(GOVERNED_ROOT).ensure_isolated().isolated:
            return False
        source = observe_source_tree(GOVERNED_ROOT)
        return source.dirty is False and verify_mail_grant(
            grant,
            self.records,
            execution.fixture,
            self.manifest,
            source_sha=source.sha,
            source_tree=source.tree,
            session_digest=self.observe_session(),
        )


def register_mail_tools(
    host: MailHost,
    *,
    ledger: MailReportStore,
    build: str,
    policy: Callable[[str, str, str], MailPolicy | None],
    recover: Callable[[str], AccountGrant | None],
    execution: MailExecution | None = None,
    session: MailSession | None = None,
) -> None:
    """Bind trusted dependencies only on the isolated host.

    The host owns a single execution domain, validates the paired setup
    and continuously guards the session, including unresolved handoffs.
    A status-only deployment needs neither a transport nor a setup reader.
    """
    _bind_mail_tools(
        host,
        ledger=ledger,
        build=build,
        policy=policy,
        recover=recover,
        execution=execution,
        session=session,
        admission=mail_capabilities,
    )


def _bind_mail_tools(
    host: MailHost,
    *,
    admission: Callable[[str, str], MailCapabilities],
    ledger: MailReportStore,
    build: str,
    policy: Callable[[str, str, str], MailPolicy | None],
    recover: Callable[[str], AccountGrant | None],
    execution: MailExecution | None = None,
    session: MailSession | None = None,
) -> None:
    """Share exact handlers between the governed operator and its qualification lab."""
    if (
        type(host) is not MailHost
        or type(ledger) not in (MailReportStore, MailReceiptStore)
        or not ledger.guarded
    ):
        raise ValueError("Invalid mail host binding")
    transport = (
        execution.transport_name
        if type(execution) is MailExecution and type(session) is MailSession
        else ""
    )
    initial = admission(build, transport)

    def capabilities():
        return admission(build, transport)

    def rights(owner: str, deployment: str, operation: str) -> MailPolicy | None:
        access = policy(owner, deployment, operation)
        if type(access) is not MailPolicy:
            return None
        return replace(access, status=access.status is True and capabilities().status)

    def admitted(mode: str) -> bool:
        caps = capabilities()
        return caps.dispatch and (
            (mode == "dispatch_only" and caps.dispatch_only)
            or (mode == "dispatch_and_observe" and caps.observe)
        )

    def active(grant: AccountGrant) -> bool:
        check_mail_request()
        try:
            return (
                execution is not None
                and type(session) is MailSession
                and admitted(grant.request.mode)
                and execution.transport_name == transport
                and session.current(grant, execution) is True
            )
        finally:
            # Source and session readback can outlast the caller.
            check_mail_request()

    def perform(grant: AccountGrant, current: Callable[[], bool]) -> MailTrace:
        if execution is None:
            raise RuntimeError("Mail authority unavailable")
        return execution(grant, current)

    service = AuthorizedMail(
        ledger,
        identify=host.identify,
        policy=rights,
        recover=recover,
        current_setup=active,
        perform=perform,
    )
    if initial.dispatch:

        @host.tool(structured_output=False)
        async def pt_request_mail(
            deployment_id: str,
            configuration_run_id: str,
            operation_id: str,
            sender_device_id: str,
            recipient_device_id: str,
            mode: str,
        ) -> str:
            """Request one authorized synthetic SMTP message. Never retry on loss."""
            if not admitted(mode):
                return "BLOCKED"
            request = MailRequest(
                deployment_id,
                configuration_run_id,
                operation_id,
                sender_device_id,
                recipient_device_id,
                mode,
            )
            return _response(
                await anyio.to_thread.run_sync(service.execute, request), build
            )

    if initial.status:

        @host.tool(structured_output=False)
        async def pt_mail_status(deployment_id: str, operation_id: str) -> str:
            """Read authorized stored evidence without dispatch or mailbox access."""
            if not capabilities().status:
                return "BLOCKED"
            return _response(
                await anyio.to_thread.run_sync(
                    service.status, deployment_id, operation_id
                ),
                build,
            )
