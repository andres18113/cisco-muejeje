"""Offline generated SMTP execution, server-only observation and loss handling."""

import hashlib
import json
import time
from dataclasses import asdict, replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
import test_service_mail_script_harness as stub

from packet_tracer_mcp.adapters.cli import mail_execution
from packet_tracer_mcp.adapters.cli.mail_execution import MailExecution
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.application.ports.secret_resolver import SecretValue
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    mail_message_text,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    PacketTracerHttpTransport,
)


class _Transport(PacketTracerHttpTransport):
    def __init__(self, engine):
        super().__init__(port=0, token="synthetic-only")
        self._owner = self._bridge
        self.engine = engine
        self.events = []

    @property
    def is_connected(self):
        return True

    def send_and_wait(self, js_code, timeout=12.0, *, before_handoff=None):
        if before_handoff is not None and not before_handoff():
            return None
        self.events.append("profile" if "getSmtpClient" in js_code else "server")
        return self.engine.evaluate(js_code)

    def dispatch_and_wait(self, js_code, timeout=12.0, *, before_handoff=None):
        if before_handoff is not None and not before_handoff():
            raise TimeoutError
        self.events.append("send")
        return self.engine.dispatch_and_wait(js_code, timeout)


@pytest.fixture
def execution_lab(tmp_path, monkeypatch):
    """Model the actual paired fixture with the measured P07 owner getter."""
    install_mail_engine(monkeypatch)
    return make_execution_lab(tmp_path, sp3a_fixture(1, "9.0.1.0858", "sp3b5-a1-01"))


def install_mail_engine(monkeypatch):
    """Give synthetic senders and Node one command instant and the P07 getter."""
    stub._needs_node()
    # Keep access expiry on its own clock. Only the scripted handoff needs
    # to be independent of the host resetting its clock while Node starts.
    issued_ns = time.time_ns()
    monkeypatch.setattr(
        mail_execution,
        "time",
        SimpleNamespace(time=time.time, time_ns=lambda: issued_ns),
    )
    node_clock = "Date.now=()=>" + json.dumps(issued_ns // 1_000_000) + ";\n"
    monkeypatch.setattr(
        stub,
        "_STUB_JS",
        node_clock
        + stub._STUB_JS.replace(
            "getSmtpClient: () => ({",
            "getSmtpClient: () => ({getOwnerDevice: () => deviceApi(dev.name),",
        ),
    )


@pytest.mark.parametrize("offset_ms", [-1, 0, 10_000])
def test_command_clock_at_handoff(execution_lab, offset_ms):
    """Deliver one command to the engine even when its wall clock is out of range."""
    lab = execution_lab
    handoff = lab.wire.dispatch_and_wait

    def shift(script, timeout, **kwargs):
        # Change only the receiver's clock, independently of the generated script.
        adjustment = (
            "const read=Date.now;Date.now=()=>read()+(" + json.dumps(offset_ms) + ");"
        )
        return handoff(adjustment + script, timeout, **kwargs)

    lab.wire.dispatch_and_wait = shift
    trace = lab.execute(lab.grant, lambda: True)
    assert lab.wire.events.count("send") == 1
    assert len(lab.engine.state["sends"]) == int(offset_ms == 0)
    if offset_ms:
        assert (trace.dispatch, trace.dispatch_reason) == (
            "UNKNOWN",
            "call_unconfirmed",
        )
        assert not lab.engine.claims()
    else:
        assert trace.dispatch == "VERIFIED" and lab.engine.claims()


def make_execution_lab(tmp_path, f):
    """Build a separate Script Engine and transport for a paired fixture."""
    send, recv = [
        a for a in f.service_plan.actions if isinstance(a, ConfigureEmailClient)
    ]
    engine = stub._MailEngine()
    server = engine.server
    server["accounts"] = {a.username: dict(mails=[]) for a in (send, recv)}
    server["smtp"].update(enabled=True, domain=f.domain)
    engine.state["devices"] = {f.mail_host: server}
    for a in (send, recv):
        dev = stub._client()
        dev["email"].update(
            user=a.username,
            name=a.username,
            mailId=a.mail_id,
            smtp=a.smtp_server,
            pop3=a.pop3_server,
        )
        engine.state["devices"][a.host_device_name] = dev
    wire = _Transport(engine)
    clock = stub._Clock()
    resolved = []

    def resolve(ref):
        resolved.append(ref)
        return SecretValue("synthetic-only-secret")

    grant = AccountGrant(
        MailRequest(
            f.manifest.deployment_id,
            "run",
            str(uuid4()),
            send.host_device_id,
            recv.host_device_id,
            "dispatch_and_observe",
        ),
        "a" * 64,
        "b" * 64,
        "c" * 64,
        "d" * 64,
        send.host_device_name,
        "msg/" + "e" * 32,
        hashlib.sha256(send.mail_id.encode()).hexdigest(),
        hashlib.sha256(recv.mail_id.encode()).hexdigest(),
    )
    execute = MailExecution(
        f,
        wire,
        SimpleNamespace(resolve=resolve),
        tmp_path,
        cutoff=80,
        clock=clock,
        wait=clock.sleep,
    )
    return SimpleNamespace(
        f=f,
        send=send,
        recv=recv,
        wire=wire,
        clock=clock,
        engine=engine,
        execute=execute,
        grant=grant,
        resolved=resolved,
        root=tmp_path,
    )


@pytest.mark.parametrize("pop", [False, True])
@pytest.mark.parametrize("mode", ["dispatch_only", "dispatch_and_observe"])
def test_bounded_send_preserves_listener_and_account_order(execution_lab, pop, mode):
    """A dispatch-only grant may not start the post-send reader."""
    lab = execution_lab
    lab.engine.state["devices"][lab.f.mail_host]["pop3"]["enabled"] = pop
    grant = replace(lab.grant, request=replace(lab.grant.request, mode=mode))
    trace = lab.execute(grant, lambda: True)
    assert trace.valid(mode)
    assert trace.dispatch == "VERIFIED" and trace.dispatch_reason == "native_return"
    assert trace.samples[0].elapsed_ms == trace.samples[0].sequence == 0
    assert trace.samples[0].counts == trace.samples[0].matches == (0, 0)
    assert lab.wire.events[:3] == ["profile", "server", "send"]
    if mode == "dispatch_only":
        assert lab.wire.events[3:] == [] and len(trace.samples) == 1
        assert (trace.copy, trace.copy_reason) == ("UNKNOWN", "not_requested")
    else:
        assert lab.wire.events[3:] == ["server", "server"]
        assert (trace.copy, trace.copy_reason) == ("VERIFIED", "two_exact_samples")
        assert [
            (s.sequence, s.elapsed_ms, s.counts, s.matches) for s in trace.samples[1:]
        ] == [(1, 750, (0, 1), (0, 1)), (2, 1500, (0, 1), (0, 1))]
    assert lab.resolved == [lab.send.secret_ref]
    state = lab.engine.state
    assert state["devices"][lab.f.mail_host]["pop3"]["enabled"] is pop
    assert not state["forbidden_calls"] and len(state["sends"]) == 1
    [msg] = state["devices"][lab.f.mail_host]["accounts"][lab.recv.username]["mails"]
    assert msg["from"] == lab.send.mail_id and msg["rcpt"] == lab.recv.mail_id
    assert msg["subject"] == msg["content"] == mail_message_text(grant.message_ref[4:])
    assert all(".setEnable(" not in js for js in lab.engine.scripts)
    assert "Date.now()" in lab.engine.scripts[2]
    assert all("EmailClient" not in js for js in lab.engine.scripts[3:])
    record = json.dumps(asdict(trace)) + "".join(
        p.read_text() for p in lab.root.iterdir()
    )
    assert not any(
        x in record
        for x in (
            "synthetic-only-secret",
            grant.message_ref[4:],
            lab.send.secret_ref,
            lab.send.mail_id,
        )
    )


@pytest.mark.parametrize(
    "fault",
    [
        "unauthorized",
        "expired",
        "stale",
        "disabled",
        "unowned",
        "file",
        "wrong_account",
        "wrong_pc",
        "wrong_deployment",
        "profile",
        "lost_baseline",
    ],
)
def test_unsafe_baseline_never_resolves_a_secret(execution_lab, fault):
    """Refuse the entire operation before reading a credential or submitting."""
    lab = execution_lab
    grant = lab.grant
    devices = lab.engine.state["devices"]
    server = devices[lab.f.mail_host]
    if fault == "expired":
        lab.clock.now = 81
    if fault == "stale":
        server["accounts"][lab.recv.username]["mails"].append(stub._mail("old"))
    if fault == "disabled":
        server["smtp"]["enabled"] = False
    if fault == "unowned":
        lab.wire._owner = None
    if fault == "file":
        lab.wire.bridge_transport = "file"
    if fault == "wrong_account":
        grant = replace(grant, sender_account="f" * 64)
    if fault == "wrong_pc":
        grant = replace(grant, sender_name="wrong")
    if fault == "wrong_deployment":
        grant = replace(
            grant, request=replace(grant.request, deployment_id="qualification/other")
        )
    if fault == "profile":
        devices[lab.send.host_device_name]["email"]["mailId"] = "other@example.test"
    if fault == "lost_baseline":
        lab.wire.send_and_wait = lambda *_: None
    assert lab.execute.transport_name == (
        "" if fault in ("file", "unowned") else "http"
    )
    with pytest.raises(RuntimeError):
        lab.execute(grant, lambda: fault != "unauthorized")
    assert (
        not lab.resolved
        and not lab.engine.state["sends"]
        and not list(lab.root.iterdir())
    )


@pytest.mark.parametrize(
    "fault",
    [
        "lost",
        "throw",
        "duplicate",
        "isolation",
        "cancel",
        "expired",
        "read_lost",
        "late",
        "revoked_before_send",
    ],
)
def test_no_retry_or_false_delivery_on_fault(execution_lab, fault):
    """Exercise real script execution and refusal after a possible handoff."""
    lab = execution_lab
    engine = lab.engine
    if fault == "lost":
        engine.lose_answers_for = "__s.sendMail("
    if fault == "throw":
        engine.state["send_throws_after_effect"] = True
    original = lab.wire.dispatch_and_wait

    def simulate(js, timeout):
        result = original(js, timeout)
        boxes = engine.state["devices"][lab.f.mail_host]["accounts"]
        if fault in ("duplicate", "isolation"):
            target = lab.recv.username if fault == "duplicate" else lab.send.username
            boxes[target]["mails"].append(dict(boxes[lab.recv.username]["mails"][0]))
        if fault == "read_lost":
            lab.wire.send_and_wait = lambda *_: None
        if fault == "late":

            def late(script, seconds):
                body = engine.evaluate(script)
                lab.clock.now += 41
                return body

            lab.wire.send_and_wait = late
        if fault == "expired":
            lab.clock.now += 41
        return result

    lab.wire.dispatch_and_wait = simulate

    def current():
        if fault == "cancel":
            return not engine.state["sends"]
        if fault == "revoked_before_send":
            return not lab.resolved
        return True

    trace = lab.execute(lab.grant, current)
    assert trace.valid(lab.grant.request.mode)
    if fault == "lost":
        assert trace.dispatch_reason == "response_unavailable"
    assert len(engine.state["sends"]) == int(fault != "revoked_before_send")
    assert trace.dispatch == (
        "UNKNOWN"
        if fault in ("lost", "throw", "revoked_before_send", "expired")
        else "VERIFIED"
    )
    if fault in ("lost", "throw"):
        assert trace.copy == "VERIFIED"
    elif fault in ("duplicate", "isolation"):
        assert (
            trace.copy == "FAILED" and trace.copy_reason == "unexpected_mailbox_state"
        )
    else:
        assert trace.copy != "VERIFIED" and len(trace.samples) == 1
    assert "synthetic-only-secret" not in repr(trace)
    assert not engine.state["forbidden_calls"]


@pytest.mark.parametrize(
    "field",
    [
        "message_ref",
        "host_device_id",
        "host_device_name",
        "sender_mail_id",
        "recipient_mail_id",
    ],
)
def test_switched_request_cannot_enter_runtime(execution_lab, monkeypatch, field):
    """A changed action after reservation must stop before credential resolution."""
    lab = execution_lab
    reserve = mail_execution.dispatch_once

    def switch(directory, action, submit, **kwargs):
        def changed(item):
            return submit(item.model_copy(update={field: "other"}))

        return reserve(directory, action, changed, **kwargs)

    monkeypatch.setattr(mail_execution, "dispatch_once", switch)
    trace = lab.execute(lab.grant, lambda: True)
    assert trace.dispatch == "UNKNOWN"
    assert not lab.resolved and not lab.engine.state["sends"]
