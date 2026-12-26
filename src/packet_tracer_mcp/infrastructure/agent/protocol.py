"""Version-one agent message checks. No executable source is accepted."""

import ipaddress
import json
import re
import time
from pathlib import Path

from ...application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    DispatchResult,
    RequestKey,
)

ID = re.compile("[a-f0-9]{32}")
BUILD = re.compile("[a-f0-9]{64}")
_MAX_MESSAGE = 1 << 20
READS = frozenset({"hello", "topology.observe", "module.observe"})
_FIELDS = {
    "module.observe": {"name"},
    "module.install": {"name", "slot", "model", "power_cycle"},
    "ios.query": {"name", "query"},
    "ios.hostname": {"name", "hostname"},
    "topology.observe": set(),
    "device.create": {"name", "model", "type", "x", "y"},
    "link.create": {"device_a", "port_a", "device_b", "port_b", "cable"},
    "endpoint.dhcp": {"name", "port"},
    "endpoint.static": {"name", "port", "address", "mask", "gateway", "dns"},
}


def _valid_argument(key: str, value: object) -> bool:
    if key == "power_cycle":
        return value is True
    if key in ("x", "y"):
        return type(value) in (int, float) and -100000 <= value <= 100000
    if key == "type":
        return type(value) is int and 0 <= value <= 40
    if key == "cable":
        return type(value) is int and 8100 <= value <= 8114
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        if key == "slot":
            return bool(re.fullmatch("0|[1-9][0-9]{0,2}", value)) and int(value) <= 255
        if key == "hostname":
            return bool(
                re.fullmatch("[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", value)
            )
        if key == "query":
            return value in {
                "show_ip_interface_brief",
                "show_interfaces_trunk",
                "show_etherchannel_summary",
            }
        if key in ("address", "mask", "gateway", "dns"):
            number = int(ipaddress.IPv4Address(value))
            inverse = number ^ 0xFFFFFFFF
            return key != "mask" or inverse & (inverse + 1) == 0
        return 0 < len(value.encode("utf-16-le")) <= 256 and not re.search(
            r"[\x00-\x1f\x7f]", value
        )
    except ValueError:
        return False


def arguments(request: AgentRequest) -> dict[str, object]:
    """Copy and validate every field before opening the session."""
    if not isinstance(request.name, str) or type(request.args) is not dict:
        raise AgentError("INVALID_REQUEST")
    args = request.args.copy()
    if _FIELDS.get(request.name) != args.keys() or not all(
        _valid_argument(key, value) for key, value in args.items()
    ):
        raise AgentError("INVALID_REQUEST")
    return args


def _unique(items: list[tuple[str, object]]) -> dict:
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("Duplicate field")
    return result


def read_object(path: Path) -> dict:
    """Reject partial, oversized, duplicate-key and non-finite JSON documents."""
    with path.open("rb") as stream:
        data = stream.read(_MAX_MESSAGE + 1)
    if len(data) > _MAX_MESSAGE:
        raise AgentError("DOCUMENT_TOO_LARGE")
    try:
        record = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique)
        json.dumps(record, allow_nan=False, ensure_ascii=False).encode()
    except (ValueError, RecursionError) as exc:
        raise AgentError("MALFORMED_DOCUMENT") from exc
    if type(record) is not dict:
        raise AgentError("MALFORMED_DOCUMENT")
    return record


def identity_for(doc: dict, session: str, build: str) -> AgentIdentity:
    """Bind module, runtime and capability claims to expectations."""
    expected = {
        "v",
        "module",
        "version",
        "build",
        "pt",
        "session",
        "heartbeat_ms",
        "state",
        "last_seq",
        "capabilities",
    }
    if doc.keys() != expected or type(doc["v"]) is not int or doc["v"] != 1:
        raise AgentError("PROTOCOL_MISMATCH")
    caps = doc["capabilities"]
    if (
        doc["module"] != "org.ciscomuejeje.agent"
        or doc["version"] != "1.0.0"
        or doc["pt"] != "9.0.1.0858"
        or doc["session"] != session
        or doc["build"] != build
        or type(doc["last_seq"]) is not int
        or not 0 <= doc["last_seq"] <= 10000
        or type(caps) is not list
        or not all(isinstance(c, str) and c in _FIELDS for c in caps)
        or len(set(caps)) != len(caps)
        or "topology.observe" not in caps
    ):
        raise AgentError("IDENTITY_MISMATCH")
    if doc["state"] != "ready":
        raise AgentError("ENGINE_UNAVAILABLE")
    if (
        type(doc["heartbeat_ms"]) is not int
        or not 0 <= int(time.time() * 1000) - doc["heartbeat_ms"] <= 10000
    ):
        raise AgentError("STALE_ENGINE")
    return AgentIdentity(
        build, doc["pt"], session, frozenset(caps), doc["module"], doc["version"]
    )


def receipt(
    doc: dict, key: RequestKey, name: str, body: str, identity: AgentIdentity
) -> DispatchResult:
    """Require a complete, internally consistent response to this exact request."""
    expected = {
        "v": 1,
        "session": key.session,
        "seq": key.seq,
        "op": key.op,
        "name": name,
        "build": identity.build,
        "request": body,
        "end": key.op,
    }
    if doc.keys() != expected.keys() | {"code", "value", "outcome", "started"} or any(
        type(doc[k]) is not type(v) or doc[k] != v for k, v in expected.items()
    ):
        raise AgentError("UNBOUND_RECEIPT")
    outcome, started, code, value = (
        doc[k] for k in ("outcome", "started", "code", "value")
    )
    if (
        not isinstance(code, str)
        or not re.fullmatch("[A-Z][A-Z0-9_]{0,63}", code)
        or type(started) is not bool
    ):
        raise AgentError("INVALID_RECEIPT")
    if outcome == "COMPLETED":
        if started != (name != "hello") or code != "OK" or type(value) is not dict:
            raise AgentError("INVALID_RECEIPT")
        if name == "hello" and (
            identity_for(value, key.session, identity.build) != identity
            or value["last_seq"] != 1
        ):
            raise AgentError("HANDSHAKE_MISMATCH")
    elif (
        outcome not in ("REFUSED", "UNKNOWN")
        or code == "OK"
        or value is not None
        or (outcome == "REFUSED" and started)
    ):
        raise AgentError("INVALID_RECEIPT")
    return DispatchResult(key, outcome, started, code, value, identity)
