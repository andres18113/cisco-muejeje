"""Exercise a wheel installed in a clean runtime-only environment."""

from importlib.metadata import version
from pathlib import Path
from sysconfig import get_path

import packet_tracer_mcp
from packet_tracer_mcp.application.dto.requests import PlanTopologyDTO
from packet_tracer_mcp.application.use_cases.plan_topology import plan_topology
from packet_tracer_mcp.settings import VERSION
from packet_tracer_mcp.shared.constants import CAPABILITIES


def main() -> None:
    """Refuse a source import, a version mismatch or a broken offline plan."""
    installed = (
        Path(get_path("purelib")).resolve() / "packet_tracer_mcp" / "__init__.py"
    )
    if Path(packet_tracer_mcp.__file__).resolve() != installed:
        raise RuntimeError("expected the installed wheel")
    if not version("packet-tracer-mcp") == VERSION == CAPABILITIES["version"]:
        raise RuntimeError("installed version mismatch")
    plan, validation = plan_topology(PlanTopologyDTO(routers=2, dhcp=True))
    if not validation.is_valid or (len(plan.devices), len(plan.links)) != (8, 7):
        raise RuntimeError("installed topology planning failed")


if __name__ == "__main__":
    main()
