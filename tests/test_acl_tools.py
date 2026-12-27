"""Check the registered object ACL tools before a script can reach PT."""

import asyncio
import json
import shutil
import subprocess
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp.acl_tools import register_acl_tools
from packet_tracer_mcp.adapters.mcp.classic_transport import ClassicBridge


@pytest.mark.parametrize(
    ("action", "replace"), [("apply", True), ("apply", False), ("remove", None)]
)
@pytest.mark.parametrize("direction", ["in", "out"])
@pytest.mark.parametrize("interface", ["", "GigabitEthernet0/0"])
def test_acl_object_preview_is_valid_script(action, replace, direction, interface):
    """Validate both conditional port binding and the unconditional device lookup."""
    mcp = FastMCP("acl-preview")
    dispatch = Mock(side_effect=AssertionError("dry run dispatched"))
    register_acl_tools(
        mcp,
        ClassicBridge(
            pick_channel=lambda: "",
            query_inventory=lambda **kwargs: [],
            send_payload=dispatch,
            send_and_wait=dispatch,
        ),
    )
    inputs = dict(
        router="R1",
        name_or_number="101",
        binding_interface=interface,
        binding_direction=direction,
        dry_run=True,
    )
    if action == "apply":
        inputs.update(
            replace_existing=replace,
            acl_type="extended",
            entries=[dict(action="permit", source="any", destination="any")],
        )
    result = asyncio.run(mcp.call_tool("pt_" + action + "_acl_object", inputs))
    payload = json.loads(result[0][0].text)
    assert payload["sent"] is False
    dispatch.assert_not_called()
    script = payload["js_payload"]
    assert 'getDevice("R1");if(!d)' in script
    assert ('getPort("GigabitEthernet0/0");if(p)' in script) == bool(interface)
    if interface:
        assert ("setAclInID" if direction == "in" else "setAclOutID") in script
    if action == "apply":
        assert ("ap.removeAcl" in script) == replace
    node = shutil.which("node")
    if not node:
        pytest.skip("Node unavailable for the syntax check after preview assertions")
    subprocess.run(
        [node, "--check", "-"],
        input=script,
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )
