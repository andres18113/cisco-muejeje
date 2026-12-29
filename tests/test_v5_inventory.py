"""Check static V5 coverage and offline MCP composition."""

import asyncio
import json
from unittest.mock import patch

import pytest
from mcp.server.fastmcp import FastMCP

from scripts.v5_inventory import inventory, legacy


def test_surface():
    """Compare real registrations without calling a tool or agent."""
    with patch.object(FastMCP, "call_tool", side_effect=AssertionError):
        result = asyncio.run(inventory())
    assert json.loads(json.dumps(result)) == result
    tools = result["tools"]
    assert set(result["read_only"]) == {
        "pt_agent_settle",
        "pt_agent_status",
        "pt_query_topology",
    }
    assert tools["pt_query_topology"]["comparison"] == "schemas_equal"
    assert tools["pt_add_device"]["input_equal"] is False
    assert tools["pt_add_link"]["input_equal"] is True
    for name in ("pt_add_link", "pt_add_device"):
        assert tools[name]["output_equal"] is False
    assert tools["pt_live_deploy"]["comparison"] == "enterprise_only"
    assert tools["pt_agent_settle"]["comparison"] == "agent_only"
    for side in ("enterprise", "agent"):
        assert result["counts"][side] == sum(
            row[side] is not None for row in tools.values()
        )
    for row in tools.values():
        if row["enterprise"] and row["agent"]:
            for field in ("input", "output"):
                assert row[field + "_equal"] == (
                    row["enterprise"][field] == row["agent"][field]
                )
    assert "pt_send_raw" not in tools
    assert result["topology_examples"] == {
        "empty": True,
        "populated": True,
        "delimiter": False,
    }
    for row in result["legacy"]["helpers"].values():
        assert all(tools[name]["agent"] for name in row["candidates"])
        assert all(tools[name]["enterprise"] for name in row["callers"])


def test_legacy():
    """Account for every helper, UI path, source dependency and unsafe action."""
    surface = legacy()
    assert len(surface["helpers"]) == 6
    assert len(surface["engine"]) == 18
    assert len(surface["handlers"]) == 16
    assert len(surface["quick_build_models"]) == 9
    assert all(
        model["create_type_known"] and model["observation"] == "none"
        for model in surface["quick_build_models"].values()
    )
    assert len(surface["web"]) == 59
    assert surface["helpers"]["configurePcIp"]["args"][-1] == "interfaceName"
    assert surface["helpers"]["swapLaptopToWireless"]["status"] == "unsupported"
    assert surface["engine"]["runFileBridgeCommand"]["status"] == "prohibited"
    assert surface["web"]["executeCode"]["status"] == "prohibited"
    assert len(surface["quick_build"]) == 11
    assert "ISR4321" in surface["quick_build"]["router-model"]
    assert len(surface["dependencies"]) == 6
    assert "switchTab" in surface["handlers"]
    assert set(surface["generated_calls"]) == {
        "addDevice",
        "addLink",
        "configureIosDevice",
        "configurePcIp",
    }


@pytest.mark.parametrize(
    "extra", ["function surprise() {}", "GLOBAL.unknown = function () {}"]
)
def test_unknown(extra):
    """Refuse silent drift in tracked declarations."""
    from scripts.v5_inventory import ENGINE

    with pytest.raises(ValueError, match="unmapped"):
        legacy(engine=ENGINE.read_text(encoding="utf-8") + "\n" + extra)
