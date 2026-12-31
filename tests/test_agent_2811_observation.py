"""Keep CP-SCALE port effects separate from hypothetical 2811 slot paths."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from packet_tracer_mcp.application.agent_module import root_cards
from packet_tracer_mcp.application.ports.packet_tracer_agent import AgentError
from packet_tracer_mcp.domain.enterprise.scenarios.cp_scale_physical import (
    cp_scale_physical_design,
)
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
    backend_verified_port_inventory,
    module_state_token,
)
from scripts.build_agent import assemble


def _measured(modules):
    result = backend_verified_port_inventory(
        "2811", backend_version=MEASURED_BACKEND_VERSION, installed_modules=modules
    )
    assert result.backend_verified
    return result.ports


def test_2811_observation_does_not_infer_identity_from_module_number(tmp_path):
    """Even a complete port delta and explicit paths cannot identify unnamed cards."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the read-only IPC fixture")
    routers = {
        d.semantic_name: [module_state_token(m.module, m.slot) for m in d.modules]
        for site in cp_scale_physical_design().sites
        for d in site.devices
        if d.model == "2811"
    }
    assert routers == {
        name: ["NM-4A/S@1"] for name in ("Router0", "Router3", "Router4")
    }
    stock = _measured([])
    expanded = _measured(routers["Router0"])
    assert set(expanded) - set(stock) == {f"Serial1/{n}" for n in range(4)}
    assemble(tmp_path)
    result = subprocess.run(
        [node, Path("tests/agent_2811_observation.js"), tmp_path / "main.js"],
        input=json.dumps(dict(routers=list(routers), stock=stock, expanded=expanded)),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
        timeout=10,
    )
    rows = json.loads(result.stdout)
    assert [row["name"] for row in rows] == list(routers)
    for row in rows:
        assert row["stock"]["ports"] == stock
        assert row["expanded"]["ports"] == expanded
        assert row["expanded"]["modules"] == [
            {"slot": "1", "type": 1, "model": None},
            {"slot": "0", "type": 18, "model": None},
        ]
        for state in (row["stock"], row["expanded"]):
            assert state["power"] is True
            with pytest.raises(AgentError, match="INVALID_MODULE_INVENTORY"):
                root_cards(state)
