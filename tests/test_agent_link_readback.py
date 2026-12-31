"""Classify link evidence at the typed tool without replaying a completed write."""

import pytest

from tests.test_agent_tools import _call, _reply
from tests.test_agent_tools import tools as tools


def _link(port="Fa0"):
    return dict(device_a="PC", port_a=port, device_b="SW", port_b="Fa1")


def _report(tools, ports, links):
    agent, server = tools
    inventory = {
        "devices": [
            dict(name="PC", model="PC-PT", type=8, x=1, y=1, ports=ports),
            dict(name="SW", model="2960-24TT", type=1, x=0, y=0, ports=["Fa1"]),
        ],
        "links": links,
    }
    receipt = _reply(2, {"created": True})
    observed = _reply(3, inventory)
    agent.dispatch.side_effect = [receipt, observed]
    result = _call(server, "pt_add_link", "SW", "Fa1", "PC", "Fa0", "straight")
    assert [call.args[0].name for call in agent.dispatch.call_args_list] == [
        "link.create",
        "topology.observe",
    ]
    assert result["outcome"] == "COMPLETED" and result["code"] == "OK"
    assert result["op"] == receipt.key.op and result["started"] is True
    assert result["observation_op"] == observed.key.op
    return result


@pytest.mark.parametrize(
    "ports,links",
    [
        ([], []),
        ([], [_link()]),
        (["Fa0", "Fa0"], [_link()]),
        (["Fa0", "Fa0=192.0.2.1/255.255.255.0"], [_link()]),
        (["Fa0=192.0.2.1/invalid"], [_link()]),
        (["Fa0"], [_link(), _link()]),
        (["Fa0", "Fa2"], [_link(), _link("Fa2")]),
        (["Fa0", "Fa2"], [_link("Fa2"), _link()]),
        (["Fa0"], [_link("Fa2")]),
        (["Fa0", "Fa2", "Fa2"], [_link("Fa2")]),
    ],
)
def test_ambiguous_post_write_link_is_unobservable(tools, ports, links):
    """Conflicting, unknown or multiply bound endpoints cannot disprove the write."""
    result = _report(tools, ports, links)
    assert result["verification"] == "UNOBSERVABLE" and not result["verified"]
    assert result["observation_code"] == "INVALID_PORT_BINDING"


@pytest.mark.parametrize(
    "links,expected",
    [
        ([], "CONTRADICTED"),
        ([_link("Fa2")], "CONTRADICTED"),
        ([_link()], "VERIFIED"),
        (
            [_link(), dict(device_a="PC", port_a="Fa2", device_b=None, port_b=None)],
            "VERIFIED",
        ),
    ],
)
def test_unique_endpoints_support_a_definite_readback(tools, links, expected):
    """Address decoration and an unrelated antenna do not hide a clear result."""
    result = _report(tools, ["Fa0=192.0.2.1/255.255.255.0", "Fa2"], links)
    assert result["verification"] == expected
    assert result["verified"] is (expected == "VERIFIED")
    assert "observation_code" not in result


def test_serial_post_write_ambiguity_preserves_the_prior_and_never_replays(tools):
    """A valid preflight cannot replace an independent serial readback."""
    agent, server = tools
    port = "Serial0/0/0"
    first = dict(name="R1", type=0, model="2911", x=0, y=0, ports=[port])
    other = dict(first, name="R2", x=1)
    edge = dict(device_a="R1", port_a=port, device_b="R2", port_b=port)
    agent.dispatch.side_effect = [
        _reply(2, dict(devices=[first, other], links=[])),
        _reply(3, {"created": True}),
        _reply(4, dict(devices=[first, dict(other, ports=[])], links=[edge])),
    ]
    result = _call(server, "pt_add_link", "R1", port, "R2", port, "serial")
    assert result["outcome"] == "COMPLETED" and result["seq"] == 3
    assert result["verification"] == "UNOBSERVABLE" and not result["verified"]
    assert result["observation_code"] == "INVALID_PORT_BINDING"
    assert [call.args[0].name for call in agent.dispatch.call_args_list] == [
        "topology.observe",
        "link.create",
        "topology.observe",
    ]
