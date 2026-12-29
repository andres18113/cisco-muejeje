"""Tests de STP y port-security."""

from packet_tracer_mcp.application.use_cases.apply_switch_security import (
    apply_port_security_uc,
    apply_stp_uc,
)
from packet_tracer_mcp.domain.models.switch_security import (
    PortSecurityConfig,
    STPConfig,
)
from packet_tracer_mcp.domain.rules.switch_security_rules import (
    validate_port_security,
    validate_stp,
    validate_stp_against_topology,
)
from packet_tracer_mcp.infrastructure.generator.classic_ios import (
    render_port_security,
    render_stp,
)
from packet_tracer_mcp.infrastructure.generator.switch_security_cli_generator import (
    generate_port_security_cli,
    generate_stp_cli,
)


class TestSTP:
    """Check spanning tree configuration."""

    def test_invalid_priority_rejected(self):
        """Reject a priority outside the supported increments."""
        cfg = STPConfig(switch="SW1", priority={10: 5000})  # no múltiplo de 4096
        assert not validate_stp(cfg).is_valid

    def test_valid_priority_passes(self):
        """Accept a supported bridge priority."""
        cfg = STPConfig(switch="SW1", priority={10: 24576})
        assert validate_stp(cfg).is_valid

    def test_cli_generation(self):
        """Include mode, root and access port settings."""
        cfg = STPConfig(
            switch="SW1",
            mode="rapid-pvst",
            root_primary_vlans=[10],
            portfast_ports=["FastEthernet0/1"],
        )
        lines = generate_stp_cli(cfg)
        assert "spanning-tree mode rapid-pvst" in lines
        assert "spanning-tree vlan 10 root primary" in lines
        assert " spanning-tree portfast" in lines

    def test_switch_not_found(self):
        """Reject an absent target switch."""
        cfg = STPConfig(switch="NOPE")
        result = validate_stp_against_topology(
            cfg, [{"name": "SW1", "model": "2960-24TT"}]
        )
        assert not result.is_valid

    def test_dry_run_payload(self):
        """Preview a single command without sending it."""
        cfg = STPConfig(switch="SW1", root_primary_vlans=[10])
        result = apply_stp_uc(cfg, render=render_stp, dry_run=True)
        assert result["valid"]
        assert not result["sent"]
        assert "\n" not in result["js_payload"]
        assert 'configureIosDevice("SW1"' in result["js_payload"]


class TestPortSecurity:
    """Check port security configuration."""

    def test_invalid_max_rejected(self):
        """Reject an invalid address limit."""
        cfg = PortSecurityConfig(switch="SW1", port="Fa0/1", max_mac=0)
        assert not validate_port_security(cfg).is_valid

    def test_invalid_mac_rejected(self):
        """Reject a malformed static address."""
        cfg = PortSecurityConfig(switch="SW1", port="Fa0/1", static_macs=["xyz"])
        assert not validate_port_security(cfg).is_valid

    def test_cli_generation(self):
        """Include the address limit, violation policy and sticky learning."""
        cfg = PortSecurityConfig(
            switch="SW1",
            port="FastEthernet0/1",
            max_mac=2,
            violation="restrict",
            sticky=True,
        )
        lines = generate_port_security_cli(cfg)
        assert " switchport port-security maximum 2" in lines
        assert " switchport port-security violation restrict" in lines
        assert " switchport port-security mac-address sticky" in lines

    def test_dry_run_payload(self):
        """Keep line breaks encoded in the preview."""
        cfg = PortSecurityConfig(switch="SW1", port="FastEthernet0/1", max_mac=2)
        result = apply_port_security_uc(cfg, render=render_port_security, dry_run=True)
        assert result["valid"]
        assert "\\n" in result["js_payload"]
        assert "\n" not in result["js_payload"]
