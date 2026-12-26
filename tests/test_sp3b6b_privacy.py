"""Check the isolated SDK boundary before it can log rejected mail input."""

import asyncio
import json
import time

import httpx
import pytest
from mcp.server.auth.provider import AccessToken

from packet_tracer_mcp.adapters.mcp.mail_host import MailHost

_CANARY = "synthetic-input-marker"
_RESOURCE = "https://resource.test/mcp"
_ISSUER = "https://issuer.test/"


class _Verifier:
    async def verify_token(self, token):
        if token == "fault":
            raise ValueError(_CANARY)
        if token == "missing":
            return None
        return AccessToken(
            token=token,
            resource=_RESOURCE if token == "valid" else "https://wrong.test/" + _CANARY,
            subject="subject",
            client_id="app",
            claims={"iss": _ISSUER},
            expires_at=int(time.time()) + 60,
            scopes=["mail:status"],
        )


async def _send(body, *, key="valid", chunked=False):
    host = MailHost(issuer=_ISSUER, resource=_RESOURCE, verifier=_Verifier())
    host.settings.max_request_body_size = 2048
    calls = []

    @host.tool(structured_output=False)
    def pt_mail_status(deployment_id: str, operation_id: str) -> str:
        """Only a valid authorized synthetic request may reach this function."""
        calls.append(1)
        return "called"

    async def chunks():
        for offset in range(0, len(body), 11):
            yield body[offset : offset + 11]

    app = host.streamable_http_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:39000"
        ) as client,
    ):
        response = await client.post(
            "/mcp",
            content=chunks() if chunked else body,
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )
    return response, calls


def _body(**updates):
    params = dict(
        name="pt_mail_status",
        arguments=dict(
            deployment_id="lab", operation_id="11111111-1111-4111-8111-111111111111"
        ),
    )
    return json.dumps(
        dict(jsonrpc="2.0", method="tools/call", id=1, params=params) | updates
    ).encode()


@pytest.mark.parametrize(
    "raw",
    [
        _body(params=_CANARY),
        _body(id=[_CANARY]),
        _body(params=dict(name=_CANARY, arguments={})),
        _body(params=dict(name="pt_mail_status", arguments=[_CANARY])),
        _body(params=dict(name="pt_mail_status", arguments={}, _meta=_CANARY)),
        _body().replace(
            b'"deployment_id":', b'"deployment_id":"duplicate","deployment_id":'
        ),
        _body().replace(b'"id": 1', b'"id": NaN'),
        b"\xff",
        b"[" * 1500,
        b'{"jsonrpc":"2.0",',
    ],
    ids=[
        "params",
        "id",
        "unknown",
        "arguments",
        "metadata",
        "duplicate",
        "nan",
        "encoding",
        "depth",
        "truncated",
    ],
)
def test_invalid_envelope_stays_out_of_sdk_diagnostics(caplog, raw):
    """Keep untrusted field values out of validation responses and warning logs."""
    response, calls = asyncio.run(_send(raw, chunked=True))
    assert _CANARY not in caplog.text and _CANARY not in response.text
    assert not calls and response.status_code == 400


@pytest.mark.parametrize("key", ["wrong", "fault", "missing"])
def test_failed_verifier_discloses_no_provider_detail(caplog, key):
    """Verifier exceptions and mismatched resource URLs have one SDK refusal."""
    response, calls = asyncio.run(_send(_body(), key=key))
    assert _CANARY not in caplog.text and _CANARY not in response.text
    assert not calls and response.status_code == 401


def test_protocol_frames_and_chunked_call_are_preserved():
    """Preserve discovery, initialization, cancellation and the raw body."""
    for frame in [
        _body(
            method="initialize",
            params=dict(
                protocolVersion="2025-11-25",
                capabilities={},
                clientInfo=dict(name="client", version="1"),
            ),
        ),
        _body(method="tools/list", params={}),
        _body(method="ping", params={}),
    ]:
        response, calls = asyncio.run(_send(frame))
        assert response.status_code == 200 and "result" in response.json() and not calls
    notification = dict(
        jsonrpc="2.0", method="notifications/cancelled", params={"requestId": 2}
    )
    response, calls = asyncio.run(_send(json.dumps(notification).encode()))
    assert response.status_code == 202 and not calls
    response, calls = asyncio.run(_send(_body(), chunked=True))
    assert calls == [1] and response.json()["result"]["content"][0]["text"] == "called"


def test_sized_stream_and_authentication_precede_validation():
    """Byte limits and authentication continue to apply to invalid inputs."""
    oversized = b" " * 2050
    response, calls = asyncio.run(_send(oversized, chunked=True))
    assert not calls and response.status_code == 413
    response, calls = asyncio.run(_send(_body(params=_CANARY), key="missing"))
    assert not calls and response.status_code == 401
