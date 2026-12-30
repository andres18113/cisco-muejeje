"""Check independent physical readback against all three closed plans."""

import json
from collections import Counter
from copy import deepcopy
from ipaddress import IPv4Address
from pathlib import Path

import pytest

from packet_tracer_mcp.measurements.measured_port_inventories import (
    MEASURED_PORT_INVENTORIES,
)
from scripts.closed_evidence import check_graph, compare_graphs
from scripts.closed_plan import compile_plan


@pytest.fixture(scope="module")
def plans():
    """Use actual profiles, including both production PSE records."""
    return {
        p: compile_plan(Path(__file__).resolve().parents[1], p)
        for p in ("hardware", "routing-core", "full")
    }


def _row(graph, name):
    return next(row for row in graph["devices"] if row["name"] == name)


def _readback(plan):
    stock = {
        m.model: list(m.ports)
        for m in MEASURED_PORT_INVENTORIES
        if not m.installed_modules
    }
    devices = []
    links = []
    for edge in plan["links"]:
        links.append(
            dict(
                device_a=edge["b"],
                port_a=edge["pb"],
                device_b=edge["a"],
                port_b=edge["pa"],
            )
        )
    for d in plan["devices"]:
        model = d["model"]
        ports = stock.get(model, ["Bluetooth", "Wireless0"]).copy()
        if model == "Webcam":
            ports.append("GigabitEthernet3")
        if model == "2811":
            ports.extend([f"Serial1/{n}" for n in range(4)])
        if model == "7960" and plan["profile"] == "full":
            ports.append("Vlan20")
        if model == "AccessPoint-PT" or d["type"] == 27:
            links.append(
                dict(
                    device_a=d["name"],
                    port_a="Port 1" if model == "AccessPoint-PT" else "Wireless0",
                    device_b=None,
                    port_b=None,
                )
            )
        kind = {"Laptop-PT": 18, "Printer-PT": 10}.get(
            model, 39 if d["type"] == 27 else d["type"]
        )
        devices.append(dict(d, x=d["x"] - 23, y=d["y"] - 15, type=kind, ports=ports))
    graph = dict(devices=devices, links=links)
    for index in range(5):
        devices.append(
            dict(
                name=f"PDU{index}",
                model="Power Distribution Device",
                type=45,
                x=0,
                y=0,
                ports=[],
            )
        )
    leases = Counter()
    for target in plan["verification"]["l3"] + plan["actions"]:
        kind = target.get("kind")
        if kind and kind not in ("set_endpoint_static", "set_endpoint_dhcp"):
            continue
        port = target["port"]
        ports = _row(graph, target["name"])["ports"]
        if "." in port:
            ports.append(port)
        if kind == "set_endpoint_dhcp":
            leases[target["network"]] += 1
            address = str(
                IPv4Address(target["network"]) + 15 + leases[target["network"]]
            )
        else:
            address = target["address"]
        ports[ports.index(port)] = f"{port}={address}/{target['mask']}"
    return graph


@pytest.mark.parametrize(
    ("profile", "devices", "ports", "serial", "cables", "radio", "ipv4"),
    [
        ("hardware", 14, 111, 4, 0, 6, 0),
        ("routing-core", 3, 30, 12, 3, 0, 15),
        ("full", 314, 1189, 12, 219, 112, 147),
    ],
)
def test_observed_scope_and_unordered_reopen(
    plans, profile, devices, ports, serial, cables, radio, ipv4
):
    """Count stock, serial, radio and optional virtual ports independently."""
    plan = plans[profile]
    graph = _readback(plan)
    observed = check_graph(plan, graph)
    assert observed["ok"] and observed["code"] == "MATCH" and not observed["verified"]
    assert observed["counts"] == dict(
        devices=devices,
        pdus=5,
        ports=ports,
        serial=serial,
        cables=cables,
        antennas=radio,
    )
    assert observed["coverage"]["addresses"] == dict(
        compared=ipv4, targets=ipv4, missing=0, untargeted=0
    )
    assert observed["coverage"]["anchor_offsets"] == [
        dict(dx=-23, dy=-15, count=devices)
    ]
    assert observed["coverage"]["cable_types"] == 0
    after = deepcopy(graph)
    after["devices"].reverse()
    after["links"].reverse()
    for d in after["devices"]:
        d["ports"].reverse()
    for e in after["links"]:
        if e["device_b"] is not None:
            e["device_a"], e["device_b"] = e["device_b"], e["device_a"]
            e["port_a"], e["port_b"] = e["port_b"], e["port_a"]
    report = compare_graphs(plan, graph, after)
    assert report["ok"] and not report["verified"] and not any(report["drift"].values())
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize(
    "fault",
    [
        "partial",
        "duplicate_device",
        "duplicate_port",
        "shared",
        "orphan",
        "type45",
        "pdu_port",
        "half",
        "suffix",
        "mask",
        "non_finite",
        "unbound",
    ],
)
def test_malformed_or_unbound_snapshots_never_match(plans, fault):
    """Reject partial endpoints, aliasing, concealed devices and altered plans."""
    plan = deepcopy(plans["routing-core"])
    g = _readback(plan)
    d = _row(g, "Router4")
    edges = g["links"]
    if fault == "partial":
        del d["ports"]
    elif fault == "duplicate_device":
        g["devices"].append(d.copy())
    elif fault == "duplicate_port":
        d["ports"].append("Serial1/0")
    elif fault == "shared":
        edges.append(dict(edges[0], device_b=None, port_b=None))
    elif fault == "orphan":
        edges[0]["port_b"] = "Serial1/9"
    elif fault == "type45":
        _row(g, "PDU0")["model"] = "Other"
    elif fault == "pdu_port":
        _row(g, "PDU0")["ports"] = ["Port 0"]
    elif fault == "half":
        edges[0]["port_b"] = None
    elif fault == "suffix":
        d["ports"][0] += "=10.0.0.1/30"
    elif fault == "mask":
        d["ports"][0] += "=10.0.0.1/255.255.0.255"
    elif fault == "non_finite":
        d["x"] = float("inf")
    else:
        plan["links"][0]["type"] = 8100
    result = check_graph(plan, g)
    assert result["code"] == "INVALID" and not result["ok"]
    assert not compare_graphs(plan, g, g)["ok"]


def test_unused_serial_delta_and_same_count_wrong_wan_are_detected(plans):
    """An unused physical port is still required after the expansion."""
    plan = plans["routing-core"]
    graph = _readback(plan)
    _row(graph, "Router3")["ports"].remove("Serial1/3")
    result = check_graph(plan, graph)
    assert result["code"] == "INCOMPLETE" and result["drift"]["serial"]
    graph = _readback(plan)
    e, f = graph["links"][:2]
    e["port_b"], f["port_b"] = f["port_b"], e["port_b"]
    assert check_graph(plan, graph)["drift"]["cables"]
    graph = _readback(plan)
    for e in graph["links"]:
        e["type"] = 8106
    assert check_graph(plan, graph)["coverage"]["cable_types"] == 3
    graph["links"][1]["type"] = 8101
    assert check_graph(plan, graph)["drift"]["cables"]


def test_reopening_detects_offset_and_identity_changes(plans):
    """An initial position offset is separate from a change after the save."""
    plan = plans["hardware"]
    g = _readback(plan)
    h = deepcopy(g)
    _row(h, "Router4")["x"] += 1
    next(d for d in h["devices"] if d["model"] == "Printer-PT")["type"] = 8
    assert check_graph(plan, h)["ok"]
    result = compare_graphs(plan, g, h)
    assert result["code"] == "DRIFT"
    assert result["drift"]["devices"] and result["drift"]["coordinates"]
    assert result["structure"]["differences"]["devices"] == 1
    assert result["structure"]["code"] == result["placement"]["code"] == "DRIFT"
    _row(h, "MLS3")["type"] = 1
    _row(h, "Router4")["model"] = "2911"
    assert len(check_graph(plan, h)["drift"]["devices"]) == 2


def test_antenna_owner_identity_and_partial_projection(plans):
    """A radio belongs to exactly one AP Port 1 or IoT Wireless0."""
    plan = plans["hardware"]
    g = _readback(plan)
    g["links"].pop()
    assert check_graph(plan, g)["code"] == "INCOMPLETE"
    g["links"].append(g["links"][0].copy())
    assert check_graph(plan, g)["code"] == "INVALID"
    g = _readback(plan)
    next(e for e in g["links"] if e["port_a"] == "Port 1")["port_a"] = "Port 0"
    assert check_graph(plan, g)["drift"]["antennas"]
    g["links"].clear()
    assert check_graph(plan, g)["coverage"]["radio_targets"] == 6
    assert compare_graphs(plan, _readback(plan), g)["drift"]["antennas"]


def test_missing_and_contradictory_ip_are_distinct(plans):
    """Only observable IP and mask fields count, without inferring DHCP success."""
    plan = plans["routing-core"]
    g = _readback(plan)
    h = deepcopy(g)
    ports = _row(h, "Router0")["ports"]
    i = next(i for i, p in enumerate(ports) if p.startswith("FastEthernet0/0.10="))
    ports[i] = "FastEthernet0/0.10"
    assert check_graph(plan, h)["coverage"]["addresses"]["missing"] == 1
    report = compare_graphs(plan, g, h)
    assert report["drift"]["addresses"]
    assert report["structure"]["code"] == "DRIFT"
    assert report["structure"]["coverage"]["addresses"] == dict(
        before=15, after=14, compared=14, matched=14
    )
    ports[i] += "=192.0.2.1/255.255.255.0"
    assert check_graph(plan, h)["drift"]["addresses"]


@pytest.mark.parametrize(
    "value",
    ["172.16.10.1", "172.16.10.0", "172.16.10.255", "172.16.10.17", "192.0.2.5"],
)
def test_lease_range_and_duplicates(plans, value):
    """Reject a gateway, network, broadcast, duplicate or foreign address."""
    plan = plans["full"]
    g = _readback(plan)
    ports = next(
        d["ports"]
        for d in g["devices"]
        if "FastEthernet0=172.16.10.16/255.255.255.0" in d["ports"]
    )
    ports[ports.index("FastEthernet0=172.16.10.16/255.255.255.0")] = (
        f"FastEthernet0={value}/255.255.255.0"
    )
    assert check_graph(plan, g)["drift"]["addresses"]


def test_configuration_address_on_wrong_port_is_not_evidence(plans):
    """Keep a physically present WAN address bound to its planned interface."""
    plan = plans["routing-core"]
    graph = _readback(plan)
    ports = _row(graph, "Router4")["ports"]
    suffix = "=10.0.0.1/255.255.255.252"
    ports[ports.index("Serial1/0" + suffix)] = "Serial1/0"
    ports[ports.index("Serial1/3")] = "Serial1/3" + suffix
    result = check_graph(plan, graph)
    assert not result["ok"] and result["coverage"]["addresses"]["compared"] == 14
    assert result["drift"]["addresses"][0]["expected_port"] == ("Router4", "Serial1/0")


def test_missing_cable_type_cannot_hide_a_persistence_change(plans):
    """Treat an unreported medium separately from the original measured one."""
    plan = plans["routing-core"]
    g = _readback(plan)
    h = deepcopy(g)
    g["links"][0]["type"] = 8106
    result = compare_graphs(plan, g, h)
    assert result["before"]["ok"] and result["after"]["ok"]
    assert not result["ok"] and len(result["drift"]["cables"]) == 1
    h["links"].pop(0)
    report = check_graph(plan, h)
    assert report["code"] == "INCOMPLETE"
    assert report["drift"]["cables"][0]["change"] == "missing"


def test_hardware_displacement_is_not_a_strict_match(plans):
    """Reproduce the six shifts and PDU displacement on synthetic inventories."""
    plan = plans["hardware"]
    before = _readback(plan)
    before["devices"] = before["devices"][:15]
    after = deepcopy(before)
    for d in after["devices"][:6]:
        d["x"] -= 1
    pdu = _row(after, "PDU0")
    pdu["x"] -= 1
    pdu["y"] -= 15
    result = compare_graphs(plan, before, after)
    assert result["code"] == "DRIFT" and not result["ok"] and not result["verified"]
    assert (
        len(result["drift"]["coordinates"]) == 6 and len(result["drift"]["pdus"]) == 1
    )
    structure = result["structure"]
    assert structure["code"] == "MATCH" and not any(structure["differences"].values())
    counts = dict(devices=14, ports=111, serial=4, cables=0, antennas=6, pdus=1)
    assert structure["counts"] == dict(before=counts, after=counts)
    assert structure["coverage"]["antennas"] == dict(
        before=6, after=6, compared=6, matched=6
    )
    assert structure["coverage"]["addresses"]["matched"] is None
    assert result["placement"] == dict(
        code="DRIFT",
        devices=dict(compared=14, changed=6, max_abs_dx=1, max_abs_dy=0),
        pdus=dict(compared=1, changed=1, max_abs_dx=1, max_abs_dy=15),
    )
    summary = json.dumps([structure, result["placement"]], allow_nan=False)
    assert not any(d["name"] in summary for d in before["devices"])


def test_rename_cannot_be_explained_by_position(plans):
    """A different managed PDU at the same position is not the same target."""
    plan = plans["hardware"]
    before = _readback(plan)
    after = deepcopy(before)
    _row(after, "PDU0")["name"] = "pdu0"
    result = compare_graphs(plan, before, after)
    assert not result["ok"] and result["code"] == "DRIFT"
    assert result["structure"]["code"] == "DRIFT"
    assert result["structure"]["differences"]["pdu_names"] == 2
    assert result["placement"]["code"] == "INCOMPLETE"
    assert result["placement"]["pdus"] == dict(
        compared=4, changed=0, max_abs_dx=0, max_abs_dy=0
    )


def test_equal_and_unobservable_are_separate(plans):
    """Missing optional projections never count as equal measurements."""
    plan = plans["hardware"]
    graph = _readback(plan)
    graph["devices"] = graph["devices"][:14]
    graph["links"].clear()
    result = compare_graphs(plan, graph, graph)
    assert result["ok"] and result["code"] == "MATCH"
    assert result["structure"]["coverage"]["antennas"] == dict(
        before=0, after=0, compared=0, matched=None
    )
    assert result["placement"]["pdus"] == dict(
        compared=0, changed=None, max_abs_dx=None, max_abs_dy=None
    )
    assert result["placement"]["devices"] == dict(
        compared=14, changed=0, max_abs_dx=0, max_abs_dy=0
    )
    other = deepcopy(graph)
    other["devices"][0]["y"] += 0.125
    changed = compare_graphs(plan, graph, other)
    assert changed["placement"]["devices"]["max_abs_dy"] == 0.125
    assert changed["placement"]["code"] == "DRIFT" and not changed["ok"]


def test_structural_coverage_is_not_plan_acceptance(plans):
    """Preserve missing records, common plan errors and changed optional facts."""
    plan = plans["routing-core"]
    graph = _readback(plan)
    after = deepcopy(graph)
    after["links"][0]["type"] = 8106
    result = compare_graphs(plan, graph, after)
    assert result["structure"]["differences"]["cables"] == 1
    assert result["structure"]["coverage"]["cable_types"] == dict(
        before=0, after=1, compared=0, matched=None
    )
    assert result["structure"]["coverage"]["addresses"]["matched"] == 15
    assert (
        result["structure"]["code"] == "DRIFT"
        and result["placement"]["code"] == "MATCH"
    )
    _row(after, "Router3")["ports"].remove("Serial1/3")
    assert compare_graphs(plan, after, after)["structure"]["code"] == "INCOMPLETE"
    del after["devices"][0]["ports"]
    report = compare_graphs(plan, graph, after)
    assert (
        report["code"]
        == report["structure"]["code"]
        == report["placement"]["code"]
        == "INVALID"
    )
    assert (
        report["placement"]["devices"] is None and not report["structure"]["coverage"]
    )
