"""Typed MCP operations for the standalone agent, opt-in at composition."""

from typing import Literal

from mcp.server.fastmcp import FastMCP
from pydantic import StrictBool, StrictInt, StrictStr

from ...application.agent_device import create_device
from ...application.agent_link import check_serial_ports, serial_pair
from ...application.agent_module import install_hwic, root_cards
from ...application.ports.packet_tracer_agent import (
    AgentError,
    AgentRequest,
    DispatchResult,
    PacketTracerAgent,
)
from ...domain.catalog.agent_devices import agent_device_type
from ...domain.catalog.cables import infer_cable
from ...domain.catalog.devices import resolve_model
from ...shared.constants import PT_CONNECT_TYPE
from .module_catalog import pt_list_modules

_Query = Literal[
    "show_vlan_brief",
    "show_ip_route",
    "show_ip_interface_brief",
    "show_interfaces_trunk",
    "show_etherchannel_summary",
]
_ALIASES = {
    "cross-over": "cross",
    "copper-crossover": "cross",
    "copper-straight": "straight",
    "straight-through": "straight",
    "rollover": "roll",
    "dce": "serial",
    "serial-dce": "serial",
}


def _refused(code: str) -> dict:
    return {
        "outcome": "NOT_SUBMITTED",
        "code": code,
        "verification": "UNOBSERVABLE",
        "verified": False,
    }


def _result(reply: DispatchResult) -> dict:
    return {
        "outcome": reply.outcome,
        "code": reply.code,
        "session": reply.key.session,
        "seq": reply.key.seq,
        "op": reply.key.op,
        "build": reply.identity.build,
        "started": reply.started,
        "value": reply.value,
        "verified": False,
        "verification": "UNOBSERVABLE",
    }


def _read(
    agent: PacketTracerAgent, request: AgentRequest
) -> tuple[DispatchResult, dict]:
    reply = agent.dispatch(request)
    if (
        reply.outcome != "COMPLETED"
        or reply.started is not True
        or reply.code != "OK"
        or not isinstance(reply.value, dict)
    ):
        raise AgentError(reply.code if reply.code != "OK" else "INVALID_READBACK")
    return reply, reply.value


def _infer(inventory: dict, names: tuple[str, str]) -> str:
    devices = inventory.get("devices")
    if not isinstance(devices, list):
        raise AgentError("INVALID_INVENTORY")
    categories = []
    for name in names:
        matches = [
            d.get("model")
            for d in devices
            if isinstance(d, dict) and d.get("name") == name
        ]
        if (
            len(matches) != 1
            or not isinstance(matches[0], str)
            or not (model := resolve_model(matches[0]))
        ):
            raise AgentError("UNKNOWN_PEER_MODEL")
        categories.append(model.category)
    return infer_cable(*categories)


def _link_matches(inventory: dict, args: dict) -> bool:
    links = inventory.get("links")
    if not isinstance(links, list):
        raise AgentError("INVALID_LINKS")
    requested = ((args["device_a"], args["port_a"]), (args["device_b"], args["port_b"]))
    matches = 0
    for item in links:
        if not isinstance(item, dict):
            raise AgentError("INVALID_LINK")
        peers = (
            (item.get("device_a"), item.get("port_a")),
            (item.get("device_b"), item.get("port_b")),
        )
        if peers in (requested, requested[::-1]):
            matches += 1
        elif any(peer in requested for peer in peers):
            return False
    return matches == 1


def _acknowledged(request: AgentRequest, reply: DispatchResult) -> bool:
    ack = reply.value
    if reply.started is not True or reply.code != "OK" or not isinstance(ack, dict):
        return False
    if request.name == "link.create":
        return ack.get("created") is True
    return (
        ack.get("installed") is True
        and ack.get("model") == request.args["model"]
        and ack.get("slot") == request.args["slot"]
        and type(ack.get("type")) is int
        and 0 <= ack["type"] <= 19
    )


def _checked_change(
    agent: PacketTracerAgent,
    request: AgentRequest,
    read: AgentRequest,
    prior: DispatchResult | None = None,
) -> dict:
    try:
        reply = agent.dispatch(request)
    except AgentError as exc:
        return _refused(exc.code)
    report = _result(reply)
    if reply.outcome != "COMPLETED":
        return report
    if not _acknowledged(request, reply):
        report.update(outcome="UNKNOWN", code="INVALID_WRITE_RECEIPT", value=None)
        return report
    try:
        observed, inventory = _read(agent, read)
        report["observation_op"] = observed.key.op
        for first, second in ((prior, reply), (reply, observed)):
            if first and (
                first.identity != second.identity
                or first.key.session != second.key.session
                or first.key.seq + 1 != second.key.seq
                or first.key.op == second.key.op
            ):
                raise AgentError("UNBOUND_OBSERVATION")
        args = request.args
        if request.name == "link.create":
            matched = _link_matches(inventory, args)
        else:
            if (
                prior is None
                or not isinstance(prior.value, dict)
                or not isinstance(reply.value, dict)
            ):
                raise AgentError("INVALID_MODULE_INVENTORY")
            if prior.key.op == observed.key.op:
                raise AgentError("UNBOUND_OBSERVATION")
            expected = root_cards(prior.value)
            expected[str(args["slot"])] = (str(args["model"]), reply.value["type"])
            matched = (
                root_cards(inventory) == expected
                and inventory["power"] is prior.value["power"]
            )
        report.update(
            verified=matched, verification="VERIFIED" if matched else "CONTRADICTED"
        )
    except AgentError as exc:
        report["observation_code"] = exc.code
    return report


def register_agent_tools(server: FastMCP, agent: PacketTracerAgent) -> None:
    """Expose one approved operation per call. The host and module enforce admission."""
    server.add_tool(pt_list_modules)

    def send(operation: str, **args: object) -> dict:
        try:
            return _result(agent.dispatch(AgentRequest(operation, args)))
        except AgentError as exc:
            return _refused(exc.code)

    @server.tool()
    def pt_add_device(
        name: StrictStr,
        model: StrictStr,
        x: StrictInt = 200,
        y: StrictInt = 200,
        allow_existing: StrictBool = False,
    ) -> dict:
        """Create one catalog device in an empty lab, or explicitly opt in to a populated lab."""
        device = resolve_model(model)
        if device is None or (native_type := agent_device_type(device)) is None:
            return _refused("UNKNOWN_MODEL")
        args = {
            "name": name,
            "model": device.pt_type,
            "type": native_type,
            "x": x,
            "y": y,
        }
        return create_device(agent, args, allow_existing=allow_existing)

    @server.tool()
    def pt_add_link(
        device1: StrictStr,
        port1: StrictStr,
        device2: StrictStr,
        port2: StrictStr,
        cable_type: StrictStr = "",
    ) -> dict:
        """Link two exact ports. Verification covers the endpoint pair only."""
        read = AgentRequest("topology.observe", {})
        prior = None
        cable = _ALIASES.get(cable_type.lower(), cable_type.lower())
        try:
            if serial_pair(port1, port2, cable):
                if device1 == device2:
                    return _refused("INCOMPATIBLE_CABLE")
                prior, inventory = _read(agent, read)
                if prior.identity.session != prior.key.session:
                    return _refused("UNBOUND_OBSERVATION")
                check_serial_ports(inventory, (device1, port1), (device2, port2))
                cable = "serial"
            elif not cable:
                prior, inventory = _read(agent, read)
                cable = _infer(inventory, (device1, device2))
        except AgentError as exc:
            return _refused(exc.code)
        if cable not in PT_CONNECT_TYPE:
            return _refused("UNKNOWN_CABLE")
        request = AgentRequest(
            "link.create",
            {
                "device_a": device1,
                "port_a": port1,
                "device_b": device2,
                "port_b": port2,
                "cable": PT_CONNECT_TYPE[cable],
            },
        )
        return _checked_change(agent, request, read, prior)

    @server.tool()
    def pt_agent_modules(device_name: StrictStr) -> dict:
        """Observe available module records and device power."""
        return send("module.observe", name=device_name)

    @server.tool()
    def pt_agent_install_module(
        device_name: StrictStr,
        slot: StrictStr,
        module_name: StrictStr,
        power_cycle: StrictBool,
    ) -> dict:
        """Require power consent. For 2911 HWIC-2T at 0/0 verify the serial port effect."""
        if power_cycle is not True:
            return _refused("POWER_CYCLE_REQUIRED")
        if "/" in slot or module_name == "HWIC-2T":
            if slot != "0/0" or module_name != "HWIC-2T":
                return _refused("MODULE_INSTALL_UNAVAILABLE")
            return install_hwic(agent, device_name, power_cycle=power_cycle)
        read = AgentRequest("module.observe", {"name": device_name})
        try:
            prior, inventory = _read(agent, read)
            if prior.identity.session != prior.key.session:
                return _refused("UNBOUND_OBSERVATION")
            if slot in root_cards(inventory):
                return _refused("SLOT_OCCUPIED")
        except AgentError as exc:
            return _refused(exc.code)
        request = AgentRequest(
            "module.install",
            {
                "name": device_name,
                "slot": slot,
                "model": module_name,
                "power_cycle": True,
            },
        )
        return _checked_change(agent, request, read, prior)

    @server.tool()
    def pt_agent_dhcp(name: StrictStr, port: StrictStr) -> dict:
        """Request DHCP on one named interface. Lease acquisition needs separate evidence."""
        return send("endpoint.dhcp", name=name, port=port)

    @server.tool()
    def pt_agent_static(
        name: StrictStr,
        port: StrictStr,
        address: StrictStr,
        mask: StrictStr,
        gateway: StrictStr,
        dns: StrictStr,
    ) -> dict:
        """Set IPv4 data on a named interface. Return dispatch evidence only."""
        return send(
            "endpoint.static",
            name=name,
            port=port,
            address=address,
            mask=mask,
            gateway=gateway,
            dns=dns,
        )

    @server.tool()
    def pt_agent_ios_state(name: StrictStr) -> dict:
        """Inspect terminal readiness on an owned device without sending input."""
        return send("ios.state", name=name)

    @server.tool()
    def pt_agent_ios_query(name: StrictStr, query: _Query) -> dict:
        """Run one registered IOS query on an idle IPC terminal with approval."""
        return send("ios.query", name=name, query=query)

    @server.tool()
    def pt_agent_hostname(name: StrictStr, hostname: StrictStr) -> dict:
        """Change the IOS hostname. Return dispatch evidence only."""
        return send("ios.hostname", name=name, hostname=hostname)
