"""Compose one authorized A1 SDK dispatch and a separately approved PC receipt.

The supervisor provisions identity, a guarded ledger and an isolated configured
lab. It owns incident handling and shutdown. No active credentials or grant
issuance are part of this entry point.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict, replace

from mcp import ClientSession
from mcp.types import CallToolResult, TextContent

from packet_tracer_mcp.adapters.mcp.mail_operator import ReceiptOperatorMail
from packet_tracer_mcp.adapters.mcp.mail_tools import _response
from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailReport,
    mail_operation_keys,
)
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    SERVER_PT_BUILD,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import AccountGrant
from packet_tracer_mcp.domain.enterprise.models.mail_client_receipt import ReceiptState
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
)

from . import endpoint
from .receipt_session_binding import (
    Flight,
    Phase,
    ReceiptAuthority,
    ReceiptBinding,
    ReceiptLab,
    ReceiptSessionError,
    require,
)
from .receipt_session_client import Client

__all__ = (
    "ReceiptAuthority",
    "ReceiptBinding",
    "ReceiptLab",
    "ReceiptSessionError",
    "run_a1_receipt",
)


def canonical_report(
    ledger: MailReceiptStore, grant: AccountGrant, observation: str = ""
) -> str:
    """Project the one verified operation from the original guarded store."""
    require(ledger.guarded is True)
    keys = mail_operation_keys(grant)
    row = ledger.lookup(*keys[:2])
    if row is None or len(row) != (6 if observation else 5) or row[4] is None:
        raise ValueError("Missing delivery")
    trace = row[4]
    require(
        row[:4] == (keys[2], "VERIFIED", "VERIFIED", "VERIFIED")
        and trace.valid(grant.request.mode)
        and trace.dispatch == trace.copy == "VERIFIED"
        and ledger.has_unresolved() is False
    )
    receipt = row[5] if len(row) == 6 else None
    if observation:
        require(
            receipt is not None
            and receipt.state is ReceiptState.EXACT
            and receipt.digest == observation
            and ledger.ready_for_pair(keys)
        )
    reference = hashlib.sha256(
        json.dumps(["mail-reference", keys[2]]).encode()
    ).hexdigest()
    report = MailReport(
        *row[1:4], grant.request, reference, grant.record, trace, receipt
    )
    return _response(report, SERVER_PT_BUILD)


def _verified(f: Flight, raw: str, observation: str = "") -> str:
    """Match the SDK text byte for byte to the same witnessed operation and trace."""
    require(
        canonical_report(f.ledger, f.grant, observation) == raw
        and f.witness() == f.head
    )
    return json.loads(raw)["evidence_sha256"]


class _A1Host(ReceiptOperatorMail):
    """Add the supervisor's live guards to the standard operator queue checks."""

    def __init__(self, flight: Flight, writer: bool) -> None:
        self.flight = flight
        b, lab = flight.binding, flight.lab

        def observe() -> str:
            require(flight.intact() and flight.current())
            return flight.grant.session

        super().__init__(
            issuer=b.issuer,
            resource=b.resource,
            subject=b.subject,
            client_id=b.client_id,
            authority=b.authority_dir,
            storage=b.storage,
            ledger_id=b.ledger_id,
            witness=b.witness,
            execution=lab.execution if writer else None,
            session=replace(lab.session, observe_session=observe) if writer else None,
            claim=lab.claim if writer else None,
        )

    def _handoff(self, grant: AccountGrant) -> tuple[int, Callable[[], bool]]:
        """Bind the durable SMTP reservation before the first command enters the queue."""
        expires, authorized = super()._handoff(grant)
        f = self.flight
        require(grant == f.grant and f.ledger.has_unresolved() is True)
        f.advance()
        f.mark("smtp", head=f.head.hex())

        def allowed() -> bool:
            return f.active() and authorized()

        return min(expires, f.permission.expires_at), allowed


def _report_text(result: CallToolResult) -> str:
    """Accept only one plain text result with no second channel for conflicting facts."""
    if len(result.content) != 1 or type(result.content[0]) is not TextContent:
        raise ValueError("Unexpected mail response")
    raw = result.content[0].text
    require(result == CallToolResult(content=[TextContent(type="text", text=raw)]))
    return raw


def _invoke(
    f: Flight, phase: Phase, evidence: str = "", observation: str = ""
) -> tuple[str, str]:
    """One fresh host and one fresh bearer. Status-only hosts have no lab port."""
    f.stage = phase
    f.check_setup()
    writer = phase == "request"
    require(f.active() and f.revoked())
    host = _A1Host(f, writer)
    try:
        token = f.authority.token(phase, evidence)
        access = host._access(token)
        if (
            access is None
            or access.grant != f.binding.grant_pin
            or access.token_sha256 in f.tokens
        ):
            raise ValueError("Unconfirmed grant pin")
        f.tokens.add(access.token_sha256)
        if writer:
            require(
                "request" in access.permissions
                and {"mail:dispatch", "mail:baseline", "mail:observe"}
                <= set(access.scopes)
            )
        else:
            require(
                access.scopes == ["mail:status"] and access.permissions == ["status"]
            )

        async def task(sdk: ClientSession) -> tuple[str, str]:
            expected = (
                {"pt_mail_status", "pt_request_mail"} if writer else {"pt_mail_status"}
            )
            listing = await sdk.list_tools()
            require(
                listing.nextCursor is None
                and len(listing.tools) == len(expected)
                and {tool.name for tool in listing.tools} == expected
            )
            request = f.grant.request
            arguments = (
                asdict(request)
                if writer
                else dict(
                    deployment_id=request.deployment_id,
                    operation_id=request.operation_id,
                )
            )
            first = seal = ""
            for _ in range(2 if phase == "after" else 1):
                require(f.active() and host._access(token) == access)
                result = await sdk.call_tool(
                    "pt_request_mail" if writer else "pt_mail_status", arguments
                )
                raw = _report_text(result)
                if writer:
                    require("smtp.json" in f.journal)
                    f.advance()
                seal = _verified(f, raw, observation)
                require(
                    (not first or first == raw)
                    and host._access(token) == access
                    and f.current()
                )
                first = raw
            return first, seal

        async def invoke() -> tuple[str, str]:
            remaining = min(
                f.lab.execution.cutoff - time.monotonic(),
                min(access.expires_at, f.permission.expires_at) - time.time(),
            )
            require(remaining > 0)
            async with asyncio.timeout(remaining):
                return await endpoint.invoke(f.binding.resource, trust, token, task)

        with endpoint.endpoint(f.binding.storage, host.host, f.port) as trust:
            response = asyncio.run(invoke())
    finally:
        try:
            revoke: Callable[[], object] = f.authority.revoke
            require(revoke() is None and f.revoked())
        except Exception:
            f.stage = "revoke"
            raise
        finally:
            if writer:
                stopped = host.stop_for_supervised_release(f.current)
    require((not writer or stopped) and f.active())
    return response


def _session(f: Flight) -> str:
    client = Client(f)
    client.baseline()
    original, seal = _invoke(f, "request")
    require(_invoke(f, "before", seal) == (original, seal))
    f.mark("delivery", head=f.head.hex(), evidence_sha256=seal)
    f.client_approval(original)
    observation = client.observe()
    final, confirmed = _invoke(f, "after", seal, observation)
    result, prior = json.loads(final), json.loads(original)
    for key in ("client_receipt", "evidence_sha256"):
        result.pop(key)
        prior.pop(key)
    require(result == prior)
    f.stage = "final"
    f.mark("final", head=f.head.hex(), evidence_sha256=confirmed)
    require(f.active() and f.revoked())
    return final


def _kind(error: BaseException) -> str:
    """Classify a nested SDK failure without exporting exception messages."""
    if isinstance(error, TimeoutError) or (
        isinstance(error, BaseExceptionGroup)
        and error.subgroup(TimeoutError) is not None
    ):
        return "timeout"
    if isinstance(error, OSError):
        return "io"
    if not isinstance(error, Exception):
        return "interrupted"
    return "unconfirmed"


def run_a1_receipt(
    binding: ReceiptBinding, lab: ReceiptLab, authority: ReceiptAuthority
) -> str:
    """Return only the settled canonical public report. Never retry or release the lab."""
    flight = None
    stage = "admission"
    try:
        flight = Flight(binding, lab, authority)
        return _session(flight)
    except BaseException as error:
        if flight is not None:
            stage = flight.stage
            if flight.started:
                try:
                    flight.mark(
                        "incident",
                        stage=stage,
                        kind=_kind(error),
                        readings=flight.readings,
                    )
                except Exception:
                    stage = "journal"
        if not isinstance(error, Exception):
            raise
    raise ReceiptSessionError(stage)
