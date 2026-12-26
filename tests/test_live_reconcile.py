"""Tests de reconcile (F16) y DHCP fallback del último host (F17)."""

import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp import tool_registry
from packet_tracer_mcp.domain.models.requests import TopologyRequest
from packet_tracer_mcp.domain.services.orchestrator import plan_from_request
from packet_tracer_mcp.infrastructure.generator.ptbuilder_generator import (
    generate_executable_script,
)


class TestDHCPFallback:
    """Keep the accepted endpoint addressing behavior."""

    def test_last_host_per_lan_is_static(self):
        """Use one static address per LAN."""
        # 1 router, 3 PCs, DHCP on → 2 DHCP + 1 estático (el de mayor IP)
        req = TopologyRequest(routers=1, pcs_per_lan=3, dhcp=True)
        plan, _ = plan_from_request(req)
        script = generate_executable_script(plan)

        dhcp_calls = re.findall(r"configurePcIp\([^,]+, true\)", script)
        static_calls = re.findall(r"configurePcIp\([^,]+, false,", script)
        assert len(dhcp_calls) == 2
        assert len(static_calls) == 1
        # el estático es el de mayor IP (.4)
        assert "192.168.0.4" in script

    def test_two_lans_one_static_each(self):
        """Count the static fallback independently per LAN."""
        req = TopologyRequest(routers=2, pcs_per_lan=2, dhcp=True, routing="static")
        plan, _ = plan_from_request(req)
        script = generate_executable_script(plan)
        static_calls = re.findall(r"configurePcIp\([^,]+, false,", script)
        # un host estático por LAN (2 LANs)
        assert len(static_calls) == 2

    def test_no_dhcp_all_static(self):
        """Keep all endpoints static when DHCP is off."""
        req = TopologyRequest(routers=1, pcs_per_lan=3, dhcp=False)
        plan, _ = plan_from_request(req)
        script = generate_executable_script(plan)
        assert "configurePcIp" in script
        assert ", true)" not in script  # ningún DHCP


class TestReconcileWiring:
    """Exercise the registered tool through a local recording transport."""

    @pytest.mark.parametrize(
        "reply,link_ok",
        [
            (None, True),
            ("UNOBSERVABLE", True),
            ("MISSING", True),
            ("OK", False),
            ("OK", True),
        ],
    )
    def test_classic_deployment_never_resends_mutations(
        self, monkeypatch, reply, link_ok
    ):
        """Keep bounded readback without replaying a batch or a subset of it."""
        transport = Mock()
        transport.pt_alive.return_value = True

        def observe(js, timeout):
            match = re.search(r"(__PT_MCP_HEALTH_FILE_\d+)", js)
            return match.group(1) if match else reply

        transport.send_and_wait.side_effect = observe
        monkeypatch.setattr(tool_registry, "FileBridge", lambda: transport)
        monkeypatch.setattr(
            tool_registry, "bridge_urlopen", Mock(side_effect=OSError())
        )
        monkeypatch.setattr(tool_registry, "get_bridge_token", lambda: "offline")
        monkeypatch.setattr(
            tool_registry,
            "verify_exact_link_convergence",
            Mock(
                return_value=SimpleNamespace(
                    verified=link_ok,
                    attempts=1,
                    observation=SimpleNamespace(
                        status=SimpleNamespace(value="unknown")
                    ),
                )
            ),
        )
        mcp = FastMCP("offline")
        tool_registry.register_tools(mcp)
        plan, _ = plan_from_request(TopologyRequest(routers=1, pcs_per_lan=2))
        assert plan.links and plan.hash_schema_version != "2"
        result = mcp._tool_manager.get_tool("pt_live_deploy").fn(plan.model_dump_json())
        assert transport.send.call_count == 1
        assert "configureIosDevice" in transport.send.call_args.args[0]
        assert result.startswith("[OK]" if reply == "OK" and link_ok else "[ERROR]")

        if reply in (None, "UNOBSERVABLE"):
            assert "UNOBSERVABLE devices" in result
            assert "MISSING devices" not in result
        if reply == "MISSING":
            assert "MISSING devices" in result
            assert "UNOBSERVABLE devices" not in result
        if reply != "OK":
            assert "Do not repeat" in result

    def test_lwadddevice_has_global_fallback(self):
        """Keep the old module's accepted laptop fallback during migration."""
        js = Path("EXTENSION/script-engine/main.js").read_text(encoding="utf-8")
        assert "GLOBAL.lwAddDevice = function" in js
        assert "if (!ipc.network().getDevice(name))" in js
        assert "addDevice(name, model, x, y)" in js
