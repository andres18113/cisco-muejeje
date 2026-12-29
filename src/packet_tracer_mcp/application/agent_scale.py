"""Observe endpoints in order, preserving page evidence across read failures."""

import ipaddress
import re

from .ports.endpoint_page import PAGE_SIZE, valid_targets
from .ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    DispatchResult,
    PacketTracerAgent,
)

_MAX_TARGETS = 1024


def _row(target: dict, item: object, parsed: dict[str, int]) -> bool:
    if type(item) is not dict or any(item.get(k) != v for k, v in target.items()):
        return False
    if item.keys() == {"name", "port", "error"}:
        return item["error"] == "UNOBSERVABLE"
    if item.keys() != {"name", "port", "address", "mask", "gateway", "dns", "dhcp"}:
        return False
    try:
        for field in ("address", "mask", "gateway", "dns"):
            literal = item[field]
            if type(literal) is not str:
                return False
            number = parsed.get(literal)
            if number is None:
                number = int(ipaddress.IPv4Address(literal))
                parsed[literal] = number
            if field == "mask":
                inverse = number ^ 0xFFFFFFFF
                if inverse & (inverse + 1):
                    return False
    except ValueError:
        return False
    return type(item["dhcp"]) is bool


def _valid_rows(targets: list[dict], rows: list) -> bool:
    # Repeated DNS, gateway and mask literals share parsing only within this
    # receipt. Field semantics still apply to each occurrence.
    parsed: dict[str, int] = {}
    return all(_row(t, r, parsed) for t, r in zip(targets, rows, strict=True))


def _bound(reply: DispatchResult, identity: AgentIdentity, pages: list[dict]) -> bool:
    key = reply.key
    return (
        reply.identity == identity
        and key.session == identity.session
        and type(key.seq) is int
        and 2 <= key.seq <= 10000
        and (not pages or key.seq == pages[-1]["seq"] + 1)
        and isinstance(key.op, str)
        and re.fullmatch("[a-f0-9]{32}", key.op) is not None
        and all(page["op"] != key.op for page in pages)
    )


def observe_endpoints(agent: PacketTracerAgent, targets: list[dict]) -> dict:
    """Collect ordered observations. No partial result authorizes mutation."""
    pages: list[dict] = []
    results: list[dict] = []

    def report(outcome: str, code: str) -> dict:
        return {
            "outcome": "PARTIAL" if results and code != "OK" else outcome,
            "code": code,
            "verified": False,
            "pages": pages,
            "results": results,
        }

    if not valid_targets(targets, _MAX_TARGETS):
        return report("NOT_SUBMITTED", "INVALID_TARGETS")
    pending = [target.copy() for target in targets]
    try:
        identity = agent.identity()
        if "endpoint.batch" not in identity.capabilities:
            return report("NOT_SUBMITTED", "UNSUPPORTED_OPERATION")
        for i in range(0, len(pending), PAGE_SIZE):
            chunk = pending[i : i + PAGE_SIZE]
            request = AgentRequest(
                "endpoint.batch", {"targets": [t.copy() for t in chunk]}
            )
            reply = agent.dispatch(request)
            if not _bound(reply, identity, pages):
                return report("UNKNOWN", "UNBOUND_RECEIPT")
            pages.append(
                {
                    "session": identity.session,
                    "build": identity.build,
                    "module": identity.module,
                    "version": identity.version,
                    "pt": identity.pt,
                    "op": reply.key.op,
                    "seq": reply.key.seq,
                    "outcome": reply.outcome,
                    "started": reply.started,
                    "code": reply.code,
                }
            )
            if reply.outcome != "COMPLETED":
                return report(
                    reply.outcome,
                    reply.code if reply.code != "OK" else "INVALID_RECEIPT",
                )
            value = reply.value
            if (
                reply.started is not True
                or reply.code != "OK"
                or type(value) is not dict
                or value.keys() != {"results"}
                or type(value["results"]) is not list
                or len(value["results"]) != len(chunk)
                or not _valid_rows(chunk, value["results"])
            ):
                return report("UNKNOWN", "INVALID_READBACK")
            results.extend(value["results"])
    except AgentError as exc:
        return report("NOT_SUBMITTED", exc.code)
    if any("error" in item for item in results):
        return report("PARTIAL", "ENDPOINT_UNOBSERVABLE")
    return report("COMPLETED", "OK")
