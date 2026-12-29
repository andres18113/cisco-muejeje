"""Render classic IOS previews and single-line Packet Tracer commands."""

from ...domain.models.acls import ACLBinding, ACLPlan
from ...domain.models.hardening import HardeningConfig
from ...domain.models.interface_tuning import InterfaceTuning
from ...domain.models.nat import NATConfig
from ...domain.models.switch_security import PortSecurityConfig, STPConfig
from ...domain.models.vlans import VLANPlan
from ...shared.ios_config import build_configure_ios_call
from .acl_cli_generator import (
    build_configure_payload,
    build_remove_payload,
    generate_acl_binding_cli,
    generate_acl_cli,
)
from .hardening_cli_generator import (
    build_hardening_js_call,
    build_hardening_payload,
    generate_hardening_cli,
)
from .interface_tuning_cli_generator import (
    build_interface_tuning_payload,
    generate_interface_tuning_cli,
)
from .nat_cli_generator import (
    build_nat_configure_payload,
    build_nat_js_call,
    build_nat_remove_payload,
    generate_nat_body_cli,
    generate_nat_interface_cli,
)
from .switch_security_cli_generator import (
    build_port_security_payload,
    build_stp_payload,
    build_switch_js_call,
    generate_port_security_cli,
    generate_stp_cli,
)
from .vlan_cli_generator import (
    build_router_subinterface_payload,
    build_switch_vlan_payload,
    build_vlan_js_call,
    generate_router_subinterface_cli,
    generate_switch_vlan_cli,
)


def render_acl(plan: ACLPlan, binding: ACLBinding | None) -> tuple[list[str], str]:
    """Include the same binding in the preview and in the command."""
    lines = generate_acl_cli(plan)
    if binding is not None:
        lines.extend(generate_acl_binding_cli(binding))
    return lines, build_configure_ios_call(
        plan.router, build_configure_payload(plan, binding)
    )


def render_removal(router: str, name: str, interface: str, direction: str) -> str:
    """Encode one ACL removal command."""
    payload = build_remove_payload(router, name, interface, direction)
    return build_configure_ios_call(router, payload)


def render_tuning(cfg: InterfaceTuning) -> tuple[list[str], str]:
    """Encode interface tuning with the common IOS serializer."""
    return generate_interface_tuning_cli(cfg), build_configure_ios_call(
        cfg.router, build_interface_tuning_payload(cfg)
    )


def render_nat(config: NATConfig) -> tuple[list[str], str]:
    """Keep the interface commands before the NAT rules."""
    lines = generate_nat_interface_cli(config)
    lines.extend(generate_nat_body_cli(config))
    return lines, build_nat_js_call(config.router, build_nat_configure_payload(config))


def render_nat_removal(
    router: str,
    mode: str,
    inside_interface: str,
    outside_interface: str,
    acl_number: str,
    pool_name: str,
    static_mappings: list[dict] | None,
) -> str:
    """Encode the selected NAT rules and interfaces for removal."""
    payload = build_nat_remove_payload(
        router,
        mode,
        inside_interface,
        outside_interface,
        acl_number,
        pool_name,
        static_mappings,
    )
    return build_nat_js_call(router, payload)


def render_hardening(cfg: HardeningConfig) -> tuple[list[str], str]:
    """Encode a device hardening preview and command."""
    return generate_hardening_cli(cfg), build_hardening_js_call(
        cfg.device, build_hardening_payload(cfg)
    )


def render_stp(cfg: STPConfig) -> tuple[list[str], str]:
    """Encode spanning tree settings for one switch."""
    return generate_stp_cli(cfg), build_switch_js_call(
        cfg.switch, build_stp_payload(cfg)
    )


def render_port_security(cfg: PortSecurityConfig) -> tuple[list[str], str]:
    """Encode switch port security settings."""
    return generate_port_security_cli(cfg), build_switch_js_call(
        cfg.switch, build_port_security_payload(cfg)
    )


def render_switch_vlan(plan: VLANPlan, supports_encap: bool) -> tuple[list[str], str]:
    """Use the observed encapsulation support for both the preview and command."""
    args = plan.vlans, plan.access_ports, plan.trunks, supports_encap
    return generate_switch_vlan_cli(*args), build_vlan_js_call(
        plan.switch, build_switch_vlan_payload(*args)
    )


def render_router_subinterfaces(plan: VLANPlan) -> tuple[list[str], str]:
    """Apply matching router encapsulation on the planned subinterfaces."""
    return generate_router_subinterface_cli(plan.subinterfaces), build_vlan_js_call(
        plan.router, build_router_subinterface_payload(plan.subinterfaces)
    )
