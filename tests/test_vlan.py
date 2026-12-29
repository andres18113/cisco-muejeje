"""Tests de VLAN / trunk / inter-VLAN (router-on-a-stick)."""

from packet_tracer_mcp.domain.models.requests import TopologyRequest
from packet_tracer_mcp.domain.models.vlans import VLANConfig, VLANPlan
from packet_tracer_mcp.domain.rules.vlan_rules import (
    validate_vlan_against_topology,
    validate_vlan_plan,
)
from packet_tracer_mcp.domain.services.orchestrator import plan_from_request
from packet_tracer_mcp.infrastructure.generator.classic_ios import (
    render_router_subinterfaces,
    render_switch_vlan,
)
from packet_tracer_mcp.infrastructure.generator.cli_config_generator import (
    generate_all_configs,
)
from packet_tracer_mcp.infrastructure.generator.vlan_cli_generator import (
    switch_supports_encap,
)
from packet_tracer_mcp.shared.enums import TopologyTemplate


def _roas_plan(vlans=3, pcs=6, dhcp=True):
    req = TopologyRequest(
        template=TopologyTemplate.ROUTER_ON_A_STICK,
        routers=1,
        switches_per_router=1,
        pcs_per_lan=pcs,
        vlans=vlans,
        dhcp=dhcp,
    )
    return plan_from_request(req)


class TestRouterOnAStickBuild:
    """Check router-on-a-stick planning and generated commands."""

    def test_vlans_and_subinterfaces_created(self):
        """Assign access ports and a subinterface to each VLAN."""
        plan, result = _roas_plan(vlans=3, pcs=6)
        assert not result.errors
        assert [v.vlan_id for v in plan.vlans] == [10, 20, 30]
        assert len(plan.subinterfaces) == 3
        # un trunk en el switch
        assert len(plan.trunks) == 1
        # cada PC tiene una VLAN asignada
        pcs = [d for d in plan.devices if d.category == "pc"]
        assert all(pc.vlan in (10, 20, 30) for pc in pcs)
        # cada PC tiene un puerto access
        assert len(plan.access_ports) == len(pcs)

    def test_distinct_subnet_per_vlan(self):
        """Allocate separate layer-three networks."""
        plan, _ = _roas_plan(vlans=3, pcs=6)
        subnets = {v.subnet for v in plan.vlans}
        assert len(subnets) == 3
        # subinterface IPs viven en router.interfaces con key ".N"
        router = next(d for d in plan.devices if d.category == "router")
        sub_keys = [k for k in router.interfaces if "." in k]
        assert len(sub_keys) == 3

    def test_switch_and_router_cli(self):
        """Configure the switch trunk and router subinterfaces together."""
        plan, _ = _roas_plan(vlans=2, pcs=4)
        configs = generate_all_configs(plan)
        router_cfg = next(c for n, c in configs.items() if n.startswith("R"))
        switch_cfg = next(c for n, c in configs.items() if n.startswith("SW"))
        # switch
        assert "vlan 10" in switch_cfg
        assert "switchport access vlan 10" in switch_cfg
        assert "switchport mode trunk" in switch_cfg
        # router subinterfaces
        assert "interface GigabitEthernet0/0.10" in router_cfg
        assert "encapsulation dot1Q 10" in router_cfg

    def test_2960_no_trunk_encapsulation(self):
        """Omit encapsulation on a switch with fixed trunk framing."""
        # 2960-24TT es dot1q-only: NO debe emitir "switchport trunk encapsulation"
        plan, _ = _roas_plan(vlans=2, pcs=4)
        configs = generate_all_configs(plan)
        switch_cfg = next(c for n, c in configs.items() if n.startswith("SW"))
        assert "switchport trunk encapsulation" not in switch_cfg

    def test_3560_emits_trunk_encapsulation(self):
        """Set explicit encapsulation on a multilayer switch."""
        req = TopologyRequest(
            template=TopologyTemplate.ROUTER_ON_A_STICK,
            routers=1,
            switches_per_router=1,
            pcs_per_lan=4,
            vlans=2,
            switch_model="3560-24PS",
        )
        plan, _ = plan_from_request(req)
        configs = generate_all_configs(plan)
        switch_cfg = next(c for n, c in configs.items() if n.startswith("SW"))
        assert "switchport trunk encapsulation dot1q" in switch_cfg


class TestVLANPlanValidation:
    """Check static and inventory validation."""

    def test_invalid_vlan_id_rejected(self):
        """Reject an unsupported identifier."""
        vp = VLANPlan(switch="SW1", vlans=[VLANConfig(vlan_id=5000)])
        result = validate_vlan_plan(vp)
        assert not result.is_valid

    def test_duplicate_vlan_id_rejected(self):
        """Reject duplicate identifiers."""
        vp = VLANPlan(
            switch="SW1", vlans=[VLANConfig(vlan_id=10), VLANConfig(vlan_id=10)]
        )
        result = validate_vlan_plan(vp)
        assert not result.is_valid

    def test_topology_switch_not_found(self):
        """Require the selected switch in the inventory."""
        vp = VLANPlan(switch="NOPE", vlans=[VLANConfig(vlan_id=10)])
        result = validate_vlan_against_topology(
            vp, [{"name": "SW1", "model": "2960-24TT"}]
        )
        assert not result.is_valid


class TestApplyVlanUseCase:
    """Check VLAN previews."""

    def test_dry_run_builds_payload_without_sending(self):
        """Prepare commands without a transport effect."""
        from packet_tracer_mcp.application.use_cases.apply_vlan import (
            apply_vlan_uc,
            build_vlan_plan,
        )

        plan = build_vlan_plan(
            switch="SW1",
            vlans=[{"vlan_id": 10, "name": "V10"}],
            access_ports=[{"switch": "SW1", "port": "FastEthernet0/1", "vlan_id": 10}],
            trunks=[{"switch": "SW1", "port": "GigabitEthernet0/1"}],
        )
        result = apply_vlan_uc(
            plan=plan,
            switch_supports_encap=switch_supports_encap,
            render_switch=render_switch_vlan,
            render_router=render_router_subinterfaces,
            dry_run=True,
        )
        assert result["valid"]
        assert not result["sent"]
        assert 'configureIosDevice("SW1"' in result["js_payload"]

    def test_js_payload_is_single_line(self):
        """Keep the serialized command on one line."""
        from packet_tracer_mcp.application.use_cases.apply_vlan import (
            apply_vlan_uc,
            build_vlan_plan,
        )

        plan = build_vlan_plan(
            router="R1",
            subinterfaces=[
                {
                    "router": "R1",
                    "parent_port": "GigabitEthernet0/0",
                    "vlan_id": 10,
                    "ip_cidr": "192.168.10.1/24",
                }
            ],
        )
        result = apply_vlan_uc(
            plan=plan,
            switch_supports_encap=switch_supports_encap,
            render_switch=render_switch_vlan,
            render_router=render_router_subinterfaces,
            dry_run=True,
        )
        # crítico: ningún \n real en el payload JS, pero sí \\n escapado
        assert "\n" not in result["js_payload"]
        assert "\\n" in result["js_payload"]
        assert "encapsulation dot1Q 10" in "\n".join(result["cli_lines"])
