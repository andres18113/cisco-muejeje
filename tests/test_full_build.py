"""Exercise full builds, project export and both deployment branches offline."""

import json
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp import generation_tools
from packet_tracer_mcp.adapters.mcp.planning_tools import register_planning_tools
from packet_tracer_mcp.adapters.mcp.project_tools import register_project_tools
from packet_tracer_mcp.application.dto.requests import PlanTopologyDTO
from packet_tracer_mcp.application.use_cases.full_build import full_build
from packet_tracer_mcp.infrastructure.generator.cli_config_generator import (
    generate_all_configs,
)
from packet_tracer_mcp.infrastructure.generator.ptbuilder_generator import (
    generate_full_script,
)


class TestFullBuild:
    """Check deterministic builds through the application boundary."""

    def test_basic_2_routers(self):
        """Render the script, CLI and explanations for a static two-router LAN."""
        dto = PlanTopologyDTO(routers=2, pcs_per_lan=2, dhcp=True, routing="static")
        result = full_build(
            dto, render_script=generate_full_script, render_configs=generate_all_configs
        )
        assert result.is_valid
        assert len(result.errors) == 0
        assert len(result.explanation) > 0
        assert "lwAddDevice" in result.script
        assert len(result.configs) >= 2  # at least 2 routers

    def test_3_routers_wan(self):
        """Include the WAN connection when requested."""
        dto = PlanTopologyDTO(routers=3, pcs_per_lan=3, has_wan=True, dhcp=True)
        result = full_build(
            dto, render_script=generate_full_script, render_configs=generate_all_configs
        )
        assert result.is_valid
        assert "WAN" in result.script or "Cloud" in result.script

    def test_ospf_routing(self):
        """Render OSPF in at least one router configuration."""
        dto = PlanTopologyDTO(routers=3, pcs_per_lan=2, routing="ospf")
        result = full_build(
            dto, render_script=generate_full_script, render_configs=generate_all_configs
        )
        assert result.is_valid
        # OSPF config should appear
        any_ospf = any("router ospf" in cfg for cfg in result.configs.values())
        assert any_ospf

    def test_single_router(self):
        """Support a single-router plan."""
        dto = PlanTopologyDTO(routers=1, pcs_per_lan=5)
        result = full_build(
            dto, render_script=generate_full_script, render_configs=generate_all_configs
        )
        assert result.is_valid

    def test_no_dhcp(self):
        """Leave DHCP pools out of static host configurations."""
        dto = PlanTopologyDTO(routers=2, pcs_per_lan=2, dhcp=False)
        result = full_build(
            dto, render_script=generate_full_script, render_configs=generate_all_configs
        )
        assert result.is_valid
        # No DHCP pools expected
        assert "ip dhcp pool" not in result.script

    def test_with_servers(self):
        """Retain server endpoints during planning."""
        dto = PlanTopologyDTO(routers=2, pcs_per_lan=2, servers=2)
        result = full_build(
            dto, render_script=generate_full_script, render_configs=generate_all_configs
        )
        assert result.is_valid

    def test_estimation_fields(self):
        """Return a nonempty estimate alongside generated artifacts."""
        dto = PlanTopologyDTO(routers=2, pcs_per_lan=2)
        result = full_build(
            dto, render_script=generate_full_script, render_configs=generate_all_configs
        )
        assert "devices_to_create" in result.estimation
        assert "links_to_create" in result.estimation
        assert result.estimation["devices_to_create"] > 0


@pytest.fixture
def tools(tmp_path, monkeypatch):
    """Use the real tool schemas and exporters with a disposable project root."""
    monkeypatch.chdir(tmp_path)
    mcp = FastMCP("build")
    calls = Mock()
    calls.pick.return_value = "http"
    calls.live.return_value = "synthetic deployment"
    monkeypatch.setattr(generation_tools, "prepare_deployment", calls.clipboard)
    register_planning_tools(mcp)
    generation_tools.register_generation_tools(
        mcp, pick_channel=calls.pick, live_deploy=calls.live
    )
    register_project_tools(mcp)

    def call(name, **arguments):
        return mcp._tool_manager.get_tool(name).fn(**arguments)

    return call, calls


@pytest.mark.parametrize("channel", ["http", "file"])
def test_deploy_branches_on_live_channel(tools, channel, tmp_path):
    """Select once and submit the complete plan before exporting any files."""
    call, calls = tools
    calls.pick.return_value = channel
    plan = call("pt_plan_topology", laptops_per_lan=1, ospf_process_id=12)
    project = tmp_path / "projects/build_2r_3pc"

    def live(payload):
        assert not project.exists()
        assert json.loads(payload) == json.loads(plan)
        return "synthetic deployment"

    calls.live.side_effect = live
    report = call("pt_full_build", laptops_per_lan=1, ospf_process_id=12)
    assert [item[0] for item in calls.mock_calls] == ["pick", "live"]
    assert "synthetic deployment" in report
    assert "SCRIPT COPIADO AL PORTAPAPELES" not in report
    assert (project / "plan.json").read_text(encoding="utf-8") == plan
    assert (project / "topology.js").read_text(encoding="utf-8") == call(
        "pt_generate_script", plan_json=plan, include_configs=False
    )
    assert (project / "full_build.js").read_text(encoding="utf-8") == call(
        "pt_generate_script", plan_json=plan
    )


@pytest.mark.parametrize("copied", [True, False])
def test_clipboard_is_the_fallback_not_the_default(tools, copied):
    """Only a disconnected request may reach the manual deployment executor."""
    call, calls = tools
    calls.pick.return_value = ""
    calls.clipboard.return_value = {
        "clipboard": copied,
        "project_dir": "local",
        "instructions": "manual directions",
    }
    report = call("pt_full_build")
    assert [item[0] for item in calls.mock_calls] == ["pick", "clipboard"]
    assert ("SCRIPT COPIADO AL PORTAPAPELES" in report) is copied
    assert "manual directions" in report


def test_preview_and_explicit_export_share_the_planned_artifacts(tools, tmp_path):
    """Render a VLAN topology without deployment and reopen its explicit export."""
    call, calls = tools
    options = dict(routers=1, template="router_on_a_stick", vlans=3, pcs_per_lan=6)
    plan = call("pt_plan_topology", **options)
    report = call("pt_full_build", deploy=False, **options)
    assert report.endswith(plan)
    assert call("pt_generate_script", plan_json=plan) in report
    assert "encapsulation dot1Q 10" in call("pt_generate_configs", plan_json=plan)
    assert not (tmp_path / "projects").exists()

    call("pt_export", plan_json=plan, project_name="lan", output_dir="saved")
    assert call("pt_load_project", project_name="lan", output_dir="saved") == plan
    assert (
        json.loads(call("pt_list_projects", output_dir="saved"))[0]["project_name"]
        == "lan"
    )
    assert not calls.mock_calls


def test_a_lost_deployment_response_cannot_trigger_manual_fallback(tools, tmp_path):
    """Stop after an uncertain deployment without resubmitting or copying a script."""
    call, calls = tools
    calls.live.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        call("pt_full_build")
    assert [item[0] for item in calls.mock_calls] == ["pick", "live"]
    assert not (tmp_path / "projects").exists()
