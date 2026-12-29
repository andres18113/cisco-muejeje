"""Opt-in FastMCP host for integration testing. No public mail registration."""

from collections.abc import Sequence
from typing import Any

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.types import ContentBlock, TextContent
from starlette.applications import Starlette
from starlette.middleware import Middleware

from packet_tracer_mcp.adapters.mcp.mail_envelope import MailEnvelope
from packet_tracer_mcp.adapters.mcp.mail_identity import current_mail_identity
from packet_tracer_mcp.adapters.mcp.mail_input import decode_mail_call
from packet_tracer_mcp.application.use_cases.authorized_mail import MailIdentity


class _MailVerifier:
    """Keep provider exceptions and foreign audience details out of SDK logs."""

    def __init__(self, verifier: TokenVerifier, resource: str) -> None:
        self._verifier = verifier
        self._resource = resource

    async def verify_token(self, token: str) -> AccessToken | None:
        """Preserve the verified token unchanged or yield no identity."""
        try:
            result = await self._verifier.verify_token(token)
            if isinstance(result, AccessToken) and result.resource == self._resource:
                return result
        except Exception:
            return None
        return None


class MailHost(FastMCP):
    """Use the SDK verifier supplied by the trusted composition root.

    This host is separate from the default server. Constructing it never
    starts a listener, provisions credentials or grants a capability.
    """

    def __init__(self, *, issuer: str, resource: str, verifier: TokenVerifier) -> None:
        """Require canonical host pins and SDK audience enforcement."""
        settings = AuthSettings.model_validate(
            {
                "issuer_url": issuer,
                "resource_server_url": resource,
                "validate_token_resource": True,
            }
        )
        if (
            getattr(settings, "validate_token_resource", None) is not True
            or verifier is None
            or settings.resource_server_url is None
            or issuer != str(settings.issuer_url)
            or resource != str(settings.resource_server_url)
            or not all(
                url.scheme == "https"
                and not (url.username or url.password or url.fragment or url.query)
                for url in (settings.issuer_url, settings.resource_server_url)
            )
        ):
            raise ValueError("Invalid mail host configuration")
        self._mail_issuer = issuer
        self._mail_resource = resource
        super().__init__(
            "packet-tracer-mail",
            host="127.0.0.1",
            stateless_http=True,
            json_response=True,
            auth=settings,
            token_verifier=_MailVerifier(verifier, resource),
        )

    def streamable_http_app(self) -> Starlette:
        """Validate mail envelopes inside SDK authentication, before routing."""
        app = super().streamable_http_app()
        app.user_middleware.append(
            Middleware(
                MailEnvelope,
                limit=self.settings.max_request_body_size,
                listed=lambda name: self._tool_manager.get_tool(name) is not None,
            )
        )
        return app

    def identify(self) -> MailIdentity | None:
        """Read a fresh principal under this host's configured policy."""
        return current_mail_identity(
            self, issuer=self._mail_issuer, resource=self._mail_resource
        )

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> Sequence[ContentBlock] | dict[str, Any]:
        """Reject invalid mail arguments before FastMCP can coerce or reflect them."""
        if name not in ("pt_request_mail", "pt_mail_status"):
            return await super().call_tool(name, arguments)
        if (
            decode_mail_call(name, arguments) is not None
            and self.identify() is not None
        ):
            try:
                return await super().call_tool(name, arguments)
            except Exception:
                # Framework errors may contain the original arguments.
                pass
        return [TextContent(type="text", text="BLOCKED")]
