"""Single-device creation on the first-party port, with independent readback."""

import math
import re

from .ports.packet_tracer_agent import AgentError, AgentRequest, PacketTracerAgent


def _label(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and value.isprintable()
        and len(value.encode("utf-16-le")) <= 256
    )


def _device(row: dict, *, observation: bool = False) -> bool:
    return (
        _label(row.get("name"))
        and _label(row.get("model"))
        and type(row.get("type")) is int
        and (
            0 <= row["type"] <= 40
            or (
                observation
                and row["type"] == 45
                and row.get("model") == "Power Distribution Device"
                and row.get("ports") == []
            )
        )
        and all(
            type(row.get(k)) in (int, float) and -100000 <= row[k] <= 100000
            for k in ("x", "y")
        )
    )


def _read_device(row: dict) -> bool:
    # The viewer can observe devices outside the creation catalog or canvas.
    return (
        _label(row.get("name"))
        and _label(row.get("model"))
        and type(row.get("type")) is int
        and all(
            type(n) is int or (type(n) is float and math.isfinite(n))
            for n in (row.get("x"), row.get("y"))
        )
    )


def _inventory(value: object, *, read_only: bool = False) -> tuple[dict, list]:
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("devices"), list)
        or not isinstance(value.get("links"), list)
    ):
        raise AgentError("INVALID_INVENTORY")
    devices = {}
    for row in value["devices"]:
        if (
            not isinstance(row, dict)
            or not (_read_device(row) if read_only else _device(row, observation=True))
            or row["name"] in devices
            or not isinstance(row.get("ports"), list)
            or not all(
                isinstance(port, str)
                and _label(port.partition("=")[0] if read_only else port)
                for port in row["ports"]
            )
        ):
            raise AgentError("INVALID_DEVICE")
        devices[row["name"]] = row
    for link in value["links"]:
        if (
            not isinstance(link, dict)
            or not _label(link.get("port_a"))
            or not _label(link.get("device_a"))
            or link["device_a"] not in devices
        ):
            raise AgentError("INVALID_LINK")
        if "device_b" not in link or "port_b" not in link:
            raise AgentError("INVALID_LINK")
        if link["device_b"] is not None or link["port_b"] is not None:
            if (
                not _label(link["device_b"])
                or link["device_b"] not in devices
                or not _label(link["port_b"])
            ):
                raise AgentError("INVALID_LINK")
    return devices, value["links"]


def create_device(
    agent: PacketTracerAgent, args: dict[str, object], *, allow_existing: bool = False
) -> dict[str, object]:
    """Return dispatch, verification and bound receipts for one attempted addition.

    A completed dispatch alone cannot establish success. Only a matching fresh
    read in the original session verifies the exact requested change. With
    allow_existing=True the prior devices and links must also remain unchanged.
    """
    evidence: list[dict] = []
    dispatch = "NOT_SUBMITTED"

    def report(code: str, verification: str = "UNOBSERVABLE") -> dict[str, object]:
        return {
            "outcome": dispatch,
            "dispatch": dispatch,
            "verification": verification,
            "verified": verification == "VERIFIED",
            "code": code,
            "evidence": evidence,
        }

    if (
        type(args) is not dict
        or set(args) != {"name", "type", "model", "x", "y"}
        or not _device(args)
    ):
        return report("INVALID_REQUEST")
    target = args.copy()
    try:
        identity = agent.identity()
        if not {"topology.observe", "device.create"} <= identity.capabilities:
            return report("UNSUPPORTED_OPERATION")

        def request(name: str, body: dict):
            nonlocal dispatch
            result = agent.dispatch(AgentRequest(name, body))
            if name == "device.create":
                # Adapter exceptions precede publication. Validate any
                # returned receipt before upgrading the dispatch fact.
                dispatch = "UNKNOWN"
            key = result.key
            if (
                result.identity != identity
                or key.session != identity.session
                or type(key.seq) is not int
                or not 2 <= key.seq <= 10000
                or (evidence and key.seq != evidence[-1]["seq"] + 1)
                or not isinstance(key.op, str)
                or not re.fullmatch("[a-f0-9]{32}", key.op)
                or any(e["op"] == key.op for e in evidence)
            ):
                raise AgentError("UNBOUND_RECEIPT")
            evidence.append(
                {
                    "name": name,
                    "session": key.session,
                    "seq": key.seq,
                    "op": key.op,
                    "build": identity.build,
                    "module": identity.module,
                    "version": identity.version,
                    "pt": identity.pt,
                    "outcome": result.outcome,
                    "started": result.started,
                    "code": result.code,
                }
            )
            if result.outcome == "COMPLETED" and (
                result.started is not True or result.code != "OK"
            ):
                raise AgentError("INVALID_RECEIPT")
            return result

        def observe():
            result = request("topology.observe", {})
            if result.outcome != "COMPLETED":
                raise AgentError(result.code)
            return _inventory(result.value)

        prior, links = observe()
        name = target["name"]
        if name in prior:
            return report("DUPLICATE_NAME")
        if allow_existing is not True and (prior or links):
            return report("EMPTY_LAB_REQUIRED")

        created = request("device.create", target.copy())
        if created.outcome != "COMPLETED":
            if created.outcome == "REFUSED" and type(created.started) is bool:
                dispatch = "REFUSED"
            return report(created.code)
        expected = {
            "created": True,
            "name": name,
            "model": target["model"],
            "type": target["type"],
        }
        if (
            created.value != expected
            or created.value["created"] is not True
            or type(created.value["type"]) is not int
        ):
            return report("CREATE_RECEIPT_MISMATCH")
        dispatch = "COMPLETED"
        after, observed_links = observe()
        added = after.pop(name, None)
        if after != prior or observed_links != links:
            return report("INVENTORY_DRIFT", "CONTRADICTED")
        if added is None or any(added[k] != value for k, value in target.items()):
            return report("DEVICE_MISMATCH", "CONTRADICTED")
        return report("OK", "VERIFIED")
    except AgentError as exc:
        return report(exc.code)
