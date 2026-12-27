"""Start the public agent entry point while denying legacy Python dependencies."""

import runpy
import sys

_FORBIDDEN = {
    "packet_tracer_mcp.adapters.mcp.tool_registry",
    "packet_tracer_mcp.infrastructure.execution.live_bridge",
    "packet_tracer_mcp.infrastructure.execution.file_bridge",
    "packet_tracer_mcp.infrastructure.generator.ptbuilder_generator",
}


class _NoLegacy:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in _FORBIDDEN:
            raise SystemExit("Legacy import attempted: " + fullname)
        return None


if __name__ == "__main__":
    if _FORBIDDEN.intersection(sys.modules):
        raise SystemExit("Legacy imports preloaded")
    sys.meta_path.insert(0, _NoLegacy())
    if sys.argv[1:] == ["--negative-control"]:
        __import__("packet_tracer_mcp.infrastructure.execution.live_bridge")
        raise SystemExit("Import guard missing")
    entrypoint = (
        "packet_tracer_mcp"
        if sys.argv[1:2] == ["agent"]
        else "packet_tracer_mcp.agent_server"
    )
    runpy.run_module(entrypoint, run_name="__main__")
