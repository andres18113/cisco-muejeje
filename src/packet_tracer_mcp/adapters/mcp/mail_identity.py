"""Resolve a mail principal from a trusted FastMCP HTTP verifier."""

import hashlib
import json
import time

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.middleware.bearer_auth import (
    AuthenticatedUser,
    RequireAuthMiddleware,
)
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.application.use_cases.authorized_mail import MailIdentity

MAIL_SCOPES = frozenset(
    {"mail:baseline", "mail:dispatch", "mail:observe", "mail:status"}
)


def mail_owner(issuer: str, resource: str, subject: str, client_id: str) -> str:
    """Bind one trusted operator to the same four fields as the SDK principal."""
    fields = [issuer, resource, subject, client_id]
    if not all(
        type(x) is str and x and x.strip() == x and x.isprintable() for x in fields
    ):
        raise ValueError("Invalid operator identity")
    return hashlib.sha256(
        json.dumps(fields, separators=(",", ":")).encode()
    ).hexdigest()


def current_mail_identity(
    mcp: FastMCP, *, issuer: str, resource: str
) -> MailIdentity | None:
    """Read the current caller on the exact, authenticated stateless HTTP host.

    The host must configure a trusted token verifier and pin both canonical
    URLs independently of the request. Re-read on each authorization check.
    Return no identity on stdio, absent claims or unsupported SDK contexts.
    """
    try:
        settings = mcp.settings.auth
        if not (
            settings is not None
            and mcp.settings.stateless_http is True
            and settings.validate_token_resource is True
            and issuer == str(settings.issuer_url)
            and resource == str(settings.resource_server_url)
        ):
            return None

        # SDK request and authentication contexts are shared across instances.
        # Bind the verified request to this exact FastMCP session manager.
        request = mcp.get_context().request_context.request
        if request is None:
            return None
        scope = request.scope
        route = scope.get("endpoint")
        user = scope.get("user")
        token = get_access_token()
        if not (
            scope.get("type") == "http"
            and isinstance(route, RequireAuthMiddleware)
            and route.app.session_manager is mcp.session_manager
            and isinstance(user, AuthenticatedUser)
            and token is not None
            and token is user.access_token
            and token.resource == resource
            and token.claims
            and token.claims.get("iss") == issuer
            and type(token.expires_at) is int
            and token.expires_at > time.time()
        ):
            return None
        if token.subject is None:
            return None
        owner = mail_owner(issuer, resource, token.subject, token.client_id)
        scopes = MAIL_SCOPES.intersection(token.scopes)
        if not scopes:
            return None
        return MailIdentity(owner, scopes)
    except Exception:
        # SDK failures can carry sensitive request fields.
        return None
