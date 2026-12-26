"""Offline SP-4 acceptance fixtures must bind every PC to the deployed servers."""

import json

import pytest

from packet_tracer_mcp.adapters.cli.sp4_fixtures import sp4_fixture
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureStaticRoute,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import SetHttpContent

BUILD = "9.0.1.0858"


@pytest.mark.parametrize("episode", [1, 2])
def test_public_sp4_fixture(episode):
    """The default product plans select every static PC and the exact web modes."""
    fixture = sp4_fixture(episode, BUILD, "acceptance")
    contract = fixture.contract
    assert contract.device_capability_catalog is None
    assert contract.device_capability_evidence == ()
    devices = {d.name: d for d in contract.topology.devices}
    endpoints = {
        a.device_name: a
        for a in contract.configuration_plan.actions
        if isinstance(a, SetEndpointStaticAddress)
    }
    assert set(fixture.clients) == {
        name for name, device in devices.items() if device.enterprise_role == "user_pc"
    }
    dns = endpoints[fixture.dns_host]
    assert all(endpoints[name].dns_server == dns.ipv4 for name in fixture.clients)
    if episode == 1:
        assert len(fixture.clients) == 2
        assert len({d.site_id for d in devices.values() if d.site_id}) == 1
        segments = {endpoints[name].segment_id for name in fixture.clients}
        assert len(segments) == 2
        assert dns.segment_id in segments
        modes = {"http": {"http"}, "https": {"https"}, "both": {"http", "https"}}
    else:
        assert len(fixture.clients) == 3
        assert {devices[name].site_id for name in fixture.clients} == {
            "hq",
            "br1",
            "br2",
        }
        assert any(
            isinstance(a, ConfigureStaticRoute)
            for a in contract.configuration_plan.actions
        )
        modes = {"https": {"https"}}
    assert fixture.web_hosts.keys() == modes.keys()
    by_id = {d.id: d.name for d in devices.values()}
    assert {
        b.semantic_device_id: b.deployed_name for b in contract.manifest.bindings
    } == by_id
    expected = {(fixture.dns_host, "dns")}
    for mode, name in fixture.web_hosts.items():
        assert endpoints[name].segment_id == dns.segment_id
        expected.update((name, protocol) for protocol in modes[mode])
    services = contract.service_plan.services
    assert {(s.host_device_name, s.service_type.value) for s in services} == expected
    for service in services:
        assert by_id[service.host_device_id] == service.host_device_name
        assert service.address == endpoints[service.host_device_name].ipv4
        assert {by_id[c] for c in service.client_device_ids} == set(fixture.clients)

    payload = json.loads(contract.intent_json)["sites"][0]["services"]
    resolver, *web = payload
    assert resolver["nslookup"] is True
    records = {r["hostname"]: r["address"] for r in resolver["dns_records"]}
    assert len(records) == len(modes)
    for requirement in web:
        assert requirement["verify_by_name"] is True
        assert records[requirement["hostname"]] == requirement["address"]
    pages = [a for a in contract.service_plan.actions if isinstance(a, SetHttpContent)]
    assert len(pages) == len(modes)
    assert len({page.content for page in pages}) == len(modes)


@pytest.mark.parametrize("episode", [0, True, 3, "1"])
def test_unknown_episode_refused(episode):
    """Never silently select another fixture for an unregistered episode."""
    with pytest.raises(ValueError, match="episode"):
        sp4_fixture(episode, BUILD, "acceptance")


@pytest.mark.parametrize("episode", [1, 2])
def test_fixture_public_admission(tmp_path, episode):
    """Default catalogs admit both episodes on the measured file channel."""
    from test_sp1_routed_admission import _run

    fixture = sp4_fixture(episode, BUILD, "acceptance")
    result, _, config, _ = _run(
        tmp_path, json.loads(fixture.contract.intent_json), channel="file"
    )
    assert not result.admission.refusals, result.admission.refusals
    assert config.applied


@pytest.mark.parametrize("episode", [1, 2])
def test_exact_registered_stage(episode):
    """A frozen stage must agree with the real E4 devices, ports and cables."""
    from packet_tracer_mcp.adapters.cli.service_qualification import fixture_plans
    from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
        stage_definition,
    )

    stage = stage_definition(f"SP4-E{episode}")
    assert stage is not None
    for run in ("acceptance", "another"):
        fixture = sp4_fixture(episode, BUILD, run)
        topology = fixture.contract.topology
        assert stage.selected_clients == fixture.clients
        assert {(x.name, x.model) for x in topology.devices} == {
            (x.name, x.model) for x in stage.fixtures
        }
        assert {
            (link.device_a, link.port_a, link.device_b, link.port_b, link.cable)
            for link in topology.links
        } == {
            (link.device_a, link.port_a, link.device_b, link.port_b, link.cable)
            for link in stage.links
        }
        devices, links = fixture_plans(stage)
        assert len(devices) == len(stage.fixtures) and len(links) == len(stage.links)
