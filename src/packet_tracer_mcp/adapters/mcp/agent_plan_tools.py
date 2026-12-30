"""Expose plan reconciliation without a deploy or retry action."""

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from ...application.agent_plan import reconcile_plan
from ...application.ports.packet_tracer_agent import PacketTracerAgent
from ...domain.enterprise.models.configuration import ConfigurationPlan
from ...domain.models.plans import TopologyPlan
from .agent_tools import _refused


def register_plan_tools(server: FastMCP, agent: PacketTracerAgent) -> None:
    """Register read-only reconciliation on a typed agent server."""

    @server.tool()
    def pt_agent_reconcile_plan(topology: dict, configuration: dict) -> dict:
        """Compare E4/E5 models, cable ends and observed IPv4 fields.

        Pass the complete compiled topology and configuration for the same stage.
        For valid plans, scope counts configuration actions. IPv4 fields on
        endpoints, routed ports, subinterfaces and switch virtual interfaces
        are eligible. A comparison counts even on drift and covers only the
        returned fields. Missing interface addresses and
        incomplete endpoint sweeps leave those actions uncompared.
        MATCH cannot verify cable media, serial roles, IOS, DHCP lease origin,
        services, voice, forwarding, PoE or deployment readiness.
        """
        try:
            physical = TopologyPlan.model_validate(topology)
            intent = ConfigurationPlan.model_validate(configuration)
        except ValidationError:
            return _refused("INVALID_PLAN")
        return reconcile_plan(agent, physical, intent)
