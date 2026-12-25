"""Recovery reads are bound to the entire deployed Server-PT pool cohort."""

from dataclasses import replace

import pytest

from packet_tracer_mcp.adapters.cli.sp2_mixed_qualification import (
    sp2_capacity_product_contract,
    sp2_mixed_product_contract,
)
from packet_tracer_mcp.application.use_cases.dhcp_recovery_census import (
    SETTLING_INDEX,
    DhcpRecoveryCensusTarget,
    StartPaceBudgetExhausted,
    compose_dhcp_census_reader,
)
from packet_tracer_mcp.application.use_cases.recover_dhcp_clients import (
    settle_dhcp_clients,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_ACQUISITION_SAMPLES,
    SP2_ACQUISITION_WAIT_SECONDS,
    SP2_SETTLING_SAMPLES,
)
from packet_tracer_mcp.domain.enterprise.services.service_qualification_evidence import (
    ProbeReading,
)


@pytest.fixture(
    params=[
        (sp2_mixed_product_contract, 11, [5, 5, 7]),
        (sp2_capacity_product_contract, 54, [7, 15, 38]),
    ],
    ids=["mixed", "capacity"],
)
def deployed_cohort(request):
    """Bind the intended capacity to runtime names unrelated to the fixture."""
    factory, count, windows = request.param
    contract = factory("9.0.1.0858", "recovery-census")
    manifest = contract.manifest
    names = {
        item.semantic_device_id: f"deployed-{index}"
        for index, item in enumerate(manifest.bindings)
    }
    server_id = next(
        item.semantic_device_id
        for item in manifest.bindings
        if item.model == "Server-PT"
    )
    target = DhcpRecoveryCensusTarget.from_plan(contract.service_plan, server_id, names)
    assert len(target.clients) == count
    assert sorted(window for _pool, window in target.pool_windows) == windows
    return contract, names, server_id, target


def test_every_client_uses_the_bound_name_and_intended_physical_pool(deployed_cohort):
    """Preserve each demand in the same observation without fixture names."""
    _contract, names, server_id, target = deployed_cohort
    assert target.server == names[server_id]
    assert all(name.startswith("deployed-") for name, _port in target.clients)
    assert set(target.client_pools) == {name for name, _port in target.clients}


def test_missing_manifest_client_refuses_the_whole_census(deployed_cohort):
    """Never silently narrow the group when a manifest binding is missing."""
    contract, names, server_id, target = deployed_cohort
    first, _port = target.clients[0]
    names = {key: value for key, value in names.items() if value != first}
    with pytest.raises(ValueError, match="ambiguous DHCP client census"):
        DhcpRecoveryCensusTarget.from_plan(contract.service_plan, server_id, names)


def test_correlated_composite_read_rejects_a_mismatched_client_port(deployed_cohort):
    """A valid DHCP result on another port cannot authorize recovery."""
    _contract, _names, _server, target = deployed_cohort
    name, _port = target.clients[0]
    replies = {
        step: ProbeReading(step, DispatchFact.ACCEPTED, ResultFact.CORRELATED, True)
        for step in ("server", "bindings", "leases")
    }
    replies["clients"] = ProbeReading(
        "clients",
        DispatchFact.ACCEPTED,
        ResultFact.CORRELATED,
        True,
        {
            "clients": [
                {
                    "device": name,
                    "interface": "FastEthernet0/1",
                    "found": True,
                    "port_found": True,
                    "mode_type": "boolean",
                    "mode": True,
                    "ipv4": "169.254.1.1",
                    "netmask": "255.255.0.0",
                    "mac": "0011.2233.4455",
                    "lease_time": "",
                }
            ]
        },
    )

    sample, _server_read = target.assemble(1, replies)

    assert sample.readings[name].observed is False
    assert sample.readings[name].cause == "client_interface_mismatch"


@pytest.mark.parametrize(
    ("index", "budget", "waits", "causes"),
    [
        (1, 10_000, SP2_ACQUISITION_SAMPLES - 1, ()),
        (1, 0, 0, ("dhcp_recovery_passive_window_budget",)),
        (2, 10_000, 1, ()),
    ],
)
def test_passive_window_is_bounded_and_only_precedes_first_start(
    deployed_cohort, index, budget, waits, causes
):
    """Pending addresses may settle within only the initial passive window."""
    _contract, _names, _server, target = deployed_cohort
    name, port = target.clients[0]
    pauses = []
    samples = []

    class PendingProbes:
        def read_dhcp_clients(self, clients):
            assert clients == target.clients
            samples.append(clients)
            return self.read_other(
                payload={
                    "clients": [
                        {
                            "device": name,
                            "interface": port,
                            "found": True,
                            "port_found": True,
                            "mode_type": "boolean",
                            "mode": True,
                            "mac": "0011.2233.4455",
                            "ipv4": "0.0.0.0",
                            "netmask": "0.0.0.0",
                            "lease_time": "",
                        }
                    ]
                }
            )

        def read_other(self, *_args, payload=None):
            return ProbeReading(
                "observation",
                DispatchFact.ACCEPTED,
                ResultFact.CORRELATED,
                True,
                payload or {},
            )

        read_client_bindings = read_dhcp_server_policy = read_dhcp_lease_calibration = (
            read_other
        )

    reader = compose_dhcp_census_reader(PendingProbes(), pauses.append, lambda: budget)
    sample, _ = reader(target, index)
    # A later census is spaced from the start before it and read once.
    assert len(samples) == (waits + 1 if index == 1 else 1)
    assert pauses == [SP2_ACQUISITION_WAIT_SECONDS] * waits
    assert sample.index == index and sample.read_causes == causes


ASKING = {"ipv4": "0.0.0.0", "netmask": "0.0.0.0"}
LINK_LOCAL = {"ipv4": "169.254.31.42", "netmask": "255.255.0.0"}
LEASED = {"ipv4": "10.80.1.23", "netmask": "255.255.255.0"}
_FULL_WAIT = SP2_SETTLING_SAMPLES - 1


def test_a_census_that_cannot_be_spaced_from_a_start_reads_nothing(deployed_cohort):
    """Without the pause no read is sent, and the reason keeps its own name."""
    target = deployed_cohort[3]
    reader = compose_dhcp_census_reader(
        object(), lambda _seconds: pytest.fail("unfunded pause"), lambda: 0
    )
    with pytest.raises(StartPaceBudgetExhausted):
        reader(target, 2)


def _settle(target, phases, budget=10_000):
    """Settle clients whose first one follows `phases`; None is an unread frame."""
    pauses, events, frames = [], [], []

    class ClientProbes:
        """Only the client step exists: any server read would raise."""

        def read_dhcp_clients(self, clients):
            state = phases[min(len(frames), len(phases) - 1)]
            frames.append(state)
            rows = [
                {
                    "device": name,
                    "interface": port,
                    "found": True,
                    "port_found": True,
                    "mode_type": "boolean",
                    "mode": True,
                    "mac": f"0011.2233.{index:04X}",
                    "lease_time": "",
                    **(LINK_LOCAL if index else state or {}),
                }
                for index, (name, port) in enumerate(clients)
            ]
            observed = state is not None
            return ProbeReading(
                "clients",
                DispatchFact.ACCEPTED,
                ResultFact.CORRELATED if observed else ResultFact.NOT_OBSERVED,
                observed,
                {"clients": rows} if observed else {},
            )

        def unexpected(self, *_args):
            raise AssertionError("A server read preceded the settled clients")

        read_client_bindings = read_dhcp_server_policy = unexpected
        read_dhcp_lease_calibration = unexpected

    reader = compose_dhcp_census_reader(ClientProbes(), pauses.append, lambda: budget)
    refusal = settle_dhcp_clients(
        target, read_census=reader, persist=lambda event: events.append(event) or True
    )
    [event] = events
    return refusal, event, len(pauses)


@pytest.mark.parametrize(
    ("phases", "waits"),
    [
        ([LINK_LOCAL], 0),
        ([LEASED], 0),
        ([{**LINK_LOCAL, "mode": False}], 0),
        ([ASKING, ASKING, LINK_LOCAL], 2),
        ([None, LINK_LOCAL], 1),
        ([ASKING] * _FULL_WAIT + [LINK_LOCAL], _FULL_WAIT),
    ],
    ids=["link_local", "leased", "not_dhcp", "falls_back", "reread", "last_sample"],
)
def test_a_client_that_is_not_asking_lets_the_server_effects_start(
    deployed_cohort, phases, waits
):
    """Every state in which no client requests an address is accepted."""
    target = deployed_cohort[3]
    refusal, event, pauses = _settle(target, phases)
    assert refusal == ""
    assert event["event"] == "clients_settled"
    assert pauses == waits
    assert event["waited_seconds"] == waits * SP2_ACQUISITION_WAIT_SECONDS


@pytest.mark.parametrize(
    ("phases", "budget", "waits", "asking", "causes"),
    [
        ([ASKING], 10_000, _FULL_WAIT, 1, []),
        ([ASKING], 0, 0, 1, ["dhcp_settling_window_budget"]),
        ([None], 10_000, _FULL_WAIT, None, ["clients:"]),
        ([{**ASKING, "ipv4": "undefined"}], 10_000, _FULL_WAIT, 1, []),
    ],
    ids=["always_asking", "no_budget", "never_read", "not_an_address"],
)
def test_an_asking_or_unread_client_stops_with_its_state_recorded(
    deployed_cohort, phases, budget, waits, asking, causes
):
    """The refusal names the clients, their states and why the wait ended."""
    target = deployed_cohort[3]
    refusal, event, pauses = _settle(target, phases, budget)
    count = asking or len(target.clients)
    assert refusal == f"dhcp_clients_not_settled:{count}:{target.clients[0][0]}"
    assert event["event"] == "clients_not_settled"
    assert len(event["asking"]) == count
    assert sum(event["states"].values()) == len(target.clients)
    assert event["causes"] == causes
    assert pauses == waits


def test_an_unobservable_or_unrecorded_settling_starts_nothing(deployed_cohort):
    """An exception and a lost record each withhold the server effects."""
    target = deployed_cohort[3]
    events = []

    def lost(_target, index):
        assert index == SETTLING_INDEX
        raise TimeoutError("private detail")

    refusal = settle_dhcp_clients(
        target, read_census=lost, persist=lambda event: events.append(event) or True
    )
    assert refusal == "dhcp_clients_unobserved:TimeoutError"
    assert events == [{"event": "clients_unobserved", "exception": "TimeoutError"}]

    settled = target.assemble_clients(
        ProbeReading("clients", DispatchFact.ACCEPTED, ResultFact.CORRELATED, True)
    )
    refusal = settle_dhcp_clients(
        replace(target, clients=()),
        read_census=lambda *_args: (settled, None),
        persist=lambda _event: False,
    )
    assert refusal == "dhcp_settling_unpersisted"
