"""Compare observed closed-profile graphs independently of engine success receipts."""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network

from packet_tracer_mcp.application.agent_link import observed_topology
from packet_tracer_mcp.application.ports.packet_tracer_agent import AgentError
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    backend_verified_port_inventory,
)
from scripts.closed_plan import _RENDERED

_PDU = "Power Distribution Device"
_ENDS = {"device_a", "port_a", "device_b", "port_b"}
_CATEGORIES = (
    "devices",
    "coordinates",
    "ports",
    "serial",
    "cables",
    "antennas",
    "addresses",
    "pdus",
)
_IOT = {
    "Smoke Detector",
    "Motion Detector",
    "Temperature Monitor",
    "Humiture Monitor",
    "Webcam",
}


def _validate_plan(plan):
    if not isinstance(plan, dict) or type(plan.get("profile")) is not str:
        raise AgentError("INVALID_PLAN")
    raw = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if hashlib.sha256(raw.encode("ascii")).hexdigest() != _RENDERED.get(
        plan["profile"]
    ):
        raise AgentError("UNBOUND_PLAN")


def _edge(a, pa, b, pb):
    return tuple(sorted(((a, pa), (b, pb))))


@dataclass
class _Graph:
    devices: dict
    coordinates: dict
    ports: dict
    serial: dict
    cables: dict
    antennas: dict
    addresses: dict
    pdus: dict


def _read(graph) -> _Graph:
    if not isinstance(graph, dict) or graph.keys() != {"devices", "links"}:
        raise AgentError("INVALID_INVENTORY")
    for key, limit in (("devices", 512), ("links", 1024)):
        if not isinstance(graph[key], list) or len(graph[key]) > limit:
            raise AgentError("INVALID_INVENTORY")
    for row in graph["devices"]:
        if (
            not isinstance(row, dict)
            or row.keys() != {"name", "model", "type", "x", "y", "ports"}
            or type(row["type"]) is not int
            or not 0 <= row["type"] <= 2000
            or not isinstance(row["ports"], list)
            or len(row["ports"]) > 512
        ):
            raise AgentError("INVALID_DEVICE")
    links = []
    for edge in graph["links"]:
        if not isinstance(edge, dict) or edge.keys() not in (_ENDS, _ENDS | {"type"}):
            raise AgentError("INVALID_LINK")
        if "type" in edge and (
            type(edge["type"]) is not int or edge["device_b"] is None
        ):
            raise AgentError("INVALID_CABLE_TYPE")
        links.append({k: edge[k] for k in _ENDS})
    # This also rejects duplicate device labels, duplicate normalized ports,
    # malformed suffixes, half-links and reuse across cables and antennas.
    rows, _, addresses = observed_topology(dict(devices=graph["devices"], links=links))
    view = _Graph({}, {}, {}, {}, {}, {}, addresses, {})
    for name, d in rows.items():
        if d["type"] == 45 or d["model"] == _PDU:
            if d["type"] != 45 or d["model"] != _PDU or d["ports"]:
                raise AgentError("INVALID_PDU")
            view.pdus[name] = [d["x"], d["y"]]
            continue
        view.devices[name] = (d["model"], d["type"])
        view.coordinates[name] = (d["x"], d["y"])
        ports = sorted(p.partition("=")[0] for p in d["ports"])
        view.ports[name] = ports
        serial = [p for p in ports if p.startswith("Serial")]
        if serial:
            view.serial[name] = serial
    for edge in graph["links"]:
        a, pa, b, pb = (edge[k] for k in ("device_a", "port_a", "device_b", "port_b"))
        if b is None:
            if a in view.antennas:
                raise AgentError("MULTIPLE_ANTENNAS")
            view.antennas[a] = pa
        else:
            view.cables[_edge(a, pa, b, pb)] = edge.get("type")
    return view


def _diff(expected, observed):
    return [
        dict(
            key=k,
            expected=expected.get(k),
            observed=observed.get(k),
            change="missing"
            if k not in observed
            else "unexpected"
            if k not in expected
            else "different",
        )
        for k in sorted(expected.keys() | observed.keys())
        if k not in expected or k not in observed or expected[k] != observed[k]
    ]


def _expected_ports(plan, d):
    model = d["model"]
    if model in _IOT:
        return {"Wireless0", "Bluetooth"} | (
            {"GigabitEthernet3"} if model == "Webcam" else set()
        )
    cards = [
        f"{m['model']}@{m['slot']}"
        for m in plan["modules"]
        if m["name"] == d["name"] and m["model"] != "AC-POWER-SUPPLY"
    ]
    inventory = backend_verified_port_inventory(
        model, backend_version=plan["source"]["pt"], installed_modules=cards
    )
    if not inventory.backend_verified or not inventory.ports:
        raise AgentError("PORT_INVENTORY_UNAVAILABLE")
    return set(inventory.ports)


def _addresses(plan, view, drift):
    targets = {
        (a["name"], a["port"]): a
        for a in plan["verification"]["l3"] + plan["actions"]
        if "address" in a or a.get("kind") == "set_endpoint_dhcp"
    }
    known = {a["address"]: key for key, a in targets.items() if "address" in a}
    seen = {}
    observed = 0
    for key, value in sorted(view.addresses.items()):
        address, _, mask = value.partition("/")
        if address in seen:
            drift.append(dict(key=key, duplicate_of=seen[address], address=address))
        seen[address] = key
        if key not in targets:
            if address in known:
                drift.append(
                    dict(key=key, expected_port=known[address], address=address)
                )
            continue
        observed += 1
        target = targets[key]
        if "address" in target:
            expected = target["address"]
            ok = address == expected
        else:
            pool = IPv4Network((target["network"], target["prefix"]))
            ip = IPv4Address(address)
            ok = (
                ip in pool
                and ip not in (pool.network_address, pool.broadcast_address)
                and address != target["gateway"]
                and address not in known
            )
            expected = str(pool)
        if not ok or mask != target["mask"]:
            drift.append(
                dict(key=key, expected=expected, mask=target["mask"], observed=value)
            )
    return dict(
        targets=len(targets),
        compared=observed,
        missing=len(targets) - observed,
        untargeted=len(view.addresses) - observed,
    )


def _check(plan, view):
    drift = {key: [] for key in _CATEGORIES}
    expected = {d["name"]: d for d in plan["devices"]}
    signals = {}
    serial = {}
    offsets = Counter()
    incomplete = False
    virtual = {
        (r["name"], r["port"]) for r in plan["verification"]["l3"] if "." in r["port"]
    }
    for name, d in expected.items():
        model = d["model"]
        if model == "AccessPoint-PT" or model in _IOT:
            signals[name] = "Port 1" if model == "AccessPoint-PT" else "Wireless0"
        if name not in view.devices:
            incomplete = True
            drift["devices"].append(dict(name=name, missing=model))
            continue
        types = {d["type"]}
        if model in _IOT:
            types.add(39)
        elif model in ("Printer-PT", "Laptop-PT"):
            types.add(10 if model == "Printer-PT" else 18)
        actual, kind = view.devices[name]
        if actual != model or kind not in types:
            drift["devices"].append(
                dict(
                    name=name,
                    expected=model,
                    types=sorted(types),
                    observed=actual,
                    type=kind,
                )
            )
        x, y = view.coordinates[name]
        offsets[x - d["x"], y - d["y"]] += 1
        required = _expected_ports(plan, d)
        allowed = {p for n, p in virtual if n == name}
        if model == "7960" and plan["profile"] == "full":
            allowed.add("Vlan20")
        actual_ports = set(view.ports[name])
        missing = required - actual_ports
        extra = actual_ports - required - allowed
        if missing or extra:
            incomplete |= bool(missing)
            drift["ports"].append(
                dict(name=name, missing=sorted(missing), extra=sorted(extra))
            )
        ports = sorted(p for p in required if p.startswith("Serial"))
        if ports:
            serial[name] = ports
    for name in sorted(view.devices.keys() - expected.keys()):
        drift["devices"].append(dict(name=name, unexpected=view.devices[name]))
    drift["serial"] = _diff(serial, view.serial)
    cables = {_edge(e["a"], e["pa"], e["b"], e["pb"]): e["type"] for e in plan["links"]}
    # Current snapshots omit cable types. Only compare a supplied type.
    drift["cables"] = _diff(
        {
            k: (None if k in view.cables and view.cables[k] is None else t)
            for k, t in cables.items()
        },
        view.cables,
    )
    incomplete |= len(cables) > len(view.cables)
    if view.antennas:
        drift["antennas"] = _diff(signals, view.antennas)
        incomplete |= len(signals) > len(view.antennas)
    address = _addresses(plan, view, drift["addresses"])
    typed = sum(t is not None for t in view.cables.values())
    counts = dict(
        devices=len(view.devices),
        pdus=len(view.pdus),
        ports=sum(map(len, view.ports.values())),
        cables=len(view.cables),
        antennas=len(view.antennas),
        serial=sum(map(len, view.serial.values())),
    )
    coverage = dict(
        addresses=address,
        cable_types=typed,
        radio_targets=len(signals),
        anchor_offsets=[
            dict(dx=x, dy=y, count=n) for (x, y), n in sorted(offsets.items())
        ],
    )
    code = "INCOMPLETE" if incomplete else "DRIFT" if any(drift.values()) else "MATCH"
    return dict(
        ok=code == "MATCH",
        code=code,
        counts=counts,
        coverage=coverage,
        drift=drift,
        verified=False,
    )


def _inspect(plan, graph):
    try:
        _validate_plan(plan)
        view = _read(graph)
        return _check(plan, view), view
    except (AgentError, ValueError, TypeError, RecursionError, OverflowError) as error:
        reason = error.code if isinstance(error, AgentError) else "MALFORMED_INPUT"
        return dict(
            ok=False,
            code="INVALID",
            reason=reason,
            verified=False,
            counts={},
            coverage={},
            drift={},
        ), None


def check_graph(plan: dict, graph: dict) -> dict:
    """Compare one snapshot with a closed plan, reporting only observable facts.

    Coordinates include native anchor offsets. Absent IPv4 suffixes, cable
    types and a wholly absent radio projection receive no comparison credit.
    A match cannot qualify service, module identity, power or native stability.
    """
    return _inspect(plan, graph)[0]


def _coverage(before, after):
    common = before.keys() & after.keys()
    return dict(
        before=len(before),
        after=len(after),
        compared=len(common),
        matched=sum(before[k] == after[k] for k in common) if common else None,
    )


def _structure(first, second, left, right, drift):
    if left is None or right is None:
        return dict(code="INVALID", counts={}, differences={}, coverage={})
    differences = {
        key: len(changes)
        for key, changes in drift.items()
        if key not in ("coordinates", "pdus")
    }
    differences["pdu_names"] = len(left.pdus.keys() ^ right.pdus.keys())

    def typed(view):
        return {edge: kind for edge, kind in view.cables.items() if kind is not None}

    return dict(
        code=_verdict(first, second, any(differences.values())),
        counts=dict(before=first["counts"].copy(), after=second["counts"].copy()),
        differences=differences,
        coverage=dict(
            addresses=_coverage(left.addresses, right.addresses),
            antennas=_coverage(left.antennas, right.antennas),
            cable_types=_coverage(typed(left), typed(right)),
        ),
    )


def _distances(before, after):
    common = before.keys() & after.keys()
    return dict(
        compared=len(common),
        changed=sum(before[k] != after[k] for k in common) if common else None,
        max_abs_dx=max((abs(before[k][0] - after[k][0]) for k in common), default=None),
        max_abs_dy=max((abs(before[k][1] - after[k][1]) for k in common), default=None),
    )


def _placement(plan, left, right):
    if left is None or right is None:
        return dict(code="INVALID", devices=None, pdus=None)
    devices = _distances(left.coordinates, right.coordinates)
    pdus = _distances(left.pdus, right.pdus)
    expected = {d["name"] for d in plan["devices"]}
    if (
        left.coordinates.keys() != expected
        or right.coordinates.keys() != expected
        or left.pdus.keys() != right.pdus.keys()
    ):
        code = "INCOMPLETE"
    elif devices["changed"] or pdus["changed"]:
        code = "DRIFT"
    else:
        code = "MATCH"
    return dict(code=code, devices=devices, pdus=pdus)


def _verdict(first, second, changed):
    return next(
        (
            code
            for code in ("INVALID", "INCOMPLETE", "DRIFT")
            if code in (first["code"], second["code"])
        ),
        "DRIFT" if changed else "MATCH",
    )


def compare_graphs(plan: dict, before: dict, after: dict) -> dict:
    """Require two valid plan comparisons and exact persistence across reopening.

    Structure retains plan failures and all observed changes except movement.
    Placement compares coordinates by exact name with no tolerance. The two
    summaries omit labels and addresses. Null measurements denote no common
    observations, including when both snapshots omit an optional projection.
    """
    first, left = _inspect(plan, before)
    second, right = _inspect(plan, after)
    drift = {}
    if left and right:
        drift = {
            key: _diff(getattr(left, key), getattr(right, key)) for key in _CATEGORIES
        }
    code = _verdict(first, second, any(drift.values()))
    return dict(
        ok=code == "MATCH",
        code=code,
        before=first,
        after=second,
        structure=_structure(first, second, left, right, drift),
        placement=_placement(plan, left, right),
        drift=drift,
        verified=False,
    )


_LAYOUT = ("devices", "ports", "serial", "cables", "antennas")
_LAYOUT_CODES = ("INVALID", "INCOMPLETE", "DRIFT", "MATCH")
_ADDRESS_CODES = (
    "INVALID",
    "DUPLICATE",
    "MISSING",
    "LINK_LOCAL",
    "UNCONFIRMED",
    "NO_CHANNEL",
    "VALID",
)


def _worst(order, states):
    return next((code for code in order if code in states), "NOT_EXPECTED")


def _layout(report, view):
    """Judge one snapshot against the plan, apart from positions and addresses."""
    if view is None:
        return "INVALID"
    if (
        report["code"] == "INCOMPLETE"
        or None in view.cables.values()
        or len(view.antennas) < report["coverage"]["radio_targets"]
    ):
        return "INCOMPLETE"
    return "DRIFT" if any(report["drift"][k] for k in _LAYOUT) else "MATCH"


def _receivers(plan):
    """Take every address role from the pinned plan, never from a snapshot."""
    models = {d["name"]: d["model"] for d in plan["devices"]}
    groups: dict[str, dict] = {
        "configured": {},
        "access_points": {},
        "wired_leases": {},
        "phone_leases": {},
    }
    voice = {}
    for row in plan["verification"]["l3"]:
        groups["configured"][row["name"], row["port"]] = row
        if row["port"] == "FastEthernet0/0.20":
            pool = IPv4Network((row["address"], row["mask"]), strict=False)
            voice[row["name"]] = dict(
                network=str(pool.network_address),
                prefix=pool.prefixlen,
                mask=row["mask"],
                gateway=row["address"],
            )
    for row in plan["actions"]:
        if row["kind"] == "set_endpoint_dhcp":
            group = "wired_leases"
        elif row["kind"] == "set_endpoint_static":
            wireless = models[row["name"]] == "AccessPoint-PT"
            group = "access_points" if wireless else "configured"
        else:
            continue
        groups[group][row["name"], row["port"]] = row
    for row in plan["verification"]["extensions"]:
        groups["phone_leases"][row["phone"], "Vlan20"] = voice[row["name"]]
    return groups


def _address_states(groups, view, readings):
    holders = Counter(v.partition("/")[0] for v in view.addresses.values())
    planned = {
        row["address"]
        for targets in groups.values()
        for row in targets.values()
        if "address" in row
    }

    def state(key, target):
        reading = readings.get(key)
        if key not in view.addresses:
            silent = reading == ("AP_NO_ADDRESS_CHANNEL", None)
            silent = silent and key in groups["access_points"]
            return "NO_CHANNEL" if silent else "MISSING"
        address, _, mask = view.addresses[key].partition("/")
        ip = IPv4Address(address)
        if ip.is_link_local:
            return "LINK_LOCAL"
        if holders[address] > 1:
            return "DUPLICATE"
        if "address" in target:
            allowed = address == target["address"]
        else:
            pool = IPv4Network((target["network"], target["prefix"]))
            ends = (pool.network_address, pool.broadcast_address)
            allowed = ip in pool and ip not in ends and address not in planned
            allowed = allowed and address != target["gateway"]
        if not allowed or mask != target["mask"]:
            return "INVALID"
        # Endpoint actions also have a separate mode, gateway and DNS reading.
        if "kind" in target and reading != ("MATCH", address):
            return "UNCONFIRMED"
        return "VALID"

    return {
        group: {key: state(key, target) for key, target in targets.items()}
        for group, targets in groups.items()
    }


def _address_evidence(plan, left, right, readings):
    if left is None or right is None:
        return dict(code="INVALID")
    groups = _receivers(plan)
    first = _address_states(groups, left, readings[0])
    second = _address_states(groups, right, readings[1])
    result = {}
    for group in groups:
        before, after = first[group], second[group]
        common = [k for k in before if before[k] == after[k] == "VALID"]
        result[group] = dict(
            code=_worst(_ADDRESS_CODES, [*before.values(), *after.values()]),
            before=dict(Counter(before.values())),
            after=dict(Counter(after.values())),
            compared=len(common),
            changed=sum(left.addresses[k] != right.addresses[k] for k in common),
        )
    known = {key for targets in groups.values() for key in targets}

    def other(view):
        local = [
            IPv4Address(v.partition("/")[0]).is_link_local
            for k, v in view.addresses.items()
            if k not in known
        ]
        return dict(link_local=sum(local), other=len(local) - sum(local))

    result["untargeted"] = dict(
        code="NOT_ASSESSED", before=other(left), after=other(right)
    )
    return result


def separate_graphs(plan: dict, before: dict, after: dict, readings: tuple) -> dict:
    """Report structure, placement and address validity as separate facts.

    This never replaces compare_graphs. Every role comes from the pinned plan,
    so neither snapshot is a baseline. Readings hold one mapping per session
    from (device, port) to (code, address), and an endpoint without its own
    matching reading is UNCONFIRMED. Phone addresses have topology evidence
    only. Missing, link-local and duplicate leases are never valid. Structure
    needs every cable type and antenna. PDU names must agree, but the plan does
    not say how many there are. Output omits labels and addresses.
    """
    first, left = _inspect(plan, before)
    second, right = _inspect(plan, after)
    codes = [_layout(first, left), _layout(second, right)]
    differences = {}
    if left and right:
        differences = {
            k: len(_diff(getattr(left, k), getattr(right, k))) for k in _LAYOUT
        }
        differences["pdu_names"] = len(left.pdus.keys() ^ right.pdus.keys())
    changed = ["DRIFT"] if any(differences.values()) else []
    return dict(
        structure=dict(
            code=_worst(_LAYOUT_CODES, codes + changed),
            before=dict(code=codes[0], counts=first["counts"]),
            after=dict(code=codes[1], counts=second["counts"]),
            differences=differences,
        ),
        placement=_placement(plan, left, right),
        addresses=_address_evidence(plan, left, right, readings),
        verified=False,
    )
