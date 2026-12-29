"""Check the E5 verification collaborators through their own ports."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration import (
    VerificationExpectation,
    VerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    DhcpRelayObservation,
    FieldVerificationStatus,
)
from packet_tracer_mcp.domain.enterprise.models.discovery import (
    DeviceInitializationResult,
    DeviceInitializationState,
)
from packet_tracer_mcp.infrastructure.execution.device_object_verification import (
    DeviceObjectVerification,
    observed_hostname,
    read_json_object,
)
from packet_tracer_mcp.infrastructure.execution.dhcp_relay_readback import (
    decide_dhcp_relay,
    read_dhcp_relay,
)
from packet_tracer_mcp.infrastructure.execution.endpoint_verification import (
    verify_endpoint_addressing,
    verify_endpoint_dhcp_mode,
)
from packet_tracer_mcp.infrastructure.execution.ios_table_verification import (
    InterfaceClaim,
    IosTableVerification,
    decide_interface,
    verify_serial_controller,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    IosCommandResult,
    OperationalQueryId,
)

VERIFIED = FieldVerificationStatus.VERIFIED
FAILED = FieldVerificationStatus.FAILED
READY = DeviceInitializationState.CONFIGURATION_READY


def _expectation(kind: VerificationKind, **expected) -> VerificationExpectation:
    return VerificationExpectation(
        id="e",
        action_id="a",
        device_id="R1",
        device_name="R1",
        kind=kind,
        expected=expected,
    )


def _brief(ip: str = "10.0.0.1", status: str = "up", protocol: str = "up") -> str:
    return (
        "R1#show ip interface brief\n"
        "Interface              IP-Address      OK? Method Status"
        "                Protocol\n"
        f"GigabitEthernet0/0     {ip:<15} YES manual {status:<21} {protocol}\n"
        "R1#"
    )


def _show(output: str, **overrides) -> IosCommandResult:
    values = {
        "executed": True,
        "output": output,
        "fresh_output_observed": True,
        "output_complete": True,
        "observed_device_name": "R1",
        "device_identity_provenance": "confirmed_unique",
        **overrides,
    }
    return IosCommandResult("R1", OperationalQueryId.SHOW_IP_INTERFACE_BRIEF, **values)


class _Ios:
    def __init__(self, *answers: IosCommandResult) -> None:
        self.answers = list(answers)
        self.queries: list[OperationalQueryId] = []

    def execute(self, device_name, query_id, **_parameters):
        self.queries.append(query_id)
        return self.answers.pop(0)


class _Wait:
    """Inspect at most `rounds` times and keep each budget it was given."""

    def __init__(self, rounds: int = 1) -> None:
        self.rounds = rounds
        self.timeouts: list[float] = []

    def __call__(self, inspect, *, timeout_seconds):
        self.timeouts.append(timeout_seconds)
        for attempt in range(1, self.rounds + 1):
            if inspect().get("configuration_channel"):
                return DeviceInitializationResult(
                    state=READY, attempts=attempt, configuration_channel=True
                )
        return DeviceInitializationResult(
            state=DeviceInitializationState.TIMEOUT, attempts=self.rounds
        )


def _never_wait(_inspect, *, timeout_seconds):
    pytest.fail(f"no wait of {timeout_seconds} s was expected")


CLAIM = InterfaceClaim("Gi0/0", "10.0.0.1", administrative_up=True)


@pytest.mark.parametrize(
    "output,overrides,converged,expected",
    [
        (_brief(), {}, True, (VERIFIED, VERIFIED, VERIFIED)),
        (_brief(status="down", protocol="down"), {}, True, (VERIFIED,) * 3),
        (_brief(), {}, False, (VERIFIED, FAILED, VERIFIED)),
        (
            _brief(),
            {"fresh_output_observed": False},
            True,
            (VERIFIED, FAILED, VERIFIED),
        ),
        (_brief("10.0.0.2"), {}, True, (VERIFIED, FAILED, VERIFIED)),
        (
            _brief(status="administratively down"),
            {},
            True,
            (VERIFIED, VERIFIED, FAILED),
        ),
        (_brief(), {"executed": False}, True, (FAILED, FAILED, FAILED)),
    ],
)
def test_interface_fields_are_decided_apart(output, overrides, converged, expected):
    """Keep address, administrative state and presence as separate claims."""
    fields, _ = decide_interface(CLAIM, _show(output, **overrides), converged=converged)

    assert tuple(fields.values()) == expected


def test_a_link_that_is_not_up_is_reported_without_failing_configuration():
    """Say the link is down beside a verified configuration."""
    _, down = decide_interface(CLAIM, _show(_brief(protocol="down")), converged=True)
    _, up = decide_interface(CLAIM, _show(_brief()), converged=True)

    assert down == "Configuration verified; operational link is not up/up."
    assert up == ""


def test_a_fresh_matching_table_is_read_once_per_pass():
    """Reuse an answer only while it is fresh and satisfies the next claim."""
    interface = _expectation(
        VerificationKind.L3_INTERFACE, interface="Gi0/0", ipv4="10.0.0.1"
    )
    other = _expectation(
        VerificationKind.L3_INTERFACE, interface="Gi0/0", ipv4="10.0.0.9"
    )
    ios = _Ios(_show(_brief()), _show(_brief()), _show(_brief()))
    wait = _Wait()
    tables = IosTableVerification(ios, wait=wait, timeout_seconds=8.0)

    first = tables.verify_interface(interface)
    second = tables.verify_interface(interface)
    third = tables.verify_interface(other)

    assert first.status is second.status is ActionExecutionStatus.VERIFIED
    assert second.convergence.last_observable_state == "cached_current_query"
    assert third.status is ActionExecutionStatus.FAILED
    assert len(ios.queries) == 2
    assert wait.timeouts == [8.0, 8.0]
    IosTableVerification(ios, wait=wait, timeout_seconds=8.0).verify_interface(
        interface
    )
    assert len(ios.queries) == 3


def test_a_stale_matching_table_is_never_reused():
    """Read again when the retained answer was not fresh."""
    interface = _expectation(
        VerificationKind.L3_INTERFACE, interface="Gi0/0", ipv4="10.0.0.1"
    )
    ios = _Ios(_show(_brief(), fresh_output_observed=False), _show(_brief()))
    tables = IosTableVerification(ios, wait=_Wait(), timeout_seconds=1.0)

    assert tables.verify_interface(interface).status is ActionExecutionStatus.FAILED
    assert tables.verify_interface(interface).status is ActionExecutionStatus.VERIFIED


@pytest.mark.parametrize(
    "verify,kind,expected",
    [
        ("verify_interface", VerificationKind.L3_INTERFACE, {"interface": "Gi0/0"}),
        ("verify_static_route", VerificationKind.STATIC_ROUTE, {"network": "10.0.0.0"}),
    ],
)
def test_a_malformed_table_claim_dispatches_nothing(verify, kind, expected):
    """Refuse an incomplete claim before any query or wait."""
    ios = _Ios()
    tables = IosTableVerification(ios, wait=_never_wait, timeout_seconds=1.0)

    with pytest.raises(KeyError):
        getattr(tables, verify)(_expectation(kind, **expected))
    assert ios.queries == []


@pytest.mark.parametrize(
    "output,overrides,status",
    [
        ("DCE V.35, clock rate 128000", {}, ActionExecutionStatus.VERIFIED),
        ("DCE V.35, clock rate 64000", {}, ActionExecutionStatus.FAILED),
        ("DTE V.35 TX and RX clocks detected", {}, ActionExecutionStatus.FAILED),
        (
            "DCE V.35, clock rate 128000",
            {"output_complete": False},
            ActionExecutionStatus.UNOBSERVABLE,
        ),
    ],
)
def test_a_serial_role_needs_a_complete_reading(output, overrides, status):
    """Contradict a role or clock only from a complete controller answer."""
    show = _show(f"Interface Serial0/0/0\n{output}\n", **overrides)
    expectation = _expectation(
        VerificationKind.SERIAL_CONTROLLER,
        interface="Serial0/0/0",
        serial_endpoint_role="DCE",
        clock_rate_bps=128000,
    )

    assert verify_serial_controller(_Ios(show), expectation).status is status


@pytest.mark.parametrize(
    "reading,name,source",
    [
        ({"hostname": " R1 ", "prompt": "X>"}, "R1", "device_hostname_getter"),
        ({"hostname": "", "prompt": "R1#"}, "R1", "terminal_prompt_identity"),
        (
            {"prompt": "R1(config)#", "output": "OLD>\nR1#\n%LINK-5-CHANGED: up"},
            "R1",
            "output_prompt_identity",
        ),
        ({"output": "R1(config)#"}, "", "output_prompt_identity"),
    ],
)
def test_the_strongest_hostname_source_wins(reading, name, source):
    """Prefer the getter, then the prompt, then the last complete prompt."""
    actual, method = observed_hostname(reading)

    assert actual == name
    assert method.endswith(source)


@pytest.mark.parametrize(
    "raw,reason",
    [
        (None, "timeout"),
        ("ERROR:x", "ERROR:x"),
        ("PT_ERROR:y", "PT_ERROR:y"),
        ("{", "malformed_json"),
        ("[]", "non_object_json"),
    ],
)
def test_an_unusable_object_answer_never_looks_configured(raw, reason):
    """Turn every broken answer into a not-found reading with its reason."""
    reading = read_json_object(lambda _js, _timeout: raw, "js", 3.0)

    assert reading == {
        "found": False,
        "configuration_channel": False,
        "failure_reason": reason,
    }


def test_each_object_wait_keeps_its_own_budget():
    """Spend the hostname and VLAN budgets on their own waits."""
    answers = iter(
        [
            {"found": True, "hostname": "R1"},
            {"found": True, "configuration_channel": True},
        ]
    )
    wait = _Wait()
    objects = DeviceObjectVerification(
        lambda _js, _timeout: json.dumps(next(answers)),
        wait=wait,
        hostname_timeout_seconds=8.0,
        vlan_timeout_seconds=5.0,
    )

    hostname = objects.verify_hostname(
        _expectation(VerificationKind.HOSTNAME, hostname="R1")
    )
    vlan = objects.verify_vlan(_expectation(VerificationKind.VLAN, vlan_id=10))

    assert hostname.status is vlan.status is ActionExecutionStatus.VERIFIED
    assert wait.timeouts == [8.0, 5.0]


RELAY = _expectation(
    VerificationKind.DHCP_RELAY, interface="Fa0/0", server_address="192.0.2.10"
)


@pytest.mark.parametrize(
    "addresses,matching,status",
    [
        (("192.0.2.10",), True, ActionExecutionStatus.VERIFIED),
        (("192.0.2.10",), False, ActionExecutionStatus.FAILED),
        (("192.0.2.10", "192.0.2.11"), True, ActionExecutionStatus.FAILED),
        ((), True, ActionExecutionStatus.FAILED),
        (None, True, ActionExecutionStatus.UNOBSERVABLE),
    ],
)
def test_a_relay_needs_exactly_the_planned_helper(addresses, matching, status):
    """Refuse an extra, missing or foreign helper, and an unread set."""
    observation = DhcpRelayObservation(
        addresses=addresses, matching_interface=matching, fresh_evidence=True
    )

    assert decide_dhcp_relay(RELAY, observation).status is status


def test_a_raised_or_foreign_relay_read_keeps_the_terminal_text_private():
    """Name the failed condition without copying an unattributed answer."""

    def fail(*_arguments, **_parameters):
        raise OSError("private console text")

    raised = read_dhcp_relay(SimpleNamespace(execute=fail), "R1", "Fa0/0")
    foreign = read_dhcp_relay(
        _Ios(_show("private console text", observed_device_name="R9")), "R1", "Fa0/0"
    )

    assert raised.addresses is foreign.addresses is None
    assert raised.cause == "relay_read_failed"
    assert "device_match=False" in foreign.cause
    assert "private" not in foreign.cause and "R9" not in foreign.cause


def _address(**overrides) -> SimpleNamespace:
    values = {
        "device_found": True,
        "port_found": True,
        "address_channel": True,
        "interface": "Fa0",
        "ipv4": "10.0.0.5",
        "netmask": "255.255.255.0",
        "fresh_evidence": True,
        "failure_reason": "",
    }
    return SimpleNamespace(**{**values, **overrides})


@pytest.mark.parametrize(
    "read,status,method",
    [
        (_address(), "partial", "structured_endpoint_getters"),
        (_address(ipv4="10.0.0.6"), "failed", "structured_endpoint_getters"),
        (_address(port_found=False), "unobservable", "runtime_observability_limit"),
        (
            _address(address_channel=False),
            "unobservable",
            "structured_endpoint_getters_absent",
        ),
    ],
)
def test_an_endpoint_fails_only_on_an_address_it_exposed(read, status, method):
    """Separate a wrong address from a port or getter that is not there."""
    result = verify_endpoint_addressing(
        SimpleNamespace(observe=lambda _device, _interface: read),
        _expectation(
            VerificationKind.ENDPOINT_ADDRESSING,
            interface="Fa0",
            mode="static",
            ipv4="10.0.0.5",
            netmask="255.255.255.0",
        ),
        wait=_Wait(rounds=2),
        timeout_seconds=30.0,
    )

    assert result.status.value.casefold() == status
    assert result.evidence_method == method


@pytest.mark.parametrize("change", [{"runtime_device_name": "Z"}, {"dhcp_mode": None}])
def test_dhcp_mode_needs_the_exact_subject_and_a_typed_value(change):
    """Withhold the mode of another device and an unreadable one."""
    values = {
        "runtime_device_name": "R1",
        "interface": "Fa0",
        "device_found": True,
        "port_found": True,
        "mode_channel": True,
        "fresh_evidence": True,
        "dhcp_mode": True,
        "failure_reason": "",
    }
    expectation = _expectation(VerificationKind.ENDPOINT_DHCP_MODE, interface="Fa0")

    def verify(**facts):
        modes = SimpleNamespace(observe=lambda _d, _i: SimpleNamespace(**facts))
        return verify_endpoint_dhcp_mode(modes, expectation).status

    assert verify(**values) is ActionExecutionStatus.VERIFIED
    assert verify(**{**values, "dhcp_mode": False}) is ActionExecutionStatus.FAILED
    assert verify(**{**values, **change}) is ActionExecutionStatus.UNOBSERVABLE
