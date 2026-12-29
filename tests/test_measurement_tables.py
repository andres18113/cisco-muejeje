"""Guard build-specific observations shared by the default paths."""

import ast
from importlib import import_module
from pathlib import Path

import pytest

from packet_tracer_mcp import measurements

TABLES = {
    "control_plane_capabilities": ("packet_tracer_control_plane_capabilities",),
    "link_mode_capabilities": (
        "link_mode_capability_for",
        "PT_2911_HWIC2T_SERIAL_CLOCK",
    ),
    "measured_port_inventories": (
        "backend_verified_port_inventory",
        "MEASURED_PORT_INVENTORIES",
    ),
    "service_capabilities": (
        "packet_tracer_service_capabilities",
        "capability_snapshot_hash",
    ),
}


def test_measurements_are_static():
    """Keep direct I/O and environment choices out of the reference tables."""
    folder = Path(measurements.__file__).parent
    assert {p.stem for p in folder.rglob("*.py")} == {"__init__", *TABLES}
    for path in folder.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert {a.name for a in node.names} <= {"json", "hashlib"}
            if isinstance(node, ast.ImportFrom):
                if node.level:
                    assert node.level == 2 and node.module.startswith(
                        "domain.enterprise.models."
                    )
                else:
                    assert node.module in {"__future__", "collections.abc"}
            if isinstance(node, ast.Call):
                assert not (
                    isinstance(node.func, ast.Name)
                    and node.func.id in {"open", "__import__", "eval", "exec", "input"}
                )
                assert not (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr
                    in {"read_text", "read_bytes", "open", "now", "today", "time"}
                )


@pytest.mark.parametrize("table", TABLES)
def test_backend_and_application_use_the_same_records(table):
    """Old import paths must expose the original objects and projections."""
    source = import_module(f"packet_tracer_mcp.measurements.{table}")
    adapter = import_module(f"packet_tracer_mcp.infrastructure.catalog.{table}")
    for name in TABLES[table]:
        assert getattr(adapter, name) is getattr(source, name)
