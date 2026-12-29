"""Dispatch decisions of E5 configuration, exercised without a live engine."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationPhase,
    ConfigureHostname,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationFailureCode,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    PostconditionFact,
    TransitionFact,
)
from packet_tracer_mcp.infrastructure.execution.configuration_dispatch import (
    MAX_ENDPOINT_CALLS_PER_SEND,
    ConfigurationDispatcher,
    endpoint_batches,
    route_actions,
)
from packet_tracer_mcp.infrastructure.execution.endpoint_payloads import (
    endpoint_call_script,
    native_mode_script,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from packet_tracer_mcp.infrastructure.execution.native_mode_decision import (
    decide_native_mode,
)
from tests.service_qualification_engine import NodeEngine

ENDPOINT_PHASE = ConfigurationPhase.ENDPOINT_ADDRESSING
ADDRESSED = {"mode": True, "ip": "192.0.2.9", "mask": "255.255.255.0"}
IDLE = {"mode": False, "ip": "", "mask": "0.0.0.0"}
REQUESTING = {"mode": True, "ip": "0.0.0.0", "mask": ""}


def _hostname(identity: str, device: str) -> ConfigureHostname:
    return ConfigureHostname(
        id=identity,
        phase=ConfigurationPhase.IDENTITY,
        device_id=device,
        device_name=device,
        site_id="hq",
        hostname=device,
    )


def _endpoint(identity: str, kind=SetEndpointStaticAddress, **values):
    if kind is SetEndpointStaticAddress:
        values.setdefault("ipv4", "192.0.2.9")
    return kind(
        id=identity,
        phase=ENDPOINT_PHASE,
        device_id=identity,
        device_name=f"PC-{identity}",
        site_id="hq",
        interface="FastEthernet0",
        segment_id="data",
        network="192.0.2.0",
        prefix=24,
        netmask="255.255.255.0",
        gateway="192.0.2.1",
        **values,
    )


def _native(identity: str, **values) -> SetEndpointDhcp:
    binding = {
        "native_effective_pool_name": "serverPool",
        "native_server_device_name": "SRV",
        "native_server_interface": "FastEthernet0",
    }
    return _endpoint(identity, SetEndpointDhcp, **(binding | values))


class _Channel:
    """Record every contact with the engine in the order it happened."""

    def __init__(self, *, unready=(), refused=(), unrenderable=(), body=None):
        self.events: list[tuple] = []
        self.unready = set(unready)
        self.refused = set(refused)
        self.unrenderable = set(unrenderable)
        self.body = body

    def dispatcher(self) -> ConfigurationDispatcher:
        return ConfigurationDispatcher(
            configuration=self,
            renderer=self,
            send=self._send,
            send_and_wait=self._send_and_wait,
            load_targets=self._load_targets,
            is_ready=self._is_ready,
            native_timeout_seconds=7.0,
        )

    def configure_ios(self, device: str, ios_payload: str) -> bool:
        self.events.append(("ios", device, ios_payload))
        return device not in self.refused

    def render_device_batches(self, device_name, model, actions):
        self.events.append(("render", device_name, model))
        if device_name in self.unrenderable:
            raise ValueError("unsupported")
        return [
            SimpleNamespace(
                phase=ConfigurationPhase.IDENTITY,
                action_ids=[item.id for item in actions],
                ios_payload=f"cfg {device_name}",
            )
        ]

    def _send(self, payload: str) -> bool:
        self.events.append(("send", payload.count("configurePcIp(")))
        return "endpoint" not in self.refused

    def _send_and_wait(self, script: str, timeout: float) -> str | None:
        self.events.append(("native", timeout))
        if isinstance(self.body, Exception):
            raise self.body
        return self.body

    def _load_targets(self):
        self.events.append(("targets",))
        return {"R1": SimpleNamespace(model="2911")}

    def _is_ready(self, device: str) -> bool:
        self.events.append(("ready", device))
        return device not in self.unready


def _response(action: SetEndpointDhcp, **changes) -> str:
    return json.dumps(
        {
            "device": action.device_name,
            "interface": action.interface,
            "pre": IDLE,
            "post": REQUESTING,
            "attempted": True,
            "call_error": "",
            "read_error": "",
        }
        | changes
    )


def test_every_device_is_rendered_before_any_is_contacted():
    """Finish the preflight of the whole batch before the first effect."""
    channel = _Channel()
    actions = [_endpoint("e"), _hostname("b", "R2"), _hostname("a", "R1")]

    rows = channel.dispatcher().apply(actions)

    assert channel.events == [
        ("targets",),
        ("render", "R1", "2911"),
        ("render", "R2", ""),
        ("ready", "R1"),
        ("ios", "R1", "cfg R1"),
        ("ready", "R2"),
        ("ios", "R2", "cfg R2"),
        ("send", 1),
    ]
    assert [row.action_id for row in rows] == ["e", "b", "a"]
    assert all(row.applied for row in rows)


def test_a_late_rendering_failure_refuses_devices_already_rendered():
    """Refuse the whole batch when its last device cannot be rendered."""
    channel = _Channel(unrenderable={"R2"})

    rows = channel.dispatcher().apply(
        [_hostname("a", "R1"), _hostname("b", "R2"), _endpoint("e")]
    )

    assert {event[0] for event in channel.events} == {"targets", "render"}
    assert not any(row.applied for row in rows)
    assert {row.message for row in rows} == {
        "R2: unsupported; the batch was refused before any device was touched."
    }


def test_an_unroutable_action_stops_the_batch_before_the_inventory():
    """Refuse a batch with an unknown action without reading anything."""
    channel = _Channel()
    alien = SimpleNamespace(id="x", device_name="R9")

    rows = channel.dispatcher().apply([_hostname("a", "R1"), alien])

    assert channel.events == []
    assert [row.applied for row in rows] == [False, False]
    assert "SimpleNamespace" in rows[0].message
    assert route_actions([alien]).unroutable == [alien]


def test_an_unready_device_fails_alone_and_is_asked_again():
    """Keep readiness per device, and remember only a proven one."""
    channel = _Channel(unready={"R1"})
    dispatcher = channel.dispatcher()
    actions = [_hostname("a", "R1"), _hostname("b", "R2")]

    first = dispatcher.apply(actions)
    channel.unready.clear()
    second = dispatcher.apply(actions)

    assert first[0].failure_code is ConfigurationFailureCode.SESSION_FAILED
    assert [row.applied for row in first + second] == [False, True, True, True]
    assert [event[1] for event in channel.events if event[0] == "ready"] == [
        "R1",
        "R2",
        "R1",
    ]


def test_endpoint_only_batches_need_neither_targets_nor_readiness():
    """Address endpoints without touching the IOS preflight."""
    channel = _Channel(refused={"endpoint"})

    (row,) = channel.dispatcher().apply([_endpoint("e")])

    assert channel.events == [("send", 1)]
    assert row.failure_code is ConfigurationFailureCode.APPLICATION_FAILED
    assert row.batch_id == f"endpoints:{int(ENDPOINT_PHASE)}"


@pytest.mark.parametrize(
    ("count", "sizes"),
    [
        (0, []),
        (1, [1]),
        (MAX_ENDPOINT_CALLS_PER_SEND, [MAX_ENDPOINT_CALLS_PER_SEND]),
        (MAX_ENDPOINT_CALLS_PER_SEND + 1, [MAX_ENDPOINT_CALLS_PER_SEND, 1]),
    ],
)
def test_ordinary_endpoints_fill_bounded_batches(count, sizes):
    """Open another send only when the previous one is full."""
    batches = endpoint_batches([_endpoint(f"{index:04}") for index in range(count)])

    assert [len(batch.actions) for batch in batches] == sizes
    suffixes = [batch.batch_id.split(":")[2:] for batch in batches]
    expected = [[]] if count and len(sizes) == 1 else [["0"], ["1"]][: len(sizes)]
    assert suffixes == expected


def test_a_guarded_action_is_always_sent_alone_and_in_order():
    """Never share one send between a guard and an ordinary call."""
    batches = endpoint_batches(
        [_endpoint("d"), _native("c"), _endpoint("b"), _endpoint("a")]
    )

    assert [[item.id for item in batch.actions] for batch in batches] == [
        ["a", "b"],
        ["c"],
        ["d"],
    ]


@pytest.mark.parametrize(
    "missing",
    [
        {"native_effective_pool_name": "other"},
        {"native_server_device_name": ""},
        {"native_server_interface": ""},
        {"native_inactive_clients": [(f"PC-{n}", "FastEthernet0") for n in range(17)]},
    ],
)
def test_an_unreadable_binding_is_never_submitted(missing):
    """Report an unsupported guard as not submitted, with no contact at all."""
    channel = _Channel()

    (row,) = channel.dispatcher().apply([_native("n", **missing)])

    assert channel.events == []
    assert row.dispatch is DispatchFact.NOT_SUBMITTED
    assert row.cause == "native_mode_binding_unsupported"


@pytest.mark.parametrize("body", [None, OSError("lost"), RuntimeError("lost")])
def test_a_lost_native_response_is_unknown_and_never_resent(body):
    """Leave acceptance unknown after one send whose answer did not arrive."""
    channel = _Channel(body=body)

    (row,) = channel.dispatcher().apply([_native("n")])

    assert channel.events == [("native", 7.0)]
    assert row.dispatch is DispatchFact.ACCEPTANCE_UNKNOWN
    assert row.attempted is None
    assert not row.applied


@pytest.mark.parametrize(
    "body",
    ["", "{", "[]", _response(_native("other")), _response(_native("n"), attempted=1)],
)
def test_a_foreign_or_malformed_response_proves_no_attempt(body):
    """Keep the attempt unstated when the response is not this action's."""
    row = decide_native_mode(_native("n"), "b", body)

    assert row.cause == "native_mode_response_malformed"
    assert row.attempted is None
    assert row.postcondition is PostconditionFact.UNOBSERVED


def test_a_refused_guard_reports_that_no_setter_ran():
    """Report the guard's refusal as a positive fact, not a missing one."""
    row = decide_native_mode(
        _native("n"), "b", _response(_native("n"), attempted=False)
    )

    assert row.cause == "native_mode_guard_refused"
    assert row.attempted is False


@pytest.mark.parametrize(
    "changes",
    [
        {"pre": None},
        {"post": None},
        {"pre": ADDRESSED},
        {"pre": IDLE | {"mode": True}},
        {"pre": IDLE | {"ip": "192.0.2.9"}},
        {"pre": IDLE | {"mode": 0}},
        {"post": {"mode": True, "ip": ""}},
        {"call_error": "boom"},
        {"read_error": "post_read"},
    ],
)
def test_an_incomplete_reading_never_becomes_a_postcondition(changes):
    """Leave the effect unobserved unless both reads and the call are clean."""
    row = decide_native_mode(_native("n"), "b", _response(_native("n"), **changes))

    assert row.cause == "native_mode_read_or_call_unobserved"
    assert row.postcondition is PostconditionFact.UNOBSERVED
    assert row.attempted is True
    assert row.call_error == changes.get("call_error", "")


@pytest.mark.parametrize(
    ("post", "postcondition", "transition"),
    [
        (REQUESTING, PostconditionFact.SATISFIED, TransitionFact.CHANGED),
        (ADDRESSED, PostconditionFact.UNSATISFIED, TransitionFact.CHANGED),
        (IDLE, PostconditionFact.UNSATISFIED, TransitionFact.UNCHANGED),
    ],
)
def test_a_complete_reading_decides_effect_and_transition_apart(
    post, postcondition, transition
):
    """Judge the reached mode separately from whether anything changed."""
    row = decide_native_mode(_native("n"), "b", _response(_native("n"), post=post))

    assert (row.postcondition, row.transition) == (postcondition, transition)
    assert row.cause == ""


def test_payload_values_stay_data_inside_the_script():
    """Encode hostile names as JSON strings in every script."""
    hostile = "PC\"');evil();//"
    action = _native("n").model_copy(update={"device_name": hostile})
    static = _endpoint("s").model_copy(update={"device_name": hostile})

    for script in (native_mode_script(action), endpoint_call_script(static)):
        assert json.dumps(hostile) in script
        assert hostile not in script


def test_a_guard_beyond_its_measured_capacity_renders_no_call():
    """Render an inert call when more clients are named than a guard reads."""
    clients = [(f"PC-{index}", "FastEthernet0") for index in range(17)]

    allowed = endpoint_call_script(_native("n", native_inactive_clients=clients[:16]))
    refused = endpoint_call_script(_native("n", native_inactive_clients=clients))

    assert "configurePcIp(" in allowed
    assert refused == "try{}catch(__e){}"


def test_complete_native_script_at_and_beyond_the_guard_limit(tmp_path):
    """Only an admissible guard can reach a Packet Tracer query or setter."""
    clients = [(f"PC-{index}", "FastEthernet0") for index in range(17)]
    engine = NodeEngine(
        tmp_path, dhcp_default_pool="native", dhcp_server_initial_enabled=False
    )
    try:
        engine.seed_device("SRV", "Server-PT")
        engine.seed_device("PC-n", "PC-PT")
        for name, _ in clients[:15]:
            engine.seed_device(name, "PC-PT")
        allowed = native_mode_script(_native("n", native_inactive_clients=clients[:16]))
        assert json.loads(engine.evaluate(allowed))["attempted"] is False
        assert engine.snapshot()["dhcp_setter_calls"]["configurePcIpDhcp"] == 0
        engine.seed_device(clients[15][0], "PC-PT")
        reply = json.loads(engine.evaluate(allowed))
        assert reply["attempted"] is True
        assert reply["post"]["mode"] is True
        assert engine.snapshot()["dhcp_setter_calls"]["configurePcIpDhcp"] == 1
        engine.seed_device(clients[16][0], "PC-PT")
        before = engine.snapshot()
        refused = native_mode_script(_native("n", native_inactive_clients=clients))
        assert engine.evaluate(refused) is None
        assert engine.snapshot() == before
        assert refused == "try{}catch(__e){}"
    finally:
        engine.close()


def test_a_readiness_gate_replaced_after_construction_decides_dispatch():
    """Consult the gate the runtime holds now, not the one it was built with."""
    sent: list[str] = []

    def never(_device: str) -> bool:
        raise AssertionError("the replaced gate must not be consulted")

    runtime = PacketTracerEnterpriseConfigurationRuntime(
        query_inventory=lambda: [],
        send=lambda payload: sent.append(payload) is None,
        send_and_wait=lambda _script, _timeout: None,
        ios_readiness=never,
    )
    runtime._ios_readiness = lambda device: device == "R1"

    rows = runtime.apply_actions([_hostname("a", "R1"), _hostname("b", "R2")])

    assert [row.applied for row in rows] == [True, False]
    assert len(sent) == 1
