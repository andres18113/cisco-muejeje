"""Exercise the first-party link adapter with the three canonical WAN pairs."""

import pytest

from packet_tracer_mcp.domain.catalog.modules import HWIC_2T, NM_4A_S
from packet_tracer_mcp.domain.enterprise.models.link_performance import LinkMedia
from packet_tracer_mcp.domain.enterprise.scenarios.cp_scale_physical import (
    cp_scale_physical_design,
)
from tests.test_agent_tools import _call, _reply
from tests.test_agent_tools import tools as tools


def _wan_pairs():
    sites = cp_scale_physical_design().sites
    routers = {
        d.id: d.semantic_name
        for site in sites
        for d in site.devices
        if d.model == "2811"
    }
    return [
        (
            routers[link.source_device],
            link.source_port,
            routers[link.target_device],
            link.target_port,
        )
        for site in sites
        for link in site.links
        if link.media == LinkMedia.SERIAL
    ]


def _router(name):
    return dict(
        name=name, type=0, model="2811", x=0, y=0, ports=list(NM_4A_S.ports_added)
    )


@pytest.mark.parametrize("pair", _wan_pairs())
@pytest.mark.parametrize("cable", ["", "serial", "serial-dce"])
def test_serial_links_select_8106_without_orientation_claim(tools, pair, cable):
    """Use exact endpoints from the physical design and independent readback."""
    agent, server = tools
    a, port_a, b, port_b = pair
    before = dict(devices=[_router(a), _router(b)], links=[])
    if cable == "serial":
        ports = before["devices"][0]["ports"]
        ports[ports.index(port_a)] = port_a + "=192.0.2.1/255.255.255.252"
    reverse = dict(device_a=b, port_a=port_b, device_b=a, port_b=port_a)
    agent.dispatch.side_effect = [
        _reply(2, before),
        _reply(3, {"created": True}),
        _reply(4, dict(before, links=[reverse])),
    ]
    result = _call(server, "pt_add_link", *pair, cable)
    requests = [call.args[0] for call in agent.dispatch.call_args_list]
    assert [r.name for r in requests] == [
        "topology.observe",
        "link.create",
        "topology.observe",
    ]
    assert requests[1].args == dict(
        device_a=a, port_a=port_a, device_b=b, port_b=port_b, cable=8106
    )
    assert result["verified"] and "orientation" not in result


@pytest.mark.parametrize(
    "a,pa,b,pb,cable",
    [
        ("A", "Serial1/0", "A", "Serial1/1", ""),
        ("A", "Serial1/0", "B", "FastEthernet0/0", ""),
        ("A", "FastEthernet0/0", "B", "Serial1/0", "serial"),
        ("A", "Fa0", "B", "Gi0", "dce"),
        ("A", "Serial1/0", "B", "Serial1/1", "cross"),
        ("A", "Serial1/0", "B", "Serial1/1", "auto"),
        ("A", "Serial1/0", "B", "Serial1/1", "fiber"),
        ("A", "Serial1/0", "B", "Serial1/1", "straight"),
        ("A", "Serial1/0", "B", "Serial1/11", ""),
        ("A", "serial1/0", "B", "Serial1/1", ""),
        ("A", "Serial1/0 ", "B", "Serial1/1", ""),
    ],
)
def test_incompatible_serial_arguments_make_no_call(tools, a, pa, b, pb, cable):
    """Reject incompatible media, malformed names and explicit cable mismatches."""
    agent, server = tools
    result = _call(server, "pt_add_link", a, pa, b, pb, cable)
    assert result["outcome"] == "NOT_SUBMITTED" and not result["verified"]
    agent.dispatch.assert_not_called()


@pytest.mark.parametrize(
    "fault", ["missing", "duplicate", "foreign", "wrong_model", "busy", "unknown"]
)
def test_serial_must_exist_once_and_be_free_on_each_router(tools, fault):
    """A port in a different module catalog or an ambiguous read cannot authorize a write."""
    agent, server = tools
    a, b = _router("A"), _router("B")
    before = dict(devices=[a, b], links=[])
    if fault == "missing":
        b["ports"].remove("Serial1/1")
    elif fault == "duplicate":
        b["ports"].append("Serial1/1")
    elif fault == "foreign":
        before["devices"].append(_router("A"))
    elif fault == "wrong_model":
        a["model"] = "2911"
    elif fault == "busy":
        before["links"].append(
            dict(device_a="B", port_a="Serial1/2", device_b="A", port_b="Serial1/0")
        )
    else:
        b["model"] = "unknown"
    agent.dispatch.side_effect = [_reply(2, before)]
    result = _call(server, "pt_add_link", "A", "Serial1/0", "B", "Serial1/1", "serial")
    assert result["outcome"] == "NOT_SUBMITTED"
    assert agent.dispatch.call_count == 1
    assert agent.dispatch.call_args.args[0].name == "topology.observe"


def test_mixed_router_models_use_their_own_serial_names_without_retry(tools):
    """The 2911 HWIC can use a different port path from the 2811 NM."""
    agent, server = tools
    a = dict(_router("A"), model="2911", ports=list(HWIC_2T.ports_added))
    agent.dispatch.side_effect = [
        _reply(2, dict(devices=[a, _router("B")], links=[])),
        _reply(3, None, outcome="UNKNOWN"),
    ]
    result = _call(server, "pt_add_link", "A", "Serial0/0/0", "B", "Serial1/0")
    assert agent.dispatch.call_count == 2
    assert agent.dispatch.call_args.args[0].args["cable"] == 8106
    assert result["outcome"] == "UNKNOWN" and not result["verified"]


def test_alternate_catalog_module_uses_observed_port(tools):
    """An observed NM-8A/S port is not limited to the default NM-4A/S port list."""
    agent, server = tools
    a = _router("A")
    a["ports"].append("Serial1/7")
    agent.dispatch.side_effect = [
        _reply(2, dict(devices=[a, _router("B")], links=[])),
        _reply(3, None, outcome="UNKNOWN"),
    ]
    _call(server, "pt_add_link", "A", "Serial1/7", "B", "Serial1/1")
    assert agent.dispatch.call_args.args[0].args["cable"] == 8106


def test_unbound_serial_preflight_never_dispatches_a_write(tools):
    """A fresh snapshot must match its receipt's engine session."""
    agent, server = tools
    before = dict(devices=[_router("A"), _router("B")], links=[])
    agent.dispatch.side_effect = [_reply(2, before, session="e" * 32)]
    result = _call(server, "pt_add_link", "A", "Serial1/0", "B", "Serial1/1")
    assert result["code"] == "UNBOUND_OBSERVATION"
    assert agent.dispatch.call_count == 1


def test_router_ethernet_keeps_classic_crossover_inference(tools):
    """A router model alone must not select serial media."""
    agent, server = tools
    agent.dispatch.side_effect = [
        _reply(2, dict(devices=[_router("A"), _router("B")])),
        _reply(3, None, outcome="UNKNOWN"),
    ]
    _call(server, "pt_add_link", "A", "FastEthernet0/0", "B", "FastEthernet0/0")
    assert agent.dispatch.call_args.args[0].args["cable"] == 8101


@pytest.mark.parametrize(
    "bad_port",
    [
        "Serial1/0=192.0.2.1/30",
        "Serial1/0=0.0.0.0/255.255.255.0",
        "Serial1/0=192.0.2.1/0.0.0.3",
        "Serial1/0=192.0.2.1/255.0.255.0",
        "Serial1/0=192.0.2.01/255.255.255.0",
        "Serial1/0=192.0.2.1/255.255.255.0=extra",
        "Serial1/0=",
        "Serial1/0=192.0.2.1",
        "=192.0.2.1/255.255.255.0",
    ],
)
def test_serial_rejects_malformed_port_before_link_creation(tools, bad_port):
    """Do not submit a write whose port inventory would fail readback."""
    agent, server = tools
    a = _router("A")
    a["ports"] = (
        [bad_port] if bad_port.startswith("Serial") else ["Serial1/0", bad_port]
    )
    agent.dispatch.side_effect = [
        _reply(2, dict(devices=[a, _router("B")], links=[])),
        _reply(3, None, outcome="UNKNOWN"),
    ]
    result = _call(server, "pt_add_link", "A", "Serial1/0", "B", "Serial1/1")
    assert [call.args[0].name for call in agent.dispatch.call_args_list] == [
        "topology.observe"
    ]
    assert result["outcome"] == "NOT_SUBMITTED"
    assert result["code"] == "INVALID_PORT_BINDING"
