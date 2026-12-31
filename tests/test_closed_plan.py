"""Exercise closed plans against the production adapters and archived PoE records."""

import json
from collections import Counter
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli.cp_scale_composition import (
    CPScaleCapabilityAdapters,
)
from packet_tracer_mcp.adapters.cli.cp_scale_poe_history import restore_cp_scale_poe
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.shared.constants import PT_CONNECT_TYPE
from scripts import closed_plan
from scripts.closed_layout import project_layout

ROOT = Path(__file__).resolve().parents[1]
BUILD = "9.0.1.0858"
WAN = [
    ("Router4", "Serial1/0", "Router0", "Serial1/0"),
    ("Router4", "Serial1/1", "Router3", "Serial1/1"),
    ("Router3", "Serial1/0", "Router0", "Serial1/1"),
]


@pytest.fixture(scope="module")
def composition(tmp_path_factory):
    """Independently compose the production plan from a fresh capability store."""
    adapter = CPScaleCapabilityAdapters(tmp_path_factory.mktemp("measurements"))
    assert restore_cp_scale_poe(ROOT, adapter.store, BUILD) == (
        "0cf67146a9d171336697831bf164babcdeed419988389cd3ad26ad3638cf14d1",
        "db9dcff4aea13d0209a360056733eba52465c4308a80d9fb3a34fd82260c784c",
    )
    result = adapter.compose(packet_tracer_version=BUILD)
    assert result.valid
    return result


@pytest.fixture(scope="module")
def full():
    """Compile the entire workload once without Packet Tracer."""
    return closed_plan.compile_plan(ROOT, "full")


def test_hardware_selects_one_per_model_and_only_required_expansions():
    """Exercise the entire input catalog without claiming native readback."""
    data = closed_plan.compile_plan(ROOT, "hardware")
    assert len(data["devices"]) == 14
    assert {d["model"]: d["type"] for d in data["devices"]} == {
        "2811": 0,
        "2960-24TT": 1,
        "3650-24PS": 16,
        "3560-24PS": 16,
        "7960": 12,
        "Laptop-PT": 17,
        "PC-PT": 8,
        "Printer-PT": 8,
        "AccessPoint-PT": 7,
        "Smoke Detector": 27,
        "Motion Detector": 27,
        "Webcam": 27,
        "Humiture Monitor": 27,
        "Temperature Monitor": 27,
    }
    assert data["modules"] == [
        dict(name="Router4", slot="1", model="NM-4A/S"),
        dict(name="MLS3", slot="2/4", model="AC-POWER-SUPPLY"),
    ]
    assert not any(data[k] for k in ("links", "actions", "voice_signals"))
    assert not any(data["verification"].values())


def test_closed_topology_matches_exact_production_bindings(full, composition):
    """Preserve cable orientation, names, model identities and all three power steps."""
    assert len(full["devices"]) == 314 and len(full["links"]) == 219
    assert [(d["name"], d["model"]) for d in full["devices"]] == [
        (d.name, d.model) for d in composition.topology.devices
    ]
    actual = full["devices"]
    assert project_layout(actual) == actual
    assert len({(d["x"], d["y"]) for d in actual}) == 314
    assert all(0 < d["x"] < 3900 and 0 < d["y"] < 3900 for d in actual)
    assert full["links"] == [
        dict(
            a=e.device_a,
            pa=e.port_a,
            b=e.device_b,
            pb=e.port_b,
            type=PT_CONNECT_TYPE[e.cable],
        )
        for e in composition.topology.links
    ]
    assert Counter(e["type"] for e in full["links"]) == {8100: 204, 8101: 12, 8106: 3}
    assert full["modules"] == [
        dict(name=m.device, slot=m.slot, model=m.module)
        for m in composition.topology.modules
    ] + [
        dict(name=name, slot="2/4", model="AC-POWER-SUPPLY")
        for name in ("MLS3", "MLS4", "MLS7")
    ]
    assert full["source"]["physical"] == composition.topology.physical_topology_hash
    assert full["source"]["pt"] == BUILD


def test_routing_core_l3_and_clocks_are_not_guessed(full):
    """Require exactly the projected WAN, all subinterfaces and relevant RIP."""
    core = closed_plan.compile_plan(ROOT, "routing-core")
    assert len(core["devices"]) == len(core["modules"]) == 3
    assert core["links"] == [
        dict(a=a, pa=pa, b=b, pb=pb, type=8106) for a, pa, b, pb in WAN
    ]
    assert Counter(a["kind"] for a in core["actions"]) == {
        "configure_hostname": 3,
        "configure_routed_interface": 6,
        "configure_subinterface": 9,
        "configure_ripv2": 3,
    }
    cfg = [a for a in core["actions"] if a["phase"] == "configuration"]
    assert all(a in full["actions"] for a in cfg)
    assert core["verification"]["l3"] == full["verification"]["l3"]
    assert len(core["verification"]["l3"]) == 15
    assert {(t["name"], t["port"]) for t in core["verification"]["serial"]} == {
        end for a, pa, b, pb in WAN for end in ((a, pa), (b, pb))
    }
    lines = [c for a in core["actions"] for c in a["commands"]]
    assert lines.count("interface FastEthernet0/0") == 3
    assert lines.count("no shutdown") == 9
    assert all(not c.startswith("clock rate") for c in lines)


def test_all_typed_actions_covered_with_prerequisites(full, composition):
    """Verify every typed action, phase, dependency and endpoint program."""
    rows = full["actions"][:-6]
    assert [a["kind"] for a in full["actions"][-6:]] == ["remote_dial_peer"] * 6
    assert [r["phase"] for r in rows] == ["configuration"] * 445 + ["voice"] * 153 + [
        "control"
    ] * 217
    seen = set()
    by_id = {r["id"]: r for r in rows}
    assert len(by_id) == 815
    for phase, section in [
        ("configuration", composition.configuration),
        ("voice", composition.voice),
        ("control", composition.control_plane),
    ]:
        assert full["source"][phase] == section.semantic_hash
        originals = {a.id: a for a in section.actions}
        for row in (r for r in rows if r["phase"] == phase):
            action = originals.pop(row["id"])
            assert row["kind"] == action.action_type.value
            assert row["name"] == (
                action.host_device_name if phase == "voice" else action.device_name
            )
            assert set(action.apply_dependencies) | set(action.depends_on) <= seen
            seen.add(action.id)
            if isinstance(action, (SetEndpointDhcp, SetEndpointStaticAddress)):
                assert not row["commands"]
                assert (row["port"], row["gateway"], row["mask"], row["dns"]) == (
                    action.interface,
                    action.gateway,
                    action.netmask,
                    action.dns_server or "",
                )
                if isinstance(action, SetEndpointDhcp):
                    assert (row["network"], row["prefix"]) == (
                        action.network,
                        action.prefix,
                    )
                else:
                    assert row["address"] == action.ipv4
            elif row["kind"] == "configure_dial_rule":
                assert row["local"] and action.local and not row["commands"]
            else:
                assert row["commands"]
        assert not originals


def test_voice_signal_barrier_and_observed_mac_only(full, composition):
    """Separate the 69 deferred access signals from the CME and MAC bindings."""
    rows = {a["id"]: a for a in full["actions"]}
    phones = {a.physical_device_name: a for a in composition.voice.phone_assignments}
    signals = {s["id"]: s for s in full["voice_signals"]}
    assert len(signals) == len(phones) == len(full["verification"]["extensions"]) == 69
    assert not any(
        c.startswith("switchport voice") for a in rows.values() for c in a["commands"]
    )
    for binding in full["verification"]["extensions"]:
        phone = phones.pop(binding["phone"])
        record = rows[phone.binding_action_id]
        assert (
            record["phone"] == phone.physical_device_name
            and record["phone_port"] == "Switch"
            and record["mac_port"] == "Vlan1"
        )
        assert record["extension"] == binding["extension"] == phone.extension
        assert record["name"] == binding["name"]
        assert record["directory_index"] == binding["directory_index"]
        assert record["commands"].count("mac-address {{PHONE_MAC}}") == 1
        access = rows[phone.access_configuration_action_id]
        signal = signals.pop(access["id"] + "/voice")
        assert signal["kind"] == "voice_signal" and signal["phase"] == "voice"
        assert signal["name"] == access["name"]
        # The qualified process dispatched the original complete access action.
        assert access["commands"][1] == "switchport mode access"
        assert signal["commands"] == [
            *access["commands"][:-1],
            "switchport voice vlan 20",
            "exit",
        ]
    assert not signals and not phones
    assert "0200.0000.0001" not in json.dumps(full)


def test_cdp_restart_covers_each_voice_switch_once(full):
    """Pin one fixed pair for the eight switches with phones and no other device."""
    rows = full["cdp_refresh"]
    names = [row["name"] for row in rows]
    assert len(names) == len(set(names)) == 8
    assert set(names) == {s["name"] for s in full["voice_signals"]}
    assert all(row["commands"] == ["no cdp run", "cdp run"] for row in rows)
    models = {d["name"]: d["model"] for d in full["devices"]}
    assert Counter(models[n] for n in names) == {"3560-24PS": 6, "3650-24PS": 2}
    # Neither the actions nor the startup comparison contain a restart.
    assert "cdp" not in json.dumps(full["actions"] + full["voice_signals"])
    for profile in ("hardware", "routing-core"):
        assert "cdp_refresh" not in closed_plan.compile_plan(ROOT, profile)


def test_mac_source_is_limited_to_the_full_bindings(full):
    """Add the MAC source to 69 bindings and leave every phone cable on Switch."""
    rows = [a for a in full["actions"] if "mac_port" in a]
    assert len(rows) == json.dumps(full).count("mac_port") == 69
    assert {a["kind"] for a in rows} == {"bind_phone_to_extension"}
    phones = {a["phone"] for a in rows}
    cables = [e["pb"] for e in full["links"] if e["b"] in phones]
    assert cables == ["Switch"] * 69
    for profile in ("hardware", "routing-core"):
        assert "mac_port" not in json.dumps(closed_plan.compile_plan(ROOT, profile))


@pytest.mark.parametrize("field", ["mac_port", "phone_port"])
def test_full_pin_covers_the_mac_source(field, monkeypatch):
    """Refuse one binding with another MAC source or cable port."""
    original = closed_plan._actions

    def altered(*args):
        rows = original(*args)
        next(a for a in rows if "mac_port" in a)[field] = "PC"
        return rows

    monkeypatch.setattr(closed_plan, "_actions", altered)
    with pytest.raises(ValueError, match="reviewed"):
        closed_plan.compile_plan(ROOT, "full")


@pytest.mark.parametrize("profile", ["", "FULL", "../full", "full\n", "custom", None])
def test_other_profiles_never_open_archives(profile, tmp_path):
    """Reject unreviewed input before touching the source."""
    with pytest.raises(ValueError, match="Unknown closed"):
        closed_plan.compile_plan(tmp_path, profile)


def test_reject_measurement_substitution(monkeypatch):
    """Never substitute a different pair of measurement identities."""
    monkeypatch.setattr(closed_plan, "restore_cp_scale_poe", lambda *_: ("x", "y"))
    with pytest.raises(ValueError, match="reviewed"):
        closed_plan.compile_plan(ROOT, "full")


def test_reject_changed_commands_after_rendering(monkeypatch):
    """Reject additional IOS even if semantic plans and wrapper are unchanged."""
    original = closed_plan.PacketTracerControlPlaneRenderer.render_action

    def altered(self, action):
        result = original(self, action)
        return result.model_copy(
            update={
                "ios_payload": result.ios_payload.replace(
                    "router rip", "router rip\n version 2"
                )
            }
        )

    monkeypatch.setattr(
        closed_plan.PacketTracerControlPlaneRenderer, "render_action", altered
    )
    with pytest.raises(ValueError, match="reviewed"):
        closed_plan.compile_plan(ROOT, "routing-core")


def test_reject_changed_dependency_even_before_execution(composition, monkeypatch):
    """Keep source identity separate from claimed hashes on the plan."""
    from copy import deepcopy

    changed = deepcopy(composition)
    changed.configuration.actions[0].apply_dependencies.append("missing")
    monkeypatch.setattr(
        CPScaleCapabilityAdapters, "compose", lambda *args, **kwargs: changed
    )
    with pytest.raises(ValueError, match="reviewed"):
        closed_plan.compile_plan(ROOT, "hardware")


def test_cme_directory_order_and_fresh_phone_files(full):
    """Complete all bindings and option 150 before generating each router's files."""
    for router, total in (("Router4", 42), ("Router0", 20), ("Router3", 7)):
        actions = [
            a for a in full["actions"] if a["phase"] == "voice" and a["name"] == router
        ]
        assert [a["kind"] for a in actions] == (
            ["enable_call_control", "configure_call_control_source"]
            + ["create_extension"] * total
            + ["bind_phone_to_extension"] * total
            + [
                "configure_voice_dhcp_option",
                "generate_phone_configuration_files",
                "configure_dial_rule",
            ]
        )
        assert f"max-ephones {total}" in actions[0]["commands"]
        assert f"max-dn {total}" in actions[0]["commands"]
        for index in range(1, total + 1):
            create = actions[index + 1]
            bind = actions[index + total + 1]
            assert create["commands"] == [
                f"ephone-dn {index}",
                f"number {bind['extension']}",
                "exit",
            ]
            assert bind["commands"] == [
                f"ephone {index}",
                "mac-address {{PHONE_MAC}}",
                "type 7960",
                f"button 1:{index}",
                "exit",
            ]
        assert "create cnf-files" in actions[-2]["commands"]


def test_native_trunks_request_encapsulation_only_where_configurable(full):
    """Keep mode and allowed VLANs on all 27 trunks, including seven 3650 ports."""
    models = {d["name"]: d["model"] for d in full["devices"]}
    trunks = [a for a in full["actions"] if a["kind"] == "configure_trunk"]
    assert Counter(models[a["name"]] for a in trunks) == {
        "2960-24TT": 5,
        "3560-24PS": 15,
        "3650-24PS": 7,
    }
    for action in trunks:
        model = models[action["name"]]
        commands = action["commands"]
        assert commands[0].startswith("interface ")
        if model == "3650-24PS":
            assert commands[0].startswith("interface GigabitEthernet1/0/")
        prefix = (
            ["switchport trunk encapsulation dot1q"] if model == "3560-24PS" else []
        )
        assert commands[1:] == [
            *prefix,
            "switchport mode trunk",
            "switchport trunk allowed vlan 10,20,30",
            "exit",
        ]


def test_radio_zone_is_an_unedited_cut(full):
    """Keep every retained row of the full plan equal and in the same order."""
    zone = closed_plan.compile_plan(ROOT, "radio-zone")
    prefix = "MULTILAYER-BRANCH-MULTILAYER-CAMPUS-ACCESS-MLS3-"
    radios = ("AP-01", "MOTION-01", "MOTION-02", "TEMP-01", "WEBCAM-01")
    assert [d["name"] for d in zone["devices"]] == [
        *(prefix + name for name in radios),
        "Router0",
        "MLS3",
        "MLS7",
    ]
    for key in ("devices", "modules", "links", "actions"):
        assert zone[key] == [row for row in full[key] if row in zone[key]]
    # All stations and access points of the zone are present.
    names = {d["name"] for d in zone["devices"]}
    assert names >= {
        d["name"]
        for d in full["devices"]
        if d["type"] in (7, 27) and d["name"].startswith(prefix)
    }
    assert zone["source"] == full["source"] and not zone["voice_signals"]
    assert [(e["a"], e["pa"], e["b"], e["pb"], e["type"]) for e in zone["links"]] == [
        ("MLS7", "GigabitEthernet1/0/1", "MLS3", "GigabitEthernet1/0/1", 8101),
        ("Router0", "FastEthernet0/0", "MLS7", "GigabitEthernet1/0/5", 8100),
        ("MLS3", "GigabitEthernet1/0/4", prefix + "AP-01", "Port 0", 8100),
    ]
    assert [(m["name"], m["model"]) for m in zone["modules"]] == [
        ("Router0", "NM-4A/S"),
        ("MLS3", "AC-POWER-SUPPLY"),
        ("MLS7", "AC-POWER-SUPPLY"),
    ]
    assert Counter(a["kind"] for a in zone["actions"]) == {
        "configure_hostname": 3,
        "create_vlan": 6,
        "configure_access_port": 1,
        "configure_trunk": 3,
        "configure_subinterface": 3,
        "configure_dhcp_pool": 1,
        "configure_stp": 2,
        "configure_stp_edge_port": 1,
    }
    lines = [c for a in zone["actions"] for c in a["commands"]]
    assert "switchport access vlan 30" in lines and "interface Serial1/0" not in lines
    assert "ip dhcp excluded-address 172.18.30.1 172.18.30.4" in lines
    spec = zone["experiment"]
    assert (spec["router"], spec["port"], spec["address"], spec["mask"]) == (
        "Router0",
        "FastEthernet0/0.30",
        "172.18.30.1",
        "255.255.255.0",
    )
    assert (spec["first"], spec["last"]) == ("172.18.30.5", "172.18.30.254")
    reserved = [
        a["address"]
        for a in full["actions"]
        if a["kind"] == "set_endpoint_static" and a["gateway"] == spec["address"]
    ]
    assert sorted(reserved) == ["172.18.30.2", "172.18.30.3", "172.18.30.4"]
