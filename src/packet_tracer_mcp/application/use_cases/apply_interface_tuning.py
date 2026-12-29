"""Use case: aplicar ajuste fino de interfaz a un router en PT."""

from __future__ import annotations

from collections.abc import Callable

from ...domain.models.interface_tuning import InterfaceTuning
from ...domain.rules.interface_tuning_rules import (
    validate_interface_tuning,
    validate_interface_tuning_against_topology,
)
from .classic_topology import check_topology


def apply_interface_tuning_uc(
    cfg: InterfaceTuning,
    query_pt_topology: Callable[[], list[dict]] | None = None,
    bridge_send: Callable[[str], bool] | None = None,
    dry_run: bool = False,
    *,
    render: Callable[[InterfaceTuning], tuple[list[str], str]],
) -> dict:
    """Validate before dispatch and keep the preview available on refusal."""
    res = validate_interface_tuning(cfg)
    errors = list(res.errors)
    warnings = list(res.warnings)
    topology = check_topology(
        query_pt_topology,
        lambda devices: validate_interface_tuning_against_topology(cfg, devices),
        cfg.router,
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
