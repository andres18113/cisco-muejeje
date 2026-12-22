"""Public candidate scope derived from the complete compiled mixed plans."""

import pytest

from packet_tracer_mcp.adapters.cli.sp2_mixed_qualification import (
    sp2_capacity_product_contract,
    sp2_mixed_product_contract,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import ConfigureDhcpRelay
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
)
from packet_tracer_mcp.domain.enterprise.services.dhcp_cohort_policy import (
    derive_dhcp_cohort_scope,
)


def cohort(capacity=False):
    """Use the real configuration and service compilers for a private fixture."""
    constructor = (
        sp2_capacity_product_contract if capacity else sp2_mixed_product_contract
    )
    contract = constructor("9.0.1.0858", "public-policy-test")
    service = contract.service_plan
    server = next(
        item.host_device_id
        for item in service.actions
        if isinstance(item, ConfigureServerDhcpPool)
    )
    return contract.configuration_plan, service, server


@pytest.mark.parametrize(
    ("capacity", "demand"), [(False, [3, 3, 5]), (True, [5, 13, 36])]
)
def test_compiled_scope_contains_every_selected_client(capacity, demand):
    """The native and relayed pools are counted in one scope at either size."""
    scope = derive_dhcp_cohort_scope(*cohort(capacity))
    assert (
        sorted(sum(count for _, _, count in pool.client_ports) for pool in scope.pools)
        == demand
    )
    assert {pool.name for pool in scope.pools if pool.relay is None} == {"serverPool"}
    assert all(
        pool.relay.server_address == scope.server_address
        for pool in scope.pools
        if pool.relay
    )


def test_scope_ignores_runtime_display_names():
    """A measured scope matches the same pool policy after device renaming."""
    configuration, services, server = cohort()
    prior = derive_dhcp_cohort_scope(configuration, services, server)
    for item in configuration.actions:
        item.device_name = "runtime-" + item.device_name
    for item in services.actions:
        item.host_device_name = "runtime-" + item.host_device_name
    assert derive_dhcp_cohort_scope(configuration, services, server) == prior


def test_changed_helper_does_not_match_the_whole_cohort():
    """One changed relay invalidates joint matching, even with usable pools."""
    configuration, services, server = cohort()
    relay = next(
        item for item in configuration.actions if isinstance(item, ConfigureDhcpRelay)
    )
    relay.server_address = "10.80.1.11"
    with pytest.raises(ValueError, match="two distinct relayed pools"):
        derive_dhcp_cohort_scope(configuration, services, server)


def test_extra_helper_to_a_different_server_refuses_the_whole_cohort():
    """A correct helper cannot hide a second destination on its segment."""
    configuration, services, server = cohort()
    relay = next(
        item for item in configuration.actions if isinstance(item, ConfigureDhcpRelay)
    )
    configuration.actions.append(
        relay.model_copy(update={"id": "second-helper", "server_address": "10.80.1.11"})
    )
    with pytest.raises(ValueError, match="two distinct relayed pools"):
        derive_dhcp_cohort_scope(configuration, services, server)


def test_partial_selection_cannot_keep_a_cohort_grant():
    """A proper subset of a pool selection cannot match the original scope."""
    configuration, services, server = cohort()
    definition = next(
        item for item in services.services if item.service_type.value == "dhcp"
    )
    definition.client_device_ids.pop()
    with pytest.raises(ValueError, match="all selected PC-PT"):
        derive_dhcp_cohort_scope(configuration, services, server)


def test_capacity_and_mixed_shapes_cannot_share_an_exact_grant():
    """A measured lower demand cannot admit the capacity fixture."""
    assert derive_dhcp_cohort_scope(*cohort()) != derive_dhcp_cohort_scope(
        *cohort(True)
    )
