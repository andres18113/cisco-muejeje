"""Summarize an immutable copy of one agent's out/ directory, entirely offline.

Run python -m scripts.agent_compatibility /path/to/out [--json]. Each line
describes one receipt. OBSERVED means the recorded observations agree at
the stated boundary. The reader supports lab 1.1.0 on 9.0.1.0858. Closed
archives require a handshake and contiguous sequence numbers.
For lab.create, OBSERVED covers the device delta. The placement field
independently compares the requested and observed coordinates. A direct
device.create requires an exact position as well.
Unexercised operations have no compatibility claim. A receipt archive alone
cannot establish LIVE origin, approval, shutdown, V5 equivalence or current
device state.
"""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from packet_tracer_mcp.application.agent_device import _inventory
from packet_tracer_mcp.application.agent_lab import _Inventory
from packet_tracer_mcp.application.agent_module import (
    _board,
    _expected_ports,
    _slot,
    verify_hwic_effect,
)
from packet_tracer_mcp.application.agent_scale import _row
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    RequestKey,
)
from packet_tracer_mcp.domain.catalog.devices import ALL_MODELS
from packet_tracer_mcp.domain.catalog.modules import ALL_MODULES
from packet_tracer_mcp.infrastructure.agent.protocol import (
    _FIELDS,
    BUILD,
    ID,
    READS,
    _unique,
    arguments,
    read_object,
    receipt,
)
from packet_tracer_mcp.shared.utils import resolve_within, safe_name_component


@dataclass
class _Event:
    name: str
    args: dict
    value: dict
    outcome: str
    code: str


def _require(valid: object) -> None:
    if not valid:
        raise AgentError("INVALID_ARCHIVE")


def _identity(hello: dict) -> AgentIdentity:
    # Historical evidence must never participate in current heartbeat discovery.
    state = hello["value"]
    capabilities = state["capabilities"]
    _require(
        hello["name"] == "hello"
        and hello["outcome"] == "COMPLETED"
        and hello["code"] == "OK"
        and hello["started"] is False
        and type(hello["v"]) is int
        and hello["v"] == 1
        and type(state["v"]) is int
        and type(state["last_seq"]) is int
        and type(state["heartbeat_ms"]) is int
        and state["heartbeat_ms"] > 0
        and ID.fullmatch(hello["session"])
        and BUILD.fullmatch(hello["build"])
        and type(capabilities) is list
        and "topology.observe" in capabilities
        and len(set(capabilities)) == len(capabilities)
        and set(capabilities) <= _FIELDS.keys()
    )
    _require(
        state
        == dict(
            v=1,
            module="org.ciscomuejeje.agent",
            version="1.1.0",
            pt="9.0.1.0858",
            session=hello["session"],
            build=hello["build"],
            state="ready",
            last_seq=1,
            capabilities=capabilities,
            heartbeat_ms=state["heartbeat_ms"],
        )
    )
    return AgentIdentity(
        state["build"],
        state["pt"],
        state["session"],
        frozenset(capabilities),
        state["module"],
        state["version"],
    )


def _load(folder: Path) -> tuple[AgentIdentity, list[_Event]]:
    root = folder.absolute()
    _require(root.resolve(strict=True) == root)
    documents: dict[int, dict] = {}
    size = 0
    for path in root.iterdir():
        _require(
            ID.fullmatch(path.stem)
            and path.suffix == ".json"
            and safe_name_component(path.name) == path.name
            and resolve_within(root, path.name) == path
            and path.is_file()
            and path.stat().st_nlink == 1
        )
        size += path.stat().st_size
        _require(size <= 128 << 20 and len(documents) < 10000)
        row = read_object(path)
        _require(
            type(row["seq"]) is int
            and row["seq"] not in documents
            and row["op"] == path.stem == row["end"]
        )
        documents[row["seq"]] = row

    identity = _identity(documents[1])
    events = []
    pin = None
    for seq in range(1, len(documents) + 1):
        row = documents[seq]
        name = row["name"]
        key = RequestKey(identity.session, seq, row["op"])
        body = row["request"]
        _require(type(body) is str and len(body) <= 256 * 1024)
        request = json.loads(body, object_pairs_hook=_unique)
        args = request["args"]
        keys = {"v", "session", "seq", "op", "name", "args", "deadline_ms"}
        if name not in READS:
            keys.add("install")
            pin = pin or request["install"]
            _require(BUILD.fullmatch(pin) and request["install"] == pin)
        _require(
            request.keys() == keys
            and type(request["v"]) is int
            and request["v"] == 1
            and type(request["seq"]) is int
            and request["seq"] == seq
            and type(request["deadline_ms"]) is int
            and request["deadline_ms"] > 0
            and request["session"] == identity.session == row["session"]
            and request["op"] == key.op
            and request["name"] == name
            and row["build"] == identity.build
        )
        if seq == 1:
            _require(
                args == {}
                and row.keys()
                == {
                    "v",
                    "seq",
                    "session",
                    "op",
                    "name",
                    "build",
                    "end",
                    "request",
                    "outcome",
                    "code",
                    "started",
                    "value",
                }
            )
        else:
            _require(name in identity.capabilities)
            arguments(AgentRequest(name, args))
            receipt(row, key, name, body, identity)
        events.append(
            _Event(name, args, row["value"] or {}, row["outcome"], row["code"])
        )
    return identity, events


def _lab(window: list[_Event]) -> str:
    if len(window) != 5:
        return "PARTIAL"
    left, first, change, right, last = window
    for ledger, topology in ((left, first), (right, last)):
        if (
            (ledger.name, topology.name) != ("lab.observe", "topology.observe")
            or not ledger.value
            or not topology.value
        ):
            return "PARTIAL"
    before = _Inventory.compare(left.value, first.value)
    after = _Inventory.compare(right.value, last.value)
    args = change.args
    expected = before.expect(change.name, args)
    if change.value != expected or any(
        type(change.value[k]) is not type(v) for k, v in expected.items()
    ):
        return "CONTRADICTED"
    if change.name == "lab.create":
        added = after.devices[args["name"]]
        before.devices[args["name"]] = dict(args, x=added["x"], y=added["y"])
    return "OBSERVED" if before.matches(after) else "CONTRADICTED"


def _direct_create(window: list[_Event]) -> str:
    """Bind the new device to an acknowledged delta between consecutive snapshots."""
    if len(window) != 3:
        return "PARTIAL"
    before, change, after = window
    if any(e.name != "topology.observe" or not e.value for e in (before, after)):
        return "PARTIAL"
    target = {k: change.args[k] for k in ("name", "model", "type")}
    ack = change.value
    if (
        ack != dict(target, created=True)
        or ack["created"] is not True
        or type(ack["type"]) is not int
    ):
        return "CONTRADICTED"
    prior, links = _inventory(before.value)
    current, remaining = _inventory(after.value)
    added = current.pop(target["name"], None)
    if (
        prior != current
        or links != remaining
        or not added
        or not target.items() <= added.items()
    ):
        return "CONTRADICTED"
    return "OBSERVED"


def _placement(record: dict, args: dict, fresh: dict | None) -> None:
    requested = [args["x"], args["y"]]
    if fresh is None:
        record["placement"] = "UNOBSERVABLE"
        record["position"] = dict(
            requested=requested, observed=None, exact=None, reason=record["result"]
        )
        return
    observed = [fresh["x"], fresh["y"]]
    exact = observed == requested
    record["position"] = dict(requested=requested, observed=observed, exact=exact)
    record["placement"] = "MATCH" if exact else "MISMATCH"
    if not exact and record["operation"] == "device.create":
        record["result"] = "CONTRADICTED"


def _modules(value: dict, pt: str) -> None:
    _require(type(value["power"]) is bool and type(value["modules"]) is list)
    if any(card["slot"] is None for card in value["modules"]):
        # Only the expanded 2911 profile permits one unlocated child. The
        # installation check separately requires a child-free stock reading.
        _, expanded = _expected_ports(pt)
        _board(value, expanded)
        return
    observed = set()
    for card in value["modules"]:
        slot = _slot(card, nested=True)
        _require(
            slot not in observed
            and (
                card["model"] is None
                or (isinstance(card["model"], str) and card["model"].strip())
            )
        )
        observed.add(slot)
    if "slots" in value or "ports" in value or "booting" in value:
        slots = value["slots"]
        ports = value["ports"]
        _require(
            type(slots) is list
            and type(ports) is list
            and len({_slot(row, nested=True) for row in slots}) == len(slots)
            and all(type(port) is str and port.strip() for port in ports)
            and len(set(ports)) == len(ports)
        )
    if "booting" in value:
        _require(type(value["booting"]) is bool)


def _hardware(events: list[_Event], index: int, pt: str) -> str:
    # Native module rows cannot establish exact card identity or placement.
    change = events[index]
    target = {"name": change.args["name"]}
    if change.args["slot"] != "0/0" or change.args["model"] != "HWIC-2T":
        return "UNOBSERVABLE"
    if change.value != {"applied": True, "power_restored": True} or not all(
        v is True for v in change.value.values()
    ):
        return "CONTRADICTED"
    stock, expanded = _expected_ports(pt)
    sequences = []
    for direction, ports in ((-1, stock), (1, expanded)):
        j = index + direction
        observations = []
        board = None
        while 0 <= j < len(events) and events[j].name == "module.observe":
            state = events[j]
            if state.args != target or not state.value:
                return "PARTIAL"
            # Boot-time serial ports may still be absent. The stable observation
            # and subsequent topology must both show the complete measured set.
            current_board = _board(state.value, ports)
            _require(board is None or current_board == board)
            board = current_board
            observations.append(state.value)
            j += direction
            if direction == 1 and not state.value["booting"]:
                break
        if (
            not observations
            or j < 0
            or j >= len(events)
            or events[j].name != "topology.observe"
            or not events[j].value
        ):
            return "PARTIAL"
        if direction < 0:
            observations.reverse()
        if (
            not all(s["booting"] for s in observations[:-1])
            or observations[-1]["booting"]
        ):
            return "PARTIAL"
        sequences.append((events[j].value, observations[-1]))
    (before, prior), (after, current) = sequences
    verify_hwic_effect(target["name"], pt, before, prior, current, after)
    return "OBSERVED"


def _endpoints(event: _Event) -> list:
    if event.name == "endpoint.observe":
        targets, results = [event.args], [event.value]
    else:
        targets, results = event.args["targets"], event.value["results"]
    _require(
        isinstance(results, list)
        and len(targets) == len(results)
        and all(_row(t, r) for t, r in zip(targets, results, strict=True))
    )
    return results


def _readback(events: list[_Event], index: int, pt: str) -> str:
    event = events[index]
    if event.name == "hello":
        return "RECORDED"
    if event.outcome != "COMPLETED":
        return event.outcome
    if event.name == "device.create":
        return _direct_create(events[index - 1 : index + 2])
    if event.name.startswith("lab.") and event.name != "lab.observe":
        return _lab(events[max(0, index - 2) : index + 3])
    if event.name == "lab.observe":
        if event.value.get("state") == "REFUSED":
            return "REFUSED"
        if (
            index + 1 >= len(events)
            or events[index + 1].name != "topology.observe"
            or not events[index + 1].value
        ):
            return "UNOBSERVABLE"
        _Inventory.compare(event.value, events[index + 1].value)
        return "OBSERVED"
    if event.name == "topology.observe":
        _inventory(event.value)
        return "OBSERVED"
    if event.name == "module.install":
        return _hardware(events, index, pt)
    if event.name == "module.observe":
        _modules(event.value, pt)
        return "PARTIAL" if event.value.get("booting") else "OBSERVED"
    if event.name in {"endpoint.batch", "endpoint.observe"}:
        rows = _endpoints(event)
        missing = sum("error" in r for r in rows)
        if missing:
            return "UNOBSERVABLE" if missing == len(rows) else "PARTIAL"
        return "OBSERVED"
    return "UNOBSERVABLE"


def _summarize(identity: AgentIdentity, events: list[_Event]) -> dict:
    records = []
    devices: dict[str, dict] = {}
    aliases: dict[str, int] = {}
    pending = {}
    owned: dict[int, dict] = {}
    next_id = 0
    for index, event in enumerate(events):
        name, args = event.name, event.args
        try:
            result = _readback(events, index, identity.pt)
        except (AgentError, KeyError, TypeError, ValueError, AttributeError):
            result = "CONTRADICTED"
        if name == "topology.observe":
            devices = _inventory(event.value)[0] if result == "OBSERVED" else {}
            aliases = {k: v for k, v in aliases.items() if k in devices}
        catalog = devices
        if name == "lab.observe":
            catalog = (
                {d["name"]: d for d in event.value["devices"]}
                if result == "OBSERVED"
                else {}
            )
        subjects = []
        if name in {"lab.observe", "topology.observe"}:
            subjects = list(catalog)
        elif "targets" in args:
            subjects = [target["name"] for target in args["targets"]]
        elif "device_a" in args:
            subjects = [args["device_a"], args["device_b"]]
        elif "name" in args:
            subjects = [args["name"]]
        targets = []
        for subject in dict.fromkeys(subjects):
            if subject not in aliases:
                next_id += 1
                aliases[subject] = next_id
            spec = (
                args
                if name in {"lab.create", "device.create"}
                else catalog.get(subject, {})
            )
            model = spec.get("model")
            targets.append(
                {
                    "device": aliases[subject],
                    "model": model if model in ALL_MODELS else "UNLISTED",
                }
            )
        record = {
            "seq": index + 1,
            "operation": name,
            "devices": targets,
            "dispatch": event.outcome,
            "code": event.code,
            "result": result,
        }
        if name in {"lab.create", "device.create"}:
            fresh = None
            if result == "OBSERVED":
                device = args["name"]
                offset = 2 if name == "lab.create" else 1
                fresh = _inventory(events[index + offset].value)[0][device]
                if name == "lab.create":
                    owned[aliases[device]] = fresh
            _placement(record, args, fresh)
        elif name == "lab.delete" and event.outcome != "REFUSED":
            owned.pop(aliases[args["name"]], None)
        if name == "module.install":
            if result == "OBSERVED":
                created = owned.get(aliases[args["name"]])
                if created is None:
                    result = record["result"] = "PARTIAL"
                elif created != devices[args["name"]]:
                    result = record["result"] = "CONTRADICTED"
            record.update(
                identity="UNOBSERVABLE", placement="UNOBSERVABLE", port_effect=result
            )
            if result == "OBSERVED":
                record.update(
                    result="PARTIAL",
                    power_restored=True,
                    added_ports=list(ALL_MODULES["HWIC-2T"].ports_added),
                )
            record["module"] = (
                args["model"] if args["model"] in ALL_MODULES else "UNLISTED"
            )
        if name == "endpoint.static" and event.outcome == "COMPLETED":
            if (
                event.value.keys() == {"configured"}
                and event.value["configured"] is True
            ):
                pending[args["name"], args["port"]] = (record, dict(args, dhcp=False))
            else:
                pending.clear()
                record["result"] = "CONTRADICTED"
        elif name in {"endpoint.batch", "endpoint.observe"} and result in {
            "OBSERVED",
            "PARTIAL",
        }:
            for row in _endpoints(event):
                pair = pending.pop((row["name"], row["port"]), None)
                if pair and "error" not in row:
                    change, expected = pair
                    change["result"] = "OBSERVED" if row == expected else "CONTRADICTED"
                    change["readback_seq"] = index + 1
        else:
            pending.clear()
        records.append(record)
    return {
        "scope": "OFFLINE_RECEIPTS",
        "pt": identity.pt,
        "version": identity.version,
        "build": identity.build,
        "counts": dict(Counter(r["result"] for r in records)),
        "unexercised": sorted(
            identity.capabilities - {r["operation"] for r in records}
        ),
        "records": records,
    }


def report(folder: Path) -> dict:
    """Read one recorded session without sending requests or exposing payload data."""
    try:
        return _summarize(*_load(folder))
    except (
        AgentError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        OverflowError,
    ) as exc:
        raise AgentError("INVALID_ARCHIVE") from exc


def main() -> None:
    """Write a redacted table or JSON on stdout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        summary = report(args.folder)
    except AgentError:
        parser.exit(2, "INVALID_ARCHIVE\n")
    if args.json:
        print(json.dumps(summary, sort_keys=True))
        return
    print("OFFLINE_RECEIPTS", summary["pt"], summary["version"], summary["build"])
    print("SEQ", "OPERATION", "DEVICES", "DISPATCH", "CODE", "RESULT", sep="\t")
    for row in summary["records"]:
        targets = ",".join(f"{d['device']}:{d['model']}" for d in row["devices"])
        if "position" in row:
            pos = row["position"]
            targets += f" placement={row['placement']} requested={pos['requested']} observed={pos['observed']}"
        if "module" in row:
            targets += f" {row['module']} ports={row['port_effect']} identity=UNOBSERVABLE placement=UNOBSERVABLE"
        print(
            row["seq"],
            row["operation"],
            targets or "-",
            row["dispatch"],
            row["code"],
            row["result"],
            sep="\t",
        )
    print("UNEXERCISED", ",".join(summary["unexercised"]) or "-", sep="\t")


if __name__ == "__main__":
    main()
