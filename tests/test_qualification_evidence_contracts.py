"""The IOS evidence contracts shared by the adapters and the qualification passes."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import FrozenInstanceError, replace
from itertools import product

import pytest
from test_module_boundaries import _edges

from packet_tracer_mcp.application.ports import (
    ios_query,
    observer_discovery,
)
from packet_tracer_mcp.application.use_cases import (
    qualify_access_port_readback,
    qualify_dhcp_pool_command,
    qualify_security_replay,
    qualify_voice_replay,
)
from packet_tracer_mcp.infrastructure.execution import (
    access_port_probe,
    ios_terminal,
    security_ios,
)
from packet_tracer_mcp.infrastructure.execution.command_dispatch import (
    DispatchClassification,
)
from packet_tracer_mcp.measurements import access_list_readback, ios_output

_PASSES = (
    qualify_access_port_readback,
    qualify_dhcp_pool_command,
    qualify_security_replay,
    qualify_voice_replay,
)
_CONSUMERS = (ios_terminal, security_ios, access_port_probe, *_PASSES)
_SHARED = {
    ios_query: (
        "DeviceIdentityEvidence",
        "DeviceIdentityProvenance",
        "IosCommandResult",
        "IosQualificationQueryId",
        "IosSessionState",
        "OperationalQueryId",
        "PagerContinuation",
    ),
    ios_output: (
        "ios_rejection_reason",
        "is_ios_syslog",
        "normalize_terminal_output",
    ),
    access_list_readback: ("AccessListRuleRow", "parse_show_access_lists"),
    observer_discovery: (
        "DeviceObserverDiscovery",
        "ObserverProbe",
        "PortObserverDiscovery",
    ),
}
_ADAPTER = {
    ios_query: ios_terminal,
    ios_output: ios_terminal,
    access_list_readback: security_ios,
    observer_discovery: access_port_probe,
}


@pytest.mark.parametrize(
    ("contract", "name"),
    [(contract, name) for contract, names in _SHARED.items() for name in names],
)
def test_every_import_path_names_the_same_object(contract, name):
    """A copy would break equality and `is` checks between adapter and pass."""
    shared = getattr(contract, name)
    assert getattr(_ADAPTER[contract], name) is shared
    for consumer in _CONSUMERS:
        assert getattr(consumer, name, shared) is shared, consumer.__name__


def test_the_contracts_load_without_any_backend():
    """A fresh interpreter reads them without an adapter or a use case."""
    modules = [contract.__name__ for contract in _SHARED]
    code = (
        "import importlib, json, sys\n"
        "for name in sys.argv[1:]:\n"
        "    importlib.import_module(name)\n"
        "print(json.dumps(sorted(name for name in sys.modules\n"
        "    if name.startswith(('packet_tracer_mcp.infrastructure',\n"
        "    'packet_tracer_mcp.adapters', 'packet_tracer_mcp.application.use_cases'))"
        ")))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, *modules],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(done.stdout) == []


@pytest.mark.parametrize("module", _PASSES)
def test_no_import_chain_of_a_pass_reaches_a_backend(module):
    """Follow each module's own imports; the `use_cases` facade is not one."""
    pending, seen = [module.__name__.removeprefix("packet_tracer_mcp.")], set()
    while pending:
        name = pending.pop()
        if name not in seen:
            seen.add(name)
            pending += [target for source, target, _eager in _edges() if source == name]
    assert "application.ports.ios_query" in seen
    assert not [name for name in seen if name.startswith("infrastructure")]


def test_ios_text_and_dispatch_stay_with_the_adapter():
    """A pass can name a query; only the adapter can turn it into a command."""
    for contract in _SHARED:
        for name in ("_COMMANDS", "_QUALIFICATION_COMMANDS", "ControlledIosExecutor"):
            assert not hasattr(contract, name)
    for reader in _SHARED[ios_output]:
        assert not hasattr(ios_query, reader)
    known = {*ios_terminal._COMMANDS, *ios_terminal._INTERFACE_COMMANDS}
    assert known == set(ios_query.OperationalQueryId)
    assert set(ios_terminal._QUALIFICATION_COMMANDS) == set(
        ios_query.IosQualificationQueryId
    )


def test_an_unattributed_result_claims_nothing():
    """The defaults are the fail-closed reading, under the adapter's own values."""
    result = ios_query.IosCommandResult(
        "R1", ios_query.OperationalQueryId.SHOW_EPHONE, True
    )
    assert (
        result.dispatch_classification == DispatchClassification.ECHO_UNOBSERVABLE.value
    )
    assert (
        DispatchClassification(result.dispatch_classification)
        is DispatchClassification.ECHO_UNOBSERVABLE
    )
    assert not result.fresh_output_observed
    assert not result.output_complete
    assert result.session_state is ios_query.IosSessionState.FAILED
    assert result.observed_device_name == ""
    assert result.device_identity_provenance == "not_observed"
    assert result.device_identity_evidence == "none"
    assert result == replace(result)
    assert result != replace(result, output_complete=True)
    with pytest.raises(FrozenInstanceError):
        result.output_complete = True


def test_command_support_keeps_its_rendered_names():
    """`str` and `format` give the member name and JSON gives the value."""
    member = qualify_dhcp_pool_command.DhcpPoolCommandSupport.NO
    assert str(member) == f"{member}" == "DhcpPoolCommandSupport.NO"
    assert member == "NO"
    assert json.dumps(member) == '"NO"'


def test_command_support_needs_every_fact_about_the_capture():
    """Over all combinations, one missing fact is never read as support."""
    support = qualify_dhcp_pool_command.DhcpPoolCommandSupport
    provenance = ios_query.DeviceIdentityProvenance
    wanted = ios_query.IosQualificationQueryId.SHOW_IP_DHCP_POOL
    queries = (*ios_query.IosQualificationQueryId, "show_ip_dhcp_pool")
    flags = (False, True)
    decided = 0
    for query, executed, fresh, complete, source, rejected in product(
        queries, flags, flags, flags, provenance, flags
    ):
        observed = qualify_dhcp_pool_command.classify_dhcp_pool_command_support(
            ios_query.IosCommandResult(
                "R1",
                query,
                executed,
                "% Invalid input detected" if rejected else "Pool P :",
                fresh_output_observed=fresh,
                output_complete=complete,
                device_identity_provenance=source.value,
            )
        )
        usable = (
            query is wanted
            and executed
            and fresh
            and complete
            and source is provenance.CONFIRMED_UNIQUE
        )
        decided += usable
        expected = support.NO if rejected else support.YES
        assert observed is (expected if usable else support.UNOBSERVABLE)
    assert decided == 2


@pytest.mark.parametrize(
    ("output", "reason"),
    [
        ("show x\r\n% Invalid input detected\r\nR1#", "% Invalid input detected"),
        ("%Duplex cannot be set to half", "%Duplex cannot be set to half"),
        ("\x1b[2K% Incomplete command.\r", "% Incomplete command."),
        ("%LINK-5-CHANGED: Interface Gi0/0, changed state to up", None),
        ("%SYS-5-CONFIG_I: x\n% Ambiguous command", "% Ambiguous command"),
        ("%\n   ^\nR1#", None),
        ("", None),
    ],
)
def test_a_rejection_is_told_apart_from_console_noise(output, reason):
    """Syslog and a bare marker are not answers, and other wording still rejects."""
    assert ios_output.ios_rejection_reason(output) == reason


def test_an_unreadable_header_never_lends_its_rows_to_the_previous_list():
    """Entries below a header this reader does not know belong to nobody."""
    output = (
        "Extended IP access list FILTER\r\n"
        "    10 deny icmp any any (4 matches)\r\n"
        "Standard IP access list 10\r\n"
        "    10 permit 198.18.160.0 0.0.0.255\r\n"
        "IPv6 access list OTHER\r\n"
        "    20 permit tcp any any\r\n"
    )
    row = access_list_readback.AccessListRuleRow
    assert access_list_readback.parse_show_access_lists(output) == [
        row("FILTER", 10, "deny", "icmp", "any any", 4),
        row("10", 10, "permit", "", "198.18.160.0 0.0.0.255", None),
    ]


def test_an_omitted_process_map_is_empty_and_never_shared():
    """Omitted and explicit None agree, without a default shared by two results."""
    discovery = observer_discovery.DeviceObserverDiscovery
    first, second = discovery(), discovery(error="TimeoutError: x")
    assert first == discovery(process_members=None) == discovery(process_members={})
    assert first.process_members == second.process_members == {}
    assert first.process_members is not second.process_members
    assert first != second


def test_only_an_invoked_observer_counts_as_readable():
    """Present and callable say that a name exists, not that it was read."""
    probe = observer_discovery.ObserverProbe
    listed = probe("setVlan", present=True, is_callable=True)
    read = probe("getVlan", present=True, is_callable=True, invoked=True, value=0)
    found = observer_discovery.PortObserverDiscovery(
        port_observers=(listed, read), vlan_manager_observers=(listed,)
    )
    assert found.readable_port_observers == (read,)
    assert found.readable_vlan_manager_observers == ()
