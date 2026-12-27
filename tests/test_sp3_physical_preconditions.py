"""Generate incorrect physical preconditions before mutation and retirement."""

import json
from itertools import product

import pytest

from packet_tracer_mcp.domain.enterprise.models.execution import MutationDisposition
from packet_tracer_mcp.domain.models.plans import DevicePlan, LinkPlan
from packet_tracer_mcp.infrastructure.execution.packet_tracer_physical_runtime import (
    PacketTracerPhysicalTopologyRuntime,
)

DEVICE = DevicePlan(id="d1", name="R1", model="2911", category="router", x=10, y=30)
LINK = LinkPlan(
    id="uplink",
    device_a_id="d1",
    device_a="R1",
    port_a="GigabitEthernet0/0",
    device_b_id="d2",
    device_b="SW",
    port_b="GigabitEthernet0/1",
    cable="straight",
)
PRESENT = dict(found=True, name="R1", model="2911", ports=["GigabitEthernet0/0"])
FREE = dict(
    exact=False,
    reason="NO_LINK",
    port_a_bound=False,
    port_b_bound=False,
    both_ports_bound=False,
    same_link=False,
    observed_link_a=[],
    observed_link_b=[],
)
ENDS = [
    dict(device=LINK.device_a, port=LINK.port_a),
    dict(device=LINK.device_b, port=LINK.port_b),
]


def _session(*replies):
    messages = iter(replies)
    calls = []

    def send(js, _timeout):
        calls.append(js)
        reply = next(messages)
        return reply if type(reply) is str else json.dumps(reply)

    return PacketTracerPhysicalTopologyRuntime(send), calls


def _device_faults():
    yield from (
        {},
        {"ack": True},
        {"unexpected": False},
        '{"found":true,"found":false}',
        '{"found":false,"found":true,"name":"R1","model":"2911","ports":[]}',
    )
    for value in (None, 0, 1, "false", "true", [], {}):
        yield {"found": value}
    for key in ("error", "ack", "name", "model", "ports"):
        yield {"found": False, key: "unexpected"}
    for key, value in (
        ("name", "wrong"),
        ("ports", ["Gi0", "Gi0"]),
        ("ports", [None]),
        ("ports", [""]),
        ("error", "other"),
        ("ack", True),
    ):
        yield PRESENT | {key: value}


@pytest.mark.parametrize("payload", list(_device_faults()))
def test_uncertain_device_read_cannot_create_or_adopt(payload):
    """No malformed affirmative or negative read may authorize a write."""
    runtime, calls = _session(payload, {"ack": True})
    result = runtime.ensure_device(DEVICE)
    assert result.disposition is MutationDisposition.FAILED
    assert len(calls) == 1


@pytest.mark.parametrize("payload", list(_device_faults()))
def test_bad_cleanup_read_keeps_ownership_until_explicit_absence(payload):
    """A later independent read can prove absence without replaying a removal."""
    runtime, calls = _session(
        {"found": False}, {"ack": True}, payload, {"found": False}
    )
    assert runtime.ensure_device(DEVICE).disposition is MutationDisposition.CHANGED
    assert runtime.remove_device(DEVICE).disposition is MutationDisposition.FAILED
    assert len(calls) == 3
    assert runtime.remove_device(DEVICE).disposition is MutationDisposition.NO_OP
    assert len(calls) == 4
    assert runtime.remove_device(DEVICE).disposition is MutationDisposition.FAILED
    assert len(calls) == 4


def test_exact_readback_allows_existing_creation_and_cleanup():
    """Both supported positive paths still work with a complete identity."""
    runtime, calls = _session(
        PRESENT, {"found": False}, {"ack": True}, PRESENT, {"ack": True}
    )
    assert runtime.ensure_device(DEVICE).disposition is MutationDisposition.NO_OP
    assert runtime.ensure_device(DEVICE).disposition is MutationDisposition.CHANGED
    assert runtime.remove_device(DEVICE).disposition is MutationDisposition.CHANGED
    assert len(calls) == 5


def _link_faults():
    for key in FREE:
        yield {k: v for k, v in FREE.items() if k != key}
    for key, value in product(
        ("exact", "port_a_bound", "port_b_bound", "both_ports_bound", "same_link"),
        (None, True, 0, "false", []),
    ):
        yield FREE | {key: value}
    for suffix in ("a", "b"):
        for field, value in (
            ("link_class", "Cable"),
            ("runtime_link_identifier", "123"),
            ("observed_link", ENDS),
            ("observed_link", None),
        ):
            yield FREE | {field + "_" + suffix: value}
    for key in ("error", "ack", "found"):
        yield FREE | {key: "unexpected"}
    yield '{"port_a_bound":true,' + json.dumps(FREE)[1:]


@pytest.mark.parametrize("payload", list(_link_faults()))
def test_free_link_requires_two_explicit_unoccupied_endpoints(payload):
    """No missing, contradictory or ambiguous reading can authorize an add."""
    runtime, calls = _session(payload, {"ack": True})
    assert runtime.ensure_link(LINK).disposition is MutationDisposition.FAILED
    assert len(calls) == 1


@pytest.mark.parametrize(
    "meta", [{}, dict(link_class_a="", runtime_link_identifier_b="")]
)
def test_link_creation_on_positive_free_read(meta):
    """Preserve both the minimum and native free-port evidence."""
    runtime, calls = _session(FREE | meta, {"ack": True})
    assert runtime.ensure_link(LINK).disposition is MutationDisposition.CHANGED
    assert len(calls) == 2


@pytest.mark.parametrize("side,order", list(product(("a", "b"), (1, -1))))
def test_exact_claim_matches_both_peer_readings(side, order):
    """Reject a different peer even when the supplied flags say EXACT."""
    occupied = dict(
        exact=True,
        reason="EXACT",
        port_a_bound=True,
        port_b_bound=True,
        both_ports_bound=True,
        same_link=True,
        observed_link_a=ENDS[::order],
        observed_link_b=ENDS[::-order],
    )
    bad = occupied | {"observed_link_" + side: [ENDS[0], ENDS[1] | {"port": "other"}]}
    runtime, calls = _session(occupied, bad)
    assert runtime.ensure_link(LINK).disposition is MutationDisposition.NO_OP
    assert runtime.ensure_link(LINK).disposition is MutationDisposition.FAILED
    assert len(calls) == 2


@pytest.mark.parametrize("value", [True, None, 17, [], {}])
def test_malformed_link_identifiers_cannot_confirm_identity(value):
    """Equal non-string UUIDs are unknown even with matching peer arrays."""
    raw = dict(
        exact=True,
        reason="EXACT",
        port_a_bound=True,
        port_b_bound=True,
        both_ports_bound=True,
        same_link=True,
        runtime_link_identifier_a=value,
        runtime_link_identifier_b=value,
        observed_link_a=ENDS,
        observed_link_b=ENDS,
    )
    runtime, calls = _session(raw)
    assert runtime.ensure_link(LINK).disposition is MutationDisposition.FAILED
    assert len(calls) == 1
