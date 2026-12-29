"""Exercise registered classic calls against two synthetic bridge channels."""

import asyncio
import inspect
import json
from itertools import permutations
from types import SimpleNamespace

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp import tool_registry
from packet_tracer_mcp.adapters.mcp.classic_transport import ClassicBridge
from packet_tracer_mcp.adapters.mcp.module_tools import register_module_tools

_ROUTER = {"name": "R1", "model": "2911"}
_SWITCH = {"name": "SW1", "model": "2960-24TT"}
_ACL = dict(router="R1", name_or_number="101")
_APPLY_ACL = dict(
    **_ACL,
    acl_type="extended",
    entries=[dict(action="permit", source="any", destination="any")],
)
_NAT = dict(
    router="R1",
    mode="static",
    inside_interface="GigabitEthernet0/0",
    outside_interface="GigabitEthernet0/1",
    static_mappings=[dict(inside_local="192.168.1.10", inside_global="203.0.113.1")],
)
_MODULES = {
    "pt_add_module": dict(device_name="R1", slot="0/0", module_name="HWIC-2T"),
    "pt_install_modules_batch": dict(
        modules=[
            dict(device="R1", slot="0/0", module="HWIC-2T"),
            dict(device="R1", slot="0/1", module="HWIC-2T"),
        ]
    ),
}
_INPUTS = {
    **_MODULES,
    "pt_apply_acl": _APPLY_ACL,
    "pt_apply_acl_object": _APPLY_ACL,
    "pt_remove_acl": _ACL,
    "pt_remove_acl_object": _ACL,
    "pt_apply_nat": _NAT,
    "pt_remove_nat": _NAT,
    "pt_apply_vlan": dict(
        switch="SW1",
        router="R1",
        vlans=[dict(vlan_id=10, name="V10")],
        subinterfaces=[
            dict(
                router="R1",
                parent_port="GigabitEthernet0/0",
                vlan_id=10,
                ip_cidr="192.168.10.1/24",
            )
        ],
    ),
    "pt_apply_stp": dict(switch="SW1", root_primary_vlans=[10]),
    "pt_apply_port_security": dict(switch="SW1", port="FastEthernet0/1", max_mac=2),
    "pt_apply_hardening": dict(device="R1", hostname="R1"),
    "pt_apply_interface_tuning": dict(
        router="R1", interface="GigabitEthernet0/0", bandwidth=512
    ),
}


def test_module_catalog_and_previews_through_fastmcp():
    """Expose only the three public handlers and keep previews disconnected."""

    def unexpected(*args, **kwargs):
        pytest.fail("A catalog read or preview touched the transport")

    mcp = FastMCP("modules")
    bridge = ClassicBridge(unexpected, unexpected, unexpected, unexpected)
    register_module_tools(mcp, bridge, unavailable=unexpected)

    async def check():
        tools = await mcp.list_tools()
        assert [tool.name for tool in tools] == ["pt_list_modules", *_MODULES]
        filters = {"router_model": "2911", "category": "router_hwic"}
        _, result = await mcp.call_tool("pt_list_modules", filters)
        catalog = json.loads(result["result"])
        assert catalog["filter"] == filters
        assert "HWIC-2T" in {row["name"] for row in catalog["modules"]}
        for name, inputs in _MODULES.items():
            _, result = await mcp.call_tool(name, {**inputs, "dry_run": True})
            preview = json.loads(result["result"])
            assert preview["dry_run"] is True and preview["sent"] is False
            assert "addModule(" in preview["js_payload"]

    asyncio.run(check())


def _replace_cell(monkeypatch, handler, name, replacement):
    closures = dict(zip(handler.__code__.co_freevars, handler.__closure__, strict=True))
    monkeypatch.setattr(closures[name], "cell_contents", replacement)


class _Channels:
    """Switch availability on a second selection and record actual bridge calls."""

    def __init__(self, monkeypatch):
        self.first = "http"
        self.selections = 0
        self.flip = True
        self.calls = []
        self.scripts = []
        self.accept = True
        self.response = '{"success": true}'
        self.inventory = json.dumps({"devices": [_ROUTER, _SWITCH]})
        mcp = FastMCP("classic")
        tool_registry.register_tools(mcp)
        self.handlers = {name: mcp._tool_manager.get_tool(name).fn for name in _INPUTS}
        hooks = inspect.getclosurevars(
            mcp._tool_manager.get_tool("pt_apply_netflow").fn
        ).nonlocals
        _replace_cell(
            monkeypatch,
            hooks["_pick_channel"],
            "_operation_transport_selection",
            self.select,
        )
        _replace_cell(
            monkeypatch,
            mcp._tool_manager.get_tool("pt_bridge_status").fn,
            "_ensure_bridge",
            lambda: None,
        )
        waiter = hooks["_bridge_send_and_wait"]
        monkeypatch.setattr(tool_registry, "get_bridge_token", lambda: "test")
        monkeypatch.setattr(
            tool_registry,
            "correlated_http_send_and_wait",
            lambda js, *a, **kw: self.wait("http", js),
        )
        _replace_cell(
            monkeypatch,
            waiter,
            "_http_post",
            lambda url, js: (200 if self.send("http", js) else 503, ""),
        )
        file = inspect.getclosurevars(waiter).nonlocals["_file_bridge"]
        monkeypatch.setattr(
            file, "send_and_wait", lambda js, timeout: self.wait("file", js)
        )
        monkeypatch.setattr(file, "send", lambda js: self.send("file", js))

    def select(self):
        self.selections += 1
        other = "file" if self.first == "http" else "http"
        channel = self.first if self.selections % 2 or not self.flip else other
        return SimpleNamespace(
            selected=SimpleNamespace(value=channel) if channel else None
        )

    def wait(self, channel, script):
        if "getDeviceCount()" in script:
            self.calls.append(("inventory", channel))
            if isinstance(self.inventory, Exception):
                raise self.inventory
            return self.inventory
        return self.response if self.send(channel, script) else None

    def send(self, channel, script):
        self.calls.append(("submit", channel))
        self.scripts.append(script)
        return self.accept

    def call(self, name, **kwargs):
        return self.handlers[name](**(_INPUTS[name] | kwargs))


@pytest.fixture
def channels(monkeypatch):
    """Register the MCP surface with synthetic HTTP and file transport endpoints."""
    return _Channels(monkeypatch)


@pytest.mark.parametrize("name", _INPUTS)
@pytest.mark.parametrize("first", ["http", "file"])
@pytest.mark.parametrize("accept", [True, False])
def test_every_classic_submission_uses_the_first_channel(channels, name, first, accept):
    """Never cross channels or retry an uncertain submission."""
    channels.first = first
    channels.accept = accept
    channels.call(name)
    expected = [] if name.startswith("pt_remove") else [("inventory", first)]
    count = 2 if name == "pt_apply_vlan" and accept else 1
    assert channels.calls == expected + [("submit", first)] * count
    assert channels.selections == 1


@pytest.mark.parametrize("name", _INPUTS)
@pytest.mark.parametrize("preview", [False, True])
def test_disconnected_invocation_never_uses_a_late_connection(channels, name, preview):
    """Allow offline previews without using a late connection to dispatch."""
    channels.first = ""
    reply = channels.call(name, dry_run=preview)
    assert not channels.calls
    if preview:
        assert json.loads(reply)["sent"] is False


@pytest.mark.parametrize("verb", ["apply", "remove"])
@pytest.mark.parametrize(
    ("channel", "preview", "accepted", "message"),
    [
        ("http", True, True, "dry_run"),
        ("", False, False, "Bridge no conectado"),
        ("http", False, False, "falló"),
        ("file", False, True, "vía bridge"),
    ],
)
def test_nat_report_preserves_the_selected_operation(
    channels, verb, channel, preview, accepted, message
):
    """Distinguish offline, refused, preview and submitted NAT reports."""
    channels.first = channel
    channels.accept = accepted
    result = json.loads(channels.call(f"pt_{verb}_nat", dry_run=preview))
    assert message in result["summary"]
    assert result["dry_run"] is preview
    assert result["sent"] is (accepted and not preview)
    assert result["mode"] == "static"
    if verb == "apply":
        assert result["valid"] and result["cli_lines"]
        assert "NAT Estático" in result["summary"]
    else:
        assert result["router"] == "R1"


@pytest.mark.parametrize("name", _MODULES)
@pytest.mark.parametrize(
    "inventory",
    [
        None,
        "PT_ERROR: private-detail",
        "bad json",
        TimeoutError("private-detail"),
        [],
        [None],
        [_SWITCH],
        [_ROUTER, _ROUTER],
        [{"name": "R1"}],
        [{"name": "R1", "model": "2811"}],
        [_ROUTER, {"model": "2911"}],
    ],
)
def test_modules_require_unambiguous_compatible_targets(channels, name, inventory):
    """Refuse unreadable, missing, ambiguous and incompatible module targets."""
    channels.flip = False
    channels.inventory = (
        json.dumps({"devices": inventory}) if isinstance(inventory, list) else inventory
    )
    reply = channels.call(name)
    assert channels.calls == [("inventory", "http")]
    assert "private-detail" not in reply
    assert reply


def test_invalid_last_target_prevents_the_entire_batch(channels):
    """Validate the entire batch before dispatching any power cycle."""
    channels.flip = False
    modules = _MODULES["pt_install_modules_batch"]["modules"]
    channels.call(
        "pt_install_modules_batch", modules=[modules[0], {**modules[1], "device": "R2"}]
    )
    assert channels.calls == [("inventory", "http")]


@pytest.mark.parametrize(
    "response",
    [
        "PT_ERROR: private-detail",
        '["private-detail"]',
        "{}",
        '{"success":"false"}',
        '{"success":1}',
    ],
)
def test_ill_typed_module_receipts_stay_unknown(channels, response):
    """An unexpected reply never proves success or exposes the raw bridge response."""
    channels.response = response
    reply = channels.call("pt_add_module")
    assert "private-detail" not in reply
    assert "unknown" in reply.lower()
    assert channels.calls == [("inventory", "http"), ("submit", "http")]


@pytest.mark.parametrize("name", _INPUTS)
def test_connected_preview_keeps_the_existing_read_policy(channels, name):
    """Do not submit even on a connected bridge, with or without an inventory."""
    reply = json.loads(channels.call(name, dry_run=True))
    queries = name.startswith("pt_apply_")
    assert channels.calls == ([("inventory", "http")] if queries else [])
    assert reply["sent"] is False


def test_module_model_evidence_is_per_target_and_per_requirement():
    """Repeated slots and generic modules keep working independently of row order."""
    from packet_tracer_mcp.domain.rules.module_rules import validate_module_targets

    devices = [_ROUTER, {"name": "R2"}, _SWITCH]
    requirements = [("R1", ("2911",)), ("R1", ("2911", "2901")), ("R2", None)]
    for rows in permutations(devices):
        for targets in permutations(requirements):
            assert validate_module_targets(list(rows), targets).is_valid
            assert not validate_module_targets(
                list(rows), [*targets, ("R2", ("2911",))]
            ).is_valid


def test_module_preview_serializes_public_fields_as_data(channels):
    """Both module commands keep control characters and quotes out of JS source."""
    name = 'R"\\\n\u2028漢'
    slot = "0/'2"
    expected = [name, slot, "HWIC-2T"]
    single = json.loads(
        channels.call("pt_add_module", device_name=name, slot=slot, dry_run=True)
    )["js_payload"]
    batch = json.loads(
        channels.call(
            "pt_install_modules_batch",
            modules=[{"device": name, "slot": slot, "module": "HWIC-2T"}],
            dry_run=True,
        )
    )["js_payload"]
    assert (
        json.loads("[" + single.removeprefix("addModule(").removesuffix(")") + "]")
        == expected
    )
    assert json.loads(batch.split("var MODS=", 1)[1].split(";", 1)[0]) == [expected]
    assert not channels.calls
