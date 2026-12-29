"""Rehearse named tool calls on authenticated in-process FastMCP and Node."""

import hashlib
import json
from contextlib import AsyncExitStack
from dataclasses import asdict, replace
from itertools import product

import httpx
import pytest
from test_sp3b5_authority import setup_record as setup_record
from test_sp3b6_identity import CANARY, _access, _host, _message
from test_sp3b6_integration import _approved
from test_sp3b6_store import IDENTITY
from test_sp3b6_store import roots as roots
from test_sp3b6b_catalog import _BUILD, _trial
from test_sp3b6b_execution import execution_lab as execution_lab

from packet_tracer_mcp.adapters.mcp import mail_tools
from packet_tracer_mcp.adapters.mcp.mail_tools import MailSession, register_mail_tools
from packet_tracer_mcp.application.use_cases.authorized_mail import MailPolicy
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.infrastructure.catalog import mail_capabilities as catalog
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
    ImportIsolationResult,
    ImportIsolationState,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReportStore,
)

_ORIGINAL = ImportIsolationPreflight.ensure_isolated
REQUEST = "pt_request_mail"
STATUS = "pt_mail_status"


def _qualify(monkeypatch, *indexes):
    monkeypatch.setattr(catalog, "_QUALIFICATIONS", tuple(_trial(i) for i in indexes))


@pytest.fixture(autouse=True)
def synthetic_process(monkeypatch, setup_record):
    """Model only the offline simulation process and its paired source."""
    params = setup_record[3]
    monkeypatch.setattr(
        ImportIsolationPreflight,
        "ensure_isolated",
        lambda self: ImportIsolationResult(ImportIsolationState.ISOLATED),
    )
    monkeypatch.setattr(
        mail_tools,
        "observe_source_tree",
        lambda root: SourceTreeIdentity(
            sha=params["source_sha"], tree=params["source_tree"], dirty=False
        ),
    )


@pytest.fixture
def anyio_backend():
    """FastMCP uses the asyncio backend."""
    return "asyncio"


@pytest.fixture
async def clients(anyio_backend):
    """Give each SDK host a single ASGI lifespan across many requests."""
    async with AsyncExitStack() as stack:
        yield stack


async def _post(host, message, key):
    response = await host.post(
        "/mcp",
        json=message,
        headers={
            "Accept": "application/json, text/event-stream",
            "Authorization": "Bearer " + key,
        },
    )
    assert response.status_code == 200 and CANARY not in response.text
    result = response.json()["result"]
    assert not result.get("isError")
    return result


async def _tools(host):
    response = await _post(
        host, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "alice"
    )
    return {t["name"]: t["inputSchema"] for t in response["tools"]}


async def _call(host, name, args, key="alice"):
    message = _message()
    message["params"].update(name=name, arguments=args)
    return (await _post(host, message, key))["content"][0]["text"]


class _Lab:
    def __init__(self, clients, roots, setup, lab, mode):
        self.clients = clients
        self.root, independent = roots
        self.witness = SQLiteMailWitness(independent)
        MailReportStore.create_guarded(self.root, IDENTITY, self.witness)
        grant = _approved(setup)
        self.grant = MailSession(setup[0], setup[2], lambda: grant.session).prepare(
            replace(grant.request, mode=mode),
            lab.execute,
            owner=grant.owner,
            record_sha256=grant.record,
        )
        assert (
            replace(self.grant, message_ref=grant.message_ref, request=grant.request)
            == grant
        )
        self.args = asdict(self.grant.request)
        self.status = {k: self.args[k] for k in ("operation_id", "deployment_id")}
        self.grants = MailGrantStore(self.root)
        pin = self.grants.issue(self.grant)
        accounts = frozenset([grant.sender_account, grant.recipient_account])
        self.policy: MailPolicy | None = MailPolicy(
            pin, grant.sender_account, accounts, accounts, True
        )
        self.setup = setup
        self.lab = lab
        self.steps = []
        self.observed_session = grant.session
        self.cancel_at_resolution = False

    async def host(self, reader=False):
        host = _host(
            {
                "alice": _access(),
                "other": _access(subject="other"),
                "reader": _access(scopes=["mail:status"]),
            }
        )

        def current():
            self.steps.append("setup")
            if self.cancel_at_resolution and self.lab.resolved:
                return ""
            return self.observed_session

        register_mail_tools(
            host,
            ledger=MailReportStore.open_guarded(self.root, IDENTITY, self.witness),
            build=_BUILD,
            policy=lambda *args: self.policy,
            recover=self.grants.load,
            execution=None if reader else self.lab.execute,
            session=None
            if reader
            else MailSession(self.setup[0], self.setup[2], current),
        )
        app = host.streamable_http_app()
        await self.clients.enter_async_context(app.router.lifespan_context(app))
        return await self.clients.enter_async_context(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:39000",
            )
        )


@pytest.mark.parametrize(
    "mode,loss",
    [
        ("dispatch_only", False),
        ("dispatch_and_observe", False),
        ("dispatch_and_observe", True),
    ],
)
@pytest.mark.anyio
async def test_authenticated_sdk_request_and_recovered_lookup(
    clients, roots, setup_record, execution_lab, monkeypatch, mode, loss
):
    """Use the real verifier context, setup digest, generated scripts and witnessed storage."""
    lab = _Lab(clients, roots, setup_record, execution_lab, mode)
    if loss:
        lab.lab.engine.lose_answers_for = "__s.sendMail("
    _qualify(monkeypatch, 0, 1, 2, 3)
    host = await lab.host()
    tools = await _tools(host)
    assert set(tools) == {REQUEST, STATUS}
    for name, args in [(REQUEST, lab.args), (STATUS, lab.status)]:
        assert (
            set(tools[name]["properties"]) == set(tools[name]["required"]) == set(args)
        )
        for key in ("password", "owner", "transport", "secret_ref"):
            assert await _call(host, name, args | {key: CANARY}) == "BLOCKED"
    assert await _call(host, REQUEST, lab.args, "other") == "BLOCKED"
    assert not lab.steps
    first = await _call(host, REQUEST, lab.args)
    report = json.loads(first)
    assert report["operation_id"] == lab.grant.request.operation_id
    assert report["dispatch"]["status"] == ("UNKNOWN" if loss else "VERIFIED")
    assert report["cleanup"]["transport_unresolved"] is loss
    assert (
        report["authentication"]["status"] == "UNKNOWN"
        and report["client_receipt"]["status"] == "UNOBSERVABLE"
    )
    for key in [
        lab.grant.message_ref[4:],
        lab.grant.owner,
        lab.grant.session,
        lab.lab.send.secret_ref,
        "synthetic-only-secret",
    ]:
        assert key not in first
    if mode == "dispatch_only":
        assert "server_copy" not in report and "delivery" not in report
        assert len(report["samples"]) == 1
    else:
        assert report["server_copy"]["status"] == "VERIFIED"
        assert report["delivery"]["status"] == ("UNKNOWN" if loss else "VERIFIED")
        assert [s["counts"] for s in report["samples"]] == [[0, 0], [0, 1], [0, 1]]
    digest = report.pop("evidence_sha256")
    assert (
        hashlib.sha256(
            json.dumps(report, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        == digest
    )
    calls = list(lab.lab.wire.events)
    lab.steps.clear()
    assert await _call(host, REQUEST, lab.args) == first
    assert (
        await _call(host, REQUEST, lab.args | {"sender_device_id": "other"})
        == "BLOCKED"
    )
    _qualify(monkeypatch, 2)
    restarted = await lab.host(reader=True)
    assert await _call(restarted, STATUS, lab.status, "reader") == first
    assert await _call(restarted, STATUS, lab.status, "other") == "BLOCKED"
    assert await _call(host, REQUEST, lab.args) == "BLOCKED"
    lab.policy = None
    assert await _call(restarted, STATUS, lab.status) == "BLOCKED"
    assert not lab.steps and lab.lab.wire.events == calls
    assert len(lab.lab.engine.state["sends"]) == len(lab.lab.resolved) == 1


@pytest.mark.anyio
async def test_empty_catalog_and_grant_combinations(
    clients, roots, setup_record, execution_lab, monkeypatch
):
    """An empty catalog cannot register either route."""
    _qualify(monkeypatch)
    lab = _Lab(clients, roots, setup_record, execution_lab, "dispatch_and_observe")
    assert not await _tools(await lab.host())
    for d, o, s in product([False, True], repeat=3):
        _qualify(monkeypatch, *(i for i, ok in enumerate((d, o, s)) if ok))
        host = await lab.host()
        names = set(await _tools(host))
        assert (REQUEST in names) == d
        assert (STATUS in names) == s
        if not d or not o:
            assert await _call(host, REQUEST, lab.args) == "BLOCKED"
        if s:
            assert await _call(host, STATUS, lab.status) == "BLOCKED"
    assert not lab.steps and not lab.lab.wire.events


@pytest.mark.anyio
@pytest.mark.parametrize(
    "fault", ["isolation", "source", "session", "file", "capability", "before_send"]
)
async def test_changed_execution_authority_blocks_live_path(
    clients, roots, setup_record, execution_lab, monkeypatch, fault
):
    """A valid grant cannot override process, source, transport or resource loss."""
    lab = _Lab(clients, roots, setup_record, execution_lab, "dispatch_and_observe")
    _qualify(monkeypatch, 0, 1, 2)
    host = await lab.host()
    if fault == "file":
        lab.lab.wire.bridge_transport = "file"
    if fault == "capability":
        _qualify(monkeypatch, 0, 2)
    if fault == "session":
        lab.observed_session = "f" * 64
    if fault == "source":
        monkeypatch.setattr(
            mail_tools, "observe_source_tree", lambda root: SourceTreeIdentity()
        )
    if fault == "isolation":
        monkeypatch.setattr(ImportIsolationPreflight, "ensure_isolated", _ORIGINAL)
    if fault == "before_send":
        lab.cancel_at_resolution = True
    response = await _call(host, REQUEST, lab.args)
    if fault == "before_send":
        report = json.loads(response)
        assert report["dispatch"]["status"] == report["delivery"]["status"] == "UNKNOWN"
        assert report["cleanup"]["transport_unresolved"] is True
    else:
        assert response == "BLOCKED"
    assert not lab.lab.engine.state["sends"]
    if fault != "before_send":
        assert not lab.lab.wire.events and not lab.lab.resolved


@pytest.mark.anyio
async def test_read_authority_is_independent_after_loss(
    clients, roots, setup_record, execution_lab, monkeypatch
):
    """The host can qualify a send without qualifying stored status or delivery."""
    lab = _Lab(clients, roots, setup_record, execution_lab, "dispatch_only")
    _qualify(monkeypatch, 0, 3)
    host = await lab.host()
    assert set(await _tools(host)) == {REQUEST}
    result = json.loads(await _call(host, REQUEST, lab.args))
    assert result["dispatch"]["status"] == "VERIFIED"
    assert await _call(host, REQUEST, lab.args) == "BLOCKED"
    assert lab.lab.wire.events == ["profile", "server", "send"]


@pytest.mark.anyio
async def test_incomplete_baseline_is_retained_across_restart(
    clients, roots, setup_record, execution_lab, monkeypatch
):
    """Incomplete observations leave an irrevocable hold, with no credential access."""
    lab = _Lab(clients, roots, setup_record, execution_lab, "dispatch_and_observe")
    _qualify(monkeypatch, 0, 1, 2)
    host = await lab.host()
    lab.lab.wire.send_and_wait = lambda *_: None
    first = await _call(host, REQUEST, lab.args)
    assert json.loads(first)["dispatch"]["status"] == "UNKNOWN"
    assert await _call(await lab.host(reader=True), STATUS, lab.status) == first
    assert await _call(host, REQUEST, lab.args) == first
    assert not lab.lab.resolved and not lab.lab.engine.state["sends"]


@pytest.mark.anyio
async def test_operator_workflow(
    clients, roots, setup_record, execution_lab, monkeypatch
):
    """One MCP call for SMTP and observation. Recover with only the two IDs."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.types import TextContent

    lab = _Lab(clients, roots, setup_record, execution_lab, "dispatch_and_observe")
    _qualify(monkeypatch, 0, 1, 2)
    http = await lab.host()
    http.headers["Authorization"] = "Bearer alice"
    async with streamable_http_client(
        "http://127.0.0.1:39000/mcp", http_client=http
    ) as (read, write, _):
        async with ClientSession(read, write) as client:
            await client.initialize()
            assert {tool.name for tool in (await client.list_tools()).tools} == {
                REQUEST,
                STATUS,
            }
            sent = await client.call_tool(REQUEST, lab.args)
            assert not sent.isError
            assert len(sent.content) == 1 and isinstance(sent.content[0], TextContent)
            report = json.loads(sent.content[0].text)
            for step in ("baseline", "dispatch", "server_copy", "delivery"):
                assert report[step]["status"] == "VERIFIED"
            calls = list(lab.lab.wire.events)
            stored = await client.call_tool(STATUS, lab.status)
            assert not stored.isError and stored.content == sent.content
            assert (
                lab.lab.wire.events == calls and len(lab.lab.engine.state["sends"]) == 1
            )


@pytest.mark.anyio
async def test_lost_post_read_keeps_transport_hold(
    clients, roots, setup_record, execution_lab, monkeypatch
):
    """A native send response cannot establish that the last read has drained."""
    lab = _Lab(clients, roots, setup_record, execution_lab, "dispatch_and_observe")
    _qualify(monkeypatch, 0, 1, 2)
    host = await lab.host()
    dispatch = lab.lab.wire.dispatch_and_wait

    def lose_read(script, timeout):
        result = dispatch(script, timeout)
        lab.lab.wire.send_and_wait = lambda *_: None
        return result

    lab.lab.wire.dispatch_and_wait = lose_read
    report = json.loads(await _call(host, REQUEST, lab.args))
    assert report["dispatch"]["status"] == "VERIFIED"
    assert report["server_copy"]["status"] == "UNOBSERVABLE"
    assert report["cleanup"]["transport_unresolved"] is True
    ledger = MailReportStore.open_guarded(lab.root, IDENTITY, lab.witness)
    assert ledger.has_unresolved()
    assert not ledger.reserve(*[str(i) * 64 for i in range(1, 6)])


@pytest.mark.anyio
@pytest.mark.parametrize("after_send", [False, True])
@pytest.mark.parametrize("timing", ["normal", "delayed_close", "during_guard"])
async def test_cancel_scope_preserves_reservation(
    clients, roots, setup_record, execution_lab, monkeypatch, after_send, timing
):
    """Actual worker cancellation before or after the send leaves an uncertain hold."""
    import anyio

    lab = _Lab(clients, roots, setup_record, execution_lab, "dispatch_and_observe")
    _qualify(monkeypatch, 0, 1, 2)
    host = await lab.host()
    wire = lab.lab.wire
    name = "dispatch_and_wait" if after_send else "send_and_wait"
    original = getattr(wire, name)

    def cancel(script, timeout):
        result = original(script, timeout)
        anyio.from_thread.run_sync(scope.cancel)
        return result

    if timing != "normal":
        # Hold the SDK's shielded shutdown until the worker has observed the
        # request cancellation itself. Never rely on a scheduling delay.
        from threading import Event

        from mcp.server.streamable_http import StreamableHTTPServerTransport

        finished = Event()
        execute = type(lab.lab.execute).__call__
        terminate = StreamableHTTPServerTransport.terminate

        def track(*args, **kwargs):
            try:
                return execute(*args, **kwargs)
            finally:
                finished.set()

        async def close(transport):
            try:
                assert await anyio.to_thread.run_sync(finished.wait, 10)
            finally:
                await terminate(transport)

        monkeypatch.setattr(type(lab.lab.execute), "__call__", track)
        monkeypatch.setattr(StreamableHTTPServerTransport, "terminate", close)

    if timing == "during_guard":
        current = MailSession.current

        def interrupt(session, grant, execution):
            valid = current(session, grant, execution)
            if wire.events and wire.events[-1] == ("send" if after_send else "profile"):
                anyio.from_thread.run_sync(scope.cancel)
            return valid

        monkeypatch.setattr(MailSession, "current", interrupt)
    else:
        monkeypatch.setattr(wire, name, cancel)
    with anyio.CancelScope() as scope:
        await _call(host, REQUEST, lab.args)
    assert scope.cancel_called
    assert wire.events == (["profile", "server", "send"] if after_send else ["profile"])
    assert len(lab.lab.engine.state["sends"]) == int(after_send)
    assert len(lab.lab.resolved) == int(after_send)
    events = list(wire.events)
    reader = await lab.host(reader=True)
    evidence = await _call(reader, STATUS, lab.status)
    result = json.loads(evidence)
    assert result["dispatch"]["status"] == "UNKNOWN"
    assert result["cleanup"]["transport_unresolved"] is True
    assert await _call(host, REQUEST, lab.args) == evidence
    assert wire.events == events


@pytest.mark.anyio
async def test_default_rejects_unmeasured_mode(
    clients, roots, setup_record, execution_lab
):
    """A valid send-only grant cannot consume the combined native measurement."""
    lab = _Lab(clients, roots, setup_record, execution_lab, "dispatch_only")
    host = await lab.host()
    assert REQUEST in await _tools(host)
    assert await _call(host, REQUEST, lab.args) == "BLOCKED"
    assert not lab.steps and not lab.lab.wire.events and not lab.lab.resolved
