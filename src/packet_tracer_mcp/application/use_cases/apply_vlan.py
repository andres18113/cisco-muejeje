"""Use case: aplicar VLAN / trunk / inter-VLAN a una topología activa de PT."""

from __future__ import annotations

from collections.abc import Callable

from ...domain.models.errors import ValidationResult
from ...domain.models.vlans import (
    AccessPortConfig,
    SubinterfaceConfig,
    TrunkConfig,
    VLANConfig,
    VLANPlan,
)
from ...domain.rules.vlan_rules import (
    validate_vlan_against_topology,
    validate_vlan_plan,
)
from .classic_topology import check_topology


def _coerce(cls, items):
    out = []
    for it in items or []:
        out.append(it if isinstance(it, cls) else cls(**it))
    return out


def build_vlan_plan(
    switch: str = "",
    router: str = "",
    vlans=None,
    access_ports=None,
    trunks=None,
    subinterfaces=None,
) -> VLANPlan:
    """Build the switch and router configuration from validated model inputs."""
    return VLANPlan(
        switch=switch,
        router=router,
        vlans=_coerce(VLANConfig, vlans),
        access_ports=_coerce(AccessPortConfig, access_ports),
        trunks=_coerce(TrunkConfig, trunks),
        subinterfaces=_coerce(SubinterfaceConfig, subinterfaces),
    )


def apply_vlan_uc(
    plan: VLANPlan,
    query_pt_topology: Callable[[], list[dict]] | None = None,
    bridge_send: Callable[[str], bool] | None = None,
    dry_run: bool = False,
    switch_model: str = "",
    *,
    switch_supports_encap: Callable[[str], bool],
    render_switch: Callable[[VLANPlan, bool], tuple[list[str], str]],
    render_router: Callable[[VLANPlan], tuple[list[str], str]],
) -> dict:
    """Valida + (opcionalmente) aplica VLANs/trunks al switch y subinterfaces al router."""
    plan_result = validate_vlan_plan(plan)
    errors = list(plan_result.errors)
    warnings = list(plan_result.warnings)

    supports_encap = switch_supports_encap(switch_model)

    def validate_devices(devices: list[dict]) -> ValidationResult:
        nonlocal supports_encap
        if not switch_model:
            for device in devices:
                if device.get("name") == plan.switch:
                    supports_encap = switch_supports_encap(device.get("model", ""))
                    break
        return validate_vlan_against_topology(plan, devices)

    topology = check_topology(
        query_pt_topology, validate_devices, plan.switch or plan.router
    )
    errors.extend(topology.errors)
    warnings.extend(topology.warnings)

    cli_lines: list[str] = []
    submissions: list[tuple[str, str]] = []

    if plan.switch and (plan.vlans or plan.access_ports or plan.trunks):
        lines, script = render_switch(plan, supports_encap)
        cli_lines.extend(lines)
        submissions.append((plan.switch, script))

    if plan.router and plan.subinterfaces:
        lines, script = render_router(plan)
        cli_lines.extend(lines)
        submissions.append((plan.router, script))

    queued: list[str] = []
    unknown = {}
    if not errors and not dry_run and bridge_send is not None:
        for target, script in submissions:
            if not bridge_send(script):
                unknown = {
                    "outcome_unknown": True,
                    "queued_targets": queued,
                    "uncertain_target": target,
                }
                break
            queued.append(target)

    return {
        "valid": len(errors) == 0,
        "errors": [e.to_dict() for e in errors],
        "warnings": [w.to_dict() for w in warnings],
        "cli_lines": cli_lines,
        "js_payload": "".join(script for _, script in submissions),
        "sent": bool(queued) and len(queued) == len(submissions),
        "dry_run": dry_run,
        **unknown,
    }
