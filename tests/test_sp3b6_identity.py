"""Use the real MCP transports with a synthetic in-process token verifier."""

import asyncio
import hashlib
import json
import time
from dataclasses import asdict

import httpx
import pytest
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.fastmcp import FastMCP
from mcp.server.stdio import stdio_server

from packet_tracer_mcp.adapters.mcp.mail_host import MailHost
from packet_tracer_mcp.adapters.mcp.mail_identity import current_mail_identity

ISSUER = "https://issuer.test/"
RESOURCE = "https://host.test/mcp"
SCOPES = ["mail:dispatch", "mail:baseline", "mail:observe", "mail:status"]
CANARY = "synthetic-sensitive-bearer"


def _access(**changes):
    fields = dict(
        token=CANARY,
        claims={"iss": ISSUER, "other": CANARY},
        subject="alice",
        client_id="client",
        resource=RESOURCE,
        expires_at=int(time.time()) + 3600,
        scopes=[*SCOPES, "unrelated"],
    )
    return AccessToken(**(fields | changes))


class _Verifier:
    def __init__(self, table):
        self.table = table

    async def verify_token(self, token):
        await asyncio.sleep(0)
        return self.table.get(token)


def _host(table):
    return MailHost(issuer=ISSUER, resource=RESOURCE, verifier=_Verifier(table))


def _inspect(server, **pins):
    identity = current_mail_identity(
        server, **({"issuer": ISSUER, "resource": RESOURCE} | pins)
    )
    if identity is None:
        return "BLOCKED"
    assert CANARY not in repr(identity)
    assert set(asdict(identity)) == {"owner", "scopes"}
    return identity.owner + " " + " ".join(sorted(identity.scopes))


def _install(server, target=None, **pins):
    @server.tool()
    def caller() -> str:
        """Read an authenticated identity from the current HTTP request."""
        return _inspect(target or server, **pins)


def _message():
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "caller",
            "arguments": {},
            "_meta": {"client_id": "spoof", "subject": "eve", "scopes": SCOPES},
        },
    }


async def _query(server, keys, message=None):
    app = server.streamable_http_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:39000"
        ) as client,
    ):

        async def send(key):
            headers = {"Accept": "application/json, text/event-stream"}
            if key:
                headers["Authorization"] = "Bearer " + key
            response = await client.post(
                "/mcp", json=message or _message(), headers=headers
            )
            assert CANARY not in response.text
            if response.status_code == 401:
                return "401"
            assert response.status_code == 200
            result = response.json()["result"]
            assert not result.get("isError")
            return result["content"][0]["text"]

        results = await asyncio.gather(*(send(key) for key in keys))
        assert _inspect(server) == "BLOCKED"
        return results


def test_identity_uses_verified_context_only(caplog):
    """Ignore forged metadata and preserve ownership across refreshed bearers."""
    table = {
        "first": _access(),
        "other": _access(subject="bob", scopes=["mail:status"]),
        "renewed": _access(token="renewed", scopes=["mail:status"]),
        "newclient": _access(client_id="alternate"),
    }
    host = _host(table)
    _install(host)
    first, other, refreshed, newclient, missing, invalid = asyncio.run(
        _query(host, [*table, "", "unknown"])
    )
    expected = hashlib.sha256(
        b'["https://issuer.test/","https://host.test/mcp","alice","client"]'
    ).hexdigest()
    assert first == expected + " " + " ".join(sorted(SCOPES))
    assert refreshed == expected + " mail:status"
    assert len({row.split()[0] for row in (first, other, newclient)}) == 3
    assert other.endswith(" mail:status")
    assert missing == invalid == "401"
    assert CANARY not in caplog.text


@pytest.mark.parametrize(
    "changes",
    [
        {"claims": None},
        {"claims": {"iss": "other"}},
        {"subject": None},
        {"subject": " alice"},
        {"client_id": ""},
        {"subject": "a\nb"},
        {"expires_at": None},
        {"expires_at": 0},
        {"scopes": ["mail:dispatch-extra"]},
        {"scopes": []},
    ],
)
def test_unusable_verified_claims_are_refused(changes):
    """A positive verifier response alone cannot authorize a mail identity."""
    host = _host({"first": _access(**changes)})
    _install(host)
    assert asyncio.run(_query(host, ["first"])) == ["BLOCKED"]


def test_wrong_audience_and_foreign_request_context():
    """A host cannot reuse ambient authorization from another FastMCP instance."""
    table = {"wrong": _access(resource="https://other.test/mcp"), "first": _access()}
    server = _host(table)
    foreign = _host(table)
    _install(server, target=foreign)
    assert asyncio.run(_query(server, table)) == ["401", "BLOCKED"]
    for pins in (
        dict(issuer="https://other.test/"),
        dict(resource="https://other.test/mcp"),
    ):
        server = _host(table)
        _install(server, **pins)
        assert asyncio.run(_query(server, ["first"])) == ["BLOCKED"]


def test_unverified_http_and_stdio_refuse_identity():
    """Even an ambient token cannot turn a stdio request into authenticated HTTP."""
    default = FastMCP("unverified-test", stateless_http=True, json_response=True)
    _install(default)
    assert asyncio.run(_query(default, ["first"])) == ["BLOCKED"]

    async def read_stdio():
        server = _host({})
        _install(server)
        flushed = asyncio.Event()
        output = []

        async def incoming():
            yield json.dumps(_message()) + "\n"
            await flushed.wait()

        class Outbound:
            async def write(self, line):
                output.append(line)

            async def flush(self):
                flushed.set()

        marker = auth_context_var.set(AuthenticatedUser(_access()))
        try:
            async with stdio_server(incoming(), Outbound()) as (r, w):
                low = server._mcp_server
                async with w:
                    await low.run(
                        r, w, low.create_initialization_options(), stateless=True
                    )
        finally:
            auth_context_var.reset(marker)
        return json.loads(output[0])["result"]["content"][0]["text"]

    assert asyncio.run(asyncio.wait_for(read_stdio(), timeout=3)) == "BLOCKED"


def test_private_host_refuses_coercion_before_fastmcp(caplog):
    """The unregistered mail routes never reflect unexpected input."""
    server = MailHost(issuer=ISSUER, resource=RESOURCE, verifier=_Verifier({}))
    assert asyncio.run(server.list_tools()) == []
    for name in ("pt_request_mail", "pt_mail_status"):
        for bad in [{"token": CANARY}, {"operation_id": {"secret": CANARY}}, {}]:
            answer = asyncio.run(server.call_tool(name, bad))
            assert len(answer) == 1 and answer[0].text == "BLOCKED"
    assert CANARY not in caplog.text


@pytest.mark.parametrize(
    "issuer,resource",
    [
        ("http://issuer.test/", RESOURCE),
        (ISSUER, "https://host.test/mcp?token=synthetic"),
        (ISSUER, "https://user@host.test/mcp"),
    ],
)
def test_host_rejects_untrusted_pins(issuer, resource):
    """Refuse insecure or credential-bearing settings before any request."""
    with pytest.raises(ValueError):
        MailHost(issuer=issuer, resource=resource, verifier=_Verifier({}))


@pytest.mark.parametrize("invalid", [True, False])
def test_authenticated_host_checks_raw_inputs_before_sdk(monkeypatch, invalid):
    """Use a stub SDK dispatcher to detect unintended coercion or error disclosure."""
    seen = []

    async def dispatcher(self, name, arguments):
        seen.append(name)
        raise ValueError(CANARY)

    monkeypatch.setattr(FastMCP, "call_tool", dispatcher)
    server = _host({"active": _access()})
    message = _message()
    args = dict(
        deployment_id="fixture", operation_id="33333333-3333-4333-8333-333333333333"
    )
    if invalid:
        args["principal"] = CANARY
    message["params"].update(name="pt_mail_status", arguments=args)
    assert asyncio.run(_query(server, ["active"], message)) == ["BLOCKED"]
    assert seen == ([] if invalid else ["pt_mail_status"])
