"""Hold the relay reader to one set of valid answers and one of damaged ones.

No complete native capture of `show ip interface <port>` exists. The rows follow
the documented IOS form, plus statements with numbers that this project has not
seen. An unknown statement is not damage: refusing it would stop a run that has a
single attempt. Every valid answer must give its helper set, and no damaged
answer may give one.
"""

from __future__ import annotations

import pytest

from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    parse_ethernet_link_mode,
    parse_show_ip_interface,
    parse_show_ip_interface_helpers,
)

_PORT = "GigabitEthernet0/2"
_PROMPT = "BR1-EDGE-RTR-01#"
_HELPER = "10.72.0.2"
_UP = "up, line protocol is up (connected)"
_STATES = (
    _UP,
    "up, line protocol is up",
    "down, line protocol is down",
    "administratively down, line protocol is down (disabled)",
)
_BEFORE = (
    "  Internet address is 10.72.32.1/29",
    "  Broadcast address is 255.255.255.255",
    "  Address determined by setup command",
    "  MTU is 1500 bytes",
)
_AFTER = (
    "  Directed broadcast forwarding is disabled",
    "  Outgoing access list is not set",
    "  Inbound  access list is not set",
    "  Proxy ARP is enabled",
    "  ICMP redirects are always sent",
    "  IP fast switching is disabled",
)
_STATEMENTS = (
    "  IPv4 WCCP Redirect outbound is disabled",
    '  Topology "base", operation state is UP',
    "  IP route-cache flags are Fast, CEF",
    "  IP CEF switching turbo vector",
    "  Peer address is 10.1.1.2",
    "  Secondary address 10.9.9.1/24",
    "  Multicast reserved groups joined: 224.0.0.5 224.0.0.6",
    "  Outgoing access list is 101",
    "  Inbound  access list is NAT-1",
    "  Inbound  access list is VLAN-10-IN",
    "  Policy routing is enabled, using route map RM1",
    "  Input features: MCI Check",
    "  TCP/IP header compression is disabled",
    "  Interface is unnumbered. Using address of Loopback0 (10.5.5.5)",
    "  Load interval 30 seconds",
    "  Unknown statement 12 of 34 units",
    "  Tunnel MTU 1476",
)
_LINK = "%LINK-5-CHANGED: Interface GigabitEthernet0/1, changed state to up"
_LINE = (
    "%LINEPROTO-5-UPDOWN: Line protocol on Interface GigabitEthernet0/1, "
    "changed state to up"
)
_NEIGHBOR = (
    "%OSPF-5-ADJCHG: Process 1, Nbr 10.1.1.1 on GigabitEthernet0/0 from LOADING to FULL"
)
_LOGS = (
    _LINK,
    _LINE,
    _NEIGHBOR,
    "%DHCPD-4-PING_CONFLICT: DHCP address conflict:  server pinged 10.72.0.9.",
    f"00:01:45: {_LINK}",
    f"*Mar  1 00:01:02.123: {_NEIGHBOR}",
    f"*Mar 01, 00:01:02.011: {_LINE}",
    f"000012: .Mar  1 2026 00:01:02.123 UTC: {_LINK}",
    f"1d02h: {_LINK}",
    f"{_PROMPT}{_LINK}",
    f"{_PROMPT}00:01:45: {_LINK}",
)


def _answer(rows, *, state=_UP, tail=f"\n{_PROMPT}"):
    return "\n".join((f"show ip interface {_PORT}", f"{_PORT} is {state}", *rows)) + (
        tail
    )


def _inserted(rows, addition):
    """Yield the rows with one addition at every position."""
    for index in range(len(rows) + 1):
        yield (*rows[:index], addition, *rows[index:])


def _addressed(value):
    return (*_BEFORE, f"  Helper address is {value}", *_AFTER)


def _valid():
    """Yield each valid answer with the helper set it states."""
    for value, expected in ((_HELPER, (_HELPER,)), ("not set", ())):
        rows = _addressed(value)
        for state in _STATES:
            for tail in (f"\n{_PROMPT}", f"\n\n{_PROMPT}\n{_PROMPT}", f"\n{_PROMPT}\n"):
                yield _answer(rows, state=state, tail=tail), expected
        for addition in (*_STATEMENTS, *_LOGS):
            for changed in _inserted(rows, addition):
                yield _answer(changed), expected
    disabled = ("  Internet protocol processing disabled",)
    for state in _STATES[1:]:
        yield _answer(disabled, state=state), ()
        for log in _LOGS:
            for changed in _inserted(disabled, log):
                yield _answer(changed, state=state), ()


_REMNANTS = ("", "-", "--", "ore--", "--More--", " --More-- ", "--Mor", "x", "e-- ")
_CUT_ADDRESSES = ("10.72.0.99", ".72.0.99", "2.0.99", ".99", "99", "9")
_FOREIGN_HEADERS = (
    "GigabitEthernet0/1 is up, line protocol is up",
    "GigabitEthernet0/1 is admini",
    "- GigabitEthernet0/1 is up, line protocol is up",
    "ore-- GigabitEthernet0/1 is admini",
    "GigabitEthernet0/1",
)


def _damaged():
    """Yield answers that hide a helper or join two interfaces."""
    helper = f"  Helper address is {_HELPER}"
    plural = f"  Helper addresses are {_HELPER}"
    for first in (helper, plural):
        for address in _CUT_ADDRESSES:
            for remnant in _REMNANTS:
                hidden = f"{remnant}              {address}"
                for after in _inserted(_AFTER, hidden):
                    yield _answer((*_BEFORE, first, *after))
    for header in _FOREIGN_HEADERS:
        for before in _inserted(_BEFORE, header):
            yield _answer((*before, helper, *_AFTER))
        yield _answer(("  Internet protocol processing disabled", header))
    # The pager stopped inside a list of helpers and only a prompt followed.
    for remnant in _REMNANTS[1:-2]:
        for log in (_LOGS[0], _LOGS[4], ""):
            yield _answer((*_BEFORE, plural, remnant, log, ""))
            yield _answer((*_BEFORE, plural, f"{remnant}{_PROMPT}", log, ""))
    for statement in ("Internet protocol processing disabled", "Helper addr"):
        for rows in _inserted(_addressed(_HELPER), f"  {statement}"):
            yield _answer(rows)


def test_every_valid_answer_gives_its_helper_set():
    """Neither a log message nor an unknown statement makes an answer unreadable."""
    wrong = []
    for text, expected in _valid():
        row = parse_show_ip_interface_helpers(text)
        if row is None or (row.interface, row.addresses) != (_PORT, expected):
            wrong.append(text)
    assert not wrong, f"{len(wrong)} refused, first:\n{wrong[0]}"


def test_no_damaged_answer_gives_a_helper_set():
    """A hidden helper or a second interface always makes the answer unreadable."""
    wrong = [text for text in _damaged() if parse_show_ip_interface_helpers(text)]
    assert not wrong, f"{len(wrong)} accepted, first:\n{wrong[0]}"


@pytest.mark.parametrize("read", [parse_show_ip_interface, parse_ethernet_link_mode])
def test_the_shared_readers_still_name_the_interface(read):
    """The one-row state rule keeps every valid state of the other readers."""
    for text, _expected in _valid():
        row = read(text)
        assert row is not None and row.interface == _PORT, text
