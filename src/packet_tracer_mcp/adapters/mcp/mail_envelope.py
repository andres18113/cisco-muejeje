"""Protect mail input before the MCP SDK's JSON-RPC and session validators."""

import asyncio
import json
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

import anyio
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.types import (
    CallToolRequest,
    ClientNotification,
    ClientRequest,
    JSONRPCMessage,
    JSONRPCNotification,
    JSONRPCRequest,
)
from starlette.requests import ClientDisconnect, Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The SDK runs each stateless server under its lifespan task group. The
# request can already be cancelling while the worker is still admitted there.
_request_active: ContextVar[Callable[[], bool] | None] = ContextVar(
    "mail_request_active", default=None
)


def check_mail_request() -> None:
    """Check both cancellation domains from an authorized mail worker."""
    anyio.from_thread.check_cancelled()
    active = _request_active.get()
    if active is None or not anyio.from_thread.run_sync(active):
        # Propagate cancellation through the worker. A regular exception
        # during observation could instead settle a partially executed send.
        raise asyncio.CancelledError


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Refuse ambiguous fields in a mail envelope or operator record."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key")
    return result


def _reject_constant(_: str) -> None:
    raise ValueError("Invalid number")


def _validate(body: bytearray, listed: Callable[[str], bool]) -> None:
    # The transport reflects JSONRPCMessage errors and the session logs
    # ClientRequest / ClientNotification failures. Check both in private.
    raw = json.loads(
        body.decode("utf-8"),
        object_pairs_hook=unique_fields,
        parse_constant=_reject_constant,
    )
    frame = JSONRPCMessage.model_validate(raw).root
    if isinstance(frame, JSONRPCRequest):
        request = ClientRequest.model_validate(
            frame.model_dump(mode="json", by_alias=True, exclude_none=True)
        ).root
        if (
            isinstance(request, CallToolRequest)
            and request.params.name not in ("pt_request_mail", "pt_mail_status")
            and not listed(request.params.name)
        ):
            # The SDK logs unlisted tool names before running call_tool.
            raise ValueError("Unlisted tool")
    elif isinstance(frame, JSONRPCNotification):
        if "id" in raw:  # An invalid request ID can parse as a notification.
            raise ValueError("Invalid notification")
        ClientNotification.model_validate(
            frame.model_dump(mode="json", by_alias=True, exclude_none=True)
        )


class MailEnvelope:
    """Check authenticated POST bodies within the SDK limit and replay unchanged."""

    def __init__(
        self, app: ASGIApp, *, limit: int, listed: Callable[[str], bool]
    ) -> None:
        """Bind the downstream ASGI handler and its configured request limit."""
        self._app = app
        self._limit = limit
        self._listed = listed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Return a constant payload on failure, without logging the exception."""
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or not isinstance(scope.get("user"), AuthenticatedUser)
        ):
            return await self._app(scope, receive, send)

        request = Request(scope, receive)
        body = bytearray()
        try:
            async for part in request.stream():
                if len(body) + len(part) > self._limit:
                    await Response("BLOCKED", 413)(scope, receive, send)
                    return
                body.extend(part)
        except ClientDisconnect:
            return
        try:
            _validate(body, self._listed)
        except Exception:
            await Response("BLOCKED", 400)(scope, receive, send)
            return

        sent = False

        async def replay() -> Message:
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        # Inspect the task only on the ASGI loop, including during the
        # SDK's shielded transport termination. A copied context must also
        # stop admitting work after this request returns on a reused task.
        owner = asyncio.current_task()

        def active() -> bool:
            return owner is not None and not owner.done() and not owner.cancelling()

        token = _request_active.set(active)
        try:
            await self._app(scope, replay, send)
        finally:
            owner = None
            _request_active.reset(token)
