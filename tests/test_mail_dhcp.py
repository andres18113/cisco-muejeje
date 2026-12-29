"""Exercise the real mail DHCP scripts against the offline SP-2 engine."""

from __future__ import annotations

import json
from dataclasses import replace
from ipaddress import IPv4Address
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters.cli.mail_dhcp import PacketTracerMailDhcp
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.services.mail_dhcp import (
    MailDhcpError,
    plan_mail_dhcp,
)
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
    ImportIsolationResult,
    ImportIsolationState,
)
from tests.service_qualification_engine import NodeEngine, NodeEngineTransport


def _lan(count: int):
    """Expand only the isolated static PC cohort, without changing the topology builder."""
    fixture = sp3a_fixture(1, "9.0.1.0858", "mail-dhcp-test")
    plan = fixture.configuration_plan.model_copy(deep=True)
    clients, inventory = list(fixture.clients), list(fixture.inventory)
    static = {
        a.device_name: a
        for a in plan.actions
        if isinstance(a, SetEndpointStaticAddress)
    }
    pc = static[clients[-1]]
    target = next(d for d in inventory if d.device_name == pc.device_name)
    for number in range(3, count + 1):
        name = f"HQ-DEFAULT-PC-{number:02d}"
        clients.append(name)
        inventory.append(target.model_copy(update={"device_name": name}))
        plan.actions.append(
            pc.model_copy(
                update={
                    "device_name": name,
                    "device_id": f"endpoint/hq/default/user_pc/{number:03d}",
                    "ipv4": str(IPv4Address(pc.ipv4) + number - 2),
                    "id": f"static/{name}",
                }
            )
        )
    if count > 4:
        for action in plan.actions:
            if isinstance(action, SetEndpointStaticAddress):
                action.netmask = "255.255.255.224"
    return plan, tuple(clients), fixture.mail_host, tuple(inventory)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """Provide a disposable Node engine, effect ledger and recorded probes."""
    engine = NodeEngine(
        tmp_path,
        dhcp_default_pool="native",
        default_pool_realigns_on_address=True,
        dhcp_native_start_behavior="coupled_candidate",
        dhcp_native_max_behavior="resize_candidate",
        dhcp_mode_acquires=True,
        dhcp_failure_address="169.254.1.22",
        dhcp_retry_on_server_enable=True,
    )
    context = SimpleNamespace(
        engine=engine,
        transport=NodeEngineTransport(engine),
        reservations=[],
        records={},
        waits=[],
        permitted=True,
        denied="",
        isolated=True,
        lose="",
        disturb=None,
        mutate=None,
    )

    def isolation(_preflight):
        state = (
            ImportIsolationState.ISOLATED
            if context.isolated
            else ImportIsolationState.TEST_PROCESS
        )
        return ImportIsolationResult(state)

    monkeypatch.setattr(ImportIsolationPreflight, "ensure_isolated", isolation)

    def reserve(name):
        assert name not in context.reservations
        if name == context.lose:
            context.transport.lose.add(len(context.transport.calls) + 1)
        if context.disturb:
            context.disturb(name)
        context.reservations.append(name)
        return name != context.denied

    def record(name, value):
        assert name not in context.records
        context.records[name] = value

    def dispatch(script, timeout):
        outcome = context.transport.dispatch_and_wait(script, timeout)
        if context.mutate and outcome.body:
            data = json.loads(outcome.body)
            context.mutate(data)
            return replace(outcome, body=json.dumps(data))
        return outcome

    def start(count=3):
        plan, clients, host, inventory = _lan(count)
        static = [a for a in plan.actions if isinstance(a, SetEndpointStaticAddress)]
        for row in reversed(static):
            engine.seed_device(
                row.device_name, "Server-PT" if row.device_name == host else "PC-PT"
            )
            fields = [
                row.device_name,
                False,
                row.ipv4,
                row.netmask,
                row.gateway,
                "",
                row.interface,
            ]
            engine.evaluate("configurePcIp(" + ",".join(map(json.dumps, fields)) + ");")
        return PacketTracerMailDhcp.from_plan(
            plan,
            clients,
            host,
            inventory=inventory,
            dispatch_and_wait=dispatch,
            guard=lambda: context.permitted,
            reserve=reserve,
            record=record,
            sleeper=context.waits.append,
        )

    context.start = start
    try:
        yield context
    finally:
        engine.close()


@pytest.mark.parametrize("count", [2, 3, 20])
def test_all_leases_before_during_and_after_mail(lab, count):
    """Server row order differs from static PC order, including a larger pool."""
    dhcp = lab.start(count)
    with pytest.raises(MailDhcpError, match="no_active_leases"):
        dhcp.observe()
    leases = dhcp.activate()
    assert len(leases) == count
    assert leases[0].ipv4.endswith(f".{count + 2}")
    assert leases[-1].ipv4.endswith(".3")
    assert all(
        x.mode
        and x.mac == x.lease_mac
        and x.mac_matches
        and x.server_lease > 0
        and x.client_lease == "3600"
        and x.dns_server == x.server_ipv4 == x.ipv4.rsplit(".", 1)[0] + ".2"
        and x.gateway == x.ipv4.rsplit(".", 1)[0] + ".1"
        for x in leases
    )
    assert dhcp.observe() == dhcp.observe() == leases
    assert len(lab.reservations) == count + 2
    assert lab.reservations == [
        "dhcp-pool",
        *(f"dhcp-mode-PC{i:02d}" for i in range(1, count + 1)),
        "dhcp-enable",
    ]
    assert sum(k.endswith("-leases") for k in lab.records) == 3
    with pytest.raises(MailDhcpError, match="activation_already_started"):
        dhcp.activate()
    setters = lab.engine.snapshot()["dhcp_setter_calls"]
    assert setters["configurePcIpDhcp"] == count
    assert setters["setEnable"] == setters["setMaxUsers"] == 1


@pytest.mark.parametrize(
    "fault", ["missing", "duplicate", "model", "gap", "mask", "foreign"]
)
def test_require_one_static_cohort(fault):
    """Reject stale, ambiguous or routed inventories before a command exists."""
    plan, clients, host, inventory = _lan(3)
    pc = next(
        a
        for a in plan.actions
        if isinstance(a, SetEndpointStaticAddress) and a.device_name == clients[-1]
    )
    if fault == "missing":
        clients = clients[:-1]
    elif fault == "duplicate":
        clients = (*clients[:-1], clients[0])
    elif fault == "model":
        inventory[-1].model = "Server-PT"
    elif fault == "gap":
        pc.ipv4 = str(IPv4Address(pc.ipv4) + 1)
    elif fault == "mask":
        pc.netmask = "255.255.255.0"
    else:
        pc.segment_id = "unrelated"
    result, selected = plan_mail_dhcp(plan, clients, host, inventory)
    assert not result.is_valid and selected is None


@pytest.mark.parametrize("fault", ["not_isolated", "denied", "released", "wrong_port"])
def test_admission_precedes_effects(lab, fault):
    """A fresh check in the setter evaluation detects a port change after reservation."""
    dhcp = lab.start()
    if fault == "not_isolated":
        lab.isolated = False
    elif fault == "denied":
        lab.denied = "dhcp-mode-PC01"
    elif fault == "released":
        lab.permitted = False
    else:

        def change_port(name):
            if name == "dhcp-pool":
                return
            assert name == "dhcp-mode-PC01"
            args = [
                "HQ-DEFAULT-PC-01",
                False,
                "192.0.2.3",
                "255.255.255.248",
                "",
                "",
                "FastEthernet0",
            ]
            lab.engine.evaluate(
                "configurePcIp(" + ",".join(map(json.dumps, args)) + ");"
            )

        lab.disturb = change_port
    with pytest.raises(MailDhcpError):
        dhcp.activate()
    assert lab.engine.snapshot()["dhcp_setter_calls"]["configurePcIpDhcp"] == 0


@pytest.mark.parametrize("effect", ["dhcp-pool", "dhcp-enable"])
def test_server_reservation_must_precede_its_sp2_action(lab, effect):
    """A denied action never reaches the server, even after a successful pool."""
    lab.denied = effect
    dhcp = lab.start()
    with pytest.raises(MailDhcpError, match="effect_not_admitted"):
        dhcp.activate()
    assert lab.reservations[-1] == effect
    calls = lab.engine.snapshot()["dhcp_setter_calls"]
    assert calls["setMaxUsers"] == int(effect == "dhcp-enable")
    assert calls["setEnable"] == 0
    with pytest.raises(MailDhcpError, match="activation_already_started"):
        dhcp.activate()
    assert lab.engine.snapshot()["dhcp_setter_calls"] == calls


@pytest.mark.parametrize("effect", ["dhcp-mode-PC02", "dhcp-pool", "dhcp-enable"])
def test_uncertain_effect_blocks_replay(lab, effect):
    """The setter ran and the reply was lost. Never repeat that write."""
    lab.lose = effect
    dhcp = lab.start()
    with pytest.raises(MailDhcpError):
        dhcp.activate()
    assert lab.reservations[-1] == effect
    before = lab.engine.snapshot()["dhcp_setter_calls"]
    assert (
        before["configurePcIpDhcp"]
        == {"dhcp-mode-PC02": 2, "dhcp-pool": 0, "dhcp-enable": 3}[effect]
    )
    assert before["setMaxUsers"] == 1
    assert before["setEnable"] == int(effect == "dhcp-enable")
    with pytest.raises(MailDhcpError, match="activation_already_started"):
        dhcp.activate()
    with pytest.raises(MailDhcpError, match="no_active_leases"):
        dhcp.observe()
    assert before == lab.engine.snapshot()["dhcp_setter_calls"]


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        ({"dhcp_mode_acquires": False}, "static_address_retained"),
        ({"dhcp_retry_on_server_enable": False}, "missing_leases"),
        ({"dhcp_lease_time": "0 days 00:00:00"}, "invalid_client_lease"),
        ({"dhcp_client_mask_override": "255.255.0.0"}, "foreign_or_duplicate_address"),
        ({"dhcp_native_max_behavior": "noop"}, "server_mutation_unsettled"),
        ({"dhcp_server_initial_enabled": True}, "server_policy_mismatch"),
        ({"dhcp_lease_field_throws": "serverPool"}, "incomplete_server_leases"),
    ],
)
def test_failed_prerequisite_or_partial_lease_blocks_mail(lab, config, reason):
    """Every activation failure is closed, with bounded read-only polling."""
    lab.engine.configure(**config)
    dhcp = lab.start()
    with pytest.raises(MailDhcpError, match=reason):
        dhcp.activate()
    expected = 29 if reason in ("static_address_retained", "missing_leases") else 0
    assert len(lab.waits) == expected
    assert list(lab.records.values())[-1]["reason"] == reason
    with pytest.raises(MailDhcpError, match="no_active_leases"):
        dhcp.observe()


def test_poll_until_original_address_is_cleared(lab):
    """A delayed transition may take several reads without another mode call."""
    lab.engine.configure(
        dhcp_mode_acquire_after_evals=7, dhcp_lease_time="2 days 00:00:01"
    )
    dhcp = lab.start()
    assert len(dhcp.activate()) == 3
    assert 0 < len(lab.waits) < 30
    assert lab.engine.snapshot()["dhcp_setter_calls"]["configurePcIpDhcp"] == 3


@pytest.mark.parametrize(
    "fault",
    [
        "dns",
        "gateway",
        "binding_ip",
        "mac",
        "duplicate",
        "mode",
        "lease",
        "subject",
        "lease_mac",
        "lease_seconds",
        "pool",
        "port",
        "server",
        "index",
    ],
)
def test_independent_rechecks_refuse_drift(lab, fault):
    """An apparent success in one channel cannot hide another channel's change."""
    dhcp = lab.start()
    dhcp.activate()

    def mutate(reply):
        if "clients" in reply:
            row = reply["clients"][-1]
            if "gateway_reads" in row:
                if fault == "dns":
                    row["dns_server"] = "0.0.0.0"
                elif fault == "gateway":
                    for reading in row["gateway_reads"]:
                        reading["value"] = "192.0.2.1"
                elif fault == "binding_ip":
                    row["ipv4"] = reply["clients"][0]["ipv4"]
            elif fault == "mac":
                row["mac"] = "0000.0123.4567"
            elif fault == "duplicate":
                row["ipv4"] = reply["clients"][0]["ipv4"]
            elif fault == "mode":
                row["mode"] = False
            elif fault == "lease":
                row["lease_time"] = ""
        if "pools" in reply:
            pool = reply["pools"][0]
            if "entries" in pool:
                lease = pool["entries"][-1]
                if fault == "subject":
                    reply["device"] = "other"
                elif fault == "lease_mac":
                    lease["row"]["macAddress"] = "0000.0123.4567"
                elif fault == "lease_seconds":
                    lease["row"]["leaseTime"] = 0
                elif fault == "port":
                    lease["row"]["port"] = "Ethernet1"
                elif fault == "index":
                    lease["index"] = 0
            elif fault == "pool":
                reply["enabled"] = False
        if "address_channel" in reply and fault == "server":
            reply["ipv4"] = "192.0.2.2"

    lab.mutate = mutate
    with pytest.raises(MailDhcpError):
        dhcp.observe()
    lab.mutate = None
    with pytest.raises(MailDhcpError, match="no_active_leases"):
        dhcp.observe()
    assert len(lab.reservations) == 5


def test_delayed_server_row_waits_only_during_activation(lab):
    """The table may fill one read later. Missing rows during mail invalidate it."""
    dhcp = lab.start()

    def hide_one_row(reply):
        pools = reply.get("pools", [])
        if pools and "entries" in pools[0]:
            pools[0]["entries"][-1].update(return_kind="null", row=None)
            lab.mutate = None

    lab.mutate = hide_one_row
    assert len(dhcp.activate()) == 3 and lab.waits == [1]
    lab.mutate = hide_one_row
    with pytest.raises(MailDhcpError, match="incomplete_server_leases"):
        dhcp.observe()
    assert lab.waits == [1] and len(lab.reservations) == 5


def test_consistent_address_swap_after_activation_is_stale(lab):
    """A later internally consistent reassignment cannot change a mail job."""
    dhcp = lab.start()
    leases = dhcp.activate()
    swap = {leases[0].ipv4: leases[1].ipv4, leases[1].ipv4: leases[0].ipv4}

    def move(reply):
        for row in reply.get("clients", []):
            row["ipv4"] = swap.get(row["ipv4"], row["ipv4"])
        for pool in reply.get("pools", []):
            for entry in pool.get("entries", []):
                row = entry["row"]
                row["ipAddress"] = swap.get(row["ipAddress"], row["ipAddress"])

    lab.mutate = move
    with pytest.raises(MailDhcpError, match="lease_changed_during_mail"):
        dhcp.observe()
