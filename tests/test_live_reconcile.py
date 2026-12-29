"""Tests de reconcile (F16) y DHCP fallback del último host (F17)."""

import re
from pathlib import Path

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp import deployment_tools
from packet_tracer_mcp.adapters.mcp.tool_channel import ToolChannel
from packet_tracer_mcp.domain.models.requests import TopologyRequest
from packet_tracer_mcp.domain.services.orchestrator import plan_from_request
from packet_tracer_mcp.infrastructure.execution.product_channel import (
    fire_and_forget_guard,
)
from packet_tracer_mcp.infrastructure.execution.topology_observation import (
    LinkConvergenceResult,
    LinkObservationStatus,
    LinkReadback,
)
from packet_tracer_mcp.infrastructure.execution.transport_health import (
    TransportName,
    TransportSelection,
)
from packet_tracer_mcp.infrastructure.generator.ptbuilder_generator import (
    generate_executable_script,
)


class TestDHCPFallback:
    """Check static addressing when DHCP fails in a LAN."""

    def test_last_host_per_lan_is_static(self):
        # 1 router, 3 PCs, DHCP on → 2 DHCP + 1 estático (el de mayor IP)
        """Keep one host reachable without a lease."""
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
        """Reserve an independent fallback on each LAN."""
        req = TopologyRequest(routers=2, pcs_per_lan=2, dhcp=True, routing="static")
        plan, _ = plan_from_request(req)
        script = generate_executable_script(plan)
        static_calls = re.findall(r"configurePcIp\([^,]+, false,", script)
        # un host estático por LAN (2 LANs)
        assert len(static_calls) == 2

    def test_no_dhcp_all_static(self):
        """Use static addresses throughout when DHCP is disabled."""
        req = TopologyRequest(routers=1, pcs_per_lan=3, dhcp=False)
        plan, _ = plan_from_request(req)
        script = generate_executable_script(plan)
        assert "configurePcIp" in script
        assert ", true)" not in script  # ningún DHCP


class TestReconcileWiring:
    """Check the bridge hooks for deployment reconciliation."""

    @pytest.mark.parametrize("selected", [TransportName.FILE, TransportName.HTTP])
    @pytest.mark.parametrize("gap", ["device", "link", "submission", "none"])
    def test_pt_live_deploy_has_reconcile(self, monkeypatch, selected, gap):
        """Keep initial submission and targeted reconciliation on one transport."""
        plan, _ = plan_from_request(TopologyRequest(routers=1, pcs_per_lan=2))
        selections, payloads, reads = [], [], []
        first_link = plan.links[0]
        missing = {
            "device": {plan.devices[0].name},
            "link": {first_link.device_a, first_link.device_b},
        }.get(gap, set())

        def select(*, require_command_path):
            selections.append(require_command_path)
            fallback = (
                TransportName.FILE
                if selected == TransportName.HTTP
                else TransportName.HTTP
            )
            return TransportSelection(selected, fallback, "both available")

        def send(payload, *, channel):
            assert channel == selected.value
            payloads.append(payload)
            return gap != "submission"

        def request(script, timeout, channel):
            assert channel == selected.value
            if script == "link":
                link_missing = gap == "link" and "link" not in reads
                reads.append(script)
                return "MISSING" if link_missing else "OK"
            reads.append(script)
            return "MISSING" if gap == "device" and len(reads) == 1 else "OK"

        def verify(wait, expectation, timeout_seconds):
            assert timeout_seconds == 4.0
            exact = wait("link", timeout_seconds) == "OK"
            status = (
                LinkObservationStatus.EXACT if exact else LinkObservationStatus.NO_LINK
            )
            return LinkConvergenceResult(exact, 1, 0.0, LinkReadback(status, exact))

        monkeypatch.setattr(deployment_tools, "verify_exact_link_convergence", verify)
        server = FastMCP("classic-deploy")
        deploy = deployment_tools.register_deployment_tools(
            server, ToolChannel(lambda: None, request, select), _channel_send=send
        )
        result = deploy(plan.model_dump_json())
        assert selections == [True]
        commands = [
            line.strip()
            for line in generate_executable_script(plan).splitlines()
            if line.strip() and not line.strip().startswith("//")
        ]
        initial = "\n".join(map(fire_and_forget_guard, commands))
        expected = [
            fire_and_forget_guard(command)
            for command in commands
            if any(f'"{name}"' in command for name in missing)
        ]
        assert payloads == [initial, *expected]
        if gap == "submission":
            assert result.startswith("[ERROR]")
            assert not reads
        else:
            assert result.startswith("[OK]")
            assert ("Reconciliados:" in result) is bool(missing)
            assert len(reads) == len(plan.devices) + len(plan.links) + bool(missing)

    def test_lwadddevice_has_global_fallback(self):
        """Preserve the extension fallback to global addDevice for Laptop-PT when lw.addDevice returns an empty name."""
        js = Path("EXTENSION/script-engine/main.js").read_text(encoding="utf-8")
        assert "GLOBAL.lwAddDevice = function" in js
        assert "if (!ipc.network().getDevice(name))" in js
        assert "addDevice(name, model, x, y)" in js
