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
from .ios import IOS_FIELDS, validate_ios
from .scale import SCALE_FIELDS, validate_scale
from .services import SERVICE_FIELDS, SERVICE_READS, SERVICE_REFUSALS, validate_service

ID = re.compile("[a-f0-9]{32}")
BUILD = re.compile("[a-f0-9]{64}")
_MAX_MESSAGE = 1 << 20
READS = (
    frozenset(
        {
            "hello",
            "ios.state",
            "topology.observe",
            "module.observe",
            "lab.observe",
            "endpoint.batch",
        }
    )
    | SERVICE_READS
)
_FIELDS = {
    **IOS_FIELDS,
    **SERVICE_FIELDS,
    **SCALE_FIELDS,
    "lab.observe": set(),
    "lab.delete": {"name"},
    "module.observe": {"name"},
    "module.install": {"name", "slot", "model", "power_cycle"},
    "ios.state": {"name"},
    "ios.query": {"name", "query"},
    "ios.hostname": {"name", "hostname"},
    "topology.observe": set(),
    "device.create": {"name", "model", "type", "x", "y"},
    "link.create": {"device_a", "port_a", "device_b", "port_b", "cable"},
    "endpoint.dhcp": {"name", "port"},
    "endpoint.static": {"name", "port", "address", "mask", "gateway", "dns"},
}


_FIELDS["lab.create"] = _FIELDS["device.create"]
_FIELDS["lab.connect"] = _FIELDS["lab.disconnect"] = _FIELDS["link.create"]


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
            if value == "0/0":
                return True
            return bool(re.fullmatch("0|[1-9][0-9]{0,2}", value)) and int(value) <= 255
        if key == "hostname":
            return bool(
                re.fullmatch("[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", value)
            )
        if key == "query":
            return value in {
                "show_ip_interface_brief",
                "show_ip_route",
                "show_vlan_brief",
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
    for fields, validator in (
        (IOS_FIELDS, validate_ios),
        (SERVICE_FIELDS, validate_service),
        (SCALE_FIELDS, validate_scale),
    ):
        if request.name in fields:
            if not validator(request.name, args):
                raise AgentError("INVALID_REQUEST")
            return args
    if request.name in {"lab.connect", "lab.disconnect"} and (
        args.get("cable") in (8107, 8109, 8112)
        or args.get("device_a") == args.get("device_b")
    ):
        raise AgentError("INVALID_REQUEST")
    if (
        request.name == "module.install"
        and args.get("slot") == "0/0"
        and args.get("model") != "HWIC-2T"
    ):
        raise AgentError("INVALID_REQUEST")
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
        or doc["version"] not in ("1.0.0", "1.1.0")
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


# Only failures known to precede every native effect can release a mutation.
_BEFORE_HANDLER = {
    "EXPIRED",
    "INVALID_ARGUMENTS",
    "HELLO_REQUIRED",
    "UNSUPPORTED_OPERATION",
    "SOURCE_UNVERIFIED",
    "NOT_AUTHORIZED",
    "AUTHORIZATION_UNAVAILABLE",
    "SESSION_CLOSED",
    "REQUEST_CHANGED",
    "RESULT_TOO_LARGE",
    "RESULT_NOT_SERIALIZABLE",
}
_UNCERTAIN = {"HANDLER_FAILED", "RESULT_TOO_LARGE", "RESULT_NOT_SERIALIZABLE"}
_ENDPOINT_REFUSALS = {"DEVICE_MISSING", "PORT_MISSING", "UNSUPPORTED_HOST_PORT"}
_IOS_REFUSALS = {
    "DEVICE_MISSING",
    "IOS_UNAVAILABLE",
    "IPC_LINE_BUSY",
    "CONSOLE_BUSY",
    "PROMPT_NOT_READY",
}
_BEFORE_EFFECT = {
    "device.create": {
        "MODEL_UNAVAILABLE",
        "INVALID_COUNT",
        "UNKNOWN_DEVICE_NAME",
        "DUPLICATE_NAME",
    },
    "link.create": {"DEVICE_MISSING", "PORT_MISSING", "SAME_PORT", "PORT_NOT_FREE"},
    "endpoint.static": _ENDPOINT_REFUSALS,
    "endpoint.dhcp": _ENDPOINT_REFUSALS,
    "module.install": {
        "DEVICE_MISSING",
        "POWER_UNOBSERVABLE",
        "INVALID_COUNT",
        "MODULE_UNOBSERVABLE",
        "SLOT_MISSING",
        "UNKNOWN_SLOT_PATH",
        "SLOT_OCCUPIED",
        "MODULE_TYPE_UNSUPPORTED",
        "MODULE_MODEL_UNAVAILABLE",
        "MODULE_INSTALL_UNAVAILABLE",
    },
    "ios.hostname": _IOS_REFUSALS,
    "ios.query": _IOS_REFUSALS | {"IPC_LINE_BUSY"},
}


_LAB_GUARDS = {
    "LAB_UNAVAILABLE",
    "LAB_SESSION_INVALID",
    "LAB_FILE_UNSAFE",
    "LAB_NETWORK_MISMATCH",
    "LAB_WORKSPACE_MISMATCH",
    "LAB_CONTEXT_UNAVAILABLE",
    "LAB_NOT_EMPTY",
    "LAB_CHANGED",
    "LAB_QUARANTINED",
    "LAB_NOT_OWNED",
}
_BEFORE_EFFECT.update(SERVICE_REFUSALS)
for _op in IOS_FIELDS:
    _BEFORE_EFFECT[_op] = _IOS_REFUSALS | {
        "IPC_LINE_BUSY",
        "PORT_MISSING",
        "IOS_WRONG_ROLE",
    }
_BEFORE_EFFECT["lab.create"] = _BEFORE_EFFECT["device.create"]
_BEFORE_EFFECT["lab.delete"] = {"LAB_ATTACHED"}
_BEFORE_EFFECT["lab.connect"] = _BEFORE_EFFECT["link.create"] | {"LAB_LINK_MISMATCH"}
_BEFORE_EFFECT["lab.disconnect"] = {"LAB_LINK_MISMATCH"}
for _op, _reasons in _BEFORE_EFFECT.items():
    _BEFORE_EFFECT[_op] = _reasons | _LAB_GUARDS

# This reader reports its own typed guards only. Do not accept write guards.
_BEFORE_EFFECT["module.observe"] = {
    "DEVICE_MISSING",
    "POWER_UNOBSERVABLE",
    "INVALID_COUNT",
    "MODULE_UNOBSERVABLE",
    "UNKNOWN_SLOT_PATH",
}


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
    elif outcome == "REFUSED" and value is None:
        allowed = _BEFORE_EFFECT.get(name, set()) if started else _BEFORE_HANDLER
        if code not in allowed:
            raise AgentError("INVALID_RECEIPT")
    elif (
        outcome != "UNKNOWN"
        or not started
        or name == "hello"
        or value is not None
        or code not in _UNCERTAIN
    ):
        raise AgentError("INVALID_RECEIPT")
    return DispatchResult(key, outcome, started, code, value, identity)
