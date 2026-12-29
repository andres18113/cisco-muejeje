"""Check readback interpretation without a runtime, bridge or terminal."""

from __future__ import annotations

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    FieldVerificationStatus,
)
from packet_tracer_mcp.infrastructure.execution.access_port_decision import (
    AccessPortClaim,
    access_port_read_js,
    decide_access_port,
)
from packet_tracer_mcp.infrastructure.execution.endpoint_addressing_decision import (
    EndpointAddressHistory,
    decide_endpoint_addressing,
    ipv4_matches,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    IosCommandResult,
    OperationalQueryId,
)
from packet_tracer_mcp.infrastructure.execution.registered_table_readback import (
    static_route_decision,
    trunk_readback,
)

VERIFIED = FieldVerificationStatus.VERIFIED
FAILED = FieldVerificationStatus.FAILED
UNOBSERVABLE = FieldVerificationStatus.UNOBSERVABLE
CLAIM = AccessPortClaim("SW", "FastEthernet0/1", 10)
VOICE = AccessPortClaim("SW", "FastEthernet0/1", 10, 20)
PORT = {
    "complete": True,
    "owner_device_name": "SW",
    "interface": "Fa0/1",
    "admin_op_mode": 3,
    "access_vlan": 10,
    "voice_vlan": 20,
}
ROUTES = """R1#show ip route
Codes: L - local, C - connected, S - static, R - RIP, M - mobile, B - BGP
       * - candidate default, U - per-user static route, o - ODR
       P - periodic downloaded static route

Gateway of last resort is not set

     10.0.0.0/8 is variably subnetted, 1 subnets, 1 masks
S       10.1.2.0/24 [1/0] via 10.9.0.2
R1#"""


@pytest.mark.parametrize("claim", [CLAIM, VOICE])
def test_a_complete_matching_port_verifies_every_claimed_field(claim):
    """Verify the whole only when each claimed field is verified."""
    decision = decide_access_port(claim, PORT)

    assert decision.status is ActionExecutionStatus.VERIFIED
    assert set(decision.fields.values()) == {VERIFIED}
    assert ("voice_vlan_id" in decision.fields) is (claim is VOICE)
    assert decision.message == ""


@pytest.mark.parametrize(
    "change,field,expected,status",
    [
        ({"access_vlan": 11}, "vlan_id", FAILED, "failed"),
        ({"access_vlan": "10"}, "vlan_id", UNOBSERVABLE, "partial"),
        ({"access_vlan": True}, "vlan_id", UNOBSERVABLE, "partial"),
        ({"admin_op_mode": 0}, "switchport_mode", FAILED, "failed"),
        ({"admin_op_mode": 9}, "switchport_mode", UNOBSERVABLE, "partial"),
        ({"interface": "Fa0/11"}, "interface", FAILED, "failed"),
        ({"owner_device_name": "OTHER"}, "device_identity", FAILED, "failed"),
        ({"owner_device_name": ""}, "device_identity", UNOBSERVABLE, "partial"),
        ({"complete": False}, "vlan_id", VERIFIED, "partial"),
    ],
)
def test_contradicted_and_unreadable_fields_stay_distinct(
    change, field, expected, status
):
    """Contradict only readable values, and never verify an incomplete read."""
    decision = decide_access_port(CLAIM, {**PORT, **change})

    assert decision.fields[field] is expected
    assert decision.status.value.casefold() == status


def test_a_dropped_voice_key_narrows_the_result_without_leaking_the_error():
    """Report the class of missing voice evidence, never its raw text."""
    reading = {key: value for key, value in PORT.items() if key != "voice_vlan"}
    decision = decide_access_port(VOICE, {**reading, "voice_vlan_error": "raw text"})

    assert decision.status is ActionExecutionStatus.PARTIAL
    assert decision.fields["vlan_id"] is VERIFIED
    assert decision.fields["voice_vlan_id"] is UNOBSERVABLE
    assert "getter unavailable (expected 20)" in decision.message
    assert "raw text" not in decision.message


def test_the_port_read_quotes_its_data_and_asks_for_voice_only_when_claimed():
    """Keep names as JSON strings inside the script."""
    hostile = AccessPortClaim('S"W', "Fa0/1');x('", 10)

    assert '"S\\"W"' in access_port_read_js(hostile)
    assert "getPort(\"Fa0/1');x('\")" in access_port_read_js(hostile)
    assert "getVoipVlanId" not in access_port_read_js(CLAIM)
    assert "getVoipVlanId" in access_port_read_js(VOICE)


@pytest.mark.parametrize(
    "expected,value,matches",
    [
        ({"mode": "static", "ipv4": "10.0.0.5"}, "10.0.0.5", True),
        ({"mode": "static", "ipv4": "10.0.0.5"}, "10.0.0.6", False),
        ({"mode": "dhcp", "network": "10.0.0.0", "prefix": 24}, "10.0.0.9", True),
        ({"mode": "dhcp", "network": "10.0.0.0", "prefix": 24}, "10.0.0.0", False),
        ({"mode": "dhcp", "network": "10.0.0.0", "prefix": 24}, "10.0.0.255", False),
        ({"mode": "dhcp", "network": "10.0.0.1", "prefix": 24}, "10.0.0.9", False),
        ({"mode": "dhcp"}, "10.0.0.9", False),
        ({"mode": "static", "ipv4": ""}, "", False),
    ],
)
def test_static_addresses_are_exact_and_leases_are_usable_hosts(
    expected, value, matches
):
    """Refuse network and broadcast addresses and an unusable plan."""
    assert ipv4_matches(expected, value) is matches


def test_a_matching_endpoint_is_partial_and_needs_convergence():
    """Keep the unread gateway and DNS from being rounded up."""
    expected = {"mode": "static", "ipv4": "10.0.0.5", "netmask": "255.255.255.0"}
    facts = {"ipv4": "10.0.0.5", "netmask": "255.255.255.0"}

    status, fields = decide_endpoint_addressing(expected, facts, converged=True)
    late, _ = decide_endpoint_addressing(expected, facts, converged=False)

    assert status is ActionExecutionStatus.PARTIAL
    assert fields["gateway"] is fields["dns"] is UNOBSERVABLE
    assert late is ActionExecutionStatus.FAILED


def test_endpoint_transitions_keep_their_round_across_a_failed_read():
    """Record changes only, numbered by the round that observed them."""
    history = EndpointAddressHistory()
    for facts in ({"ipv4": ""}, {"ipv4": ""}, None, {"ipv4": "10.0.0.5"}):
        history.sample_round += 1
        if facts is not None:
            history.record(facts)

    assert history.transitions == [
        {"sample_round": 1, "ipv4": ""},
        {"sample_round": 4, "ipv4": "10.0.0.5"},
    ]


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
    return IosCommandResult("R1", OperationalQueryId.SHOW_IP_ROUTE, **values)


@pytest.mark.parametrize(
    "show,next_hop,decision",
    [
        (_show(ROUTES), "10.9.0.2", (True, "")),
        (
            _show(ROUTES),
            "10.9.0.3",
            (False, "static_route_next_hop_differs:10.9.0.2"),
        ),
        (
            _show(ROUTES, output_complete=False),
            "10.9.0.2",
            (False, "route_table_incomplete"),
        ),
        (
            _show(ROUTES, fresh_output_observed=False),
            "10.9.0.2",
            (False, "route_table_not_fresh"),
        ),
    ],
)
def test_only_a_fresh_complete_table_decides_a_static_route(show, next_hop, decision):
    """Name the first condition that keeps a table from deciding."""
    assert static_route_decision(show, "10.1.2.0", 24, next_hop) == decision


def test_an_unattributed_trunk_table_says_so_before_the_missing_row():
    """Prefer the provenance failure over the row it makes meaningless."""
    show = _show("", device_identity_provenance="not_observed")
    readback = trunk_readback(show, "R1", "Gig0/1")

    assert (
        readback.failure_reason == "The trunk table was not attributed to one device."
    )
    assert readback.allowed_vlans is None
