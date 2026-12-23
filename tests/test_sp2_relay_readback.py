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
    console_excerpt,
    parse_ethernet_link_mode,
    parse_show_ip_interface,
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
    """The record shows the known interface rows and only the size of others."""
    text = (
        "R1#show ip interface FastEthernet0/0.10\n"
        "username admin secret 5 $1$hidden\n"
        "FastEthernet0/0.10 is up, line protocol is up\n"
        "  Internet protocol processing suspended\n" + "\x07" + "x" * 4999 + "\n"
        "  Helper address is 192.0.2.10 -\nR1#"
    )
    row = _verify(replace(_readback(), output=text))

    assert row.status is ActionExecutionStatus.UNOBSERVABLE
    assert row.message.startswith("relay_helper_unreadable")
    assert "show ip interface FastEthernet0/0.10" in row.message
    assert "FastEthernet0/0.10 is up, line protocol is up" in row.message
    assert "Internet protocol processing <9>" in row.message
    assert "Helper address is 192.0.2.10 -" in row.message
    assert "<5000 characters>" in row.message
    assert "hidden" not in row.message and "xx" not in row.message
    assert "\x07" not in row.message and "\n" not in row.message
    assert len(row.message) <= 1000


@pytest.mark.parametrize(
    "leak",
    [
        "snmp-server user bob group v3 auth sha fakeSecret priv aes 128 fakeSecret",
        "username bob secret 0\nfakeSecret",
        "username bob secret 0\n fakeSecret#",
        "enable secret 5\n$1$fakeSecret",
        "crypto isakmp key 6\nfakeSecret address 192.0.2.1",
        "snmp-server host 192.0.2.1 fakeSecret",
        "R1(config)#tacacs-server host 192.0.2.1 key fakeSecret",
        "Password: fakeSecret",
        "%PARSER-5-CFGLOG_LOGGEDCMD: logged command:username bob fakeSecret",
        "fakeSecret",
        "Internet fakeSecret",
    ],
)
def test_no_configuration_text_reaches_a_diagnostic(leak):
    """Text outside the known vocabulary of this command is never kept."""
    text = _output("192.0.2.10").replace("\nR1#", f"\n{leak}\nR1#")
    assert "fakeSecret" not in console_excerpt(text)
    assert "fakeSecret" not in console_excerpt(leak)


@pytest.mark.parametrize("remnant", ["-", " -", "--", "ore--", " --More--", "x"])
@pytest.mark.parametrize("address", ["192.0.2.99", ".0.2.99", "2.99"])
def test_a_pager_remnant_never_hides_a_continued_helper(remnant, address):
    """A redraw can leave part of its marker before the second helper."""
    text = _output().replace(
        "\nR1#",
        "\n  Helper addresses are 192.0.2.10\n"
        f"{remnant}                       {address}\nR1#",
    )
    assert parse_show_ip_interface_helpers(text) is None
    single = _output("192.0.2.10").replace(
        "\nR1#", f"\n{remnant}          {address}\nR1#"
    )
    assert parse_show_ip_interface_helpers(single) is None


def test_every_labelled_address_row_stays_readable():
    """Known rows with addresses are not taken for a continued helper."""
    text = _output("192.0.2.10").replace(
        "\nR1#",
        "\n  Broadcast address is 255.255.255.255\n"
        "  Secondary address 198.18.161.1/29\n"
        "  Multicast reserved groups joined: 224.0.0.5 224.0.0.6\n"
        "%OSPF-5-ADJCHG: Process 1, Nbr 192.0.2.7 on Gig0/0 from LOADING to FULL\n"
        "  Proxy ARP is enabled\nR1#",
    )
    row = parse_show_ip_interface_helpers(text)
    assert row is not None and row.addresses == ("192.0.2.10",)


_CUT_HEADER = "GigabitEthernet0/2 is admini\n"


def test_a_cut_header_never_takes_the_next_interface():
    """The state of one interface cannot be completed by another section."""
    text = _CUT_HEADER + _UNADDRESSED.split("\n", 1)[1].replace("t0/2", "t0/1")
    assert parse_show_ip_interface_helpers(text) is None
    row = parse_show_ip_interface(text)
    assert row is not None and row.interface == "GigabitEthernet0/1"
    link = parse_ethernet_link_mode(text)
    assert link is not None and link.interface == "GigabitEthernet0/1"


@pytest.mark.parametrize("cut", [_CUT_HEADER, "GigabitEthernet0/2\n", "Vlan10 is\n"])
def test_a_cut_foreign_header_after_the_section_is_unreadable(cut):
    """Rows below a cut header may belong to the interface it names."""
    text = _output().replace("\nR1#", f"\n{cut}  Helper address is 192.0.2.10\nR1#")
    assert parse_show_ip_interface_helpers(text) is None


@pytest.mark.parametrize("helper", ["192.0.2.10", "not set"])
@pytest.mark.parametrize(
    "statement",
    [
        "  Internet protocol processing disabled",
        "  Internet protocol processing disab",
        "- Internet protocol processing disabled",
    ],
)
def test_a_helper_beside_disabled_processing_is_unreadable(helper, statement):
    """IOS prints that statement in place of a helper row, never beside one."""
    text = _output(helper).replace("\nR1#", f"\n{statement}\nR1#")
    assert parse_show_ip_interface_helpers(text) is None
    assert _verify(replace(_readback(), output=text)).status is (
        ActionExecutionStatus.UNOBSERVABLE
    )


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
