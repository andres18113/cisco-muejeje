"""Render device configurations with the selected backend."""

from collections.abc import Callable

from ...domain.models.plans import TopologyPlan


def generate_configs_uc(
    plan: TopologyPlan, *, render: Callable[[TopologyPlan], dict[str, str]]
) -> dict[str, str]:
    """Return one configuration per device in the renderer's original order."""
    return render(plan)
