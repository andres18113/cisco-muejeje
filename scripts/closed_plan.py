"""Compile reviewed CP-SCALE workloads from the archived Packet Tracer measurements."""

import hashlib
import ipaddress
import json
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory

from packet_tracer_mcp.adapters.cli.cp_scale_composition import (
    CPScaleCapabilityAdapters,
)
from packet_tracer_mcp.adapters.cli.cp_scale_poe_history import restore_cp_scale_poe
from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    CPScaleCanonicalStage,
    project_cp_scale_canonical_stage,
)
from packet_tracer_mcp.domain.catalog.agent_devices import agent_device_type
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureAccessPort,
    ConfigureSubinterface,
    ConfigureTrunk,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.voice_plan import (
    BindPhoneToExtension,
    ConfigureDialRule,
    CreateExtension,
)
from packet_tracer_mcp.domain.enterprise.services.configuration_compiler import (
    configuration_plan_semantic_hash,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_compiler import (
    control_plane_plan_semantic_hash,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_planning import (
    L3_ACTIONS,
    interface_of,
)
from packet_tracer_mcp.domain.enterprise.services.topology_identity import (
    compute_topology_hashes,
)
from packet_tracer_mcp.domain.enterprise.services.voice_compiler import (
    voice_plan_semantic_hash,
)
from packet_tracer_mcp.infrastructure.catalog.factory_modules import (
    factory_module_requirement_for,
)
from packet_tracer_mcp.infrastructure.generator.configuration_renderer import (
    PacketTracerIosRenderer,
)
from packet_tracer_mcp.infrastructure.generator.control_plane_renderer import (
    PacketTracerControlPlaneRenderer,
)
from packet_tracer_mcp.infrastructure.generator.voice_renderer import (
    PacketTracerVoiceRenderer,
)
from packet_tracer_mcp.shared.constants import PT_CONNECT_TYPE

_BUILD = "9.0.1.0858"
_POE = (
    "0cf67146a9d171336697831bf164babcdeed419988389cd3ad26ad3638cf14d1",
    "db9dcff4aea13d0209a360056733eba52465c4308a80d9fb3a34fd82260c784c",
)
# Physical v2, coordinate layout, E5, E9 and E7, in that order. The layout
# projection uses only actual device positions, without the compiler's regions.
_FULL = (
    "065d06cfe9374c2be9ec80e711913be7339333ed42854359ca640bb8e303c150",
    "f8f03715c1d4bf99d62c62b7745d88f8915dc587ef4ee2b8bb31059f66947276",
    "21c2913a2d447990943ad2990baa9c97b522507da843af2a16db970c3875208a",
    "41aacff0881002b06e782106a83a686dfc6beebbf5fcf38a50ba022ea61769cc",
    "d0ecc7c512bf0df5fee4a867da911222423f7dbaaa09c71f36fbe2d8c957e993",
)
_CORE = (
    "da9c09183a5e44efc229652c1d1f963b5991482b4cb985ab1fd2720f6eb1f85b",
    "13cca08e284ab9f2fb2215b3ddcb668aa659648bbed5e902bb5e3d292f2412bf",
    "63258bd25f9a8225d0b1d4f447733a60c80146e5e5ea5c30c96355a38bec14b0",
    "675f2dea4b4405f92d9c4ed7e7868968225f6ac062c86e260c1e3830f9dbcba9",
    None,
)


# Bind rendered effects as well as semantic inputs. Expanding a renderer or
# changing a model mapping requires a fresh review of the resulting workload.
_RENDERED = {
    "full": "bcd1ba92e30e8de7515e4ba967b3d0af8ffbbedb52af54c4d15f623207ca677e",
    "hardware": "5d82e30998a496cacb1c5f12a39130731f0a3a7eeb44d84c47f73f1f3332b2a3",
    "routing-core": "4329e131b9523abebf16d7cc007d42aceb61cfc30570af6d51178fe993e3ddb2",
}
# The MLS3 zone cut from the full plan above, with its experiment.
_ZONE = "7c71a9cfb70d279cef6d04b01f672e935c9d64b6f9b1188fc3bf71dda08b6dd1"


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("Closed CP-SCALE profile differs from the reviewed contract")


def _source(plan, pins) -> dict:
    topology, cfg, cp, voice = (
        plan.topology,
        plan.configuration,
        plan.control_plane,
        plan.voice,
    )
    actual = compute_topology_hashes(topology)
    _require(
        (
            actual.physical_topology_hash,
            actual.layout_hash,
            configuration_plan_semantic_hash(cfg),
            control_plane_plan_semantic_hash(cp),
            voice_plan_semantic_hash(voice) if voice else None,
        )
        == pins
    )
    physical, layout, configuration, control, voice_hash = pins
    _require(topology.physical_topology_hash == cfg.source_topology_hash == physical)
    _require(cfg.semantic_hash == cp.source_configuration_hash == configuration)
    _require(cp.source_topology_hash == physical and cp.semantic_hash == control)
    if voice:
        _require(
            voice.source_topology_hash == physical and voice.semantic_hash == voice_hash
        )
        _require(voice.source_configuration_hash == configuration)
    return dict(
        pt=_BUILD,
        poe=list(_POE),
        physical=physical,
        layout=layout,
        configuration=configuration,
        control=control,
        voice=voice_hash,
    )


def _hardware(topology, sample: bool) -> tuple[list, list, list]:
    devices, modules, links = [], [], []
    models = {}
    for d in topology.devices:
        if sample and d.model in models.values():
            continue
        native = agent_device_type(resolve_model(d.model))
        _require(native is not None and d.name not in models)
        models[d.name] = d.model
        devices.append(dict(name=d.name, model=d.model, type=native, x=d.x, y=d.y))
    for m in topology.modules:
        if m.device in models:
            _require((models[m.device], m.slot, m.module) == ("2811", "1", "NM-4A/S"))
            modules.append(dict(name=m.device, slot=m.slot, model=m.module))
    for name, model in models.items():
        requirement = factory_module_requirement_for(model, _BUILD)
        if requirement:
            # POE-3H measured the indexed power container and its first PSU bay.
            _require(
                requirement.module_model == "AC-POWER-SUPPLY"
                and requirement.required_count == 1
            )
            modules.append(dict(name=name, slot="2/4", model=requirement.module_model))
    if not sample:
        used = set()
        for edge in topology.links:
            a, pa = edge.device_a, edge.port_a
            b, pb = edge.device_b, edge.port_b
            _require(a in models and b in models and a != b and bool(pa and pb))
            _require((a, pa) not in used and (b, pb) not in used)
            used.update(((a, pa), (b, pb)))
            links.append(dict(a=a, pa=pa, b=b, pb=pb, type=PT_CONNECT_TYPE[edge.cable]))
    return devices, modules, links


def _body(payload: str) -> list[str]:
    lines = [line.strip() for line in payload.splitlines()]
    _require(lines[:2] == ["enable", "configure terminal"])
    _require(lines[-2:] == ["end", "write memory"])
    body = lines[2:-2]
    _require(
        bool(body)
        and all(line and line.isascii() and line.isprintable() for line in body)
    )
    return body


def _batch(batches, name: str, identifier: str) -> list[str]:
    _require(len(batches) == 1)
    batch = batches[0]
    _require(batch.action_ids == [identifier] and batch.device_name == name)
    return _body(batch.ios_payload)


def _configuration(a, row, model, parents, signals):
    if isinstance(a, (SetEndpointStaticAddress, SetEndpointDhcp)):
        row.update(
            port=a.interface, mask=a.netmask, gateway=a.gateway, dns=a.dns_server or ""
        )
        if isinstance(a, SetEndpointDhcp):
            row.update(network=a.network, prefix=a.prefix)
        else:
            row.update(address=a.ipv4)
        return

    def render(action):
        batches = PacketTracerIosRenderer().render_device_batches(
            a.device_name, model, [action]
        )
        return _batch(batches, a.device_name, a.id)

    commands = render(a)
    if isinstance(a, ConfigureTrunk) and model == "3650-24PS":
        # PT 9.0.1.0858 returned status 2 on the 3650 encapsulation selector.
        # Compile this fixed profile before dispatch. Never retry an IOS line.
        _require(
            commands
            == [
                f"interface {a.interface}",
                "switchport trunk encapsulation dot1q",
                "switchport mode trunk",
                "switchport trunk allowed vlan 10,20,30",
                "exit",
            ]
        )
        commands = [commands[0], *commands[2:]]
    if isinstance(a, ConfigureAccessPort) and a.voice_vlan_id is not None:
        # E5 data first. Signal voice only after the complete CME bootstrap.
        data = render(a.model_copy(update={"voice_vlan_id": None}))
        _require(commands[:-2] + commands[-1:] == data)
        _require(commands[-2] == f"switchport voice vlan {a.voice_vlan_id}")
        signals.append(
            dict(
                id=a.id + "/voice",
                phase="voice",
                kind="voice_signal",
                name=a.device_name,
                commands=list(commands),
            )
        )
        commands = data
    if isinstance(a, ConfigureSubinterface):
        # The phase renderer brings each shared physical parent up just once.
        key = a.device_name, a.parent_interface
        _require(
            commands[:3] == [f"interface {a.parent_interface}", "no shutdown", "exit"]
        )
        if key in parents:
            commands = commands[3:]
        parents.add(key)
    row["commands"] = commands


def _voice(a, row, model, extensions):
    binding = isinstance(a, BindPhoneToExtension)
    # Supply a valid renderer token and remove it before emitting the plan.
    token = "0200.0000.0001"
    batches = PacketTracerVoiceRenderer().render_device_batches(
        a.host_device_name,
        model,
        [a],
        phone_macs={a.phone_id: token} if binding else {},
    )
    if isinstance(a, ConfigureDialRule):
        _require(a.local and not batches)
        row["local"] = True
        return
    commands = _batch(batches, a.host_device_name, a.id)
    if binding:
        marker = f"mac-address {token}"
        _require(commands.count(marker) == 1)
        commands[commands.index(marker)] = "mac-address {{PHONE_MAC}}"
        _require(all(token not in command for command in commands))
        row.update(
            phone=a.physical_device_name,
            # The cable stays on Switch. In seven native readings Vlan1 came
            # first with another MAC, so V5's rule would have picked Vlan1.
            phone_port="Switch",
            mac_port="Vlan1",
            extension=a.extension,
            directory_index=a.directory_index,
        )
        extensions.append(
            {k: row[k] for k in ("name", "phone", "extension", "directory_index")}
        )
    row["commands"] = commands


def _voice_order(action):
    # Numbered CME objects must be emitted in directory order per router.
    index = (
        action.directory_index
        if isinstance(action, (CreateExtension, BindPhoneToExtension))
        else 0
    )
    return action.phase, action.host_device_name, index


def _actions(plan, devices, signals, extensions):
    models = {d["name"]: d["model"] for d in devices}
    rows, seen, parents = [], set(), set()
    phases = [
        ("configuration", plan.configuration.actions),
        ("voice", sorted(plan.voice.actions, key=_voice_order) if plan.voice else []),
        ("control", plan.control_plane.actions),
    ]
    for phase, actions in phases:
        last = -1
        for a in actions:
            _require(a.id not in seen and a.phase >= last)
            _require(set(a.apply_dependencies) | set(a.depends_on) <= seen)
            last = a.phase
            name = a.host_device_name if phase == "voice" else a.device_name
            row = dict(
                id=a.id, phase=phase, kind=a.action_type.value, name=name, commands=[]
            )
            if phase == "configuration":
                _configuration(a, row, models[name], parents, signals)
            elif phase == "voice":
                _require(models[name] == a.host_model)
                _voice(a, row, models[name], extensions)
            else:
                _require(models[name] == a.model)
                result = PacketTracerControlPlaneRenderer().render_action(a)
                _require(result.action_id == a.id and result.device_name == name)
                row["commands"] = _body(result.ios_payload)
            seen.add(a.id)
            rows.append(row)
    return rows


def _radio_zone(full: dict) -> dict:
    """Cut the MLS3 zone from the full plan without editing one retained row."""
    prefix = "MULTILAYER-BRANCH-MULTILAYER-CAMPUS-ACCESS-MLS3-"
    network = {"Router0", "MLS7", "MLS3"}
    devices = [
        d
        for d in full["devices"]
        if d["name"] in network
        or (d["name"].startswith(prefix) and d["type"] in (7, 27))
    ]
    names = {d["name"] for d in devices}
    links = [e for e in full["links"] if e["a"] in names and e["b"] in names]
    ports = {(e[k], f"interface {e['p' + k]}") for e in links for k in ("a", "b")}
    whole = {"configure_hostname", "create_vlan", "configure_subinterface"}
    cabled = {"configure_access_port", "configure_trunk", "configure_stp_edge_port"}
    actions = [
        a
        for a in full["actions"]
        if a["name"] in network
        and (
            a["kind"] in whole | {"configure_stp"}
            or (a["kind"] in cabled and (a["name"], a["commands"][0]) in ports)
            or (
                a["kind"] == "configure_dhcp_pool"
                and a["commands"][1].endswith("_CCTV")
            )
        )
    ]
    # The first exclusion holds the gateway and the three reserved AP addresses.
    pool = next(a["commands"] for a in actions if a["kind"] == "configure_dhcp_pool")
    low, high = map(ipaddress.ip_address, pool[0].split()[3:])
    subnet = ipaddress.ip_network("/".join(pool[2].split()[1:]))
    gateway = pool[3].split()[1]
    _require(str(low) == gateway == str(subnet[1]) and high in subnet)
    l3 = [t for t in full["verification"]["l3"] if t["port"].startswith("Fast")]
    l3 = [t for t in l3 if t["name"] == "Router0"]
    entry = next(t for t in l3 if t["address"] == gateway)
    plan = dict(
        {k: v for k, v in full.items() if k != "cdp_refresh"},
        profile="radio-zone",
        devices=devices,
        modules=[m for m in full["modules"] if m["name"] in names],
        links=links,
        actions=actions,
        voice_signals=[],
        verification=dict(serial=[], l3=l3, extensions=[]),
        experiment=dict(
            access_point=0,
            requested=[1, 2, 3, 4],
            written=[0],
            zero_delta=[0, 0],
            stp_ms=60000,
            pre_ms=[15000, 30000],
            aligned_ms=30000,
            post_ms=[30000, 60000, 120000],
            router=entry["name"],
            port=entry["port"],
            address=gateway,
            mask=entry["mask"],
            first=str(high + 1),
            last=str(subnet[-2]),
        ),
    )
    _require([len(plan[k]) for k in ("devices", "links", "modules")] == [8, 3, 3])
    _require(len(actions) == 20 and [d["type"] for d in devices[:5]] == [7] + [27] * 4)
    wire = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False)
    _require(hashlib.sha256(wire.encode("ascii")).hexdigest() == _ZONE)
    return plan


def compile_plan(root: Path, profile: str) -> dict:
    """Return the pinned JSON workload or raise ValueError on profile or plan drift.

    The hardware sample identifies its complete source composition. The separate
    voice signals finish the matching access actions after the voice bootstrap
    and before control. Serial verification targets make no DCE assumption.
    """
    if type(profile) is str and profile == "radio-zone":
        return _radio_zone(compile_plan(root, "full"))
    if type(profile) is str and profile == "radio-six":
        base = compile_plan(root, "radio-align")
        spec = dict(base["experiment"], requested=[2, 3, 4, 5, 6, 7])
        six = dict(base, profile=profile, experiment=spec)
        wire = json.dumps(six, sort_keys=True, separators=(",", ":"), allow_nan=False)
        _require(
            hashlib.sha256(wire.encode("ascii")).hexdigest()
            == "193e6e9230c61b99e787ee2e628c46ad14105c2d9f481262b4b0d534f8362b33"
        )
        return six
    if type(profile) is str and profile == "radio-align":
        base = compile_plan(root, "radio-profile-only")
        spec = dict(
            base["experiment"],
            written=[0],
            control_ap=1,
            pre_ms=[15000, 30000],
            aligned_ms=30000,
            post_ms=[30000, 60000, 120000],
        )
        aligned = dict(base, profile=profile, experiment=spec)
        wire = json.dumps(
            aligned, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        _require(
            hashlib.sha256(wire.encode("ascii")).hexdigest()
            == "3a5ca8f7af8e784274523636e76110df663ed2fca46621dad8f8587b69bf0510"
        )
        return aligned
    if type(profile) is str and profile == "radio-stock":
        base = compile_plan(root, "radio-profile-only")
        spec = dict(
            base["experiment"], untouched=[0, 2], post_ms=[30000, 60000, 120000]
        )
        stock = dict(base, profile=profile, experiment=spec)
        wire = json.dumps(stock, sort_keys=True, separators=(",", ":"), allow_nan=False)
        _require(
            hashlib.sha256(wire.encode("ascii")).hexdigest()
            == "2aeff6f0a0e75582daa96543f0d2f3b1318484f1b59b2bd2495f105b0650d057"
        )
        return stock
    if type(profile) is str and profile == "radio-profile-only":
        cross = compile_plan(root, "radio-cross")
        router, access = "PILOT-ZONE-A-RTR-01", cross["devices"][0]["name"]
        gateway, mask, reserved = "10.250.77.1", "255.255.255.0", "10.250.77.10"
        commands = dict(
            configure_hostname=[f"hostname {router}"],
            configure_radio_gateway=[
                "interface FastEthernet0/0",
                f"ip address {gateway} {mask}",
                "no shutdown",
                "exit",
            ],
            configure_dhcp_pool=[
                f"ip dhcp excluded-address {gateway} {reserved}",
                "ip dhcp pool PILOT-RADIO",
                f"network 10.250.77.0 {mask}",
                f"default-router {gateway}",
                "exit",
            ],
        )
        joined = dict(
            cross,
            profile=profile,
            devices=[
                *cross["devices"],
                dict(name=router, model="2811", type=0, x=700, y=400),
            ],
            links=[
                dict(
                    a=router,
                    pa="FastEthernet0/0",
                    b=access,
                    pb="Port 0",
                    type=PT_CONNECT_TYPE["cross"],
                )
            ],
            actions=[
                dict(
                    id=f"{router}/{kind}",
                    phase="configuration",
                    kind=kind,
                    name=router,
                    commands=lines,
                )
                for kind, lines in commands.items()
            ],
            experiment=dict(
                subject=2,
                reference=7,
                access_point=0,
                settle_ms=15000,
                zero_delta=[0, 0],
                router=router,
                address=gateway,
                first="10.250.77.11",
                last="10.250.77.254",
            ),
        )
        wire = json.dumps(
            joined, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        _require(
            hashlib.sha256(wire.encode("ascii")).hexdigest()
            == "a70d5c3f907c177a44a1ae46ecb6597a2403453a3a5947cd568902a81c8926b9"
        )
        return joined
    if type(profile) is str and profile == "radio-discovery":
        experiment = dict(
            channel_index=5,
            channel_target=1,
            move_target=2,
            move_reference=0,
            max_delta=100,
            reset_target=0,
            settle_ms=30000,
        )
        discovery = dict(
            compile_plan(root, "radio-cross"), profile=profile, experiment=experiment
        )
        wire = json.dumps(
            discovery, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        _require(
            hashlib.sha256(wire.encode("ascii")).hexdigest()
            == "e0754330528a34996b3247c2e6899bccfe9309f86eb6e9cc7a0ca007fd818e32"
        )
        return discovery
    if type(profile) is str and profile == "radio-cross":
        sample = compile_plan(root, "radio-sample")
        devices = list(sample["devices"])
        devices.insert(1, dict(devices[0], name="PILOT-ZONE-A-AP-02", x=600))
        cross = dict(sample, profile=profile, devices=devices)
        wire = json.dumps(cross, sort_keys=True, separators=(",", ":"), allow_nan=False)
        _require(
            hashlib.sha256(wire.encode("ascii")).hexdigest()
            == "51464194c49042f65f980a1d0a74a6f0276479bed5fd682b713fd61c0ea861a4"
        )
        return cross
    if type(profile) is str and profile == "radio-sample":
        hardware = compile_plan(root, "hardware")
        models = {item["model"]: item["type"] for item in hardware["devices"]}
        devices = []
        for suffix, model, x, y in (
            ("AP-01", "AccessPoint-PT", 500, 400),
            ("CAM-01", "Webcam", 400, 300),
            ("MOT-01", "Motion Detector", 500, 300),
            ("SMK-01", "Smoke Detector", 600, 300),
            ("HUM-01", "Humiture Monitor", 400, 500),
            ("TMP-01", "Temperature Monitor", 500, 500),
            ("CAM-02", "Webcam", 600, 500),
        ):
            _require(models[model] == (7 if suffix == "AP-01" else 27))
            devices.append(
                dict(
                    name="PILOT-ZONE-A-" + suffix,
                    model=model,
                    type=models[model],
                    x=x,
                    y=y,
                )
            )
        radio = dict(hardware, profile=profile, devices=devices, modules=[])
        _require(not any(radio[key] for key in ("links", "actions", "voice_signals")))
        wire = json.dumps(radio, sort_keys=True, separators=(",", ":"), allow_nan=False)
        _require(
            hashlib.sha256(wire.encode("ascii")).hexdigest()
            == "aec9b44bb8a9d5f5028fcf80d4f58cc566c1b52b3bff055ff71cb174438f8054"
        )
        return radio
    if type(profile) is not str or profile not in _RENDERED:
        raise ValueError("Unknown closed CP-SCALE profile")
    with TemporaryDirectory() as folder:
        adapter = CPScaleCapabilityAdapters(Path(folder))
        _require(restore_cp_scale_poe(root, adapter.store, _BUILD) == _POE)
        plan = adapter.compose(packet_tracer_version=_BUILD)
    _require(plan.valid)
    source = _source(plan, _FULL)
    if profile == "routing-core":
        plan = project_cp_scale_canonical_stage(
            plan, CPScaleCanonicalStage.ROUTING_CORE
        )
        source = _source(plan, _CORE)
    sample = profile == "hardware"
    devices, modules, links = _hardware(plan.topology, sample)
    if profile == "full":
        # Load from the compiler directory even under python -I. The production
        # layout hash above still identifies the original, unclipped design.
        layout = Path(__file__).with_name("closed_layout.py")
        _require(layout.is_file() and layout.resolve() == layout.absolute())
        devices = runpy.run_path(str(layout))["project_layout"](devices)
    signals, extensions, actions, l3 = [], [], [], []
    if not sample:
        actions = _actions(plan, devices, signals, extensions)
        l3 = [
            dict(
                name=a.device_name, port=interface_of(a), address=a.ipv4, mask=a.netmask
            )
            for a in plan.configuration.actions
            if isinstance(a, L3_ACTIONS)
        ]
    # Cable end order supplies no authority to configure a DCE clock.
    serial = [
        dict(name=e[k], port=e["p" + k])
        for e in links
        if e["type"] == PT_CONNECT_TYPE["serial"]
        for k in ("a", "b")
    ]
    verification = dict(serial=serial, l3=l3, extensions=extensions)
    workload = dict(
        profile=profile,
        source=source,
        devices=devices,
        modules=modules,
        links=links,
        actions=actions,
        voice_signals=signals,
        verification=verification,
    )
    if profile == "full":
        peers = runpy.run_path(str(Path(__file__).with_name("closed_dial.py")))
        actions.extend(peers["remote_peers"](workload))
        # Restart CDP once on every switch with phones. Keep these rows apart
        # from the actions because no saved configuration can show a restart.
        workload["cdp_refresh"] = [
            dict(name=name, commands=["no cdp run", "cdp run"])
            for name in dict.fromkeys(s["name"] for s in signals)
        ]
        _require(len(workload["cdp_refresh"]) == 8)
    encoded = json.dumps(
        workload, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    _require(hashlib.sha256(encoded.encode("ascii")).hexdigest() == _RENDERED[profile])
    return workload
