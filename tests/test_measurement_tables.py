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
READER_IMPORTS = {
    "ios_output": {"from __future__ import annotations", "import re"},
    "access_list_readback": {
        "from __future__ import annotations",
        "import re",
        "from dataclasses import dataclass",
        "from .ios_output import normalize_terminal_output",
    },
    "dhcp_lease_scan": {
        "import re",
        "from collections.abc import Mapping",
        "from dataclasses import dataclass",
        "from ipaddress import IPv4Address",
        "from math import isfinite",
        "from ..domain.enterprise.services.dhcp_lease_evidence import normalized_mac",
    },
    "sp2_capacity_campaign": {
        "from __future__ import annotations",
        "from ..domain.enterprise.models.server_pt_campaign import "
        "CampaignAllowance, ExecutionPurpose, ServerPtCampaign",
        "from ..domain.enterprise.services.sp2_capacity_parent_evidence import "
        "ParentRequirement",
    },
}
FORBIDDEN_BUILTINS = {
    "__import__",
    "breakpoint",
    "compile",
    "eval",
    "exec",
    "input",
    "open",
    "print",
}
FORBIDDEN_METHODS = {
    "getcwd",
    "getenv",
    "import_module",
    "monotonic",
    "now",
    "open",
    "perf_counter",
    "read_bytes",
    "read_text",
    "time",
    "today",
    "utcnow",
    "write_bytes",
    "write_text",
}


def test_measurements_are_static():
    """Only reviewed readers may import their own extra dependencies."""
    folder = Path(measurements.__file__).parent
    assert TABLES.keys().isdisjoint(READER_IMPORTS)
    expected = {"__init__", *TABLES, *READER_IMPORTS}
    assert set(folder.rglob("*.py")) == {folder / f"{name}.py" for name in expected}
    for path in folder.glob("*.py"):
        imports = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if path.stem in READER_IMPORTS and isinstance(
                node, (ast.Import, ast.ImportFrom)
            ):
                imports.add(ast.unparse(node))
            elif isinstance(node, ast.Import):
                assert {a.name for a in node.names} <= {"json", "hashlib"}
            elif isinstance(node, ast.ImportFrom):
                assert node.module is not None
                if node.level:
                    assert node.level == 2 and node.module.startswith(
                        "domain.enterprise.models."
                    )
                else:
                    assert node.module in {"__future__", "collections.abc"}
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    assert node.func.id not in FORBIDDEN_BUILTINS, path.name
                elif isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in FORBIDDEN_METHODS, path.name
        if path.stem in READER_IMPORTS:
            assert imports == READER_IMPORTS[path.stem], path.name


@pytest.mark.parametrize("table", TABLES)
def test_backend_and_application_use_the_same_records(table):
    """Old import paths must expose the original objects and projections."""
    source = import_module(f"packet_tracer_mcp.measurements.{table}")
    adapter = import_module(f"packet_tracer_mcp.infrastructure.catalog.{table}")
    for name in TABLES[table]:
        assert getattr(adapter, name) is getattr(source, name)
