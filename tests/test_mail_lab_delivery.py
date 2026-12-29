"""Exercise the public mail transaction with synthetic IPC and Qt endpoints."""

import json
import time
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters.cli.mail_lab import (
    delivery,
    identity,
    projection,
    routing,
    session,
    transport,
    verdict,
)
from packet_tracer_mcp.adapters.cli.mail_lab.setup import layout
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import mail_exchange_fixture
from packet_tracer_mcp.application.ports.secret_resolver import SecretValue
from packet_tracer_mcp.application.use_cases.mail_flow import (
    Approval,
    Refused,
    Reservations,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceDeviceObservation,
    PhysicalWorkspaceLinkObservation,
    PhysicalWorkspaceObservation,
)
from packet_tracer_mcp.domain.enterprise.services.mail_dhcp import (
    MailLease,
    plan_mail_dhcp,
)
from packet_tracer_mcp.infrastructure.execution.transport_outcome import (
    BridgeDispatchOutcome,
)
from tests.test_mail_exchange_routes import _Lab as _RouteLab

_MARK = "offline-synthetic-password/"
_TOKEN = "0123456789abcdef" * 4


class _Lab:
    """Model mailbox indices behind the real Wire and generated scripts."""

    def __init__(self, monkeypatch, tmp_path, profile="pair", fault=""):
        self.grant = Approval(
            "a" * 32, profile, "1" * 40, "2" * 40, "3" * 64, int(time.time()) + 600
        )
        self.plan = self.grant.limit.plan(self.grant.job)
        self.f = mail_exchange_fixture(len(self.plan.sites), self.grant.job)
        self.accounts, _ = layout(self.f, len(self.f.clients))
        self.ops = tuple(self.plan.messages())
        self.fault = fault
        self.events, self.retrieved, self.leases = [], [], []
        self.sent: list[int] = []
        self.server: list[list[int]] = [[] for _ in self.f.clients]
        self.clients: list[list[int]] = [[] for _ in self.f.clients]
        self.valid = True
        self.target = SimpleNamespace(pid=8192)
        self.http = SimpleNamespace(
            http=self,
            limit=self.grant.limit.calls,
            bind=lambda: True,
            live=lambda: True,
            drained=lambda: not (self.sent and self.fault == "undrained"),
            transmit=self.transmit,
            close=lambda: {"drained": True, "bridge_closed": True},
            released=lambda: True,
        )
        monkeypatch.setattr(transport, "token_path", lambda: tmp_path / "synthetic")
        monkeypatch.setattr(transport, "persisted", lambda _: _TOKEN)
        monkeypatch.setattr(transport, "PacketTracerHttpTransport", lambda token: self)
        monkeypatch.setattr(transport, "HttpCustody", lambda *a, **kw: self.http)
        self.wire = transport.Wire(self.guard, time.monotonic() + 600, self.http.limit)
        self.wire.open()
        self.reserve = Reservations(self.log, self.wire.guard)

    def guard(self):
        return self.valid and time.time() < self.grant.expires

    def start(self, **kwargs):
        return True

    def log(self, name, data):
        self.events.append((name, data))

    def resolve(self, ref):
        return SecretValue(_MARK + ref)

    def transmit(self, method, js, timeout, *, before_handoff):
        assert timeout > 0
        if self.fault == "expired_handoff" and method == self.dispatch_and_wait:
            self.valid = False
        if not before_handoff():
            raise Refused("expired_handoff")
        payload = json.loads(js[js.rindex('({"pid"') + 1 : -2])
        assert payload["pid"] == self.target.pid and payload["domain"] == self.f.domain
        return method(payload)

    def dispatch_and_wait(self, data):
        op = self.ops[len(self.sent)]
        assert self.events[-1] == ("reserve", {"effect": f"send-{op.index}"})
        assert data["client"] == self.f.clients[op.sender]
        assert data["password"] == _MARK + self.f.secret_refs[op.sender]
        assert data["envelope"] == self.rows[op.index]
        self.sent.append(op.index)
        self.server[op.recipient].append(op.index)
        if self.fault == "lost":
            return BridgeDispatchOutcome(DispatchFact.ACCEPTED, ResultFact.LOST)
        return BridgeDispatchOutcome(
            DispatchFact.ACCEPTED, ResultFact.CORRELATED, '{"ok":true}'
        )

    def send_and_wait(self, data):
        self.rows = data["planned"]
        assert tuple(data["clients"]) == self.f.clients
        if self.fault == "late" and self.sent == [0]:
            self.fault = ""
            return json.dumps(dict(ok=True, server=[[], []], clients=self.clients))
        if self.fault == "corrupt" and self.sent:
            return '{"ok":false,"reason":"message"}'
        return json.dumps(dict(ok=True, server=self.server, clients=self.clients))

    def receive(
        self, target, *, recipient, expected, reserve, capture, cancelled, **kwargs
    ):
        assert target is self.target and not cancelled()
        i = self.f.clients.index(recipient)
        assert expected == tuple(
            (self.rows[k][0], self.rows[k][2]) for k in self.server[i]
        )
        assert reserve("open")
        if self.fault == "crossed":
            assert reserve("save") and reserve("receive")
            assert capture("save") and capture("baseline")
        else:
            assert capture("save") and reserve("save")
            assert capture("baseline") and reserve("receive")
        self.retrieved.append(i)
        self.clients[i] = self.server[i][::-1]
        self.server[i] = []
        if self.fault == "duplicate":
            self.clients[i][0] = self.clients[i][1]
        if self.fault == "wrong_pc":
            self.clients[i], self.clients[0] = [], self.clients[i]
        assert capture("fetched")
        if self.fault == "lost_at_close":
            self.clients[i].pop()
        if self.fault != "no_close":
            assert capture("closed")
        return SimpleNamespace(
            verified=True,
            restored=self.fault != "not_restored",
            reason="",
            observations={},
            protocol={},
        )

    def check_leases(self, phase):
        self.leases.append(phase)
        if self.fault == "lease" and phase == "before_receive":
            raise Refused("changed_lease")

    def run(self):
        return delivery.deliver(
            self.plan,
            self.f,
            self.accounts,
            self,
            self.wire,
            self.reserve,
            self.target,
            self,
            self.check_leases,
            self.log,
            self.log,
        )


@pytest.mark.parametrize("fault", ["crossed", "no_close", "not_restored"])
def test_qt_success_without_the_ordered_witnesses_cannot_credit_receipt(
    monkeypatch, tmp_path, fault
):
    """A positive helper flag cannot replace independent pre-effect and final reads."""
    lab = _Lab(monkeypatch, tmp_path, fault=fault)
    reason = "receipt_order" if fault == "crossed" else "qt_receipt_unconfirmed"
    with pytest.raises(Refused, match=reason):
        lab.run()
    assert lab.wire.pending
    assert not any(label == "receipt" for label, _ in lab.events)


@pytest.mark.parametrize(
    ("profile", "count"), [("pair", 2), ("dhcp3", 6), ("vlan6", 30)]
)
def test_exact_round_trip_and_no_second_submission(
    monkeypatch, tmp_path, profile, count
):
    """Check every deposit, batch, lease boundary and closed mailbox independently."""
    lab = _Lab(monkeypatch, tmp_path, profile)
    result = lab.run()
    size = len(lab.f.clients)
    assert lab.sent == list(range(count))
    assert sorted(lab.retrieved) == list(range(size))
    assert all(not box for box in lab.server)
    assert (
        result["mailboxes"] == size and result["missing"] == result["duplicates"] == 0
    )
    assert len(result["messages"]) == count
    assert result["reads"] == 2 + 3 * count + 4 * size
    for i in range(size):
        assert sorted(lab.clients[i]) == [
            op.index for op in lab.ops if op.recipient == i
        ]
    for op, row in zip(lab.ops, result["messages"], strict=True):
        assert (row["index"], row["from"], row["to"]) == (
            op.index,
            op.sender,
            op.recipient,
        )
        assert row["subject"] == op.subject
        assert row["body_sha256"] == sha256(op.body.encode("ascii")).hexdigest()
        assert row["delivery"] == row["client_receipt"] == "VERIFIED"
    assert (
        lab.leases
        == (
            ["before_send", "after_send"] * (size - 1)
            + ["before_receive", "after_receive"]
        )
        * size
    )
    evidence = json.dumps([result, lab.events])
    assert (
        _MARK not in evidence
        and _TOKEN not in evidence
        and lab.grant.job not in evidence
    )
    assert not lab.wire.pending
    with pytest.raises(Refused, match="submission_phase"):
        lab.wire.submit(0, "", lab.reserve)
    assert len(lab.sent) == count
    lab.wire.cleanup()
    assert lab.wire.close()


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("duplicate", "mailbox_change"),
        ("wrong_pc", "mailbox_change"),
        ("lost_at_close", "mailbox_change"),
        ("corrupt", "mail_message"),
    ],
)
def test_vlans_reject_a_third_mailbox_state(monkeypatch, tmp_path, fault, reason):
    """No recipient gets credit for an altered copy, even at the right total."""
    lab = _Lab(monkeypatch, tmp_path, "vlan6", fault)
    with pytest.raises(Refused, match=reason):
        lab.run()
    assert not any(label == "receipt" for label, _ in lab.events)
    assert lab.sent == list(range(1 if fault == "corrupt" else 5))
    assert len(lab.retrieved) <= 1
    assert lab.wire.pending


@pytest.mark.parametrize("previous", [0, True, 30])
def test_nonempty_or_malformed_baseline_prevents_every_effect(
    monkeypatch, tmp_path, previous
):
    """Do not drain, overwrite or credit pre-existing mailbox contents."""
    lab = _Lab(monkeypatch, tmp_path, "vlan6")
    lab.server[1].append(previous)
    reason = "mailbox_change" if previous == 0 else "invalid_mail_index"
    with pytest.raises(Refused, match=reason):
        lab.run()
    assert lab.server[1] == [previous]
    assert not lab.events and not lab.sent and not lab.retrieved


@pytest.mark.parametrize(
    ("fault", "reason", "sent"),
    [
        ("lost", "submission_unconfirmed", [0]),
        ("undrained", "unconfirmed_reply", [0]),
        ("expired_handoff", "expired_handoff", []),
    ],
)
def test_interrupted_handoff_never_repeats_or_releases(
    monkeypatch, tmp_path, fault, reason, sent
):
    """Keep a possibly completed send spent and block cleanup."""
    lab = _Lab(monkeypatch, tmp_path, fault=fault)
    with pytest.raises(Refused, match=reason):
        lab.run()
    with pytest.raises(Refused, match="submission_phase"):
        lab.wire.submit(0, "", lab.reserve)
    with pytest.raises(Refused, match="unresolved_effect"):
        lab.wire.cleanup()
    assert lab.sent == sent
    assert [data["effect"] for name, data in lab.events if name == "reserve"] == [
        "send-0"
    ]


def test_expiry_and_http_identity_come_from_the_host(monkeypatch, tmp_path):
    """Reject an expired host approval before any native read."""
    lab = _Lab(monkeypatch, tmp_path)
    grant = lab.grant
    monkeypatch.setattr(
        identity,
        "fingerprint",
        lambda: dict(
            source=grant.source,
            tree=grant.tree,
            inventory=grant.inventory,
        ),
    )
    identity.validate(grant)
    lab.grant = replace(grant, expires=int(time.time()) - 1)
    with pytest.raises(Refused, match="approval_expired"):
        identity.validate(lab.grant)
    with pytest.raises(Refused, match="channel_guard"):
        lab.run()
    assert lab.wire.calls == 0


def test_a_truthy_nonboolean_receipt_permit_is_not_authority(monkeypatch, tmp_path):
    """Deny Receive if no exact positive witness comes back."""
    lab = _Lab(monkeypatch, tmp_path)
    reserve = lab.reserve
    monkeypatch.setattr(
        lab, "reserve", lambda name: 1 if name.endswith("-receive") else reserve(name)
    )
    with pytest.raises(Refused, match="receipt_reservation"):
        lab.run()
    assert lab.wire.pending and lab.sent == [0] and not lab.retrieved


def test_lost_lease_prevents_retrieval_and_later_submissions(monkeypatch, tmp_path):
    """Stop at the first failing DHCP recheck without disturbing deposits."""
    lab = _Lab(monkeypatch, tmp_path, "dhcp3", "lease")
    with pytest.raises(Refused, match="changed_lease"):
        lab.run()
    assert lab.sent == lab.server[1] == [0, 1]
    assert not lab.retrieved


def test_http_guard_refuses_a_swapped_generation_and_unreserved_writes(
    monkeypatch, tmp_path
):
    """Ordinary calls cannot send mail or reach protected setup operations."""
    lab = _Lab(monkeypatch, tmp_path)
    for text in (
        "client.sendMail()",
        "user.setPassword()",
        "db.addUser()",
        "getMailIpc()",
    ):
        with pytest.raises(Refused, match="forbidden_dispatch"):
            lab.wire.dispatch_and_wait(text, 1)
    lab.http.http = object()
    with pytest.raises(Refused, match="channel_guard"):
        lab.run()
    assert not lab.wire.calls and not lab.sent


def test_one_delayed_deposit_costs_only_an_extra_read(monkeypatch, tmp_path):
    """The known previous state may be observed again without resending."""
    lab = _Lab(monkeypatch, tmp_path, fault="late")
    assert lab.run()["reads"] == 17
    assert lab.sent == [0, 1]


class _Physical:
    def __init__(self, f):
        self.f = f
        self.devices = {}
        self.links = []
        self.configured = False

    def change(self, before, kind, item):
        assert before == self.observe_workspace()
        if kind == "device":
            binding = next(
                d for d in self.f.manifest.bindings if d.deployed_name == item.name
            )
            self.devices[item.name] = PhysicalWorkspaceDeviceObservation(
                name=item.name, model=item.model, ports=list(binding.ports)
            )
        elif kind == "link":
            self.links.append(
                PhysicalWorkspaceLinkObservation(
                    device_a=item.device_a,
                    port_a=item.port_a,
                    device_b=item.device_b,
                    port_b=item.port_b,
                )
            )
        else:
            assert kind == "remove"
            self.links = [
                link
                for link in self.links
                if item.name not in (link.device_a, link.device_b)
            ]
            self.devices.pop(item.name)
        return self.observe_workspace()

    def observe_workspace(self):
        logical = projection._logical_ports(self.f) if self.configured else {}
        return PhysicalWorkspaceObservation(
            devices=[
                device.model_copy(
                    update={"ports": [*device.ports, *logical.get(name, {})]}
                )
                for name, device in self.devices.items()
            ],
            links=list(self.links),
        )


def _install_session(monkeypatch, lab):
    f = lab.f
    lab.token = _TOKEN
    lab.target.validate = lambda: None
    lab.NativeTarget = lambda *_: lab.target
    physical = _Physical(f)
    previous = lab.transmit
    lab.http.transmit = lambda method, js, *a, **kw: (
        '{"real":true}' if js == session._REALTIME else previous(method, js, *a, **kw)
    )
    monkeypatch.setattr(session.graph, "Topology", lambda _: physical)
    monkeypatch.setattr(session, "persisted_token", lambda: _TOKEN)
    monkeypatch.setattr(session, "native_receipt", lambda: lab)
    monkeypatch.setattr(session.setup, "manifest_for", lambda f, _: f.manifest)

    def configure(f, manifest, fixed, wire, grant, directory, transition, record):
        physical.configured = True
        transition()
        record("durable", {"record_sha256": "5" * 64})
        return lab, "5" * 64

    def routes(f, wire, managed, reserve, record, *, leased):
        assert bool(leased) == lab.grant.limit.dhcp
        # Exercise the actual gate and attempt records, including a settled retry.
        clock = [0.0]
        monkeypatch.setattr(routing, "monotonic", lambda: clock[0])
        monkeypatch.setattr(
            routing, "sleep", lambda delay: clock.__setitem__(0, clock[0] + delay)
        )
        probe = _RouteLab(f, monkeypatch, "startup" if len(f.clients) == 9 else "")
        probe.names = [d.name for d in f.topology.devices] + [d.name for d in managed]
        probe.logs = lab.events
        return routing.verify_routes(f, probe, managed, reserve, record, leased=leased)

    def dhcp(*args, reserve, **kwargs):
        _, plan = plan_mail_dhcp(
            f.configuration_plan, f.clients, f.mail_host, tuple(f.inventory)
        )
        assert plan is not None

        def sample():
            return tuple(
                MailLease(
                    pc.device_name,
                    pc.ipv4,
                    pc.netmask,
                    plan.pool.gateway,
                    plan.pool.dns_server,
                    "synthetic",
                    f.mail_host,
                    "720",
                    720.0,
                    plan.server.ipv4,
                    "synthetic",
                    pc.interface,
                    plan.pool.effective_pool_name,
                    True,
                    True,
                )
                for pc in plan.clients
            )

        def activate():
            reserve("dhcp-pool")
            for i in range(len(plan.clients)):
                reserve(f"dhcp-mode-PC{i + 1:02d}")
            reserve("dhcp-enable")
            return sample()

        return SimpleNamespace(activate=activate, observe=sample)

    monkeypatch.setattr(session.setup, "configure", configure)
    monkeypatch.setattr(session, "verify_routes", routes)
    monkeypatch.setattr(session.PacketTracerMailDhcp, "from_plan", dhcp)


@pytest.mark.parametrize("profile", ["pair", "dhcp3", "vlan6", "sites9", "lan20"])
def test_witnessed_session_and_independent_crosschecks(monkeypatch, tmp_path, profile):
    """Run a complete synthetic job. Missing or altered observations deny credit."""
    lab = _Lab(monkeypatch, tmp_path, profile)
    _install_session(monkeypatch, lab)
    for effect in ("private-desktop", "process-launch"):
        lab.reserve(effect)
    out = session.run(
        lab.grant,
        lab.guard,
        time.monotonic() + 600,
        {"pid": 8192, "document_handle": 1, "log_handle": 2},
        3,
        tmp_path,
        lab.log,
    )
    lab.reserve("process-close")
    assert not [d for k, d in lab.events if k == "failure"]
    assert verdict.complete(lab.grant, lab.events, out)
    if profile in ("vlan6", "sites9"):
        gate = next(i for i, (k, _) in enumerate(lab.events) if k == "routing_gate")
        ping = next(i for i, (k, _) in enumerate(lab.events) if k == "routing_ping")
        if profile == "sites9":
            assert lab.events[ping][1]["state"] == "startup"
        for index in (gate - 1, gate, ping, ping - 1):
            missing = lab.events[:index] + lab.events[index + 1 :]
            assert not verdict.complete(lab.grant, missing, out)
        for index in (gate, ping):
            late = list(lab.events)
            late.append(late.pop(index))
            assert not verdict.complete(lab.grant, late, out)
        assert not verdict.complete(lab.grant, [*lab.events, ("routing_stop", {})], out)
        false_out = deepcopy(out)
        false_out["routes"].update(access_groups=0, routed_groups=0)
        assert not verdict.complete(lab.grant, lab.events, false_out)
        altered = deepcopy(lab.events)
        altered[gate][1]["routed_groups"] = 0
        assert not verdict.complete(lab.grant, altered, out)
        altered = deepcopy(lab.events)
        altered[ping][1]["attempt"] = 2
        assert not verdict.complete(lab.grant, altered, out)
    assert not verdict.complete(lab.grant, lab.events[:-1], out)
    first = next(i for i, (k, _) in enumerate(lab.events) if k == "deposit")
    assert not verdict.complete(
        lab.grant, lab.events[:first] + lab.events[first + 1 :], out
    )
    bad = deepcopy(out)
    bad["messages"][0]["body_sha256"] = "0" * 64
    assert not verdict.complete(lab.grant, lab.events, bad)
    if profile == "dhcp3":
        events = deepcopy(lab.events)
        next(d for k, d in events if k == "leases" and d["phase"] == "before_receive")[
            "clients"
        ][1]["gateway"] = "0.0.0.0"
        assert not verdict.complete(lab.grant, events, out)


def test_unsettled_pair_ports_never_submit_and_restore_cleanly(monkeypatch, tmp_path):
    """No amount of elapsed setup time proves a working switch path."""
    lab = _Lab(monkeypatch, tmp_path)
    _install_session(monkeypatch, lab)

    def listening(*a, **kw):
        raise Refused("routing_forwarding")

    monkeypatch.setattr(session, "verify_routes", listening)
    out = session.run(
        lab.grant,
        lab.guard,
        time.monotonic() + 600,
        {"pid": 8192, "document_handle": 1, "log_handle": 2},
        3,
        tmp_path,
        lab.log,
    )
    assert not lab.sent
    assert not any(
        k == "reserve" and d["effect"].startswith("send-") for k, d in lab.events
    )
    assert [d["reason"] for k, d in lab.events if k == "failure"] == [
        "routing_forwarding"
    ]
    assert out["restorations"] == 2 and out["http_closed"] is True
    assert not verdict.complete(lab.grant, lab.events, out)
