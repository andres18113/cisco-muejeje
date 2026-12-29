"""Typed service controls with separate, target-bound readback evidence."""

import ipaddress
import re
from typing import Literal

from mcp.server.fastmcp import FastMCP
from pydantic import StrictStr

from ...application.ports.packet_tracer_agent import (
    AgentError,
    AgentRequest,
    DispatchResult,
    PacketTracerAgent,
)
from .agent_tools import _read, _refused, _result

_Listener = Literal["dns", "http", "https", "smtp", "pop3"]
_Writable = Literal["dns", "http", "https"]
_READBACK = {"dns.add": "dns.observe", "service.enable": "service.observe"}


def _bound(reply: DispatchResult) -> bool:
    return (
        reply.key.session == reply.identity.session
        and type(reply.key.seq) is int
        and 2 <= reply.key.seq <= 10000
        and isinstance(reply.key.op, str)
        and bool(re.fullmatch("[a-f0-9]{32}", reply.key.op))
    )


def _addresses(body: dict, fields: set[str]) -> bool:
    try:
        for field in fields:
            if type(body[field]) is not str:
                return False
            address = int(ipaddress.IPv4Address(body[field]))
            if field == "mask":
                inverse = address ^ 0xFFFFFFFF
                if inverse & (inverse + 1):
                    return False
    except ValueError:
        return False
    return True


def _matches(request: AgentRequest, body: object) -> bool:
    if not isinstance(body, dict) or not request.args.items() <= body.items():
        return False
    fields = body.keys() - request.args.keys()
    if request.name == "service.observe":
        return fields == {"enabled"} and type(body["enabled"]) is bool
    if request.name == "dns.observe":
        return fields == {"present"} and type(body["present"]) is bool
    if request.name == "endpoint.observe":
        ips = {"address", "mask", "gateway", "dns"}
        return (
            fields == ips | {"dhcp"}
            and type(body["dhcp"]) is bool
            and _addresses(body, ips)
        )
    if request.name != "dhcp.pool.observe":
        return False
    flags = {"enabled", "present"}
    if any(type(body.get(key)) is not bool for key in flags):
        return False
    if not body["present"]:
        return fields == flags
    ips = {"network", "mask", "gateway", "dns", "start", "end"}
    return (
        fields == flags | ips | {"users"}
        and type(body["users"]) is int
        and 0 <= body["users"] <= 2147483647
        and _addresses(body, ips)
    )


def _observe(agent: PacketTracerAgent, operation: str, **args: str) -> dict:
    request = AgentRequest(operation, dict(args))
    try:
        reply = agent.dispatch(request)
    except AgentError as exc:
        return _refused(exc.code)
    report = _result(reply)
    if reply.outcome == "COMPLETED" and (
        reply.started is not True
        or reply.code != "OK"
        or not _bound(reply)
        or not _matches(request, reply.value)
    ):
        report.update(outcome="UNKNOWN", code="INVALID_READBACK", value=None)
    return report


def _change(agent: PacketTracerAgent, operation: str, **args: str) -> dict:
    try:
        reply = agent.dispatch(AgentRequest(operation, dict(args)))
    except AgentError as exc:
        return _refused(exc.code)
    report = _result(reply)
    if reply.outcome != "COMPLETED":
        return report
    flag = "present" if operation == "dns.add" else "enabled"
    read = AgentRequest(_READBACK[operation], dict(args))
    ack = reply.value
    if (
        reply.started is not True
        or reply.code != "OK"
        or not _bound(reply)
        or not isinstance(ack, dict)
        or type(ack.get("changed")) is not bool
        or ack.get(flag) is not True
        or not _matches(read, {k: v for k, v in ack.items() if k != "changed"})
    ):
        report.update(outcome="UNKNOWN", code="INVALID_WRITE_RECEIPT", value=None)
        return report
    try:
        observed, body = _read(agent, read)
        if (
            not _bound(observed)
            or observed.identity != reply.identity
            or observed.key.seq != reply.key.seq + 1
            or observed.key.op == reply.key.op
        ):
            raise AgentError("UNBOUND_OBSERVATION")
        if not _matches(read, body):
            raise AgentError("INVALID_READBACK")
        matched = body[flag]
        report.update(
            verified=matched,
            verification="VERIFIED" if matched else "CONTRADICTED",
            observation_op=observed.key.op,
        )
    except AgentError as exc:
        report["observation_code"] = exc.code
    return report


def register_service_tools(server: FastMCP, agent: PacketTracerAgent) -> None:
    """Expose fixed reads and two owned-server actions, with no secret inputs."""

    @server.tool()
    def pt_agent_endpoint(name: StrictStr, port: StrictStr) -> dict:
        """Read IPv4 and DHCP mode on one port plus host gateway and DNS."""
        return _observe(agent, "endpoint.observe", name=name, port=port)

    @server.tool()
    def pt_agent_service(name: StrictStr, service: _Listener) -> dict:
        """Read a listener flag without inferring client reachability."""
        return _observe(agent, "service.observe", name=name, service=service)

    @server.tool()
    def pt_agent_enable_service(name: StrictStr, service: _Writable) -> dict:
        """Enable a listener on an owned lab server and re-read its flag."""
        return _change(agent, "service.enable", name=name, service=service)

    @server.tool()
    def pt_agent_dns_record(
        name: StrictStr, hostname: StrictStr, address: StrictStr
    ) -> dict:
        """Observe a specific IPv4 DNS A record on a Server-PT device."""
        return _observe(
            agent, "dns.observe", name=name, hostname=hostname, address=address
        )

    @server.tool()
    def pt_agent_add_dns_record(
        name: StrictStr, hostname: StrictStr, address: StrictStr
    ) -> dict:
        """Ensure an owned server has a DNS A record without replacing a conflict."""
        return _change(agent, "dns.add", name=name, hostname=hostname, address=address)

    @server.tool()
    def pt_agent_dhcp_pool(name: StrictStr, port: StrictStr, pool: StrictStr) -> dict:
        """Read a single DHCP pool without changing the default pool or exclusions."""
        return _observe(agent, "dhcp.pool.observe", name=name, port=port, pool=pool)
