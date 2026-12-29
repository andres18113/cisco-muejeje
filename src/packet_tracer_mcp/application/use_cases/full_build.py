"""Plan and render the classic topology without owning a backend or deployment."""

from collections.abc import Callable

from ...domain.models.plans import TopologyPlan
from ...domain.services.estimator import estimate_from_plan
from ...domain.services.explainer import explain_plan
from ..dto.requests import PlanTopologyDTO
from ..dto.responses import BuildResponse
from .generate_configs import generate_configs_uc
from .plan_topology import plan_topology


def build_artifacts(
    plan: TopologyPlan,
    *,
    render_script: Callable[[TopologyPlan], str],
    render_configs: Callable[[TopologyPlan], dict[str, str]],
) -> tuple[str, dict[str, str]]:
    """Render both outputs from the same plan, including advanced MCP options."""
    script = render_script(plan)
    configs = generate_configs_uc(plan, render=render_configs)
    return script, configs


def full_build(
    dto: PlanTopologyDTO,
    *,
    render_script: Callable[[TopologyPlan], str],
    render_configs: Callable[[TopologyPlan], dict[str, str]],
) -> BuildResponse:
    """Return generated artifacts, validation and estimates for the DTO request."""
    plan, validation = plan_topology(dto)
    script, configs = build_artifacts(
        plan, render_script=render_script, render_configs=render_configs
    )
    explanation = explain_plan(plan)
    estimation = estimate_from_plan(plan)

    return BuildResponse(
        plan_json=plan.model_dump_json(indent=2),
        script=script,
        configs=configs,
        validation=validation.to_dict(),
        explanation=explanation,
        estimation=estimation,
        is_valid=validation.is_valid,
        errors=[e.to_dict() for e in validation.errors],
        warnings=[w.to_dict() for w in validation.warnings],
    )
