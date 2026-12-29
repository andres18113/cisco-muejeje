"""Use cases: aplicar STP y port-security a un switch en PT."""

from __future__ import annotations

from collections.abc import Callable

from ...domain.models.switch_security import PortSecurityConfig, STPConfig
from ...domain.rules.switch_security_rules import (
    validate_port_security,
    validate_port_security_against_topology,
    validate_stp,
    validate_stp_against_topology,
)
from .classic_topology import check_topology


def _run(
    cfg,
    static_validate,
    topo_validate,
    render,
    device,
    query_pt_topology,
    bridge_send,
    dry_run,
) -> dict:
    res = static_validate(cfg)
    errors = list(res.errors)
    warnings = list(res.warnings)
    topology = check_topology(
        query_pt_topology, lambda devices: topo_validate(cfg, devices), device
    )
    errors.extend(topology.errors)
    warnings.extend(topology.warnings)
    cli_lines, js_call = render(cfg)
    sent = False
    if not errors and not dry_run and bridge_send is not None:
        sent = bool(bridge_send(js_call))
    return {
        "valid": len(errors) == 0,
        "errors": [e.to_dict() for e in errors],
        "warnings": [w.to_dict() for w in warnings],
        "cli_lines": cli_lines,
        "js_payload": js_call,
        "sent": sent,
        "dry_run": dry_run,
    }


def apply_stp_uc(
    cfg: STPConfig,
    query_pt_topology: Callable | None = None,
    bridge_send: Callable | None = None,
    dry_run: bool = False,
    *,
    render: Callable[[STPConfig], tuple[list[str], str]],
) -> dict:
    """Validate and optionally submit spanning tree settings."""
    return _run(
        cfg,
        validate_stp,
        validate_stp_against_topology,
        render,
        cfg.switch,
        query_pt_topology,
        bridge_send,
        dry_run,
    )


def apply_port_security_uc(
    cfg: PortSecurityConfig,
    query_pt_topology: Callable | None = None,
    bridge_send: Callable | None = None,
    dry_run: bool = False,
    *,
    render: Callable[[PortSecurityConfig], tuple[list[str], str]],
) -> dict:
    """Validate and optionally submit port security settings."""
    return _run(
        cfg,
        validate_port_security,
        validate_port_security_against_topology,
        render,
        cfg.switch,
        query_pt_topology,
        bridge_send,
        dry_run,
    )
