"""Offline authorization through stateless SDK requests, durable grants and HTTP."""

import asyncio
import hashlib
import secrets
from dataclasses import replace
from uuid import uuid4

import pytest
from test_sp3b5_authority import setup_record as setup_record
from test_sp3b5_queue import _request
from test_sp3b5_queue import channel as channel
from test_sp3b6_identity import CANARY, ISSUER, RESOURCE, _access, _host, _query
from test_sp3b6_store import _new, _open
from test_sp3b6_store import roots as roots

from packet_tracer_mcp.adapters.cli.mail_setup_authority import verify_mail_grant
from packet_tracer_mcp.adapters.mcp.mail_identity import current_mail_identity
from packet_tracer_mcp.application.use_cases.authorized_mail import (
    AuthorizedMail,
    MailPolicy,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import ConfigureEmailClient
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore


def _approved(setup):
    _, fixture, manifest, params = setup
    clients = {
        a.host_device_name: a
        for a in fixture.service_plan.actions
        if isinstance(a, ConfigureEmailClient)
    }
    a, b = [clients[name] for name in fixture.clients]
    request = MailRequest(
        manifest.deployment_id,
        params["run_id"],
        str(uuid4()),
        a.host_device_id,
        b.host_device_id,
        "dispatch_and_observe",
    )
    owner = hashlib.sha256(
        b'["https://issuer.test/","https://host.test/mcp","alice","client"]'
    ).hexdigest()
    return AccountGrant(
        request,
        owner,
        "a" * 64,
        params["record_sha256"],
        manifest.semantic_hash,
        a.host_device_name,
        "msg/" + secrets.token_hex(16),
        hashlib.sha256(a.mail_id.encode()).hexdigest(),
        hashlib.sha256(b.mail_id.encode()).hexdigest(),
    )


def _matches(setup, grant):
    store, fixture, manifest, params = setup
    return verify_mail_grant(
        grant,
        store,
        fixture,
        manifest,
        source_sha=params["source_sha"],
        source_tree=params["source_tree"],
        session_digest="a" * 64,
    )


def test_grant_membership_requires_exact_pair(setup_record):
    """Reject valid-looking grants with an inconsistent mapping or session."""
    grant = _approved(setup_record)
    assert _matches(setup_record, grant)
    for key in (
        "session",
        "manifest",
        "record",
        "sender_name",
        "sender_account",
        "recipient_account",
    ):
        assert not _matches(setup_record, replace(grant, **{key: "f" * 64}))
    for key in (
        "deployment_id",
        "configuration_run_id",
        "sender_device_id",
        "recipient_device_id",
    ):
        request = replace(grant.request, **{key: "other"})
        assert not _matches(setup_record, replace(grant, request=request))


@pytest.mark.parametrize("loss", [True, False])
def test_grant_survives_new_mcp_host_and_handoff_loss(
    tmp_path, roots, setup_record, channel, monkeypatch, caplog, loss
):
    """A fresh host must authenticate again and must never repeat a submission."""
    ledger = _new(roots)
    grant = _approved(setup_record)
    pin = MailGrantStore(tmp_path).issue(grant)
    accounts = frozenset((grant.sender_account, grant.recipient_account))
    rules = {
        (
            grant.owner,
            grant.request.deployment_id,
            grant.request.operation_id,
        ): MailPolicy(pin, grant.sender_account, accounts, accounts, True)
    }
    calls = []
    password = secrets.token_hex(24)

    def collect(url, timeout):
        assert ledger.has_unresolved()
        code, script = _request(channel, "/next")
        if code != 200 or script.count(password) != 1:
            pytest.fail("Missing mock handoff")
        calls.append("handoff")
        if loss:
            raise TimeoutError(password)
        return 200, "one"

    monkeypatch.setattr(channel, "_http_get", collect)

    def perform(approved, guard):
        assert approved == grant and guard()
        calls.append("submit")
        # Synthetic payload and correlated response, never a native assertion.
        outcome = channel.dispatch_and_wait(
            "/*" + password + "*/reportResult('one');", 1
        )
        assert outcome.body == "one"
        return "VERIFIED", "VERIFIED"

    def serve(*, lookup, actors):
        server = _host(
            {
                "initial": _access(),
                "renewed": _access(token="replacement"),
                "reader": _access(scopes=["mail:status"]),
                "other": _access(subject="bob"),
            }
        )

        def identify():
            return current_mail_identity(server, issuer=ISSUER, resource=RESOURCE)

        def setup(g):
            calls.append("setup")
            return _matches(setup_record, g)

        @server.tool()
        def caller() -> str:
            """Test-only entry exercising verified SDK identity."""
            service = AuthorizedMail(
                _open(roots),
                identify=identify,
                policy=lambda *args: rules.get(args),
                recover=MailGrantStore(tmp_path).load,
                current_setup=setup,
                perform=perform,
            )
            if lookup:
                return service.status(
                    grant.request.deployment_id, grant.request.operation_id
                ).dispatch
            return service.execute(grant.request).dispatch

        return asyncio.run(_query(server, actors))

    expected = "UNKNOWN" if loss else "VERIFIED"
    assert serve(lookup=False, actors=["initial"]) == [expected]
    assert calls.count("submit") == calls.count("handoff") == 1
    assert ledger.has_unresolved() is loss
    channel.stop()
    calls.clear()
    assert serve(lookup=True, actors=["reader", "other"]) == [expected, "BLOCKED"]
    assert serve(lookup=False, actors=["reader", "renewed"]) == ["BLOCKED", expected]
    rules.clear()
    assert serve(lookup=True, actors=["renewed"]) == ["BLOCKED"]
    assert calls == []
    for marker in [password, CANARY, "replacement", channel.token]:
        if marker in caplog.text or any(
            marker.encode() in f.read_bytes()
            for f in tmp_path.rglob("*")
            if f.is_file()
        ):
            pytest.fail("A credential reached logs or persistent state")
