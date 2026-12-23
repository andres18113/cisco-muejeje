"""Exact, attributable IOS helper readback for an SP-2 relay interface."""

from __future__ import annotations

from dataclasses import replace

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration import (
    VerificationExpectation,
    VerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    DeviceIdentityProvenance,
    IosCommandResult,
    OperationalQueryId,
    parse_show_ip_interface_helpers,
)


def _output(*helpers: str) -> str:
    return "\n".join(
        [
            "R1#show ip interface FastEthernet0/0.10",
            "FastEthernet0/0.10 is up, line protocol is up",
            "  Internet address is 198.18.160.1/29",
            *[f"  Helper address is {item}" for item in helpers],
            "R1#",
        ]
    )


def test_helper_parser_retains_every_complete_helper_on_the_interface():
    """Repeated helper lines remain visible for exact-set comparison."""
    row = parse_show_ip_interface_helpers(_output("192.0.2.10", "192.0.2.11"))
    assert row is not None
    assert row.interface == "FastEthernet0/0.10"
    assert row.addresses == ("192.0.2.10", "192.0.2.11")


def test_helper_parser_distinguishes_none_from_unreadable():
    """An explicit empty set differs from a missing or malformed field."""
    absent = parse_show_ip_interface_helpers(_output("not set"))
    assert absent is not None and absent.addresses == ()
    assert parse_show_ip_interface_helpers(_output()) is None
    assert parse_show_ip_interface_helpers(_output("192.0.2.10;evil")) is None


_UNADDRESSED = (
    "Router#show ip interface GigabitEthernet0/2\n"
    "GigabitEthernet0/2 is administratively down, line protocol is down (disabled)\n"
    "  Internet protocol processing disabled\n"
    "Router#"
)


@pytest.mark.parametrize(
    "text",
    [
        _UNADDRESSED,
        _UNADDRESSED.replace("\n", "\r\n"),
        _UNADDRESSED.replace(" (disabled)", ""),
        _UNADDRESSED.replace("administratively down", "up"),
        _UNADDRESSED + "\nRouter#",
        _UNADDRESSED.replace(
            "\nRouter#",
            "\n%LINK-5-CHANGED: Interface Vlan1, changed state to up\nRouter#",
        ),
    ],
)
def test_a_port_without_ip_processing_shows_no_helper(text):
    """An unaddressed port prints this statement in place of its helper row."""
    row = parse_show_ip_interface_helpers(text)
    assert row is not None
    assert (row.interface, row.addresses) == ("GigabitEthernet0/2", ())


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Router#",
        "Router#show ip interface GigabitEthernet0/2\nRouter#",
        # The statement without its interface, and the interface without it.
        "  Internet protocol processing disabled\nRouter#",
        _UNADDRESSED.replace("  Internet protocol processing disabled\n", ""),
        # Cut, altered, repeated or glued to other text.
        _UNADDRESSED.replace("processing disabled", "processing disab"),
        _UNADDRESSED.replace("processing disabled", "processing enabled"),
        _UNADDRESSED.replace("processing disabled", "processing disabled x"),
        _UNADDRESSED.replace("  Internet protocol", "Router#  Internet protocol"),
        _UNADDRESSED.replace(" (disabled)", " (disabled) --More--"),
        _UNADDRESSED.replace(
            "\nRouter#", "\n  Internet protocol processing disabled\nRouter#"
        ),
        # Anything beside the statement contradicts or exceeds it.
        _UNADDRESSED.replace(
            "\nRouter#", "\n  Internet address is 10.0.0.1/24\nRouter#"
        ),
        _UNADDRESSED.replace("\nRouter#", "\n  MTU is 1500 bytes\nRouter#"),
        _UNADDRESSED.replace("\nRouter#", "\n                 192.0.2.99\nRouter#"),
        _UNADDRESSED.replace("\nRouter#", "\n  Helper addr\nRouter#"),
        _UNADDRESSED + "\n% Invalid input detected at '^' marker.",
        _UNADDRESSED + "\n" + _UNADDRESSED,
        _UNADDRESSED.replace(
            "\nRouter#",
            "\nGigabitEthernet0/1 is up, line protocol is up\nRouter#",
        ),
    ],
)
def test_an_incomplete_or_altered_disabled_answer_is_unreadable(text):
    """Only one whole section that states it proves that no helper is shown."""
    assert parse_show_ip_interface_helpers(text) is None


def test_a_helper_on_a_continuation_row_is_never_left_out():
    """IOS prints a second helper alone on the next row."""
    text = _output().replace(
        "\nR1#",
        "\n  Helper addresses are 192.0.2.10\n                       192.0.2.99\nR1#",
    )
    assert parse_show_ip_interface_helpers(text) is None


class _Ios:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def execute(self, device_name, query_id, *, interface=""):
        self.calls.append((device_name, query_id, interface))
        return self.result


def _readback(*helpers, fresh=True, complete=True, device="R1"):
    return IosCommandResult(
        device_name="R1",
        query_id=OperationalQueryId.SHOW_IP_INTERFACE_HELPER,
        executed=True,
        output=_output(*helpers),
        fresh_output_observed=fresh,
        output_complete=complete,
        observed_device_name=device,
        device_identity_provenance=DeviceIdentityProvenance.CONFIRMED_UNIQUE.value,
    )


def _verify(result):
    runtime = object.__new__(PacketTracerEnterpriseConfigurationRuntime)
    runtime._ios = _Ios(result)
    expectation = VerificationExpectation(
        id="relay-readback",
        action_id="relay-action",
        kind=VerificationKind.DHCP_RELAY,
        device_id="router-1",
        device_name="R1",
        expected={"interface": "FastEthernet0/0.10", "server_address": "192.0.2.10"},
    )
    row = runtime._verify_dhcp_relay(expectation)
    assert runtime._ios.calls == [
        ("R1", OperationalQueryId.SHOW_IP_INTERFACE_HELPER, "FastEthernet0/0.10")
    ]
    return row


def test_exact_fresh_complete_helper_is_verified():
    """Only an exact attributed helper line verifies the relay action."""
    assert _verify(_readback("192.0.2.10")).status is ActionExecutionStatus.VERIFIED


@pytest.mark.parametrize(
    "helpers", [(), ("not set",), ("192.0.2.11",), ("192.0.2.10", "192.0.2.11")]
)
def test_missing_wrong_or_extra_helper_never_verifies(helpers):
    """A wrong or competing helper cannot satisfy the plan."""
    status = _verify(_readback(*helpers)).status
    assert status is not ActionExecutionStatus.VERIFIED


@pytest.mark.parametrize(
    "attributes",
    [
        {"fresh": False},
        {"complete": False},
        {"device": "OtherRouter"},
    ],
)
def test_stale_incomplete_or_foreign_helper_is_unobservable(attributes):
    """Only the current complete response from the selected router counts."""
    assert _verify(_readback("192.0.2.10", **attributes)).status is (
        ActionExecutionStatus.UNOBSERVABLE
    )


def test_an_unreadable_answer_keeps_bounded_console_text():
    """The record names what the console printed, without secrets or controls."""
    text = (
        "R1#show ip interface FastEthernet0/0.10\n"
        "username admin secret 5 $1$hidden\n"
        "FastEthernet0/0.10 is up, line protocol is up\x07\n" + "x" * 5000 + "TAIL\nR1#"
    )
    row = _verify(replace(_readback(), output=text))

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert row.message.startswith("relay_helper_unreadable")
    assert "FastEthernet0/0.10 is up, line protocol is up" in row.message
    assert "TAIL" in row.message
    assert "$1$hidden" not in row.message
    assert "\x07" not in row.message and "\n" not in row.message
    assert len(row.message) <= 1000


def test_a_port_that_stays_unaddressed_never_verifies_its_helper():
    """The read after configuration needs the expected helper, not silence."""
    text = _UNADDRESSED.replace("GigabitEthernet0/2", "FastEthernet0/0.10")
    row = _verify(replace(_readback(), output=text))
    assert row.status is ActionExecutionStatus.FAILED


def test_the_read_after_configuration_refuses_a_continued_helper():
    """The expected helper plus a hidden one is not the expected set."""
    text = _output("192.0.2.10").replace("\nR1#", "\n              192.0.2.99\nR1#")
    assert "192.0.2.99" in text
    assert _verify(replace(_readback(), output=text)).status is not (
        ActionExecutionStatus.VERIFIED
    )
