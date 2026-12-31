"""Independent lab observations, safe cleanup planning and uncertain execution."""

from copy import deepcopy
from dataclasses import replace

import pytest

from packet_tracer_mcp.application.agent_lab import (
    _Inventory,
    lab_change,
    lab_reconcile,
)
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    DispatchResult,
    RequestKey,
)
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
)
from packet_tracer_mcp.shared.constants import PT_CONNECT_TYPE
from tests.agent_deviceplan import _device
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)

_A = {"name": "A", "type": 8, "model": "PC-PT", "x": 10, "y": 20}
_B = dict(_A, name="B", x=50)
_LINK = {
    "device_a": "A",
    "device_b": "B",
    "port_a": "Eth0",
    "port_b": "Eth1",
    "cable": 8100,
}
_CREATE = {"created": True, "name": "A", "model": "PC-PT", "type": 8}
_ID = AgentIdentity(
    "a" * 64,
    "9.0.1.0858",
    "b" * 32,
    frozenset(
        (
            "lab.create",
            "lab.delete",
            "lab.connect",
            "lab.disconnect",
            "lab.observe",
            "topology.observe",
        )
    ),
    "org.ciscomuejeje.agent",
    "1.0.0",
)


def _reads(*devices, linked=False):
    return [
        dict(
            state="OWNED" if devices else "EMPTY",
            code="OK",
            devices=[d.copy() for d in devices],
            links=[_LINK.copy()] if linked else [],
        ),
        dict(
            devices=[
                dict(d, ports=["Eth0=192.0.2.5/255.255.255.0", "Eth1"]) for d in devices
            ],
            links=[dict(device_a="B", port_a="Eth1", device_b="A", port_b="Eth0")]
            if linked
            else [],
        ),
    ]


class _Agent:
    def __init__(self, script):
        self.calls = []
        self.results = [
            DispatchResult(
                RequestKey(_ID.session, i, f"{i:032x}"), "COMPLETED", True, "OK", v, _ID
            )
            for i, v in enumerate(script, 2)
        ]

    def identity(self):
        return _ID

    def dispatch(self, request):
        self.calls.append((request.name, request.args))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@pytest.mark.parametrize(
    ("action", "args", "before", "ack", "after"),
    [
        ("lab.create", _A, _reads(), _CREATE, _reads(_A)),
        (
            "lab.delete",
            {"name": "A"},
            _reads(_A, _B),
            {"deleted": True, "name": "A"},
            _reads(_B),
        ),
        (
            "lab.connect",
            _LINK,
            _reads(_A, _B),
            {"created": True},
            _reads(_B, _A, linked=True),
        ),
        (
            "lab.disconnect",
            _LINK,
            _reads(_A, _B, linked=True),
            {"deleted": True},
            _reads(_A, _B),
        ),
    ],
)
def test_only_verified_after_exact_change(action, args, before, ack, after):
    """All four operations require both fresh postconditions and exact receipts."""
    agent = _Agent([*before, ack, *after])
    result = lab_change(agent, action, args)
    assert result["verified"] and result["dispatch"] == "COMPLETED"
    assert [r["seq"] for r in result["evidence"]] == [2, 3, 4, 5, 6]
    reads = [("lab.observe", {}), ("topology.observe", {})]
    assert agent.calls == [*reads, (action, args), *reads]


def test_recovery_never_dispatches_cleanup():
    """Cleanup is advice in safe dependency order, never an automatic mutation."""
    agent = _Agent(_reads(_A, _B, linked=True))
    result = lab_reconcile(agent)
    assert result["verified"]
    assert result["cleanup"] == [
        {"name": "lab.disconnect", "args": _LINK},
        {"name": "lab.delete", "args": {"name": "B"}},
        {"name": "lab.delete", "args": {"name": "A"}},
    ]
    assert agent.calls == [("lab.observe", {}), ("topology.observe", {})]


@pytest.mark.parametrize("position", range(5))
@pytest.mark.parametrize("fault", ["op", "session", "seq", "build", "started", "code"])
def test_unbound_observation_ends_the_operation(position, fault):
    """Corrupt any receipt before, during or after the write."""
    agent = _Agent([*_reads(), _CREATE, *_reads(_A)])
    r = agent.results[position]
    if fault in ("op", "session", "seq"):
        key = replace(
            r.key,
            **{
                fault: {
                    "op": agent.results[0].key.op if position else "n/a",
                    "seq": True,
                    "session": "e" * 32,
                }[fault]
            },
        )
        bad = replace(r, key=key)
    elif fault == "build":
        bad = replace(r, identity=replace(_ID, build="c" * 64))
    elif fault == "started":
        bad = replace(r, started=1)
    else:
        bad = replace(r, code="noisy secret")
    agent.results[position] = bad
    result = lab_change(agent, "lab.create", _A)
    assert not result["verified"] and result["cleanup"] == []
    assert result["dispatch"] == (
        "NOT_SUBMITTED" if position < 2 else "UNKNOWN" if position == 2 else "COMPLETED"
    )
    assert len(agent.calls) == position + 1 and "noisy secret" not in str(result)


@pytest.mark.parametrize(
    ("action", "args"),
    [
        ("lab.delete", {"name": "A", "override": True}),
        ("lab.create", dict(_A, type=False)),
        ("lab.create", dict(_A, x=float("nan"))),
        ("lab.connect", dict(_LINK, cable=8107)),
        ("lab.connect", dict(_LINK, port_a="")),
        ("lab.disconnect", dict(_LINK, cable=8100.0)),
        ("device.create", _A),
    ],
)
def test_invalid_requests_never_reach_the_agent(action, args):
    """Closed operation set, exact schemas and explicit cable types only."""
    agent = _Agent([])
    assert lab_change(agent, action, args)["dispatch"] == "NOT_SUBMITTED"
    assert not agent.calls


@pytest.mark.parametrize(
    ("action", "args", "before"),
    [
        ("lab.create", _A, _reads(_A)),
        ("lab.delete", {"name": "A"}, _reads(_B)),
        ("lab.delete", {"name": "A"}, _reads(_A, _B, linked=True)),
        ("lab.connect", _LINK, _reads(_A)),
        ("lab.connect", _LINK, _reads(_A, _B, linked=True)),
        ("lab.disconnect", dict(_LINK, cable=8101), _reads(_A, _B, linked=True)),
        ("lab.connect", dict(_LINK, port_b="unseen"), _reads(_A, _B)),
    ],
)
def test_foreign_or_inconsistent_target_is_refused(action, args, before):
    """Absence, occupied ports and conflicting observations deny mutation."""
    agent = _Agent(before)
    assert lab_change(agent, action, args)["dispatch"] == "NOT_SUBMITTED"
    assert len(agent.calls) == 2


@pytest.mark.parametrize(
    "fault",
    [
        "restarted",
        "missing",
        "substituted",
        "relabelled",
        "moved",
        "partial",
        "hidden",
        "extra",
        "duplicate",
        "unknown",
        "malformed",
    ],
)
def test_w9_never_adopts_or_suggests_removing_ambiguous_objects(fault):
    """Independent topology disagreement revokes cleanup advice."""
    owned, topology = _reads(_A, _B, linked=True)
    if fault == "restarted":
        owned.update(state="REFUSED", code="LAB_NOT_EMPTY", devices=[], links=[])
    elif fault == "missing":
        topology["links"].clear()
    elif fault == "substituted":
        topology["links"][0]["port_a"] = "Eth0"
    elif fault == "relabelled":
        topology["devices"][0]["model"] = "Server-PT"
    elif fault == "moved":
        topology["devices"][0]["x"] = 1
    elif fault == "partial":
        topology["devices"][0]["ports"].clear()
    elif fault == "hidden":
        owned["links"][0]["foreign"] = "secret"
    elif fault == "extra":
        topology["devices"].append(dict(_A, name="Guest", ports=[]))
    elif fault == "duplicate":
        owned["links"] *= 2
    elif fault == "unknown":
        owned["state"] = "EMPTY"
    elif fault == "malformed":
        owned["devices"][0]["type"] = False
    agent = _Agent([owned, topology])
    result = lab_reconcile(agent)
    assert (
        not result["verified"] and not result["cleanup"] and "secret" not in str(result)
    )
    assert agent.calls == [("lab.observe", {}), ("topology.observe", {})]


@pytest.mark.parametrize(
    "fault", ["timeout", "prepublish", "refusal", "false_ack", "wrong_name"]
)
def test_never_retry_a_change_with_missing_or_invalid_receipt(fault):
    """Preserve ambiguity without attributing another request's effect."""
    agent = _Agent([*_reads(), _CREATE])
    reply = agent.results[2]
    agent.results[2] = {
        "timeout": replace(
            reply, outcome="UNKNOWN", started=None, value=None, code="RECEIPT_MISSING"
        ),
        "prepublish": AgentError("SOURCE_PIN_REQUIRED"),
        "refusal": replace(
            reply, outcome="REFUSED", started=True, value=None, code="LAB_CHANGED"
        ),
        "false_ack": replace(reply, value=dict(_CREATE, created=1)),
        "wrong_name": replace(reply, value=dict(_CREATE, name="Other")),
    }[fault]
    result = lab_change(agent, "lab.create", _A)
    assert result["dispatch"] == {
        "prepublish": "NOT_SUBMITTED",
        "refusal": "REFUSED",
    }.get(fault, "UNKNOWN")
    assert len(agent.calls) == 3 and not result["verified"] and not result["cleanup"]


def test_ownership_and_topology_can_agree_on_the_wrong_result():
    """A postcondition must also equal the requested delta from the preflight."""
    agent = _Agent([*_reads(_B), _CREATE, *_reads(_A)])
    result = lab_change(agent, "lab.create", _A)
    assert (
        result["dispatch"] == "COMPLETED" and result["verification"] == "CONTRADICTED"
    )
    assert not result["cleanup"]


def test_insufficient_sequence_space():
    """Avoid a change when its required postconditions cannot be observed."""
    agent = _Agent(_reads())
    for i, r in enumerate(agent.results, 9997):
        agent.results[i - 9997] = replace(r, key=replace(r.key, seq=i))
    result = lab_change(agent, "lab.create", _A)
    assert len(agent.calls) == 2 and result["dispatch"] == "NOT_SUBMITTED"


@pytest.mark.parametrize("ports", [[], ["Eth0"]])
@pytest.mark.parametrize("kind", [8, 45])
def test_host_separates_observed_position_and_only_excludes_zero_port_power(
    ports, kind
):
    """Never adopt backend objects or ignore port-bearing lookalikes."""
    after = _reads(dict(_A, x=15))
    after[1]["devices"].append(
        dict(
            _A,
            type=kind,
            name="Power Distribution Device0",
            model="Power Distribution Device",
            ports=ports,
        )
    )
    result = lab_change(_Agent([*_reads(), _CREATE, *after]), "lab.create", _A)
    assert result["verified"] == (not ports)
    if not ports:
        assert result["position"] == {
            "requested": [10, 20],
            "observed": [15, 20],
            "exact": False,
        }
        assert result["lab"]["devices"] == [dict(_A, x=15)]


def test_type_45_is_never_a_mutation_target_or_unknown_inventory_exception():
    """Only the observed backend-managed read shape may have type 45."""
    target = dict(_A, type=45)
    assert not lab_change(_Agent([]), "lab.create", target)["verified"]
    owned, live = _reads()
    live["devices"].append(dict(target, ports=[]))
    assert lab_reconcile(_Agent([owned, live]))["code"] == "INVALID_DEVICE"


@pytest.fixture(scope="module")
def canonical_link_change():
    """Replay the last canonical cable with reversed native enumeration."""
    plan = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    assert plan.valid
    devices = [_device(d.name, d.model, d.x, d.y) for d in plan.topology.devices]
    assert len(devices) == 314 and len(plan.topology.links) == 219
    live = {d["name"]: dict(d, ports=[]) for d in devices}
    links = []
    for edge in plan.topology.links:
        live[edge.device_a]["ports"].append(edge.port_a)
        live[edge.device_b]["ports"].append(edge.port_b)
        links.append(
            dict(
                device_a=edge.device_a,
                port_a=edge.port_a,
                device_b=edge.device_b,
                port_b=edge.port_b,
                cable=PT_CONNECT_TYPE[edge.cable],
            )
        )

    def reads(rows):
        observed = [
            dict(
                device_a=e["device_b"],
                port_a=e["port_b"],
                device_b=e["device_a"],
                port_b=e["port_a"],
            )
            for e in rows
        ]
        return [
            dict(state="OWNED", code="OK", devices=devices, links=rows),
            dict(devices=list(live.values()), links=observed),
        ]

    return reads(links[:-1]), links[-1], reads(links[::-1])


def test_canonical_link_comparison_work(canonical_link_change):
    """Bound complete row comparisons independently of timing or host load."""
    before, change, after = canonical_link_change
    expected, observed = _Inventory.compare(*before), _Inventory.compare(*after)
    expected.expect("lab.connect", change)
    comparisons = 0

    class Link(dict):
        def __eq__(self, other):
            nonlocal comparisons
            comparisons += 1
            return super().__eq__(other)

    observed.links = [Link(row) for row in observed.links]
    assert expected.matches(observed)
    assert comparisons == len(expected.links)


@pytest.mark.parametrize("fault", [None, "extra", "duplicate", "orientation", "cable"])
def test_canonical_link_postcondition(canonical_link_change, fault):
    """Preserve full ownership semantics and cleanup order after a change."""
    before, change, post = canonical_link_change
    after = deepcopy(post)
    links = after[0]["links"]
    row = links[-1]
    if fault == "extra":
        row["extra"] = "invalid"
    elif fault == "duplicate":
        links[-1] = links[0].copy()
    elif fault == "orientation":
        row.update(after[1]["links"][-1])
    elif fault == "cable":
        row["cable"] = 8100 if row["cable"] != 8100 else 8101
    agent = _Agent([*before, {"created": True}, *after])
    report = lab_change(agent, "lab.connect", change)
    assert report["verified"] is (fault is None)
    assert len(agent.calls) == 5 and agent.calls[2] == ("lab.connect", change)
    if fault:
        assert not report["cleanup"]
        assert report["code"] == (
            "INVALID_LAB" if fault in ("extra", "duplicate") else "INVENTORY_DRIFT"
        )
    else:
        assert report["lab"]["links"] == links
        assert [s["args"] for s in report["cleanup"][:219]] == links[::-1]
