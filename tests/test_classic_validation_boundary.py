"""Classic topology checks must fail before a bridge effect."""

import json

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
    render_tuning,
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
