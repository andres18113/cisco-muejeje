"""Authorized mail requests on independent in-memory SDK hosts and Node doubles."""

import asyncio
import json
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import anyio
import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from test_sp3b5_authority import BUILD, write_setup
from test_sp3b6_identity import ISSUER, RESOURCE, SCOPES
from test_sp3b6b_execution import install_owner_getter, make_execution_lab
from test_sp3b6b_tools import REQUEST, STATUS
from test_sp3b6b_tools import anyio_backend as anyio_backend
from test_sp3b6b_tools import setup_record as setup_record
from test_sp3b6b_tools import synthetic_process as synthetic_process

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.adapters.mcp.mail_operator import ReceiptOperatorMail
from packet_tracer_mcp.adapters.mcp.mail_tools import MailSession
from packet_tracer_mcp.application.ports.secret_resolver import SecretValue
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import MailRequest
from packet_tracer_mcp.domain.enterprise.models.service_plan import mail_message_text
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    FileCampaignCoordinator,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
)

pytestmark = pytest.mark.anyio
_SENT = ["profile", "server", "send", "server", "server"]


def _digest(value):
    return sha256(value.encode()).hexdigest()


class _Campaign:
    """One independent operator, witness, deployment, engine and campaign claim."""

    def __init__(self, factory, setup, subject):
        records, fixture, manifest, self.origin = setup
        self.subject = subject
        self.deployment = manifest.deployment_id
        self.root = factory.mktemp(subject)
        self.data = self.root / "data"
        remote = self.root / "witness"
        self.data.mkdir()
        remote.mkdir()
        self.witness = SQLiteMailWitness(remote)
        self.identity = _digest(self.deployment)
        self.store = MailReceiptStore.create_guarded(
            self.data, self.identity, self.witness
        )
        self.grants = MailGrantStore(self.data)
        self.coordinator = FileCampaignCoordinator(self.root / "scope")
        self.claim = self.coordinator.claim(attempt_id=self.deployment.split("/")[-1])
        self.session = MailSession(records, manifest, lambda: _digest(subject))
        self.lab = make_execution_lab(self.root, fixture)
        self.secrets = {ref: secrets.token_hex(16) for ref in fixture.secret_refs}
        self.tokens = []
        self.pins = {}

        def resolve(ref):
            self.lab.resolved.append(ref)
            return SecretValue(self.secrets[ref])

        self.execution = replace(
            self.lab.execute, secret_resolver=SimpleNamespace(resolve=resolve)
        )

    def approve(self, *, inverse=False):
        left, right = self.lab.send, self.lab.recv
        if inverse:
            left, right = right, left
        grant = self.session.prepare(
            MailRequest(
                self.deployment,
                self.origin["run_id"],
                str(uuid4()),
                left.host_device_id,
                right.host_device_id,
                "dispatch_and_observe",
            ),
            self.execution,
            owner=mail_owner(ISSUER, RESOURCE, self.subject, "client"),
            record_sha256=self.origin["record_sha256"],
        )
        self.pins[grant] = self.grants.issue(grant)
        return grant

    @asynccontextmanager
    async def open(self, grant, *, reader=False):
        """Boot a fresh host for the exact approved operation and permission."""
        authority = self.root / ("reader" if reader else "writer")
        authority.mkdir(mode=0o700, exist_ok=True)
        token = secrets.token_hex(32)
        self.tokens.append(token)
        ticket = authority / "mail-access.json"
        ticket.write_text(
            json.dumps(
                dict(
                    owner=grant.owner,
                    ledger=self.identity,
                    grant=self.pins[grant],
                    token_sha256=_digest(token),
                    expires_at=int(time.time()) + 120,
                    scopes=["mail:status"] if reader else SCOPES,
                    permissions=["status"] if reader else ["request", "status"],
                )
            )
        )
        ticket.chmod(0o600)
        bindings = (
            {}
            if reader
            else dict(execution=self.execution, session=self.session, claim=self.claim)
        )
        operator = ReceiptOperatorMail(
            issuer=ISSUER,
            resource=RESOURCE,
            subject=self.subject,
            client_id="client",
            authority=authority,
            storage=self.data,
            ledger_id=self.identity,
            witness=self.witness,
            **bindings,
        )
        app = operator.host.streamable_http_app()
        url = "http://127.0.0.1:39000"
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url=url,
                headers={"Authorization": "Bearer " + token},
            ) as http,
            streamable_http_client(url + "/mcp", http_client=http) as streams,
            ClientSession(*streams[:2]) as sdk,
        ):
            await sdk.initialize()
            assert {t.name for t in (await sdk.list_tools()).tools} == (
                {STATUS} if reader else {REQUEST, STATUS}
            )
            yield sdk, operator

    async def status(self, grant):
        before = self.witness.current(self.identity)
        async with self.open(grant, reader=True) as (sdk, _):
            result = await _call(sdk, grant, STATUS)
        assert before == self.witness.current(self.identity)
        return result

    def check_sent(self, *pairs):
        assert self.lab.resolved == [sender.secret_ref for sender, _, _ in pairs]
        for msg, (sender, recipient, grant) in zip(
            self.lab.engine.state["sends"], pairs, strict=True
        ):
            assert msg["from"] == sender.mail_id and msg["to"] == recipient.mail_id
            assert (
                msg["subject"]
                == msg["body"]
                == mail_message_text(grant.message_ref[4:])
            )
            if msg["password"] != self.secrets[sender.secret_ref]:
                pytest.fail("Wrong credential in the synthetic SMTP command")

    def check_private(self, evidence, *others):
        files = [
            p.read_bytes()
            for domain in (self, *others)
            for p in domain.root.rglob("*")
            if p.is_file()
        ]
        for value in [*self.tokens, *self.secrets.values()]:
            if value in evidence or any(value.encode() in raw for raw in files):
                pytest.fail("Credential escaped the synthetic mail session")
        for grant in self.pins:
            assert grant.message_ref[4:] not in evidence


@pytest.fixture(scope="module")
def setups(tmp_path_factory):
    """Write two silent private A1 fixtures through the public service path."""

    def prepare(scope):
        fixture = sp3a_fixture(1, BUILD, scope, private_a1=True)
        return write_setup(tmp_path_factory, fixture, scope)

    return prepare("sp3c-a1-80"), prepare("sp3c-a1-81")


@pytest.fixture
def campaign(tmp_path_factory, setups, monkeypatch):
    """Isolate each test in fresh host and transport state."""
    install_owner_getter(monkeypatch)
    return _Campaign(tmp_path_factory, setups[0], "alice")


async def _call(sdk, grant, tool=REQUEST):
    args = asdict(grant.request)
    if tool == STATUS:
        args = {k: args[k] for k in ("deployment_id", "operation_id")}
    result = await sdk.call_tool(tool, args)
    assert not result.isError
    return result.content[0].text


def _confirmed(raw, grant):
    report = json.loads(raw)
    assert asdict(grant.request).items() <= report.items()
    assert report["delivery"]["status"] == "VERIFIED"
    assert report["authentication"]["status"] == "UNKNOWN"
    assert report["client_receipt"]["status"] == "UNOBSERVABLE"
    assert report["cleanup"]["transport_unresolved"] is False


@pytest.mark.parametrize("outcome", ["confirmed", "nonempty", "lost_reply"])
async def test_one_grant_per_direction_and_no_second_send_on_a_spent_pc(
    campaign, outcome, caplog
):
    """Multiple calls never confer approval for another message on the same sender."""
    first = campaign.approve()
    inverse = campaign.approve(inverse=True)
    repeated = campaign.approve()
    async with campaign.open(first) as (sdk, _):
        changed = replace(
            inverse,
            request=replace(inverse.request, operation_id=first.request.operation_id),
        )
        assert await _call(sdk, changed) == "BLOCKED"
        assert await _call(sdk, inverse) == "BLOCKED"
        assert await _call(sdk, repeated, STATUS) == "BLOCKED"
        sent = await _call(sdk, first)
        _confirmed(sent, first)
        assert await _call(sdk, first) == sent
    lab = campaign.lab
    assert lab.wire.events == _SENT
    accounts = lab.engine.state["devices"][lab.f.mail_host]["accounts"]
    mailbox = accounts[lab.recv.username]["mails"]
    assert len(mailbox) == 1
    transferred = outcome != "nonempty"
    original = [item.copy() for item in mailbox]
    if transferred:
        # Model an external effect. No SDK request can retrieve mail here.
        lab.engine.state["devices"][lab.recv.host_device_name]["mails"] = mailbox[:]
        mailbox.clear()
    if outcome == "lost_reply":
        lab.engine.lose_answers_for = "__s.sendMail("
    async with campaign.open(repeated) as (sdk, _):
        assert await _call(sdk, repeated) == "BLOCKED"
    assert lab.wire.events == _SENT
    async with campaign.open(inverse) as (sdk, operator):
        assert await _call(sdk, first, STATUS) == "BLOCKED"
        reply = await _call(sdk, inverse)
        assert await _call(sdk, inverse) == reply
    if transferred:
        if outcome == "lost_reply":
            report = json.loads(reply)
            assert report["server_copy"]["status"] == "VERIFIED"
            assert (
                report["dispatch"]["status"]
                == report["delivery"]["status"]
                == "UNKNOWN"
            )
        else:
            _confirmed(reply, inverse)
        assert (
            lab.engine.state["devices"][lab.recv.host_device_name]["mails"] == original
        )
        assert lab.wire.events == _SENT * 2
    else:
        assert json.loads(reply)["dispatch"]["status"] == "UNKNOWN"
        assert lab.wire.events == [*_SENT, "profile"]
    assert await campaign.status(first) == sent
    assert await campaign.status(inverse) == reply
    assert await campaign.status(repeated) == "BLOCKED"
    assert campaign.store.has_unresolved() is (outcome != "confirmed")
    assert operator.release_after_shutdown(lambda: True) == (
        "VERIFIED" if outcome == "confirmed" else "BLOCKED"
    )
    pairs = [(lab.send, lab.recv, first)]
    if transferred:
        pairs.append((lab.recv, lab.send, inverse))
    campaign.check_sent(*pairs)
    campaign.check_private(sent + reply + caplog.text)


async def _retained(campaign, grant, neighbor, report):
    """Require fresh hosts to retain the hold and block the inverse."""
    assert campaign.store.has_unresolved()
    assert json.loads(report)["cleanup"]["transport_unresolved"] is True
    events = campaign.lab.wire.events[:]
    resolutions = campaign.lab.resolved[:]
    before = campaign.witness.current(campaign.identity)
    assert await campaign.status(grant) == report
    async with campaign.open(grant) as (sdk, _):
        assert await _call(sdk, grant) == report
    async with campaign.open(neighbor) as (sdk, writer):
        assert await _call(sdk, neighbor) == "BLOCKED"
    assert writer.release_after_shutdown(lambda: True) == "BLOCKED"
    assert campaign.coordinator.verify(campaign.claim) == ()
    assert campaign.witness.current(campaign.identity) == before
    assert campaign.lab.wire.events == events and campaign.lab.resolved == resolutions


async def test_a_delayed_answer_and_loss_only_hold_the_affected_campaign(
    campaign, setups, tmp_path_factory, monkeypatch, caplog
):
    """Two pre-existing hosts overlap without sharing accounts, policy or reservations."""
    other = _Campaign(tmp_path_factory, setups[1], "bob")
    first, inverse = campaign.approve(), campaign.approve(inverse=True)
    independent = other.approve(inverse=True)
    assert first.owner != independent.owner
    assert first.record != independent.record
    assert first.session != independent.session
    assert first.request.deployment_id != independent.request.deployment_id
    entered, release = Event(), Event()
    wire = campaign.lab.wire
    read = wire.send_and_wait

    def stall(script, timeout, **kwargs):
        response = read(script, timeout, **kwargs)
        if wire.events == _SENT[:4]:
            entered.set()
            if not release.wait(30):
                raise TimeoutError
            return None
        return response

    monkeypatch.setattr(wire, "send_and_wait", stall)
    async with (
        campaign.open(first) as (a, _),
        other.open(independent) as (b, writer),
        asyncio.TaskGroup() as tasks,
    ):
        pending = tasks.create_task(_call(a, first))
        try:
            assert await anyio.to_thread.run_sync(entered.wait, 15)
            current = await campaign.status(first)
            assert json.loads(current)["dispatch"]["status"] == "UNKNOWN"
            assert campaign.store.has_unresolved()
            with anyio.fail_after(10):
                assert await _call(a, first) == current
            assert await _call(b, first) == "BLOCKED"
            assert await _call(b, first, STATUS) == "BLOCKED"
            complete = await _call(b, independent)
            _confirmed(complete, independent)
            assert await _call(b, independent) == complete
            assert not pending.done()
        finally:
            release.set()
    result = pending.result()
    assert json.loads(result)["dispatch"]["status"] == "VERIFIED"
    assert json.loads(result)["server_copy"]["status"] == "UNOBSERVABLE"
    await _retained(campaign, first, inverse, result)
    assert writer.release_after_shutdown(lambda: True) == "VERIFIED"
    assert await other.status(independent) == complete
    assert wire.events == _SENT[:4] and other.lab.wire.events == _SENT
    campaign.check_sent((campaign.lab.send, campaign.lab.recv, first))
    other.check_sent((other.lab.recv, other.lab.send, independent))
    evidence = current + result + complete + caplog.text
    campaign.check_private(evidence, other)
    other.check_private(evidence, campaign)


@pytest.mark.parametrize("dispatched", [False, True])
async def test_sdk_cancellation_keeps_the_original_claim(
    campaign, monkeypatch, dispatched
):
    """Cancel the SDK lifespan on a known handoff, then start a fresh reader."""
    first, inverse = campaign.approve(), campaign.approve(inverse=True)
    wire = campaign.lab.wire
    method = "dispatch_and_wait" if dispatched else "send_and_wait"
    perform = getattr(wire, method)

    def cancel(script, timeout, **kwargs):
        result = perform(script, timeout, **kwargs)
        anyio.from_thread.run_sync(scope.cancel)
        return result

    monkeypatch.setattr(wire, method, cancel)
    with anyio.fail_after(20), anyio.CancelScope() as scope:
        async with campaign.open(first) as (sdk, _):
            await _call(sdk, first)
    assert scope.cancel_called
    assert wire.events == (_SENT[:3] if dispatched else ["profile"])
    assert (
        len(campaign.lab.engine.state["sends"])
        == len(campaign.lab.resolved)
        == int(dispatched)
    )
    result = await campaign.status(first)
    assert json.loads(result)["dispatch"]["status"] == "UNKNOWN"
    await _retained(campaign, first, inverse, result)
