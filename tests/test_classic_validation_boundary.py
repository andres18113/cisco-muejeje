"""Classic topology checks must fail before a bridge effect."""

import json
from functools import partial

import pytest

from packet_tracer_mcp.application.use_cases.apply_acl import (
    apply_acl_uc,
    build_acl_plan,
)
from packet_tracer_mcp.application.use_cases.apply_interface_tuning import (
    apply_interface_tuning_uc,
)
from packet_tracer_mcp.domain.catalog import templates
from packet_tracer_mcp.domain.models.interface_tuning import InterfaceTuning
from packet_tracer_mcp.domain.models.requests import TopologyRequest
from packet_tracer_mcp.domain.services.orchestrator import plan_from_request
from packet_tracer_mcp.infrastructure.generator.classic_ios import (
    render_acl,
    render_hardening,
    render_nat,
    render_port_security,
    render_router_subinterfaces,
    render_stp,
    render_switch_vlan,
    render_tuning,
)
from packet_tracer_mcp.infrastructure.generator.vlan_cli_generator import (
    switch_supports_encap,
)
from packet_tracer_mcp.shared.enums import TopologyTemplate


@pytest.mark.parametrize("family", ["acl", "tuning"])
@pytest.mark.parametrize("fault", ["unavailable", "malformed", "valid"])
@pytest.mark.parametrize("preview", [False, True])
def test_topology_check_controls_dispatch(family, fault, preview):
    """A supplied query must succeed, with no exception detail in the reply."""
    sent = []

    def query():
        if fault == "unavailable":
            raise RuntimeError("private-bridge-detail")
        if fault == "malformed":
            return [None]
        return [
            {"name": "R1", "model": "2911", "ports": [{"name": "GigabitEthernet0/0"}]}
        ]

    def send(script):
        sent.append(script)
        return True

    if family == "acl":
        plan = build_acl_plan(
            "R1",
            "101",
            "extended",
            [{"action": "permit", "source": "any", "destination": "any"}],
        )
        result = apply_acl_uc(
            plan,
            render=render_acl,
            query_pt_topology=query,
            bridge_send=send,
            dry_run=preview,
        )
    else:
        cfg = InterfaceTuning(router="R1", interface="GigabitEthernet0/0", ospf_cost=7)
        result = apply_interface_tuning_uc(
            cfg,
            render=render_tuning,
            query_pt_topology=query,
            bridge_send=send,
            dry_run=preview,
        )
    assert result["valid"] is (fault == "valid")
    assert result["sent"] is (fault == "valid" and not preview)
    assert sent == ([result["js_payload"]] if result["sent"] else [])
    assert result["cli_lines"]
    assert "private-bridge-detail" not in json.dumps(result)
    if fault != "valid":
        assert result["errors"][0]["error_code"] == "VALIDATION_ERROR"


def test_missing_template_refuses_plan(monkeypatch):
    """A catalog failure cannot authorize a generic two-router plan."""
    monkeypatch.delitem(templates.TEMPLATES, TopologyTemplate.STAR)
    with pytest.raises(ValueError, match="Topology template unavailable"):
        plan_from_request(TopologyRequest(template=TopologyTemplate.STAR))


def test_star_clamp_preserves_request():
    """Only one router belongs in STAR even with the two-router default."""
    request = TopologyRequest(template=TopologyTemplate.STAR)
    plan, validation = plan_from_request(request)
    assert validation.is_valid
    assert sum(d.category == "router" for d in plan.devices) == 1
    assert request.routers == 2


@pytest.mark.parametrize("family", ["nat", "hardening", "stp", "port_security", "vlan"])
@pytest.mark.parametrize("fault", ["lost", "malformed"])
def test_other_classic_actions_refuse_a_lost_topology_query(family, fault):
    """A formerly optional check becomes mandatory once supplied."""
    from packet_tracer_mcp.application.use_cases.apply_hardening import (
        apply_hardening_uc,
        build_hardening_config,
    )
    from packet_tracer_mcp.application.use_cases.apply_nat import (
        apply_nat_uc,
        build_nat_config,
    )
    from packet_tracer_mcp.application.use_cases.apply_switch_security import (
        apply_port_security_uc,
        apply_stp_uc,
    )
    from packet_tracer_mcp.application.use_cases.apply_vlan import (
        apply_vlan_uc,
        build_vlan_plan,
    )
    from packet_tracer_mcp.domain.models.switch_security import (
        PortSecurityConfig,
        STPConfig,
    )

    action, cfg = {
        "nat": (
            partial(apply_nat_uc, render=render_nat),
            build_nat_config(
                "R1",
                "static",
                "GigabitEthernet0/0",
                "GigabitEthernet0/1",
                static_mappings=[
                    dict(inside_local="192.168.1.10", inside_global="203.0.113.1")
                ],
            ),
        ),
        "hardening": (
            partial(apply_hardening_uc, render=render_hardening),
            build_hardening_config(device="R1", hostname="R1"),
        ),
        "stp": (
            partial(apply_stp_uc, render=render_stp),
            STPConfig(switch="SW1", root_primary_vlans=[10]),
        ),
        "port_security": (
            partial(apply_port_security_uc, render=render_port_security),
            PortSecurityConfig(switch="SW1", port="FastEthernet0/1", max_mac=2),
        ),
        "vlan": (
            partial(
                apply_vlan_uc,
                switch_supports_encap=switch_supports_encap,
                render_switch=render_switch_vlan,
                render_router=render_router_subinterfaces,
            ),
            build_vlan_plan(switch="SW1", vlans=[{"vlan_id": 10, "name": "V10"}]),
        ),
    }[family]
    assert action(cfg, dry_run=True)["valid"]
    sent = []

    def unavailable():
        if fault == "malformed":
            return [None]
        raise TimeoutError("private-bridge-detail")

    result = action(
        cfg, query_pt_topology=unavailable, bridge_send=lambda s: sent.append(s) or True
    )
    assert not sent
    assert not result["valid"] and not result["sent"]
    assert result["errors"][0]["error_code"] == "VALIDATION_ERROR"
    assert "private-bridge-detail" not in json.dumps(result)


@pytest.mark.parametrize("remove", [False, True])
@pytest.mark.parametrize("state", ["failed", "late", "http", "file"])
def test_registered_netflow_requires_the_validated_channel(remove, state, monkeypatch):
    """Late connection never replaces a topology check, including on removal."""
    import inspect

    from mcp.server.fastmcp import FastMCP

    from packet_tracer_mcp.adapters.mcp.tool_registry import register_tools

    mcp = FastMCP("netflow-test")
    register_tools(mcp)
    handler = mcp._tool_manager.get_tool("pt_apply_netflow").fn
    calls = []
    channel = "" if state == "late" else "http" if state == "failed" else state

    def send(script, timeout, channel=None):
        calls.append(channel)
        return None

    def devices(*args, **kwargs):
        calls.append(kwargs.get("channel"))
        if state == "failed":
            raise RuntimeError("private-bridge-detail")
        return [{"name": "R1"}]

    overrides = {
        "_pick_channel": lambda: channel,
        "_live_devices": devices,
        "_bridge_send_and_wait": send,
        "_check_bridge": lambda: None,
    }
    assert overrides.keys() <= inspect.getclosurevars(handler).nonlocals.keys()
    for name, cell in zip(
        handler.__code__.co_freevars, handler.__closure__, strict=True
    ):
        if name in overrides:
            monkeypatch.setattr(cell, "cell_contents", overrides[name])
    reply = handler(
        device="R1", name="Probe", destination_ip="192.0.2.1", remove=remove
    )
    assert "private-bridge-detail" not in reply
    if state == "failed":
        assert calls == [channel]
        assert json.loads(reply)["valid"] is False
    elif state == "late":
        assert not calls
    else:
        assert calls == [channel, channel]
