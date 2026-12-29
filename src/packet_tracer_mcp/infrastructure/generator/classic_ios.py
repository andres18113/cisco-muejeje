"""Render classic IOS previews and single-line Packet Tracer commands."""

from ...domain.models.acls import ACLBinding, ACLPlan
from ...domain.models.interface_tuning import InterfaceTuning
from ...shared.ios_config import build_configure_ios_call
from .acl_cli_generator import (
    build_configure_payload,
    build_remove_payload,
    generate_acl_binding_cli,
    generate_acl_cli,
)
from .interface_tuning_cli_generator import (
    build_interface_tuning_payload,
    generate_interface_tuning_cli,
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
