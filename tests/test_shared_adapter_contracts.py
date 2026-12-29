"""Compare the three non-query MCP names with disposable, in-memory responses."""

import asyncio
import json
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from packet_tracer_mcp.adapters.mcp.module_tools import register_module_tools
from packet_tracer_mcp.adapters.mcp.tool_channel import TIMEOUT_MESSAGE, ToolChannel
from packet_tracer_mcp.adapters.mcp.topology_tools import register_topology_tools
from packet_tracer_mcp.agent_server import create_server
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentIdentity,
    AgentRequest,
    RequestKey,
)
from packet_tracer_mcp.infrastructure.agent.protocol import arguments, receipt

_ID = AgentIdentity(
    "c" * 64,
    "9.0.1.0858",
    "a" * 32,
    frozenset({"device.create", "link.create", "topology.observe"}),
    "org.ciscomuejeje.agent",
    "1.1.0",
)
_DEVICE = {"name": "R1", "model": "2911"}
_TARGET = dict(_DEVICE, type=0, x=200, y=200)
_EMPTY = {"devices": [], "links": []}
_PAIR = dict(device1="SW", port1="Fa1", device2="PC", port2="Fa0")
_EDGE = dict(device_a="SW", port_a="Fa1", device_b="PC", port_b="Fa0")
_DEVICES = [
    dict(name="SW", model="2960-24TT", type=1, x=1, y=2, ports=["Fa1"]),
    dict(
        name="PC",
        model="PC-PT",
        type=8,
        x=3,
        y=4,
        ports=["Fa0=192.0.2.3/255.255.255.0"],
    ),
]


def _result(server, name, args):
    """Check both FastMCP representations if a structured result is advertised."""
    reply = asyncio.run(server.call_tool(name, args))
    if isinstance(reply, tuple):
        (item,), structured = reply
        assert item.type == "text" and structured == {"result": item.text}
        return item.text
    (item,) = reply
    assert item.type == "text"
    return json.loads(item.text)


def _classic(*responses):
    """Capture generated commands without running any generated JavaScript."""
    server = FastMCP("offline reference")
    send = Mock(side_effect=responses)
    select = Mock()
    select.return_value.selected.value = "file"
    register_topology_tools(server, ToolChannel(lambda: None, send, select))
    register_module_tools(server, Mock(), unavailable=Mock())
    return server, send


def _typed(*values, corrupt_read=None):
    """Bind each synthetic receipt to the actual operation at the public port."""
    agent = Mock()
    agent.identity.return_value = _ID
    steps = iter(enumerate(values, start=2))

    def dispatch(request):
        seq, value = next(steps)
        key = RequestKey(_ID.session, seq, f"{seq:032x}")
        fields = dict(v=1, session=key.session, seq=seq, op=key.op, name=request.name)
        body = json.dumps(
            dict(fields, args=arguments(request), deadline_ms=9999999999999)
        )
        doc = dict(
            fields,
            build=_ID.build,
            request=body,
            end=key.op,
            started=True,
            outcome="COMPLETED" if value is not None else "UNKNOWN",
            code="OK" if value is not None else "HANDLER_FAILED",
            value=value,
        )
        if corrupt_read is not None and request.name == "topology.observe" and seq > 2:
            doc.update(corrupt_read)
        return receipt(doc, key, request.name, body, _ID)

    agent.dispatch.side_effect = dispatch
    return create_server(agent, operations=True), agent.dispatch


def _calls(dispatch):
    return [call.args[0] for call in dispatch.call_args_list]


def test_visible_contracts():
    """The two write methods return JSON text without an agent output schema."""

    def exposed(server):
        return {tool.name: tool for tool in asyncio.run(server.list_tools())}

    old, new = exposed(_classic()[0]), exposed(_typed()[0])
    for name in ("pt_add_device", "pt_add_link", "pt_list_modules"):
        before, after = old[name], new[name]
        assert before.outputSchema["properties"]["result"]["type"] == "string"
        if name == "pt_list_modules":
            assert before.outputSchema == after.outputSchema
        else:
            assert after.outputSchema is None
        if name == "pt_add_device":
            props = dict(after.inputSchema["properties"])
            assert props.pop("allow_existing")["default"] is False
            assert dict(after.inputSchema, properties=props) == before.inputSchema
        else:
            assert after.inputSchema == before.inputSchema


@pytest.mark.parametrize(
    "filters",
    [
        {},
        {"router_model": " 2811 ", "category": " router_NM "},
        {"router_model": "2911", "category": "router_hwic"},
        {"router_model": "unknown|Ñ"},
        {"category": "missing"},
    ],
)
def test_catalog_bytes_and_invalid_arguments_have_no_dispatch(filters):
    """Filters, empty results and argument errors stay local to the catalog."""
    old, send = _classic()
    new, dispatch = _typed()
    reference = _result(old, "pt_list_modules", filters)
    assert _result(new, "pt_list_modules", filters) == reference
    data = json.loads(reference)
    assert data["count"] == len(data["modules"])
    if filters.get("category") == "missing":
        assert data["count"] == 0
    for server in (old, new):
        with pytest.raises(ToolError, match="category"):
            _result(server, "pt_list_modules", {"category": ["not a label"]})
    send.assert_not_called()
    dispatch.assert_not_called()


@pytest.mark.parametrize(
    "name,args,code",
    [
        ("pt_add_device", dict(_DEVICE, model="absent"), "UNKNOWN_MODEL"),
        ("pt_add_device", dict(_DEVICE, name=" "), "INVALID_REQUEST"),
        ("pt_add_link", dict(_PAIR, cable_type="missing"), "UNKNOWN_CABLE"),
    ],
)
def test_invalid_input_rejected_before_dispatch(name, args, code):
    """Check refusal semantics separately from the different result shapes."""
    old, send = _classic()
    new, dispatch = _typed()
    assert _result(old, name, args).startswith("ERROR:")
    result = _result(new, name, args)
    assert result["outcome"] == "NOT_SUBMITTED" and not result["verified"]
    assert result["code"] == code
    send.assert_not_called()
    dispatch.assert_not_called()


@pytest.mark.parametrize("case", ["exact", "wrong_model", "unknown", "duplicate"])
def test_device_receipt_and_independent_readback(case):
    """Only an exact independent readback can verify the agent's creation."""
    target = dict(_TARGET, ports=[])
    created = dict(_DEVICE, type=0, created=True)
    before = dict(devices=[target], links=[]) if case == "duplicate" else _EMPTY
    after = dict(target, model="1941") if case == "wrong_model" else target
    new, dispatch = _typed(
        before, None if case == "unknown" else created, dict(devices=[after], links=[])
    )
    old, send = _classic(
        {
            "exact": "OK:R1|2911",
            "wrong_model": "OK:R1|2911",
            "unknown": None,
            "duplicate": "ERROR:DUPLICATE:Device already exists",
        }[case]
    )
    text = _result(old, "pt_add_device", _DEVICE)
    assert send.call_count == 1
    assert 'addDevice("R1", "2911", 200, 200)' in send.call_args.args[0]
    result = _result(new, "pt_add_device", _DEVICE)
    assert result["verified"] is (case == "exact")
    observe = AgentRequest("topology.observe", {})
    if case == "duplicate":
        assert text.startswith("DUPLICATE:") and result["code"] == "DUPLICATE_NAME"
        assert _calls(dispatch) == [observe]
        return
    expected = [observe, AgentRequest("device.create", _TARGET)]
    if case == "unknown":
        assert text == TIMEOUT_MESSAGE and result["outcome"] == "UNKNOWN"
    else:
        expected.append(observe)
        assert text == "Device 'R1' (2911) created at (200, 200)."
        assert result["code"] == ("OK" if case == "exact" else "DEVICE_MISMATCH")
    assert _calls(dispatch) == expected


def _readback():
    ends = [dict(device="SW", port="Fa1"), dict(device="PC", port="Fa0")]
    return json.dumps(
        dict(
            exact=True,
            reason="EXACT",
            both_ports_bound=True,
            same_link=True,
            port_a_bound=True,
            port_b_bound=True,
            observed_link_a=ends,
            observed_link_b=ends[::-1],
        )
    )


@pytest.mark.parametrize("case", ["exact", "bad_ack", "unknown"])
def test_link_preserves_one_transport_and_never_replays(case):
    """Correlate actual ports, cable, acknowledgment and the number of writes."""
    old, send = _classic(
        "PRE_OK:switch|pc",
        {"exact": "ACK", "unknown": None, "bad_ack": "OK"}[case],
        _readback(),
    )
    new, dispatch = _typed(
        {"exact": {"created": True}, "bad_ack": {"created": 1}, "unknown": None}[case],
        dict(devices=_DEVICES, links=[_EDGE]),
    )
    args = dict(_PAIR, cable_type="straight-through")
    text = _result(old, "pt_add_link", args)
    result = _result(new, "pt_add_link", args)
    exact = case == "exact"
    assert text.startswith("[OK] Link verified:" if exact else "[ERROR]")
    assert result["verified"] is exact
    assert result["outcome"] == ("COMPLETED" if exact else "UNKNOWN")
    commands = _calls(send)
    assert len(commands) == (3 if exact else 2)
    assert all(call.kwargs["channel"] == "file" for call in send.call_args_list)
    assert sum("addLink(" in cmd for cmd in commands) == 1
    assert 'addLink("SW","Fa1","PC","Fa0","straight")' in commands[1]
    expected = [AgentRequest("link.create", dict(_EDGE, cable=8100))]
    if exact:
        expected.append(AgentRequest("topology.observe", {}))
    assert _calls(dispatch) == expected


@pytest.mark.parametrize(
    "drift",
    [
        {"name": "device.create"},
        {"session": "d" * 32},
        {"seq": 2},
        {"op": "b" * 32},
        {"request": "{}"},
        {"end": "0" * 32},
    ],
)
@pytest.mark.parametrize("tool", ["pt_add_device", "pt_add_link"])
def test_foreign_observation_never_verifies_or_replays(tool, drift):
    """Any mismatch in the readback envelope preserves the single completed write."""
    if tool == "pt_add_device":
        request = _DEVICE
        steps = [
            _EMPTY,
            dict(_DEVICE, created=True, type=0),
            dict(devices=[dict(_TARGET, ports=[])], links=[]),
        ]
        operations = ["topology.observe", "device.create", "topology.observe"]
    else:
        request = dict(_PAIR, cable_type="straight")
        steps = [{"created": True}, dict(devices=_DEVICES, links=[_EDGE])]
        operations = ["link.create", "topology.observe"]
    new, dispatch = _typed(*steps, corrupt_read=drift)
    result = _result(new, tool, request)
    assert [r.name for r in _calls(dispatch)] == operations
    assert result["outcome"] == "COMPLETED" and not result["verified"]
    assert result["verification"] == "UNOBSERVABLE"
    assert result.get("observation_code", result["code"]) == "UNBOUND_RECEIPT"


@pytest.mark.parametrize(
    "devices",
    [
        [],
        _DEVICES[:1],
        [*_DEVICES, _DEVICES[0]],
        [_DEVICES[0], dict(_DEVICES[1], ports=[])],
        [_DEVICES[0], dict(_DEVICES[1], ports=["Fa0", "Fa0"])],
        [_DEVICES[0], dict(_DEVICES[1], ports=["Fa0", *_DEVICES[1]["ports"]])],
        [_DEVICES[0], dict(_DEVICES[1], ports=["Fa0=192.0.2.3/24"])],
    ],
    ids=[
        "empty",
        "missing-device",
        "ambiguous-device",
        "missing-port",
        "ambiguous-port",
        "decorated-duplicate",
        "malformed-mask",
    ],
)
def test_agent_link_requires_unambiguous_present_endpoints(devices):
    """A link row alone cannot resolve absent or duplicate device or port names."""
    new, dispatch = _typed({"created": True}, dict(devices=devices, links=[_EDGE]))
    result = _result(new, "pt_add_link", dict(_PAIR, cable_type="straight"))
    assert [op.name for op in _calls(dispatch)] == ["link.create", "topology.observe"]
    assert result["outcome"] == "COMPLETED"
    assert result["verified"] is False


def test_agent_link_rejects_conflicting_write_receipt():
    """Only the exact creation acknowledgment may establish handler success."""
    new, dispatch = _typed(
        {"created": True, "device_a": "Other"},
        dict(devices=_DEVICES, links=[_EDGE]),
    )
    result = _result(new, "pt_add_link", dict(_PAIR, cable_type="straight"))
    assert sum(op.name == "link.create" for op in _calls(dispatch)) == 1
    assert result["verified"] is False
    assert result["outcome"] == "UNKNOWN"
    assert result["code"] == "INVALID_WRITE_RECEIPT"
    assert dispatch.call_count == 1


@pytest.mark.parametrize("reverse", [False, True])
def test_agent_link_accepts_addressed_ports_virtual_interfaces_and_pdu(reverse):
    """Preserve exact cable endpoints amid unrelated native inventory."""
    devices = [
        dict(_DEVICES[0], ports=["Vlan1", "Fa1", "GigabitEthernet0/1"]),
        _DEVICES[1],
        dict(
            name="Power Distribution Device0",
            model="Power Distribution Device",
            type=45,
            x=10,
            y=20,
            ports=[],
        ),
    ]
    edge = (
        dict(device_a="PC", port_a="Fa0", device_b="SW", port_b="Fa1")
        if reverse
        else _EDGE
    )
    new, dispatch = _typed({"created": True}, dict(devices=devices, links=[edge]))
    result = _result(new, "pt_add_link", dict(_PAIR, cable_type="straight"))
    assert result["verified"] is True and result["verification"] == "VERIFIED"
    assert _calls(dispatch) == [
        AgentRequest("link.create", dict(_EDGE, cable=8100)),
        AgentRequest("topology.observe", {}),
    ]
