"""Generated SMTP execution to witnessed status with synthetic PT responses only."""

import json
import secrets
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_service_mail_integration import (
    PC_NAMES,
    SERVER_NAME,
    _mail_payload,
    _rows,
    _Run,
)
from test_service_mail_script_harness import _needs_node
from test_sp3b6_authorization import SCOPES
from test_sp3b6_store import IDENTITY
from test_sp3b6_store import roots as roots
from test_sp3b6b_execution import execution_lab as execution_lab

from packet_tracer_mcp.adapters.mcp.mail_tools import _response
from packet_tracer_mcp.application.ports.secret_resolver import SecretValue
from packet_tracer_mcp.application.use_cases.authorized_mail import (
    AuthorizedMail,
    MailIdentity,
    MailPolicy,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReportStore,
)


def _unavailable(*_):
    pytest.fail("Historical status reached a live dependency")


def _attempt(lab, roots, *, sends, held):
    """Exercise one authorized call, fresh status and exact replay after reopening."""
    local, remote = roots
    grant, request = lab.grant, lab.grant.request
    accounts = frozenset((grant.sender_account, grant.recipient_account))
    pin = MailGrantStore(local).issue(grant)
    policy = MailPolicy(pin, grant.sender_account, accounts, accounts, True)
    start = MailReportStore.create_guarded(local, IDENTITY, SQLiteMailWitness(remote))

    def service(store, perform=_unavailable, setup=_unavailable):
        return AuthorizedMail(
            store,
            identify=lambda: MailIdentity(grant.owner, SCOPES),
            policy=lambda *_: policy,
            recover=MailGrantStore(local).load,
            current_setup=setup,
            perform=perform,
        )

    build = lab.f.manifest.backend_version
    report = service(start, lab.execute, lambda g: g == grant).execute(request)
    encoded = _response(report, build)
    reopened = MailReportStore.open_guarded(local, IDENTITY, SQLiteMailWitness(remote))
    history = service(reopened)
    assert reopened.has_unresolved() is held
    assert (
        _response(history.status(request.deployment_id, request.operation_id), build)
        == encoded
    )
    assert _response(history.execute(request), build) == encoded
    assert lab.wire.events.count("send") == len(lab.engine.state["sends"]) == sends
    assert not lab.engine.state["forbidden_calls"]
    assert lab.resolved == [lab.send.secret_ref] * sends
    answer = json.loads(encoded)
    assert answer["cleanup"]["reservation_retained"] is True
    assert answer["cleanup"]["transport_unresolved"] is held
    assert answer["authentication"]["status"] == "UNKNOWN"
    assert answer["client_receipt"]["status"] == "UNOBSERVABLE"
    return answer


@pytest.mark.parametrize("fault", ["sender", "recipient", "smtp", "server"])
@pytest.mark.parametrize("after", [0, 1, 2], ids=["profile", "baseline", "first_match"])
def test_loss_at_each_observation_boundary(execution_lab, roots, fault, after):
    """A missing target even after SMTP accepts cannot establish a server copy."""
    lab = execution_lab
    original = lab.wire.send_and_wait
    reads = []

    def change(script, timeout):
        result = original(script, timeout)
        if len(reads) == after:
            devices = lab.engine.state["devices"]
            server = devices[lab.f.mail_host]
            if fault == "server":
                del devices[lab.f.mail_host]
            elif fault == "smtp":
                server["smtp"]["enabled"] = False
            else:
                account = lab.send if fault == "sender" else lab.recv
                del server["accounts"][account.username]
        reads.append(1)
        return result

    lab.wire.send_and_wait = change
    answer = _attempt(lab, roots, sends=int(after > 0), held=True)
    assert len(reads) == after + 2
    if after == 0:
        assert answer["dispatch"]["status"] == "UNKNOWN"
        assert answer["samples"] == []
    else:
        assert answer["dispatch"]["status"] == "VERIFIED"
        assert answer["server_copy"]["status"] == "UNOBSERVABLE"
        assert answer["delivery"]["status"] == "UNOBSERVABLE"
        assert len(answer["samples"]) == after


@pytest.mark.parametrize(
    "source", [0, 1, 2], ids=["profile", "baseline", "first_match"]
)
def test_prior_reply_is_never_a_new_read(execution_lab, roots, source):
    """Replay one captured aggregate in place of the next fresh challenged response."""
    lab = execution_lab
    original = lab.wire.send_and_wait
    replies = []

    def stale(script, timeout):
        if len(replies) == source + 1:
            replies.append(replies[source])
        else:
            replies.append(original(script, timeout))
        return replies[-1]

    lab.wire.send_and_wait = stale
    answer = _attempt(lab, roots, sends=int(source > 0), held=True)
    assert len(replies) == source + 2
    assert len(answer["samples"]) == source
    assert answer["dispatch"]["status"] == ("VERIFIED" if source else "UNKNOWN")
    assert answer["server_copy"]["reason"] == (
        "invalid_observation" if source else "unsettled"
    )


@pytest.mark.parametrize("field", ["smtp", "pop3"])
def test_hostname_cannot_replace_the_pinned_direct_address(execution_lab, roots, field):
    """A changed profile stops before lookup or submission on the direct-IP path."""
    lab = execution_lab
    device = lab.engine.state["devices"][lab.send.host_device_name]
    device["email"][field] = "unapproved.lab.invalid"
    answer = _attempt(lab, roots, sends=0, held=True)
    assert lab.wire.events == ["profile"]
    assert answer["baseline"]["status"] == "UNKNOWN"


@pytest.mark.parametrize(
    "leg,accepted,copy",
    [
        ("smtp", True, False),
        ("smtp", False, True),
        ("smtp", True, True),
        ("pop3", True, True),
    ],
)
def test_independent_credential_discrepancies(
    execution_lab, roots, leg, accepted, copy
):
    """Vary one private credential independently of the simulated PT observations."""
    lab = execution_lab
    state = lab.engine.state
    devices = state["devices"]
    server = devices[lab.f.mail_host]
    server["pop3"]["enabled"] = True
    sender, recipient, other = (secrets.token_hex(16) for _ in range(3))
    server["accounts"][lab.send.username]["password"] = sender
    server["accounts"][lab.recv.username]["password"] = recipient
    devices[lab.send.host_device_name]["email"]["password"] = sender
    devices[lab.recv.host_device_name]["email"]["password"] = (
        other if leg == "pop3" else recipient
    )
    transmitted = other if leg == "smtp" else sender

    def resolve(ref):
        lab.resolved.append(ref)
        return SecretValue(transmitted)

    lab.execute = replace(lab.execute, secret_resolver=SimpleNamespace(resolve=resolve))
    state.update(deliver=copy, smtp_return=accepted)
    answer = _attempt(lab, roots, sends=1, held=not copy)
    sent = lab.engine.state["sends"][0]["password"]
    devices = lab.engine.state["devices"]
    accounts = devices[lab.f.mail_host]["accounts"]
    recipient_profile = devices[lab.recv.host_device_name]["email"]["password"]
    discrepancies = (
        sent != accounts[lab.send.username]["password"],
        recipient_profile != accounts[lab.recv.username]["password"],
    )
    if sent != transmitted or discrepancies != (leg == "smtp", leg == "pop3"):
        pytest.fail("The synthetic credential control was not isolated")
    assert answer["dispatch"]["status"] == ("VERIFIED" if accepted else "FAILED")
    assert answer["server_copy"]["status"] == ("VERIFIED" if copy else "INCONCLUSIVE")
    assert answer["delivery"]["status"] == (
        answer["server_copy"]["status"] if accepted else "UNKNOWN"
    )
    external = [json.dumps(answer), *lab.engine.reports]
    artifacts = [p.read_bytes() for p in lab.root.rglob("*") if p.is_file()]
    for value in (sender, recipient, other):
        if any(value in text for text in external if text) or any(
            value.encode() in data for data in artifacts
        ):
            pytest.fail("Private credential escaped into evidence")


@pytest.fixture
def setup_lab(tmp_path):
    """Paired mail and DNS on the default catalog with generated mail scripts."""
    _needs_node()
    payload = _mail_payload()
    for service in payload["sites"][0]["services"][-2:]:
        service["verification_mode"] = "state_only"
    return _Run(tmp_path, payload)


@pytest.mark.parametrize("index", [0, 1], ids=["sender", "recipient"])
def test_credential_mismatch_remains_private_and_unverified(setup_lab, index):
    """An existing account retains its password while the PC receives the approved value."""
    run = setup_lab
    user = f"user{index + 1}"
    other = secrets.token_hex(16)
    accounts = run.engine.state["devices"][SERVER_NAME]["accounts"]
    accounts[user] = {"password": other, "mails": []}
    result = run.run()
    stored = run.record_store.load(result.deployment_id, result.run_id)
    accounts = run.engine.state["devices"][SERVER_NAME]["accounts"]
    profile = run.engine.client(PC_NAMES[index])
    if accounts[user]["password"] != other or profile["password"] in ("", other):
        pytest.fail("The private account discrepancy was lost")
    if other in result.model_dump_json() or other in stored.model_dump_json():
        pytest.fail("An existing account credential escaped through the service record")
    readings = _rows(result, ServiceVerificationKind.EMAIL_CLIENT_STATE)
    assert len(readings) == 2
    assert all(
        r.observation == "observed" and "password_not_read" in r.limitations
        for r in readings
    )
    assert any(
        "credential_claim:unverified" in r.limitations
        for r in stored.service_result.verification_results
    )
    assert result.status == stored.service_result.status == "partial"
    assert not run.engine.state["sends"] and not run.engine.state["forbidden_calls"]


def test_mixed_setup_keeps_wrong_dns_separate_from_mail(setup_lab, monkeypatch):
    """Use an actual typed DNS verification alongside paired direct-IP mail setup."""
    run = setup_lab
    original = run.services.recording.verify
    readings = []

    def verify(expectation):
        if expectation.kind is not ServiceVerificationKind.DNS_RESOLUTION:
            return original(expectation)
        hostname = expectation.expected["hostname"]
        assert expectation.expected["address"] != "192.0.2.88"
        replies = iter(
            [
                {"started": True, "blocked": False, "before": "C:\\>"},
                {
                    "found": True,
                    "output": "C:\\>ping "
                    + hostname
                    + "\nPinging 192.0.2.88 with 32 bytes of data:\nPackets: Sent = 4, Received = 4, Lost = 0",
                },
            ]
        )
        dns = PacketTracerEnterpriseServiceRuntime(
            lambda: [],
            lambda *_: json.dumps(next(replies)),
            dns_timeout_seconds=0.0,
            convergence_interval_seconds=0.0,
        )
        result = dns.verify(expectation)
        readings.append(
            (result.status.value, result.fresh_evidence, result.observation.value)
        )
        return result

    monkeypatch.setattr(run.services.recording, "verify", verify)
    result = run.run()
    assert readings and set(readings) == {("failed", True, "contradicted")}
    dns_rows = _rows(result, ServiceVerificationKind.DNS_RESOLUTION)
    assert len(dns_rows) == len(readings)
    assert all(
        row.fresh_evidence
        and row.observation == "contradicted"
        and row.status == "failed"
        for row in dns_rows
    )
    mail = [row for row in result.services if row.service_type in {"smtp", "pop3"}]
    assert len(mail) == 2
    for row in mail:
        assert row.direct_readback_status == "verified"
        assert row.usability_status != "verified"
    assert not run.engine.state["sends"]
