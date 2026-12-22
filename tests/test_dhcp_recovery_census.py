"""Recovery reads are bound to the entire deployed Server-PT pool cohort."""

import pytest

from packet_tracer_mcp.adapters.cli.sp2_mixed_qualification import (
    sp2_capacity_product_contract,
    sp2_mixed_product_contract,
)
from packet_tracer_mcp.application.use_cases.dhcp_recovery_census import (
    DhcpRecoveryCensusTarget,
    compose_dhcp_census_reader,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_ACQUISITION_SAMPLES,
    SP2_ACQUISITION_WAIT_SECONDS,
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
        (2, 10_000, 0, ()),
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
    assert len(samples) == waits + 1
    assert pauses == [SP2_ACQUISITION_WAIT_SECONDS] * waits
    assert sample.index == index and sample.read_causes == causes
