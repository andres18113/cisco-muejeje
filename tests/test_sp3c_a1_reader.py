"""Run actual A1 source-correlated reads against the Node IPC double."""

from dataclasses import replace
from functools import partial

import pytest
import test_service_mail_script_harness as stub
import test_sp3b6b_execution as execution
from test_sp3b6_store import roots as roots
from test_sp3c_a1_reply import ANSWER, GRANT, NEW, OLD
from test_sp3c_a1_reply import flow as flow
from test_sp3c_receipt_store import BUILD

from packet_tracer_mcp.adapters.cli.mail_execution import _plan
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.infrastructure.execution.mail_census import read_mail_census
from scripts.sp3.private_qt.mail import reader


def configured_inboxes(lab, monkeypatch):
    """Model configured client identities, client inboxes and PT process ownership."""
    monkeypatch.setattr(
        stub,
        "_STUB_JS",
        stub._STUB_JS.replace(
            "global.ipc = {", "global.ipc = {appWindow:()=>({getProcessId:()=>44}),"
        )
        .replace(
            "getPop3Client: () => ({",
            "getPop3Client: () => ({getOwnerDevice:()=>deviceApi(dev.name),",
        )
        .replace(
            "getUser: () => e.user,",
            "getUser: () => e.user, getMailBox:()=>({getMails:()=>e.inbox}),",
        ),
    )
    devices = lab.engine.state["devices"]
    devices[lab.f.mail_host]["pop3"]["enabled"] = True
    for client in lab.f.clients:
        devices[client]["email"]["inbox"] = []


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """Supply the same concrete fixture as the reader."""
    fixture = sp3a_fixture(1, BUILD, "sp3c-a1-28", private_a1=True)
    monkeypatch.setattr(execution, "sp3a_fixture", lambda *_args: fixture)
    result = execution.execution_lab.__wrapped__(tmp_path, monkeypatch)
    configured_inboxes(result, monkeypatch)
    return result


def _reader(lab):
    return partial(
        reader.read_a1, pid=44, send_and_wait=lambda js, t: lab.engine.evaluate(js)
    )


def test_real_client_and_server_readers_preserve_the_first_inbox(flow, lab):
    """Observe a second one-shot transfer, leaving the first PC untouched."""

    def read(grant, slot, seed):
        action, _ = _plan(lab.f, grant)
        target = lab.recv if grant == GRANT else lab.send
        devices = lab.engine.state["devices"]
        account = devices[lab.f.mail_host]["accounts"][target.username]
        if slot == 1:
            account["mails"].append(
                stub._mail(
                    action.nonce,
                    **{"from": action.sender_mail_id, "rcpt": action.recipient_mail_id},
                )
            )
        if slot == 6:
            devices[target.host_device_name]["email"]["inbox"].append(
                account["mails"].pop()
            )
        return _reader(lab)(grant, slot, seed)

    for grant, digest in ((GRANT, OLD), (ANSWER, NEW)):
        assert flow.perform(grant, flow.open(grant, reader=read), digest=digest)
    assert len(lab.engine.scripts) == 20
    assert not lab.engine.state["sends"] and not lab.engine.state["forbidden_calls"]
    for name in lab.f.clients:
        assert len(lab.engine.state["devices"][name]["email"]["inbox"]) == 1


@pytest.mark.parametrize("slot", [0, 2])
@pytest.mark.parametrize(
    "fault",
    [
        "late",
        "foreign_pc",
        "foreign_grant",
        "other_slot",
        "wrong_account",
        "other_source",
    ],
)
def test_actual_source_or_echo_drift_stops_at_the_reader(flow, lab, slot, fault):
    """Reject a complete but uncorrelated fresh IPC reply from a different operation."""
    flow.first()

    def read(grant, index, seed):
        if slot != index:
            return flow.read(grant, index, seed)
        if fault == "late":
            seed = "2" * 64
        if fault == "foreign_pc":
            grant = GRANT
        if fault == "foreign_grant":
            grant = replace(grant, message_ref=GRANT.message_ref)
        if fault == "other_slot":
            index = 3 if slot == 0 else 4
        if fault == "wrong_account":
            lab.engine.state["devices"][grant.sender_name]["email"]["user"] = "other"
        if fault == "other_source":
            index = 2 if slot == 0 else 3
        # Make the wrong-source answer look exactly like the required state.
        if slot == 2:
            action, _ = _plan(lab.f, grant)
            devices = lab.engine.state["devices"]
            msg = stub._mail(
                action.nonce,
                **{"from": action.sender_mail_id, "rcpt": action.recipient_mail_id},
            )
            if fault == "other_source":
                devices[lab.send.host_device_name]["email"]["inbox"].append(msg)
            else:
                devices[lab.f.mail_host]["accounts"][action.recipient_username][
                    "mails"
                ].append(msg)
        return _reader(lab)(grant, index, seed)

    assert not flow.perform(ANSWER, flow.open(reader=read), digest=NEW)
    assert len(lab.engine.scripts) == 1 and flow.store.has_unresolved() is (slot > 0)


@pytest.mark.parametrize(
    "value", ["", "a" * 31, "B" * 32, "z" * 32, True, GRANT.message_ref[4:]]
)
def test_invalid_private_server_challenge_never_enters_transport(lab, value):
    """Reject ambiguous preselected challenges before the IPC getter."""
    action, scope = _plan(lab.f, GRANT)
    result = read_mail_census(
        lambda *_: pytest.fail("unadmitted read"),
        action,
        scope.server_name,
        scope.accounts,
        sequence=2,
        challenge=value,
    )
    assert not result.complete and result.reason == "invalid_scope"
