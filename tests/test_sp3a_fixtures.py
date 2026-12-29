"""Check SP-3A against the public planners, before a credential is resolved."""

import json
from collections import Counter
from ipaddress import IPv4Interface

import pytest

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from packet_tracer_mcp.domain.enterprise.models.capabilities import CapabilityStatus
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureStaticRoute,
    ConfigureSubinterface,
    CreateVlan,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    EnablePop3Service,
    EnableSmtpService,
    EnsureEmailAccount,
)

BUILD = "9.0.1.0858"


@pytest.mark.parametrize(("episode", "count"), [(1, 2), (2, 6), (3, 9)])
def test_sp3a_public_mail_configuration(episode, count):
    """Each PC uses its own server account by IP, with no message operations."""
    fixture = sp3a_fixture(episode, BUILD, "acceptance")
    devices = {d.name: d for d in fixture.topology.devices}
    assert [d.name for d in devices.values() if d.model == "Server-PT"] == [
        fixture.mail_host
    ]
    assert sorted(d.name for d in devices.values() if d.model == "PC-PT") == list(
        fixture.clients
    )
    assert len(fixture.clients) == len(set(fixture.secret_refs)) == count
    assert {
        b.deployed_name: b.semantic_device_id for b in fixture.manifest.bindings
    } == {name: d.id for name, d in devices.items()}
    actions = fixture.configuration_plan.actions
    endpoints = {
        a.device_name: a for a in actions if isinstance(a, SetEndpointStaticAddress)
    }
    assert endpoints.keys() == {fixture.mail_host, *fixture.clients}
    assert len({a.ipv4 for a in endpoints.values()}) == count + 1
    for endpoint in endpoints.values():
        network = IPv4Interface(f"{endpoint.ipv4}/{endpoint.netmask}").network
        assert IPv4Interface(endpoint.gateway).ip in network
        assert endpoint.gateway != endpoint.ipv4
    server = endpoints[fixture.mail_host]
    clients = [endpoints[name] for name in fixture.clients]
    segments = Counter(a.segment_id for a in clients)
    assert devices[fixture.mail_host].site_id == "hq"
    if episode == 1:
        assert segments == {server.segment_id: 2}
    elif episode == 2:
        assert sorted(segments.values()) == [3, 3]
        vlans = {a.segment_id: a.vlan_id for a in actions if isinstance(a, CreateVlan)}
        assert len({vlans[s] for s in segments}) == 2
        assert {
            (a.segment_id, a.ipv4, a.vlan_id)
            for a in actions
            if isinstance(a, ConfigureSubinterface)
        } == {(c.segment_id, c.gateway, vlans[c.segment_id]) for c in clients}
    else:
        assert Counter(devices[name].site_id for name in fixture.clients) == {
            "hq": 3,
            "br1": 3,
            "br2": 3,
        }
        routes = {
            (devices[a.device_name].site_id, a.destination_segment_id)
            for a in actions
            if isinstance(a, ConfigureStaticRoute)
        }
        for client in clients:
            site = devices[client.device_name].site_id
            if site != "hq":
                assert (site, server.segment_id) in routes
                assert ("hq", client.segment_id) in routes

    smtp, pop3 = json.loads(fixture.intent_json)["sites"][0]["services"]
    for requirement in (smtp, pop3):
        assert requirement["verification_mode"] == "state_only"
        assert requirement["address"] == server.ipv4
        assert requirement["host_device_id"] == devices[fixture.mail_host].id
        assert "email_pairs" not in requirement
    assert smtp["service_type"] == "smtp" and pop3["service_type"] == "pop3"
    assert smtp["domain_name"] == fixture.domain
    assert all(
        account.keys() == {"username", "secret_ref"}
        for account in smtp["email_accounts"]
    )
    plan = fixture.service_plan
    assert Counter(map(type, plan.actions)) == {
        EnableSmtpService: 1,
        EnablePop3Service: 1,
        EnsureEmailAccount: count,
        ConfigureEmailClient: count,
    }
    assert {row.kind.value for row in plan.verification_expectations} == {
        "direct_service_state",
        "email_client_state",
    }
    assert all(
        a.host_device_name == fixture.mail_host
        for a in plan.actions
        if not isinstance(a, ConfigureEmailClient)
    )
    assert [
        a.domain_name for a in plan.actions if isinstance(a, EnableSmtpService)
    ] == [fixture.domain]
    accounts = {
        a.secret_ref: a.username
        for a in plan.actions
        if isinstance(a, EnsureEmailAccount)
    }
    assert len(set(accounts.values())) == count
    configured = {
        a.host_device_name: a
        for a in plan.actions
        if isinstance(a, ConfigureEmailClient)
    }
    for name, ref in zip(fixture.clients, fixture.secret_refs, strict=True):
        client = configured[name]
        assert client.smtp_server == client.pop3_server == server.ipv4
        assert client.secret_ref == ref
        assert client.username == accounts[ref]
        assert client.mail_id == f"{client.username}@{fixture.domain}"


@pytest.mark.parametrize("mode", ["state_only", "configure_only"])
def test_sp3a_inter_vlan_mail_requires_measured_routing(mode):
    """A2 cannot use a gateway whose layer-3 support is unknown."""
    fixture = sp3a_fixture(2, BUILD, "acceptance")
    payload = json.loads(fixture.intent_json)
    for service in payload["sites"][0]["services"]:
        service["verification_mode"] = mode
    result = compose_enterprise_reference(
        EnterpriseIntent.model_validate(payload), packet_tracer_version=BUILD
    )
    assert not result.issues
    (gateway,) = (
        d for d in result.topology.devices if d.enterprise_role == "edge_router"
    )
    assert result.capabilities[gateway.model].layer3 is CapabilityStatus.SUPPORTED


@pytest.mark.parametrize("episode", [0, True, 4, "1"])
def test_sp3a_refuses_unknown_episode(episode):
    """Unknown selectors must never choose an unintended scenario."""
    with pytest.raises(ValueError, match="episode"):
        sp3a_fixture(episode, BUILD, "acceptance")


@pytest.mark.parametrize(
    "build, channel",
    [(BUILD, "file"), (BUILD, ""), ("", "http"), ("9.0.0", "http"), (BUILD, "http")],
)
def test_setup_authority_matches_only_sealed_p07_primitives(build, channel):
    """Tie each scoped operation to the recorded authenticated setup."""
    from test_sp3_native_records import _read

    from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
        packet_tracer_service_capabilities,
    )

    p07 = _read("p07")
    for key in (
        "freeA",
        "freeB",
        "addA",
        "addB",
        "smtp",
        "pop",
        "domain",
        "sender",
        "recipient",
        "a",
        "b",
    ):
        assert p07["setup"][key] is True
    env = p07["environment"]
    allowed = (
        build == env["build"]
        and channel == env["channel"]
        and env["authenticated_poll"]
    )
    records = packet_tracer_service_capabilities(
        build, mail_configuration_channel=channel
    )
    expected = CapabilityStatus.SUPPORTED if allowed else CapabilityStatus.UNKNOWN
    for name in ("Server-PT:smtp", "Server-PT:pop3"):
        server = records[name]
        assert server.application_support is server.direct_readback_support is expected
        assert server.behavioral_verification_support is CapabilityStatus.UNKNOWN
    for key in ("PC-PT:configure_email_client", "PC-PT:email_client_state"):
        record = records[key]
        assert record.support is expected
        if allowed:
            assert record.build == build and record.transport == channel
            assert record.executed_sha == p07["opening"]["source_sha"]
            assert record.run_id == p07["opening"]["attempt_id"]
    for op in (
        "PC-PT:send_mail_message",
        "PC-PT:smtp_send",
        "Server-PT:smtp_delivered",
        "PC-PT:pop3_retrieve",
        "PC-PT:email_end_to_end",
    ):
        assert records[op].support is CapabilityStatus.UNKNOWN
