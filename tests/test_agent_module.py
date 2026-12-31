"""Test the port effect separately from module identity and placement."""

from dataclasses import replace

import pytest

from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
)
from tests.test_agent_tools import _call, _reply
from tests.test_agent_tools import tools as tools

_TOOL = "pt_agent_install_module"
_ARGS = ("R1", "0/0", "HWIC-2T", True)
_BASE = [f"GigabitEthernet0/{i}" for i in range(3)] + ["Vlan1"]
_SERIAL = ["Serial0/0/0", "Serial0/0/1"]
_TOPO = "topology.observe"
_CARDS = "module.observe"
_WRITE = "module.install"
_IDENTITY = AgentIdentity(
    "b" * 64,
    "9.0.1.0858",
    "a" * 32,
    frozenset({_TOPO, _CARDS, _WRITE}),
    "org.ciscomuejeje.agent",
    "1.1.0",
)


def _topology(ports):
    return {
        "devices": [
            {
                "name": "R1",
                "model": "2911",
                "type": 0,
                "x": 42,
                "y": 33,
                "ports": ports.copy(),
            }
        ],
        "links": [],
    }


def _modules(ports):
    return {
        "power": True,
        "booting": False,
        "onboardPorts": 3,
        "modules": [{"slot": "0", "type": 18, "model": None}],
        "ports": ports.copy(),
        "slots": [
            {"slot": str(i), "type": code}
            for i, code in enumerate([18, 29, 30, 32, 2000])
        ]
        + [{"slot": "0/0", "type": 2}],
    }


def _run(agent, server, replies):
    agent.identity.return_value = _IDENTITY
    agent.dispatch.side_effect = replies
    return _call(server, _TOOL, *_ARGS)


@pytest.fixture
def evidence():
    """Fresh receipts from one controller, including a portless slot observation."""
    values = [
        _topology(_BASE),
        _modules(_BASE),
        {"applied": True, "power_restored": True},
        _modules(_BASE + _SERIAL),
        _topology(_BASE + _SERIAL),
    ]
    return [replace(_reply(i, v), identity=_IDENTITY) for i, v in enumerate(values, 2)]


def test_measured_2911_port_effect(tools, evidence):
    """The onboard row alone cannot identify the HWIC or its placement."""
    agent, server = tools
    result = _run(agent, server, evidence)
    assert [call.args[0].name for call in agent.dispatch.call_args_list] == [
        _TOPO,
        _CARDS,
        _WRITE,
        _CARDS,
        _TOPO,
    ]
    assert result["verified"] and result["verification"] == "VERIFIED"
    assert result["scope"] == "MODULE_PORT_EFFECT"
    assert result["power_restored"] is True
    assert result["added_ports"] == _SERIAL
    assert result["identity"] == result["placement"] == "UNOBSERVABLE"
    assert result["observation_op"] == evidence[-1].key.op
    assert result["op"] == evidence[2].key.op


@pytest.mark.parametrize("model", [None, "HWIC-2T"])
@pytest.mark.parametrize("slot", [None, "0/0"])
def test_optional_nested_row_after_power_cycle(tools, evidence, model, slot):
    """A visible nested row cannot promote the module identity or slot."""
    for i in (1, 3):
        evidence[i].value["slots"] = [{"slot": "0", "type": 18}] + [
            {"slot": f"0/{n}", "type": 2} for n in range(4)
        ]
    child = {"slot": slot, "type": 2, "model": model}
    evidence[3].value["modules"].append(child)
    result = _run(*tools, evidence)
    assert child["slot"] == slot
    assert result["verified"] and result["added_ports"] == _SERIAL
    assert result["identity"] == result["placement"] == "UNOBSERVABLE"


@pytest.mark.parametrize("model", [None, "HWIC-2T"])
def test_unplaced_card_prevents_installation(tools, evidence, model):
    """A child without a known slot cannot establish an empty baseline."""
    evidence[1].value["modules"].append({"slot": None, "type": 2, "model": model})
    result = _run(*tools, evidence)
    assert result["outcome"] == "NOT_SUBMITTED" and tools[0].dispatch.call_count == 2


@pytest.mark.parametrize("index", [1, 3])
@pytest.mark.parametrize(
    "row",
    [
        {"type": 2, "model": None},
        {"slot": None, "type": 1, "model": None},
        {"slot": None, "type": 2.0, "model": None},
        {"slot": None, "type": 2, "model": "HWIC-4ESW"},
        {"slot": "0/0", "type": 1, "model": None},
        {"slot": "0/0", "type": 2.0, "model": None},
        {"slot": "0/1", "type": 2, "model": None},
        {"slot": "1", "type": 2, "model": None},
        {"slot": "0", "type": 18, "model": None},
        {"slot": "0/0", "type": 2, "model": "HWIC-4ESW"},
        {"slot": "0/0", "type": 2},
        {"slot": "0/0", "type": 2, "model": None, "extra": True},
    ],
)
def test_unexpected_module_rows_never_qualify(tools, evidence, index, row):
    """Reject duplicate onboard rows, misplaced cards and ambiguous data."""
    evidence[index].value["modules"].append(row)
    result = _run(*tools, evidence)
    assert not result["verified"]
    assert result["outcome"] == ("NOT_SUBMITTED" if index == 1 else "COMPLETED")


@pytest.mark.parametrize(
    "fault", ["occupied", "duplicate", "power", "ports", "topology"]
)
def test_nested_row_cannot_replace_independent_evidence(tools, evidence, fault):
    """Neither the new card row nor its model proves the port effect."""
    card = {"slot": "0/0", "type": 2, "model": None}
    evidence[3].value["modules"].append(card)
    if fault == "occupied":
        evidence[1].value["modules"].append(card)
    elif fault == "duplicate":
        evidence[3].value["modules"].append(card)
    elif fault == "power":
        evidence[3].value["power"] = False
    elif fault == "ports":
        evidence[3].value["ports"].pop()
    else:
        evidence[4].value["devices"][0]["ports"].pop()
    result = _run(*tools, evidence)
    assert not result["verified"]
    assert result["outcome"] == (
        "NOT_SUBMITTED" if fault == "occupied" else "COMPLETED"
    )
    assert [c.args[0].name for c in tools[0].dispatch.call_args_list].count(
        _WRITE
    ) == int(fault != "occupied")


@pytest.mark.parametrize(
    "fault",
    [
        "occupied",
        "preexisting",
        "duplicate",
        "partial",
        "wrong_slot",
        "no_slots",
        "power",
        "model",
        "type",
        "attached",
        "bad_baseline",
    ],
)
def test_refuse_before_install(tools, evidence, fault):
    """Reject absent prerequisites before a possible native effect."""
    agent, server = tools
    topo, inventory = evidence[0].value, evidence[1].value
    router = topo["devices"][0]
    if fault == "occupied":
        inventory["modules"].append({"slot": "0/0", "type": 2, "model": "HWIC-2T"})
    elif fault == "preexisting":
        router["ports"] += _SERIAL
        inventory["ports"] += _SERIAL
    elif fault == "partial":
        inventory["ports"].append(_SERIAL[0])
    elif fault == "duplicate":
        inventory["slots"].append(inventory["slots"][-1])
    elif fault == "wrong_slot":
        inventory["slots"][-1]["type"] = 3
    elif fault == "no_slots":
        inventory.pop("slots")
    elif fault == "power":
        inventory["power"] = 1
    elif fault == "model":
        router["model"] = "1941"
    elif fault == "type":
        router["type"] = False
    elif fault == "attached":
        topo["links"] = [
            {"device_a": "R1", "port_a": _BASE[0], "device_b": "R1", "port_b": _BASE[1]}
        ]
    elif fault == "bad_baseline":
        inventory["modules"][0]["slot"] = "0//0"
    result = _run(agent, server, evidence)
    assert result["outcome"] == "NOT_SUBMITTED" and not result["verified"]
    assert _WRITE not in [c.args[0].name for c in agent.dispatch.call_args_list]


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "extra",
        "unrestored",
        "preserved",
        "misplaced",
        "inconsistent",
        "lost",
        "ack",
        "null",
        "malformed",
    ],
)
def test_no_verified_effect_without_fresh_complete_delta(tools, evidence, fault):
    """Never repeat a submitted request, even when the final observation fails."""
    agent, server = tools
    inventory = evidence[3].value
    router = evidence[4].value["devices"][0]
    if fault == "missing":
        inventory["ports"].pop()
        router["ports"].pop()
    elif fault == "extra":
        inventory["ports"].append("Serial0/1/0")
        router["ports"].append("Serial0/1/0")
    elif fault == "unrestored":
        inventory["power"] = False
    elif fault == "preserved":
        inventory["modules"][0]["model"] = "changed"
    elif fault == "misplaced":
        inventory["modules"].append({"slot": "0/1", "type": 2, "model": "HWIC-2T"})
    elif fault == "inconsistent":
        router["ports"].pop()
    elif fault == "lost":
        evidence[-1] = AgentError("SESSION_CHANGED")
    elif fault == "ack":
        evidence[2].value["applied"] = 1
    elif fault == "null":
        evidence[2] = replace(evidence[2], value=None)
    elif fault == "malformed":
        inventory["ports"] = [[], {}]
    result = _run(agent, server, evidence)
    assert not result["verified"] and result["outcome"] in ("COMPLETED", "UNKNOWN")
    assert [c.args[0].name for c in agent.dispatch.call_args_list].count(_WRITE) == 1


@pytest.mark.parametrize("code", [-1, False, 33, 2001, "29"])
def test_invalid_root_slot_type(tools, evidence, code):
    """Unsupported types in other root slots invalidate the entire inventory."""
    evidence[1].value["slots"][1]["type"] = code
    assert _run(*tools, evidence)["outcome"] == "NOT_SUBMITTED"


@pytest.mark.parametrize(
    "ack",
    [
        dict(applied=True, port_effect=True),
        dict(applied=True, power_restored=False),
        dict(applied=True, power_restored=1),
        dict(applied=True, power_restored=True, port_effect=True),
    ],
)
def test_require_exact_power_receipt(tools, evidence, ack):
    """An obsolete or ambiguous write acknowledgement stops without replay."""
    evidence[2] = replace(evidence[2], value=ack)
    result = _run(*tools, evidence)
    assert result["outcome"] == "UNKNOWN" and result["code"] == "INVALID_WRITE_RECEIPT"
    assert tools[0].dispatch.call_count == 3


@pytest.mark.parametrize("position", range(5))
@pytest.mark.parametrize("field", ["session", "seq", "op", "identity"])
def test_unbound_receipts_never_verify(tools, evidence, position, field):
    """Identity, contiguous sequences and unique operation IDs bind both reads."""
    agent, server = tools
    item = evidence[position]
    if field == "identity":
        evidence[position] = replace(
            item, identity=replace(item.identity, build="c" * 64)
        )
    else:
        bad = {
            "session": "f" * 32,
            "seq": True,
            "op": evidence[0].key.op if position else "bad",
        }
        evidence[position] = replace(item, key=replace(item.key, **{field: bad[field]}))
    result = _run(agent, server, evidence)
    assert not result["verified"]
    assert [c.args[0].name for c in agent.dispatch.call_args_list].count(_WRITE) == int(
        position >= 2
    )


def _renumber(items, start=2):
    return [
        replace(item, key=replace(item.key, seq=i, op=f"{i:032x}"))
        for i, item in enumerate(items, start)
    ]


@pytest.mark.parametrize("index", [1, 3])
def test_bounded_boot_observations(tools, evidence, index, monkeypatch):
    """Booting may repeat readback only. The same installation runs once."""
    from packet_tracer_mcp.application import agent_module

    sleeps = []
    monkeypatch.setattr(agent_module.time, "sleep", sleeps.append)
    item = evidence[index]
    pending = dict(item.value, booting=True, ports=[] if index == 1 else _BASE)
    evidence.insert(index, replace(item, value=pending))
    agent, server = tools
    result = _run(agent, server, _renumber(evidence))
    assert result["verified"] and sleeps == [1]
    names = [c.args[0].name for c in agent.dispatch.call_args_list]
    assert names.count(_WRITE) == 1 and names[index : index + 2] == [_CARDS, _CARDS]


@pytest.mark.parametrize("index", [1, 3])
@pytest.mark.parametrize("reason", ["deadline", "bound", "stale", "lost"])
def test_boot_uncertainty_blocks_promotion(tools, evidence, index, reason, monkeypatch):
    """A hung boot cannot lead to another write or a stale success."""
    from packet_tracer_mcp.application import agent_module

    monkeypatch.setattr(agent_module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(agent_module, "_BOOT_LIMIT", 3)
    item = evidence[index]
    waiting = replace(item, value=dict(item.value, booting=True))
    if reason == "bound":
        evidence[index : index + 1] = [waiting] * 4
        evidence = _renumber(evidence)
    elif reason == "deadline":
        start = agent_module.time.monotonic()

        def advance():
            return start + 120 if agent.dispatch.call_count >= index + 1 else start

        monkeypatch.setattr(agent_module.time, "monotonic", advance)
        evidence[index] = waiting
    else:
        evidence.insert(index, waiting)
        if reason == "lost":
            evidence[index + 1] = AgentError("READ_FAILED")
    agent, server = tools
    result = _run(agent, server, evidence)
    assert not result["verified"]
    assert result["outcome"] == ("NOT_SUBMITTED" if index == 1 else "COMPLETED")
    assert [c.args[0].name for c in agent.dispatch.call_args_list].count(_WRITE) == int(
        index == 3
    )
    assert agent.dispatch.call_count <= index + 4


@pytest.mark.parametrize("elapsed", [119, 120, 121])
def test_boot_respects_elapsed_time_even_if_scheduler_is_late(
    tools, evidence, elapsed, monkeypatch
):
    """Never start a read after the 120 second deadline, even on oversleep."""
    from packet_tracer_mcp.application import agent_module

    now = [0]
    monkeypatch.setattr(agent_module.time, "monotonic", lambda: now[-1])
    monkeypatch.setattr(agent_module.time, "sleep", lambda _: now.append(elapsed))
    pending = dict(evidence[3].value, booting=True, ports=_BASE + _SERIAL[:1])
    evidence.insert(3, replace(evidence[3], value=pending))
    result = _run(*tools, _renumber(evidence))
    if elapsed < 120:
        assert result["verified"]
    else:
        assert not result["verified"] and result["observation_code"] == "BOOT_PENDING"
        assert tools[0].dispatch.call_count == 4


def test_insufficient_receipt_space_refuses_before_change(tools, evidence):
    """The last identity in a session cannot reserve a five-action transaction."""
    agent, server = tools
    result = _run(agent, server, _renumber(evidence, 9997))
    assert (
        result["code"] == "INSUFFICIENT_SEQUENCE"
        and result["outcome"] == "NOT_SUBMITTED"
    )
    assert agent.dispatch.call_count == 1


@pytest.mark.parametrize(
    "args",
    [
        ("R1", "0/1", "HWIC-2T", True),
        ("R1", "0", "HWIC-2T", True),
        ("R1", "0/0", "HWIC-4ESW", True),
        ("R1", "0/0", "HWIC-2T", False),
        ("R1", "0/0", "HWIC-2T", 1),
    ],
)
def test_unapproved_expansion_does_not_dispatch(tools, args):
    """Incompatible slots, models and false power consent never reach the port."""
    agent, server = tools
    result = _call(server, _TOOL, *args)
    assert result["outcome"] == "NOT_SUBMITTED"
    agent.dispatch.assert_not_called()


@pytest.mark.parametrize("outcome", ["UNKNOWN", "REFUSED"])
def test_uncertain_write_or_refusal_stops_the_chain(tools, evidence, outcome):
    """A refused or uncertain insertion cannot be verified by later discovery."""
    agent, server = tools
    evidence[2] = replace(
        evidence[2],
        outcome=outcome,
        code="DECLINED",
        started=False if outcome == "REFUSED" else None,
        value=None,
    )
    result = _run(agent, server, evidence)
    assert result["outcome"] == outcome and not result["verified"]
    assert agent.dispatch.call_count == 3


def test_occupied_root_never_dispatches(tools):
    """A matching root card already present is not a fresh installation."""
    agent, server = tools
    card = {"slot": "0", "type": 1, "model": "card"}
    snapshot = {"power": True, "modules": [card]}
    agent.dispatch.side_effect = [
        _reply(1, snapshot),
        _reply(2, dict(installed=True, **card)),
        _reply(3, snapshot),
    ]
    result = _call(server, _TOOL, "R1", "0", "card", True)
    assert result["code"] == "SLOT_OCCUPIED" and result["outcome"] == "NOT_SUBMITTED"
    assert agent.dispatch.call_count == 1


def test_root_verification_preserves_other_cards(tools):
    """A disappearing card denies verification despite the new row."""
    agent, server = tools
    card = {"slot": "0", "type": 1, "model": "card"}
    prior = {"power": True, "modules": [dict(card, slot="1")]}
    agent.dispatch.side_effect = [
        _reply(1, prior),
        _reply(2, dict(installed=True, **card)),
        _reply(3, dict(power=True, modules=[card])),
    ]
    result = _call(server, _TOOL, "R1", "0", "card", True)
    assert not result["verified"] and result["verification"] == "CONTRADICTED"


@pytest.mark.parametrize("i", [0, 1, 3, 4])
def test_sole_router_and_identical_onboard_inventory(tools, evidence, i):
    """Disallow other devices and changing counts on the built-in module."""
    if i in (0, 4):
        evidence[i].value["devices"].append(
            dict(evidence[i].value["devices"][0], name="foreign")
        )
    else:
        evidence[i].value["onboardPorts"] = 2
    agent, server = tools
    result = _run(agent, server, evidence)
    assert not result["verified"]
    assert result["outcome"] == ("NOT_SUBMITTED" if i < 2 else "COMPLETED")


def test_managed_power_device_does_not_own_the_expansion(tools, evidence):
    """The simulator adds a portless power device to some fresh lab sessions."""
    for i in (0, 4):
        evidence[i].value["devices"].append(
            dict(
                name="Power Distribution Device0",
                model="Power Distribution Device",
                type=45,
                ports=[],
                x=3899,
                y=3900,
            )
        )
    assert _run(*tools, evidence)["verified"]


def test_power_registration_must_stay_stable(tools, evidence):
    """A different managed device cannot be hidden during module verification."""
    evidence[4].value["devices"].append(
        dict(
            name="Power Distribution Device0",
            model="Power Distribution Device",
            type=45,
            ports=[],
            x=3899,
            y=3900,
        )
    )
    assert not _run(*tools, evidence)["verified"]
