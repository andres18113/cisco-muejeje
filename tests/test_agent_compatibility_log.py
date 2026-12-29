"""Regression tests for offline device and operation evidence."""

import json
from pathlib import Path

import pytest

from packet_tracer_mcp.infrastructure.agent.protocol import READS, AgentError
from scripts.agent_compatibility import _Event, report

_SESSION = "a" * 32
_BUILD = "b" * 64
_NAME = "private-fixture"
_PC = dict(name=_NAME, type=8, model="PC-PT", x=100, y=70)
_TARGET = dict(name=_NAME, port="FastEthernet0")
_STATIC = dict(
    _TARGET,
    address="192.0.2.25",
    mask="255.255.255.0",
    gateway="192.0.2.1",
    dns="192.0.2.2",
)
_CAPS = [
    "device.create",
    "lab.create",
    "lab.observe",
    "topology.observe",
    "endpoint.static",
    "endpoint.batch",
    "module.observe",
    "module.install",
]


def _hello():
    return dict(
        v=1,
        session=_SESSION,
        module="org.ciscomuejeje.agent",
        version="1.1.0",
        pt="9.0.1.0858",
        build=_BUILD,
        heartbeat_ms=1,
        state="ready",
        last_seq=1,
        capabilities=_CAPS,
    )


def _write(
    folder: Path,
    sequence: int,
    name: str,
    args: dict,
    value: dict | None,
    outcome="COMPLETED",
    code="OK",
    **changes,
):
    op = f"{sequence:032x}"
    fields = dict(v=1, session=_SESSION, seq=sequence, name=name, op=op)
    request = dict(fields, args=args, deadline_ms=100)
    if name not in READS:
        request["install"] = "c" * 64
    record = dict(
        fields,
        build=_BUILD,
        end=op,
        request=json.dumps(request),
        started=name != "hello",
        outcome=outcome,
        code=code,
        value=value,
    )
    record.update(changes)
    (folder / f"{op}.json").write_text(json.dumps(record), encoding="utf-8")
    return record


@pytest.fixture
def archive(tmp_path):
    """Make a synthetically complete handshake without a current clock."""
    _write(tmp_path, 1, "hello", {}, _hello())
    return tmp_path


@pytest.mark.parametrize(
    "change,expected",
    [("none", "OBSERVED"), ("missing", "PARTIAL"), ("different", "CONTRADICTED")],
)
def test_creation_requires_paired_readback(
    archive, change, expected, monkeypatch, capsys
):
    """Cross-check the recorded requested change with two independent views."""
    _write(
        archive,
        2,
        "lab.observe",
        {},
        dict(state="EMPTY", code="OK", devices=[], links=[]),
    )
    _write(archive, 3, "topology.observe", {}, dict(devices=[], links=[]))
    _write(
        archive,
        4,
        "lab.create",
        _PC,
        dict(created=True, name=_NAME, type=8, model="PC-PT"),
    )
    actual = dict(_PC, x=80)
    _write(
        archive,
        5,
        "lab.observe",
        {},
        dict(state="OWNED", code="OK", devices=[actual], links=[]),
    )
    if change != "missing":
        device = dict(actual, ports=["FastEthernet0"])
        if change == "different":
            device["x"] = 111
        _write(archive, 6, "topology.observe", {}, dict(devices=[device], links=[]))
    summary = report(archive)
    assert summary["records"][3]["result"] == expected
    assert summary["records"][3]["devices"] == [dict(device=1, model="PC-PT")]
    assert _NAME not in json.dumps(summary)
    if change == "none":
        from scripts.agent_compatibility import main

        monkeypatch.setattr("sys.argv", ["command", str(archive)])
        main()
        output = capsys.readouterr().out
        assert "placement=MISMATCH requested=[100, 70] observed=[80, 70]" in output
        assert _NAME not in output
    else:
        row = summary["records"][3]
        assert row["placement"] == "UNOBSERVABLE"
        assert row["position"] == dict(
            requested=[100, 70], observed=None, exact=None, reason=expected
        )


@pytest.mark.parametrize(
    "outcome,code", [("REFUSED", "LAB_NOT_OWNED"), ("UNKNOWN", "HANDLER_FAILED")]
)
def test_refusal_or_uncertainty_survives(archive, outcome, code):
    """Never infer an effect from an uncertain or refused installation."""
    _write(
        archive,
        2,
        "module.install",
        dict(name=_NAME, slot="0", model="undisclosed", power_cycle=True),
        None,
        outcome,
        code,
    )
    row = report(archive)["records"][1]
    assert row["result"] == outcome and row["module"] == "UNLISTED"
    assert row["identity"] == row["placement"] == "UNOBSERVABLE"


@pytest.mark.parametrize(
    "variation,result",
    [
        ("match", "OBSERVED"),
        ("wrong", "CONTRADICTED"),
        ("missing", "UNOBSERVABLE"),
        ("interrupted", "UNOBSERVABLE"),
    ],
)
def test_static_needs_fresh_address_evidence(archive, variation, result):
    """A batch can establish addresses for one endpoint and miss another."""
    _write(
        archive,
        2,
        "topology.observe",
        {},
        dict(devices=[dict(_PC, ports=[_TARGET["port"]])], links=[]),
    )
    _write(archive, 3, "endpoint.static", _STATIC, dict(configured=True))
    other = dict(_TARGET, name="another-private-name")
    row = dict(_STATIC, dhcp=variation == "wrong")
    if variation == "missing":
        row = dict(_TARGET, error="UNOBSERVABLE")
    if variation == "interrupted":
        _write(archive, 4, "lab.observe", {}, dict(state="REFUSED", code="LAB_CHANGED"))
    _write(
        archive,
        5 if variation == "interrupted" else 4,
        "endpoint.batch",
        {"targets": [_TARGET, other]},
        dict(results=[row, dict(other, error="UNOBSERVABLE")]),
    )
    summary = report(archive)
    assert summary["records"][2]["result"] == result
    assert summary["records"][-1]["result"] == (
        "UNOBSERVABLE" if variation == "missing" else "PARTIAL"
    )
    payload = json.dumps(summary)
    assert not any(
        private in payload
        for private in (
            _SESSION,
            _NAME,
            other["name"],
            _STATIC["address"],
            _TARGET["port"],
        )
    )


@pytest.mark.parametrize(
    "fault",
    ["gap", "mixed", "alias", "claim", "duplicate", "extra", "build", "directory"],
)
def test_invalid_chain_fails_closed(archive, fault):
    """Reject substituted files, duplicate fields and inconsistent requests."""
    row = _write(
        archive,
        3 if fault == "gap" else 2,
        "topology.observe",
        {},
        dict(devices=[], links=[]),
    )
    path = archive / (row["op"] + ".json")
    if fault == "directory":
        path.unlink()
        path.mkdir()
    elif fault == "alias":
        path.rename(archive / ("f" * 32 + ".json"))
    elif fault != "gap":
        if fault == "mixed":
            row["session"] = "d" * 32
        if fault == "claim":
            row["request"] = row["request"].replace("topology.observe", "lab.observe")
        if fault == "duplicate":
            row["request"] = row["request"].replace('"v": 1', '"v": 1,"v": 1')
        if fault == "extra":
            row["unrelated"] = _NAME
        if fault == "build":
            row["build"] = "0" * 64
        path.write_text(json.dumps(row))
    with pytest.raises(AgentError, match="INVALID_ARCHIVE"):
        report(archive)


def _hardware():
    original = ["Vlan1", *[f"GigabitEthernet0/{i}" for i in range(3)]]
    upgraded = [*original, "Serial0/0/0", "Serial0/0/1"]
    router = dict(_PC, type=0, model="2911")

    def topology(ports):
        return _Event(
            "topology.observe",
            {},
            dict(devices=[dict(router, ports=ports)], links=[]),
            "COMPLETED",
            "OK",
        )

    def modules(ports, booting=False):
        body = dict(
            modules=[dict(slot="0", type=18, model=None)],
            slots=[dict(slot="0", type=18), dict(slot="0/0", type=2)],
            ports=ports,
            power=True,
            booting=booting,
            onboardPorts=3,
        )
        return _Event("module.observe", {"name": _NAME}, body, "COMPLETED", "OK")

    request = dict(name=_NAME, slot="0/0", model="HWIC-2T", power_cycle=True)
    return [
        _Event(
            "lab.observe",
            {},
            dict(state="EMPTY", code="OK", devices=[], links=[]),
            "COMPLETED",
            "OK",
        ),
        _Event("topology.observe", {}, dict(devices=[], links=[]), "COMPLETED", "OK"),
        _Event(
            "lab.create",
            router,
            dict(created=True, name=_NAME, model="2911", type=0),
            "COMPLETED",
            "OK",
        ),
        _Event(
            "lab.observe",
            {},
            dict(state="OWNED", code="OK", devices=[router], links=[]),
            "COMPLETED",
            "OK",
        ),
        topology(original),
        topology(original),
        modules(original, True),
        modules(original),
        _Event(
            "module.install",
            request,
            dict(applied=True, power_restored=True),
            "COMPLETED",
            "OK",
        ),
        modules(upgraded, True),
        modules(upgraded),
        topology(upgraded),
    ]


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "lost",
        "port",
        "power",
        "swapped",
        "identity",
        "model",
        "ack",
        "foreign",
        "bad_boot",
        "bad_slot",
        "old_ack",
        "extra_ack",
        "lost_power",
        "missing_ports",
        "boot_pending",
        "bad_type",
        "bad_boot_inventory",
        "drift_during_boot",
    ],
)
def test_module_effect_has_no_placement_claim(archive, fault):
    """Only the observed port effect may pass with the onboard tree unchanged."""
    events = _hardware()
    if fault == "lost":
        events.pop()
    if fault == "port":
        events[-1].value["devices"][0]["ports"] = ["Serial0/0/0", "Serial0/0/1"]
    if fault == "power":
        events[-2].value["power"] = False
    if fault == "swapped":
        events[-2].args["name"] = "foreign"
    if fault == "identity":
        events[-1].value["devices"][0]["name"] = "foreign"
    if fault == "model":
        events[-1].value["devices"][0]["model"] = "1941"
    if fault == "ack":
        events[-4].value["power_restored"] = 1
    if fault == "old_ack":
        events[-4].value = dict(applied=True, port_effect=True)
    if fault == "extra_ack":
        events[-4].value["port_effect"] = True
    if fault == "lost_power":
        events[-4].value["power_restored"] = False
    if fault == "missing_ports":
        events[-2].value["ports"] = events[-5].value["ports"]
    if fault == "boot_pending":
        events[-2].value["booting"] = True
    if fault == "bad_type":
        events[-2].value["slots"].append(dict(slot="0/2", type=33))
    if fault == "bad_boot_inventory":
        events[-3].value["slots"][1]["type"] = 1
    if fault == "drift_during_boot":
        events[-3].value["slots"].append(dict(slot="0/2", type=2))
    if fault == "foreign":
        events = events[5:]
    if fault == "bad_boot":
        events[-3].value["power"] = False
    if fault == "bad_slot":
        events[-5].value["slots"][1]["type"] = 1
    for i, event in enumerate(events, 2):
        _write(archive, i, event.name, event.args, event.value)
    record = next(
        r for r in report(archive)["records"] if r["operation"] == "module.install"
    )
    assert record["identity"] == record["placement"] == "UNOBSERVABLE"
    assert record["result"] != "OBSERVED"
    assert record["devices"] == [dict(device=1, model="2911")]
    assert (record["port_effect"] == "OBSERVED") is (fault == "none")


@pytest.mark.parametrize("model", [None, "HWIC-2T"])
@pytest.mark.parametrize("slot", [None, "0/0"])
def test_optional_expansion_row_cannot_prove_placement(archive, model, slot):
    """A native child row may lack a path, even when the serial ports appear."""
    events = _hardware()
    for event in events[-3:-1]:
        event.value["modules"].append(dict(slot=slot, type=2, model=model))
    events[-3].value["ports"] = events[-5].value["ports"]
    for i, event in enumerate(events, 2):
        _write(archive, i, event.name, event.args, event.value)
    install, boot, stable = report(archive)["records"][-4:-1]
    assert boot["result"] == "PARTIAL" and stable["result"] == "OBSERVED"
    assert install["result"] == "PARTIAL" and install["port_effect"] == "OBSERVED"
    assert install["placement"] == install["identity"] == "UNOBSERVABLE"


@pytest.mark.parametrize(
    "fault",
    [
        "before",
        "root",
        "duplicate",
        "extra",
        "missing",
        "wrong_type",
        "float_type",
        "wrong_model",
        "slot_inventory",
        "missing_ports",
    ],
)
def test_unknown_slot_does_not_relax_other_inventory_checks(archive, fault):
    """Only one specific, post-expansion child may lack an observed path."""
    events = _hardware()
    index = -5 if fault == "before" else -2
    state = events[index].value
    card = dict(slot=None, type=2, model=None)
    state["modules"].append(card)
    if fault == "root":
        state["modules"][0]["slot"] = None
    if fault == "duplicate":
        state["modules"].append(card.copy())
    if fault == "extra":
        card["extra"] = True
    if fault == "missing":
        del card["slot"]
    if fault == "wrong_type":
        card["type"] = 3
    if fault == "float_type":
        card["type"] = 2.0
    if fault == "wrong_model":
        card["model"] = "unknown"
    if fault == "slot_inventory":
        state["slots"][1]["slot"] = None
    if fault == "missing_ports":
        state["ports"] = events[-5].value["ports"]
    for i, event in enumerate(events, 2):
        _write(archive, i, event.name, event.args, event.value)
    records = report(archive)["records"]
    assert records[index]["result"] == "CONTRADICTED"
    assert records[-4]["port_effect"] == "CONTRADICTED"


@pytest.mark.parametrize("slot_type", [0, 19, 20, 32, 2000])
@pytest.mark.parametrize("serial_count", [0, 1, 2])
def test_serial_ports_can_appear_late_during_boot(archive, slot_type, serial_count):
    """Transient inventories give no port evidence until a stable read and a fresh topology."""
    events = _hardware()
    for event in events:
        if event.name == "module.observe":
            event.value["slots"].append(dict(slot="0/1", type=slot_type))
    events[-3].value["ports"] = events[-2].value["ports"][: 4 + serial_count]
    for i, event in enumerate(events, 2):
        _write(archive, i, event.name, event.args, event.value)
    records = report(archive)["records"]
    install = next(r for r in records if r["operation"] == "module.install")
    assert install["port_effect"] == "OBSERVED"
    assert install["power_restored"] is True
    assert install["added_ports"] == ["Serial0/0/0", "Serial0/0/1"]
    assert install["result"] == "PARTIAL"
    assert install["identity"] == install["placement"] == "UNOBSERVABLE"
    assert records[-3]["result"] == "PARTIAL"


def test_cli_hides_private_data(archive, monkeypatch, capsys):
    """Suppress names, local paths and unrelated identifiers in both formats."""
    from scripts.agent_compatibility import main

    _write(
        archive,
        2,
        "topology.observe",
        {},
        dict(devices=[dict(_PC, model="PRIVATE", ports=[])], links=[]),
    )
    for flags in ([], ["--json"]):
        monkeypatch.setattr("sys.argv", ["command", str(archive), *flags])
        main()
        output = capsys.readouterr().out
        assert "UNLISTED" in output
        assert "module.install" in output
        assert not any(
            raw in output for raw in ("PRIVATE", _NAME, _SESSION, str(archive))
        )
    (archive / "canary").touch()
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert capsys.readouterr().err == "INVALID_ARCHIVE\n"


@pytest.mark.parametrize("operation", ["lab.create", "device.create"])
@pytest.mark.parametrize(
    "model,kind", [("PC-PT", 8), ("Server-PT", 9), ("2960-24TT", 1), ("2911", 0)]
)
@pytest.mark.parametrize("placed", [(160, 120), (137, 105)])
def test_device_placement_is_distinct_from_creation(
    archive, operation, model, kind, placed
):
    """A matching device can still have coordinates different from the request."""
    target = dict(name=_NAME, type=kind, model=model, x=160, y=120)
    observed = dict(target, x=placed[0], y=placed[1])
    ledger = operation == "lab.create"
    if ledger:
        _write(
            archive,
            2,
            "lab.observe",
            {},
            dict(state="EMPTY", code="OK", devices=[], links=[]),
        )
    _write(archive, 2 + ledger, "topology.observe", {}, dict(devices=[], links=[]))
    _write(
        archive,
        3 + ledger,
        operation,
        target,
        dict(created=True, name=_NAME, model=model, type=kind),
    )
    if ledger:
        _write(
            archive,
            5,
            "lab.observe",
            {},
            dict(state="OWNED", code="OK", devices=[observed], links=[]),
        )
    _write(
        archive,
        6 if ledger else 4,
        "topology.observe",
        {},
        dict(devices=[dict(observed, ports=[])], links=[]),
    )
    row = report(archive)["records"][2 + ledger]
    exact = placed == (160, 120)
    assert row["placement"] == ("MATCH" if exact else "MISMATCH")
    assert row["position"] == dict(
        requested=[160, 120], observed=list(placed), exact=exact
    )
    assert row["devices"] == [dict(device=1, model=model)]
    assert row["result"] == ("OBSERVED" if ledger or exact else "CONTRADICTED")
    assert _NAME not in json.dumps(row)


@pytest.mark.parametrize(
    "fault",
    ["preexisting", "foreign", "model", "coordinate", "missing", "ack", "refused"],
)
def test_direct_creation_never_borrows_unbound_coordinates(archive, fault):
    """Only the single admitted device and its matching adjacent delta can supply coordinates."""
    actual = dict(_PC, ports=[])
    before = [actual] if fault == "preexisting" else []
    _write(archive, 2, "topology.observe", {}, dict(devices=before, links=[]))
    if fault == "refused":
        _write(
            archive,
            3,
            "device.create",
            _PC,
            None,
            "REFUSED",
            "NOT_AUTHORIZED",
            started=False,
        )
    else:
        _write(
            archive,
            3,
            "device.create",
            _PC,
            dict(created=fault != "ack", name=_NAME, type=8, model="PC-PT"),
        )
    if fault == "foreign":
        actual["name"] = "FOREIGN"
    if fault == "model":
        actual["model"] = "Server-PT"
    if fault == "coordinate":
        actual["y"] = True
    if fault != "missing":
        _write(archive, 4, "topology.observe", {}, dict(devices=[actual], links=[]))
    row = report(archive)["records"][2]
    assert row["result"] != "OBSERVED"
    assert row["placement"] == "UNOBSERVABLE"
    assert row["position"]["observed"] is row["position"]["exact"] is None
    assert row["position"]["reason"] == row["result"]
