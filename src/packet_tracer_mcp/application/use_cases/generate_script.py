"""Choose the requested topology script without depending on a generator."""

from collections.abc import Callable

from ...domain.models.plans import TopologyPlan


def generate_script_uc(
    plan: TopologyPlan,
    include_configs: bool = True,
    *,
    render_full: Callable[[TopologyPlan], str],
    render_topology: Callable[[TopologyPlan], str],
) -> str:
    """Render either the complete script or just the topology, once."""
    return render_full(plan) if include_configs else render_topology(plan)
