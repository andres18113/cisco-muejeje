"""One provisioned operator through the actual FastMCP verifier and tool surface."""

import asyncio
import hashlib
import json
import secrets
import time
from dataclasses import replace

import httpx
import pytest
from test_sp3b5_authority import setup_record as setup_record
from test_sp3b5_queue import _request
from test_sp3b5_queue import channel as channel
from test_sp3b6_store import IDENTITY
from test_sp3b6_store import roots as roots
from test_sp3b6b_execution import execution_lab as execution_lab
from test_sp3b6b_tools import REQUEST, STATUS, _call, _Lab, _qualify
from test_sp3b6b_tools import anyio_backend as anyio_backend
from test_sp3b6b_tools import clients as clients
from test_sp3b6b_tools import synthetic_process as synthetic_process

from packet_tracer_mcp.adapters.mcp.mail_operator import OperatorMail
from packet_tracer_mcp.adapters.mcp.mail_tools import MailSession
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    FileCampaignCoordinator,
)


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class _OperatorLab:
    def __init__(self, clients, roots, setup, execution, tmp_path):
        self.lab = _Lab(clients, roots, setup, execution, "dispatch_and_observe")
        self.root = tmp_path / "authority"
        self.root.mkdir(mode=0o700)
        self.file = self.root / "mail-access.json"
        self.token = secrets.token_hex(32)
        self.record = dict(
            owner=self.lab.grant.owner,
            ledger=IDENTITY,
            grant=self.lab.policy.pin,
            expires_at=int(time.time()) + 120,
            token_sha256=_digest(self.token),
            scopes=["mail:baseline", "mail:dispatch", "mail:observe", "mail:status"],
            permissions=["request", "status"],
        )
        self.write()
        self.coordinator = FileCampaignCoordinator(tmp_path / "scope")
        self.claim = self.coordinator.claim(attempt_id="sp3b5-a1-01")
        self.session = MailSession(
            setup[0], setup[2], lambda: self.lab.observed_session
        )

    def write(self, **changes):
        """Replace the external approval."""
        self.file.write_text(json.dumps(self.record | changes))
        self.file.chmod(0o600)

    def open(self, reader=False, **changes):
        """Open the single operator composition."""
        args = dict(
            issuer="https://issuer.test/",
            resource="https://host.test/mcp",
            subject="alice",
            client_id="client",
            authority=self.root,
            storage=self.lab.root,
            ledger_id=IDENTITY,
            witness=self.lab.witness,
        )
        if not reader:
            args.update(
                execution=self.lab.lab.execute, session=self.session, claim=self.claim
            )
        return OperatorMail(**(args | changes))

    async def client(self, operator):
        """Keep the SDK host alive through the whole test."""
        app = operator.host.streamable_http_app()
        stack = self.lab.clients
        await stack.enter_async_context(app.router.lifespan_context(app))
        return await stack.enter_async_context(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:39000",
                headers={"Authorization": "Bearer " + self.token},
            )
        )


@pytest.fixture
def operator(clients, roots, setup_record, execution_lab, tmp_path):
    """Provision only temporary operator and test witness directories."""
    return _OperatorLab(clients, roots, setup_record, execution_lab, tmp_path)


@pytest.mark.anyio
async def test_sdk_operator_flow(operator, caplog):
    """Exercise the measured defaults on the SDK without synthetic qualifications."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    op = operator
    live = op.open()
    client = await op.client(live)
    async with streamable_http_client(
        "http://127.0.0.1:39000/mcp", http_client=client
    ) as streams:
        async with ClientSession(*streams[:2]) as session:
            await session.initialize()
            assert {t.name for t in (await session.list_tools()).tools} == {
                REQUEST,
                STATUS,
            }
            sent = await session.call_tool(REQUEST, op.lab.args)
            assert not sent.isError
            first = sent.content[0].text
    assert json.loads(first)["delivery"]["status"] == "VERIFIED"
    calls = list(op.lab.lab.wire.events)
    assert calls == ["profile", "server", "send", "server", "server"]
    assert live.release_after_shutdown(lambda: False) == "BLOCKED"
    assert op.coordinator.verify(op.claim) == ()
    assert live.release_after_shutdown(lambda: True) == "VERIFIED"
    assert op.coordinator.verify(op.claim)
    op.token = secrets.token_hex(32)
    op.write(
        token_sha256=_digest(op.token), permissions=["status"], scopes=["mail:status"]
    )
    reader = await op.client(op.open(reader=True))
    assert await _tools_with_token(reader, op.token) == {STATUS}
    assert await _call(reader, STATUS, op.lab.status, op.token) == first
    assert op.lab.lab.wire.events == calls
    assert op.token not in first + caplog.text
    for base in [op.root, op.lab.root]:
        for item in base.iterdir():
            if item.is_file():
                assert op.token.encode() not in item.read_bytes()


async def _tools_with_token(client, token):
    from test_sp3b6b_tools import _post

    response = await _post(
        client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token
    )
    return {tool["name"] for tool in response["tools"]}


@pytest.mark.anyio
async def test_recheck_operator_record(operator, monkeypatch, caplog):
    """Reject changed credentials, identity and policy before any bridge call."""
    op = operator
    _qualify(monkeypatch, 0, 1, 2)
    host = await op.client(op.open())
    for fault in [
        dict(owner="c" * 64),
        dict(ledger="f" * 64),
        dict(expires_at=True),
        dict(expires_at=int(time.time()) - 1),
        dict(token_sha256=_digest("other")),
        dict(scopes=["mail:bad"]),
        dict(scopes=["mail:status"] * 2),
        dict(permissions=["other"]),
        dict(extra=op.token),
    ]:
        op.write(**fault)
        await _refused(host, op.token)
    op.write()
    await _refused(host, secrets.token_hex(32))
    for key, value in [
        ("issuer", "https://other.test/"),
        ("resource", "https://other.test/mcp"),
        ("client_id", "other"),
        ("subject", "other"),
    ]:
        await _refused(await op.client(op.open(**{key: value})), op.token)
    for bad in ["{}", "{", " " * 9000, '{"owner":"other",' + json.dumps(op.record)[1:]]:
        op.file.write_text(bad)
        await _refused(host, op.token)
    op.file.unlink()
    await _refused(host, op.token)
    assert not op.lab.lab.wire.events and op.token not in caplog.text


async def _refused(client, token):
    response = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json, text/event-stream",
        },
    )
    assert response.status_code == 401 and token not in response.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "fault",
    [
        "policy",
        "scope",
        "pin",
        "claim",
        "session",
        "revoked",
        "rotated",
        "lost_read",
        "witness",
    ],
)
async def test_operation_guard_and_lease(operator, monkeypatch, fault):
    """Revalidate even during an authenticated request. Uncertain work retains ownership."""
    op = operator
    lab = op.lab
    _qualify(monkeypatch, 0, 1, 2)
    service = op.open()
    client = await op.client(service)
    if fault == "policy":
        op.write(permissions=["status"])
    if fault == "scope":
        op.write(scopes=["mail:status"])
    if fault == "pin":
        op.write(grant="f" * 64)
    if fault == "claim":
        assert op.coordinator.release(op.claim) == ()
    if fault == "session":
        lab.observed_session = "e" * 64
    if fault == "witness":
        monkeypatch.setattr(lab.witness, "current", lambda _: b"x" * 32)
    if fault in {"revoked", "rotated"}:
        resolver = lab.lab.execute.secret_resolver
        original = resolver.resolve

        def revoke(ref):
            if fault == "rotated":
                op.write(token_sha256=_digest(secrets.token_hex(32)))
            else:
                op.file.unlink()
            return original(ref)

        resolver.resolve = revoke
    if fault == "lost_read":
        wire = lab.lab.wire
        dispatch = wire.dispatch_and_wait

        def lose(script, timeout, **kwargs):
            answer = dispatch(script, timeout, **kwargs)
            wire.send_and_wait = lambda *_, **kw: None
            return answer

        wire.dispatch_and_wait = lose
    outcome = await _call(client, REQUEST, lab.args, op.token)
    if fault == "lost_read":
        assert json.loads(outcome)["cleanup"]["transport_unresolved"] is True
    else:
        assert outcome == "BLOCKED"
    assert len(lab.lab.engine.state["sends"]) == int(fault == "lost_read")
    if fault in {"revoked", "rotated", "witness", "lost_read", "claim"}:
        cleaned = []
        assert (
            service.release_after_shutdown(lambda: cleaned.append(True) or True)
            == "BLOCKED"
        )
        assert not cleaned
        if fault != "claim":
            assert not op.coordinator.verify(op.claim)


def test_missing_or_mismatched_dependencies(operator):
    """A status-only host may omit the simulator. Partial execution bindings fail."""
    op = operator
    for fault in [
        dict(authority=op.lab.root),
        dict(ledger_id="c" * 64),
        dict(witness=None),
        dict(claim=None),
        dict(session=None),
        dict(execution=None),
    ]:
        with pytest.raises((ValueError, OSError)):
            op.open(**fault)
    op.open(reader=True)


@pytest.mark.anyio
async def test_campaign_marker_must_survive(operator, monkeypatch):
    """Another reservation or a missing original marker cannot own this deployment."""
    op = operator
    _qualify(monkeypatch, 0, 1, 2)
    service = op.open()
    client = await op.client(service)
    op.claim.attempt_path.unlink()
    assert await _call(client, REQUEST, op.lab.args, op.token) == "BLOCKED"
    assert not op.lab.lab.wire.events
    assert service.release_after_shutdown(lambda: True) == "BLOCKED"
    assert not op.coordinator.verify(op.claim)


@pytest.mark.anyio
async def test_parallel_requests_through_authenticated_bridge(
    operator, monkeypatch, channel
):
    """Competing MCP requests share one real HTTP queue, one runtime and one send."""
    op = operator
    engine = op.lab.lab.engine
    _qualify(monkeypatch, 0, 1, 2)
    assert _request(channel, "/next") == (200, "")
    service = op.open(execution=replace(op.lab.lab.execute, transport=channel))
    client = await op.client(service)
    stub = """
    const respond = reportResult;
    class XHR {
        open(method, url) { this.rid = new URL(url).searchParams.get("rid"); }
        setRequestHeader() {}
        send(body) { respond(JSON.stringify([this.rid, body])); }
    }
    const window = {webview: {evaluateJavaScriptAsync(code) {
        new Function("XMLHttpRequest", code)(XHR);
    }}};
    """
    stop = asyncio.Event()

    async def simulate():
        while not stop.is_set():
            code, batch = await asyncio.to_thread(_request, channel, "/next")
            assert code == 200
            if batch:
                reported = await asyncio.to_thread(engine.evaluate, stub + batch)
                rid, body = json.loads(reported)
                code, _ = await asyncio.to_thread(
                    _request, channel, "/result?rid=" + rid, body
                )
                assert code == 200

    worker = asyncio.create_task(simulate())
    try:
        results = await asyncio.gather(
            *(_call(client, REQUEST, op.lab.args, op.token) for _ in range(2))
        )
    finally:
        stop.set()
        await worker
    stored = await _call(client, STATUS, op.lab.status, op.token)
    assert stored in results
    assert json.loads(stored)["delivery"]["status"] == "VERIFIED"
    assert len(engine.state["sends"]) == len(op.lab.lab.resolved) == 1
    assert _request(channel, "/next") == (200, "")


@pytest.mark.anyio
@pytest.mark.parametrize("offset", [-1, 0])
async def test_expiry_bounds_send(operator, monkeypatch, offset):
    """Compare the millisecond before expiry with the exclusive boundary."""
    from types import SimpleNamespace

    from packet_tracer_mcp.adapters.cli import mail_execution

    op = operator
    _qualify(monkeypatch, 0, 1, 2)
    # Advance the command clock to six seconds before the pinned expiry.
    # The independent SDK clock remains valid while Node polls empty mailboxes.
    end = op.record["expires_at"]
    issued = end - 6
    monkeypatch.setattr(
        mail_execution,
        "time",
        SimpleNamespace(time=lambda: issued, time_ns=lambda: issued * 1_000_000_000),
    )
    wire = op.lab.lab.wire
    send = wire.dispatch_and_wait

    def slow(script, timeout, **kwargs):
        return send(
            "Date.now=()=>" + json.dumps(end * 1000 + offset) + ";" + script,
            timeout,
            **kwargs,
        )

    wire.dispatch_and_wait = slow
    client = await op.client(op.open())
    result = await _call(client, REQUEST, op.lab.args, op.token)
    assert "send" in wire.events
    assert len(op.lab.lab.engine.state["sends"]) == int(offset < 0)
    assert json.loads(result)["dispatch"]["status"] == (
        "VERIFIED" if offset < 0 else "UNKNOWN"
    )


@pytest.mark.anyio
async def test_revocation_before_collect(operator, monkeypatch, channel):
    """Withdraw access after staging the send but before the webview collects it."""
    op = operator
    _qualify(monkeypatch, 0, 1, 2)
    assert _request(channel, "/next") == (200, "")
    # Use the same synthetic PC and server reads, but the real SMTP queue.
    channel.send_and_wait = op.lab.lab.wire.send_and_wait
    transferred = []

    def withdraw(url, timeout):
        op.file.unlink()
        code, command = _request(channel, "/next")
        transferred.append((code, bool(command)))
        return 204, ""

    channel._http_get = withdraw
    service = op.open(execution=replace(op.lab.lab.execute, transport=channel))
    client = await op.client(service)
    await _call(client, REQUEST, op.lab.args, op.token)
    assert transferred == [(200, False)]
    assert service.release_after_shutdown(lambda: True) == "BLOCKED"


@pytest.mark.parametrize("decision", [False, None, 1, "throw"])
def test_denied_handoff_discards_payload_and_guard(channel, monkeypatch, decision):
    """Only literal approval may release bytes. Clear guarded slots on all denials."""
    from packet_tracer_mcp.domain.enterprise.models.execution import ResultFact

    calls = []

    def check():
        calls.append("check")
        if decision == "throw":
            raise ValueError("sensitive")
        return decision

    observed = []

    def collect(url, timeout):
        observed.append(_request(channel, "/next"))
        return 204, ""

    monkeypatch.setattr(channel, "_http_get", collect)
    outcome = channel.dispatch_and_wait("one()", 3, before_handoff=check)
    assert outcome.result is not ResultFact.CORRELATED
    assert calls == ["check"] and observed == [(200, "")]
    assert all(
        s.before_handoff is None and s.command is None
        for s in channel._bridge._results.values()
    )


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "unknown",
        "refused",
        "missing",
        "interrupted",
        "stale",
        "pending",
        "disappeared",
        "witness",
    ],
)
@pytest.mark.parametrize("parent", [False, True])
@pytest.mark.anyio
async def test_operator_shutdown_preserves_original_custody(
    operator, monkeypatch, fault, parent
):
    """Both shutdown paths require definite clearance. Only one releases the claim."""
    live = operator.open()
    assert await live.verify_token(operator.token) is not None
    original = live._ledger.has_unresolved
    calls = []

    def reading():
        calls.append("ledger")
        if fault == "unknown":
            return None
        if calls.count("ledger") == 2:
            if fault == "missing":
                return 0
            if fault == "pending":
                return True
            if fault == "witness":
                raise OSError()
        return original()

    def confirm():
        calls.append("cleanup")
        if fault == "interrupted":
            raise ValueError()
        if fault == "stale":
            return 1
        if fault == "disappeared":
            operator.claim.attempt_path.unlink()
        return fault != "refused"

    monkeypatch.setattr(live._ledger, "has_unresolved", reading)
    if parent:
        assert live.stop_for_supervised_release(confirm) is (fault == "ok")
    else:
        assert (live.release_after_shutdown(confirm) == "VERIFIED") is (fault == "ok")
    assert await live.verify_token(operator.token) is None
    assert bool(operator.coordinator.verify(operator.claim)) is (
        not parent and fault == "ok"
    )
    assert (
        calls
        == ["ledger", "cleanup", "ledger"][
            : 1
            if fault == "unknown"
            else 2
            if fault in ("stale", "refused", "interrupted")
            else 3
        ]
    )


@pytest.mark.anyio
async def test_undrained_stop_does_not_clear_a_late_reservation(operator, monkeypatch):
    """Reproduce a stop between admission and commit, without scheduling races."""
    service = operator.open()
    client = await operator.client(service)
    reserve = service._ledger.reserve
    stopped = []

    def interrupt(*keys):
        stopped.append(service.stop_for_supervised_release(lambda: True))
        return reserve(*keys)

    monkeypatch.setattr(service._ledger, "reserve", interrupt)
    result = await _call(client, REQUEST, operator.lab.args, operator.token)
    assert result == "BLOCKED" and stopped == [True]
    assert not operator.lab.lab.engine.state["sends"]
    reader = operator.open(reader=True)
    assert reader._ledger.has_unresolved()
    assert not service.stop_for_supervised_release(lambda: True)
    assert operator.coordinator.verify(operator.claim) == ()
