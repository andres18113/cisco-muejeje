"""Verify configured IOS port values without inferring link or forwarding state."""

import re
from ipaddress import IPv4Address, IPv4Network

from .ports.packet_tracer_agent import (
    AgentError,
    AgentRequest,
    DispatchResult,
    PacketTracerAgent,
    RequestKey,
)


def _observed_port(value: object, port: object, operation: str) -> dict:
    rows = value.get("ports") if isinstance(value, dict) else None
    if (
        not isinstance(rows, list)
        or not 1 <= len(rows) <= 512
        or not all(
            isinstance(row, dict)
            and isinstance(row.get("name"), str)
            and row["name"].strip()
            for row in rows
        )
    ):
        raise AgentError("INVALID_READBACK")
    matches = [row for row in rows if row["name"] == port]
    if len(matches) != 1:
        raise AgentError("PORT_UNOBSERVABLE")
    row = matches[0]
    if operation == "ios.address":
        address, mask = row.get("address"), row.get("mask")
        if isinstance(address, str) and isinstance(mask, str):
            try:
                if str(IPv4Network((0, mask)).netmask) == mask:
                    return {"address": str(IPv4Address(address)), "mask": mask}
            except ValueError:
                pass
    else:
        admin, vlan = row.get("admin"), row.get("vlan")
        if type(admin) is int and 0 <= admin <= 3:
            if operation == "ios.trunk":
                return {"admin": admin}
            if type(vlan) is int and 1 <= vlan <= 4094:
                return {"admin": admin, "vlan": vlan}
    raise AgentError("INVALID_READBACK")


def verify_ios_port(
    agent: PacketTracerAgent, operation: str, args: dict, write: DispatchResult
) -> dict:
    """Add independent evidence to a validated admission without changing its outcome."""
    if (
        write.outcome != "COMPLETED"
        or "ios.state" not in write.identity.capabilities
        or operation not in {"ios.address", "ios.access", "ios.trunk"}
    ):
        return {}
    evidence = {}
    try:
        reply = agent.dispatch(AgentRequest("ios.state", {"name": args["name"]}))
        if (
            not isinstance(reply, DispatchResult)
            or reply.identity != write.identity
            or not isinstance(reply.key, RequestKey)
            or reply.key.session != write.key.session
            or type(reply.key.seq) is not int
            or reply.key.seq != write.key.seq + 1
            or reply.key.seq > 10000
            or not isinstance(reply.key.op, str)
            or not re.fullmatch("[a-f0-9]{32}", reply.key.op)
            or reply.key.op == write.key.op
        ):
            raise AgentError("UNBOUND_RECEIPT")
        evidence.update(observation_op=reply.key.op, observation_seq=reply.key.seq)
        if (
            reply.outcome != "COMPLETED"
            or reply.started is not True
            or reply.code != "OK"
        ):
            raise AgentError(reply.code if reply.code != "OK" else "INVALID_READBACK")
        state = reply.value
        last = state.get("last") if type(state) is dict else None
        if (
            type(last) is not dict
            or last.get("name") != args["name"]
            or type(last.get("step")) is not int
            or type(write.value) is not dict
            or last["step"] != write.value.get("accepted")
            or type(last.get("status")) is not int
            or last["status"] != 0
            or state.get("available") is not True
            or type(state.get("hostname")) is not str
            or not re.fullmatch(
                r"[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", state["hostname"]
            )
        ):
            raise AgentError("INVALID_READBACK")
        observed = _observed_port(state, args["port"], operation)
    except AgentError as exc:
        return {**evidence, "observation_code": exc.code}
    if operation == "ios.address":
        expected = {"address": args["address"], "mask": args["mask"]}
    elif operation == "ios.access":
        expected = {"admin": 3, "vlan": args["vlan"]}
    else:
        expected = {"admin": 2}
    match = observed == expected
    return {
        **evidence,
        "observation_code": "OK",
        "observed": {"name": args["name"], "port": args["port"], **observed},
        "verified": match,
        "verification": "VERIFIED" if match else "CONTRADICTED",
    }
