"""Project a caller-supplied export into the public file receipt."""

from collections.abc import Callable

from ...domain.models.plans import TopologyPlan
from ..dto.responses import ExportResponse


def export_artifacts_uc(
    plan: TopologyPlan,
    output_dir: str = "projects",
    *,
    project_name: str | None = None,
    write: Callable[[TopologyPlan, str, str | None], dict],
) -> ExportResponse:
    """Write the plan once and propagate failures before returning a receipt."""
    result = write(plan, output_dir, project_name)
    return ExportResponse(
        status=result["status"],
        project_dir=result["project_dir"],
        files=result["files"],
    )
