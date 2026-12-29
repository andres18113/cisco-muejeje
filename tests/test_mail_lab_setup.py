"""Check the public mail setup boundary through E5 and E6 without a live lab."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from packet_tracer_mcp.adapters import service_session
from packet_tracer_mcp.adapters.cli.mail_dhcp import PacketTracerMailDhcp
from packet_tracer_mcp.adapters.cli.mail_lab import setup, transport, verdict
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import mail_exchange_fixture
from packet_tracer_mcp.application.ports.service_run_record import (
    RunRecordPersistenceError,
)
from packet_tracer_mcp.application.use_cases.mail_flow import Refused
from packet_tracer_mcp.application.use_cases.mail_lab_setup import ServiceBoundary
from packet_tracer_mcp.domain.enterprise.models.configuration import VerificationKind
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.domain.enterprise.services.mail_dhcp import MailLease
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationState,
)
from packet_tracer_mcp.infrastructure.execution.product_channel import (
    FixedChannelProductTransport,
)
from packet_tracer_mcp.infrastructure.execution.secret_resolver import (
    secret_environment_name,
)
from tests.service_entry_fixture import (
    IsolationPreflight,
    RecordingConfigurationRuntime,
)
from tests.service_qualification_engine import NodeEngine, NodeEngineTransport
from tests.test_service_mail_script_harness import SERVER, _client, _MailEngine

_JOB = "a" * 32


def test_failed_address_transition_seals_the_bound_service_runtime():
    """A later E6 batch cannot retry a transition of unknown effect."""
    runtime = Mock()
    transition = Mock(side_effect=Refused("transition_denied"))
    boundary = ServiceBoundary(runtime, transition)
    actions = mail_exchange_fixture(2, _JOB).service_plan.actions
    with pytest.raises(Refused, match="transition_denied"):
        boundary.apply_actions(actions[:1])
    with pytest.raises(Refused, match="address_transition_failed"):
        boundary.apply_actions(actions[1:2])
    transition.assert_called_once_with()
    runtime.apply_actions.assert_not_called()


@pytest.mark.parametrize("count", [2, 3, 6, 9, 20])
def test_each_public_layout_uses_its_server_and_client_roster(count):
    """Require one account and PC profile per client on every public topology."""
    f = mail_exchange_fixture(count, _JOB)
    clients, addresses = setup.layout(f, count)
    assert len(clients) == count
    assert set(addresses) == {f.mail_host, *f.clients}
    assert {c.host_device_name: c.secret_ref for c in clients} == dict(
        zip(f.clients, f.secret_refs, strict=True)
    )
    assert {c.smtp_server for c in clients} == {addresses[f.mail_host].ipv4}
    with pytest.raises(Refused):
        setup.layout(f, count + 1)
    clients[0].secret_ref = clients[1].secret_ref
    with pytest.raises(Refused):
        setup.layout(f, count)


@pytest.fixture
def lab(request, monkeypatch, tmp_path):
    """Use real endpoint JS and mail JS, with the existing IOS observation double."""
    count = getattr(request, "param", 2)
    f = mail_exchange_fixture(count, _JOB)
    node = NodeEngine(
        tmp_path,
        dhcp_default_pool="native",
        default_pool_realigns_on_address=True,
        dhcp_native_start_behavior="coupled_candidate",
        dhcp_native_max_behavior="resize_candidate",
        dhcp_mode_acquires=True,
        dhcp_failure_address="169.254.1.22",
        dhcp_retry_on_server_enable=True,
    )
    for d in f.inventory:
        if d.model in ("PC-PT", "Server-PT"):
            node.seed_device(d.device_name, d.model)
    mail = _MailEngine()
    mail.state["devices"] = {
        f.mail_host: mail.state["devices"][SERVER],
        **{pc: _client() for pc in f.clients},
    }
    grant = SimpleNamespace(source="b" * 40, tree="c" * 40, job=_JOB)
    observed = SourceTreeIdentity(sha=grant.source, tree=grant.tree, dirty=False)
    events = []
    records = {}
    ios = RecordingConfigurationRuntime(targets=list(f.inventory))

    class OfflineConfiguration(PacketTracerEnterpriseConfigurationRuntime):
        def __init__(self, *args, **kwargs):
            super().__init__(
                *args,
                ios_readiness=lambda name: True,
                endpoint_timeout_seconds=1,
                **kwargs,
            )

        def verify(self, expectations):
            rows = []
            for item in expectations:
                if item.kind is VerificationKind.ENDPOINT_ADDRESSING:
                    rows.extend(super().verify([item]))
                    events.append("endpoint_read")
                else:
                    rows.extend(ios.verify([item]))
            return rows

        def observe_access_forwarding(self, *args, **kwargs):
            return ios.observe_access_forwarding(*args, **kwargs)

    class OfflineWire(NodeEngineTransport):
        leases: tuple[MailLease, ...]
        ready = False
        reject_endpoints = False
        reject_transition = False

        def send(self, script):
            events.append("e5")
            if "configurePcIp(" in script:
                return not self.reject_endpoints and super().send(script)
            return "configureIosDevice(" in script

        def dispatch_and_wait(self, js_code, timeout):
            if self.ready:
                events.append("e6")
                return mail.dispatch_and_wait(js_code, timeout)
            return super().dispatch_and_wait(js_code, timeout)

    class Inventory(FixedChannelProductTransport):
        def query_inventory(self, device_names, channel):
            assert channel == "http"
            return [
                {
                    "name": x.device_name,
                    "model": x.model,
                    "ports": [
                        {"name": p}
                        for p in (
                            *x.interfaces,
                            *(("FastEthernet1/8",) if x.model == "IE-2000" else ()),
                        )
                    ],
                }
                for x in f.inventory
                if x.device_name in device_names
            ]

    def transmit(method, *args, plain=False, before_handoff=None):
        assert plain or before_handoff()
        return method(*args)

    bridge = OfflineWire(node)
    custody = SimpleNamespace(
        http=bridge,
        limit=2200,
        live=lambda: True,
        drained=lambda: True,
        transmit=transmit,
    )
    monkeypatch.setattr(transport, "token_path", lambda: tmp_path / "synthetic")
    monkeypatch.setattr(transport, "persisted", lambda path: "synthetic-token")
    monkeypatch.setattr(transport, "PacketTracerHttpTransport", lambda token: bridge)
    monkeypatch.setattr(transport, "HttpCustody", lambda *args, **kwargs: custody)
    wire = transport.Wire(lambda: True, time.monotonic() + 600, 2200)
    wire.pending = True
    fixed = Inventory("http", wire)
    monkeypatch.setattr(
        service_session,
        "PacketTracerEnterpriseConfigurationRuntime",
        OfflineConfiguration,
    )
    monkeypatch.setattr(
        setup.ImportIsolationPreflight,
        "ensure_isolated",
        lambda _: IsolationPreflight().ensure_isolated(),
    )
    monkeypatch.setattr(setup, "observe_source_tree", lambda root: observed)
    for ref in f.secret_refs:
        monkeypatch.delenv(secret_environment_name(ref), raising=False)

    def transition():
        assert wire.setup and not bridge.ready
        events.append("transition")
        if bridge.reject_transition:
            raise Refused("transition_denied")
        if count == 3:
            dhcp = PacketTracerMailDhcp.from_plan(
                f.configuration_plan,
                f.clients,
                f.mail_host,
                inventory=tuple(f.inventory),
                dispatch_and_wait=wire.dispatch_and_wait,
                guard=wire.guard,
                reserve=lambda name: True,
                record=record,
                sleeper=lambda _: None,
            )
            leases = dhcp.activate()
            assert len(leases) == count
            bridge.leases = leases
            events.append("leases")
        bridge.ready = True

    def record(label, data):
        events.append(label)
        records[label] = data

    def configure():
        manifest = setup.manifest_for(f, fixed)
        return setup.configure(
            f, manifest, fixed, wire, grant, tmp_path, transition, record
        )

    try:
        yield SimpleNamespace(
            f=f,
            grant=grant,
            source=observed,
            events=events,
            records=records,
            mail=mail,
            wire=wire,
            fixed=fixed,
            bridge=bridge,
            configure=configure,
        )
    finally:
        node.close()


@pytest.mark.parametrize("lab", [2, 3, 6, 9, 20], indirect=True)
def test_reaches_a_durable_setup_record_before_mail(lab, tmp_path):
    """Use the actual product gates, resolver, HTTP binding, E5/E6 and atomic record."""
    resolver, digest = lab.configure()
    assert lab.wire.setup is False
    assert lab.events.count("transition") == 1
    boundary = lab.events.index("transition")
    assert lab.events[:boundary].count("endpoint_read") == len(lab.f.clients) + 1
    if len(lab.f.clients) == 3:
        assert boundary < lab.events.index("leases") < lab.events.index("e6")
    assert "e6" not in lab.events[:boundary] and "e5" not in lab.events[boundary:]
    assert lab.events[-1] == "durable"
    assert lab.records["durable"]["record_sha256"] == digest
    paths = list((tmp_path / "services").rglob("*.json"))
    assert len(paths) == 1
    raw = paths[0].read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest
    server = lab.mail.state["devices"][lab.f.mail_host]
    assert len(server["accounts"]) == len(lab.f.clients)
    assert not lab.mail.state["sends"]
    for ref in lab.f.secret_refs:
        assert secret_environment_name(ref) not in os.environ
        if resolver.resolve(ref).reveal().encode() in raw:
            pytest.fail("A generated credential reached the stored result.")


@pytest.mark.parametrize("fault", ["sha", "tree", "dirty"])
def test_wrong_source_precedes_any_dispatch(lab, fault):
    """A mismatched checkout cannot reach E5 or E6."""
    setattr(lab.source, fault, True if fault == "dirty" else "d" * 40)
    with pytest.raises(Refused):
        lab.configure()
    assert not {"e5", "transition", "e6", "durable"}.intersection(lab.events)
    assert lab.wire.setup is False


@pytest.mark.parametrize("fault", ["e5", "persistence", "transition"])
def test_setup_failures_leave_e6_untouched(lab, monkeypatch, fault):
    """A failed setup handoff cannot retry DHCP or reach account mutations."""
    lab.bridge.reject_endpoints = fault == "e5"
    lab.bridge.reject_transition = fault == "transition"
    if fault == "persistence":
        original = setup.GuardedStore.advance

        def fail_before_e6(store, row):
            if row.persisted_stage is setup.ServiceStage.SERVICE_APPLY:
                raise RunRecordPersistenceError("simulated write failure")
            return original(store, row)

        monkeypatch.setattr(setup.GuardedStore, "advance", fail_before_e6)
    with pytest.raises(Refused):
        lab.configure()
    assert "e5" in lab.events and lab.events.count("transition") == int(
        fault == "transition"
    )
    assert not {"e6", "durable"}.intersection(lab.events)
    assert not lab.mail.state["add_user_calls"] and lab.wire.setup is False


@pytest.mark.parametrize("fault", ["bytes", "plan", "source"])
def test_changed_durable_record_refuses_mail(lab, monkeypatch, fault):
    """A successful setup response alone never authorizes mail."""
    original = setup.GuardedStore.load_evidence

    def disturb(store, deployment, run):
        row, path, digest = original(store, deployment, run)
        if fault == "bytes":
            with Path(path).open("ab") as stream:
                stream.write(b"\n")
        elif fault == "plan":
            row.configuration_semantic_hash = "0" * 64
        else:
            row.source_tree.tree = "0" * 40
        return row, path, digest

    monkeypatch.setattr(setup.GuardedStore, "load_evidence", disturb)
    with pytest.raises(
        Refused, match=r"record_changed_during_validation|durable_record_mismatch"
    ):
        lab.configure()
    assert "e6" in lab.events and "durable" not in lab.events
    assert not lab.mail.state["sends"] and lab.wire.setup is False


def test_process_isolation_denial_precedes_any_setup(lab, monkeypatch):
    """An actual use-case preflight refusal must not create an account."""
    denial = IsolationPreflight(state=ImportIsolationState.TEST_PROCESS)
    monkeypatch.setattr(
        setup.ImportIsolationPreflight,
        "ensure_isolated",
        lambda _: denial.ensure_isolated(),
    )
    with pytest.raises(Refused):
        lab.configure()
    assert denial.calls == 1
    assert not {"e5", "transition", "e6", "durable"}.intersection(lab.events)
    assert lab.wire.setup is False


def test_duplicate_inventory_port_cannot_reach_e5(lab, monkeypatch):
    """Normalizing the bridge response must not hide a duplicate port."""
    query = lab.fixed.query_inventory

    def ambiguous(names, channel):
        rows = query(names, channel)
        rows[0]["ports"].append(dict(rows[0]["ports"][0]))
        return rows

    monkeypatch.setattr(lab.fixed, "query_inventory", ambiguous)
    with pytest.raises(Refused, match="ambiguous ports"):
        lab.configure()
    assert not lab.events and lab.wire.setup is False


def test_pair_can_reassert_enabled_services_without_transmitting(lab):
    """Default enabled SMTP and POP flags still require explicit account checks."""
    server = lab.mail.state["devices"][lab.f.mail_host]
    server["smtp"].update(enabled=True, domain=lab.f.domain)
    server["pop3"]["enabled"] = True
    lab.configure()
    assert lab.records["durable"]["checks"] == len(
        lab.f.service_plan.verification_expectations
    )
    assert len(lab.mail.state["add_user_calls"]) == 2
    assert not lab.mail.state["sends"]


@pytest.mark.parametrize("lab", [3], indirect=True)
def test_physical_pool_is_used_by_the_public_lease_verdict(lab):
    """Feed real SP-2 lease rows through the same redaction and verdict as the host."""
    from dataclasses import asdict

    lab.configure()
    clients = [
        {k: v for k, v in asdict(lease).items() if k not in {"mac", "lease_mac"}}
        for lease in lab.bridge.leases
    ]
    assert {row["pool"] for row in clients} == {"serverPool"}
    sample = [("leases", dict(phase="acquired", clients=clients))]
    out = dict(dhcp="VERIFIED", lease_samples=1, initial_leases=clients, leases=clients)
    assert verdict._leases(lab.f, sample, out, ["acquired"])
    clients[0]["pool"] = "MAIL_PCS"
    assert not verdict._leases(lab.f, sample, out, ["acquired"])
