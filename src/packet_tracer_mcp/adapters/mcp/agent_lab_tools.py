"""MCP registration for lab ownership, endpoint reads and fixed IOS changes."""

import re

from mcp.server.fastmcp import FastMCP
from pydantic import StrictBool, StrictFloat, StrictInt, StrictStr

from ...application.agent_ios import verify_ios_port
from ...application.agent_lab import lab_change, lab_reconcile
from ...application.agent_scale import observe_endpoints
from ...application.ports.packet_tracer_agent import (
    AgentError,
    AgentRequest,
    DispatchResult,
    PacketTracerAgent,
    RequestKey,
)
from ...infrastructure.agent.ios import validate_ios
from .agent_tools import _refused, _result

_COMMAND_COUNTS = {
    "ios.interface": 3,
    "ios.address": 3,
    "ios.vlan": 2,
    "ios.access": 4,
    "ios.trunk": 3,
    "ios.route": 2,
}


def _ios(agent: PacketTracerAgent, operation: str, **args: object) -> dict:
    """Preserve admission and verify supported port settings by a separate read."""
    if not validate_ios(operation, args):
        return _refused("INVALID_REQUEST")
    try:
        identity = agent.identity()
        if operation not in identity.capabilities:
            return _refused("UNSUPPORTED_OPERATION")
        reply = agent.dispatch(AgentRequest(operation, args))
    except AgentError as exc:
        return _refused(exc.code)
    if (
        not isinstance(reply, DispatchResult)
        or reply.identity != identity
        or not isinstance(reply.key, RequestKey)
        or reply.key.session != identity.session
        or type(reply.key.seq) is not int
        or not 2 <= reply.key.seq <= 10000
        or type(reply.key.op) is not str
        or not re.fullmatch("[a-f0-9]{32}", reply.key.op)
    ):
        return dict(_refused("UNBOUND_RECEIPT"), outcome="UNKNOWN")
    if reply.outcome == "COMPLETED":
        valid = (
            reply.started is True
            and reply.code == "OK"
            and type(reply.value) is dict
            and reply.value.keys() == {"accepted"}
            and type(reply.value["accepted"]) is int
            and reply.value["accepted"] == _COMMAND_COUNTS[operation]
        )
    else:
        valid = (
            reply.outcome in ("UNKNOWN", "REFUSED")
            and reply.value is None
            and type(reply.code) is str
            and reply.code != "OK"
            and re.fullmatch("[A-Z][A-Z0-9_]{0,63}", reply.code) is not None
            and (
                type(reply.started) is bool
                or (reply.outcome == "UNKNOWN" and reply.started is None)
            )
        )
    if not valid:
        return dict(
            _refused("INVALID_WRITE_RECEIPT"),
            outcome="UNKNOWN",
            session=reply.key.session,
            seq=reply.key.seq,
            op=reply.key.op,
            build=identity.build,
        )
    return {**_result(reply), **verify_ios_port(agent, operation, args, reply)}


def register_lab_tools(server: FastMCP, agent: PacketTracerAgent) -> None:
    """Register the explicit lab operations only on an opted-in controller."""

    @server.tool()
    def pt_lab_create(
        name: StrictStr,
        model: StrictStr,
        type: StrictInt,
        x: StrictInt | StrictFloat,
        y: StrictInt | StrictFloat,
    ) -> dict:
        """Create a device with an explicit native type and model in the owned lab."""
        return lab_change(
            agent,
            "lab.create",
            {"name": name, "model": model, "type": type, "x": x, "y": y},
        )

    @server.tool()
    def pt_lab_delete(name: StrictStr) -> dict:
        """Remove one unchanged, disconnected device created by this lab session."""
        return lab_change(agent, "lab.delete", {"name": name})

    @server.tool()
    def pt_lab_connect(
        device_a: StrictStr,
        port_a: StrictStr,
        device_b: StrictStr,
        port_b: StrictStr,
        cable: StrictInt,
    ) -> dict:
        """Connect two observed free lab ports using an explicit cable number."""
        return lab_change(
            agent,
            "lab.connect",
            dict(
                device_a=device_a,
                port_a=port_a,
                device_b=device_b,
                port_b=port_b,
                cable=cable,
            ),
        )

    @server.tool()
    def pt_lab_disconnect(
        device_a: StrictStr,
        port_a: StrictStr,
        device_b: StrictStr,
        port_b: StrictStr,
        cable: StrictInt,
    ) -> dict:
        """Remove a lab cable using its original port order and exact cable number."""
        return lab_change(
            agent,
            "lab.disconnect",
            dict(
                device_a=device_a,
                port_a=port_a,
                device_b=device_b,
                port_b=port_b,
                cable=cable,
            ),
        )

    @server.tool()
    def pt_lab_reconcile() -> dict:
        """Compare ownership and topology. Return cleanup advice without applying it."""
        return lab_reconcile(agent)

    @server.tool()
    def pt_agent_endpoints(targets: list[dict]) -> dict:
        """Observe explicit name and port pairs, returning page evidence and failures."""
        return observe_endpoints(agent, targets)

    @server.tool()
    def pt_agent_ios_interface(
        name: StrictStr, port: StrictStr, enabled: StrictBool
    ) -> dict:
        """Set an owned IOS interface administratively up or down. Reports acceptance only."""
        return _ios(agent, "ios.interface", name=name, port=port, enabled=enabled)

    @server.tool()
    def pt_agent_ios_address(
        name: StrictStr, port: StrictStr, address: StrictStr, mask: StrictStr
    ) -> dict:
        """Set router IPv4 and verify the address and mask when observable."""
        return _ios(
            agent, "ios.address", name=name, port=port, address=address, mask=mask
        )

    @server.tool()
    def pt_agent_ios_vlan(name: StrictStr, vlan: StrictInt) -> dict:
        """Enter VLAN configuration on an owned switch. Reports acceptance only."""
        return _ios(agent, "ios.vlan", name=name, vlan=vlan)

    @server.tool()
    def pt_agent_ios_access(name: StrictStr, port: StrictStr, vlan: StrictInt) -> dict:
        """Set and check administrative access mode and VLAN when observable."""
        return _ios(agent, "ios.access", name=name, port=port, vlan=vlan)

    @server.tool()
    def pt_agent_ios_trunk(name: StrictStr, port: StrictStr) -> dict:
        """Set and check administrative trunk mode, without inferring link state."""
        return _ios(agent, "ios.trunk", name=name, port=port)

    @server.tool()
    def pt_agent_ios_route(
        name: StrictStr, network: StrictStr, prefix: StrictInt, next_hop: StrictStr
    ) -> dict:
        """Configure a static IPv4 next hop on an owned router. Reports acceptance only."""
        return _ios(
            agent,
            "ios.route",
            name=name,
            network=network,
            prefix=prefix,
            next_hop=next_hop,
        )
