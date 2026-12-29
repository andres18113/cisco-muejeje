"""Separate measured CP-SCALE port names from evidence of delivered PoE."""

from collections import Counter

import pytest

from packet_tracer_mcp.adapters.cli.cp_scale_composition import (
    compose_cp_scale_canonical,
)
from packet_tracer_mcp.domain.enterprise.models.capabilities import (
    CapabilityStatus,
    DeviceCandidateStatus,
)
from packet_tracer_mcp.domain.enterprise.models.hardware import HardwarePlanStatus
from packet_tracer_mcp.domain.enterprise.scenarios.cp_scale_physical import (
    cp_scale_physical_design,
)
from packet_tracer_mcp.domain.enterprise.services.reference_hardware_planner import (
    ReferenceHardwarePlanner,
)
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
    backend_verified_port_inventory,
    module_state_token,
)
from packet_tracer_mcp.infrastructure.persistence.capability_snapshot_store import (
    CapabilitySnapshotStore,
)
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)

_MODEL = "3650-24PS"


@pytest.fixture(scope="module")
def synthetic():
    """Compile the downstream fixture with its explicit test-only delivery premise."""
    plan = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    assert plan.valid and plan.hardware_plan.status is HardwarePlanStatus.VALID
    return plan


@pytest.fixture(scope="module")
def product(tmp_path_factory):
    """Keep the productive path independent of any operator's local measurements."""
    return compose_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION,
        capability_store=CapabilitySnapshotStore(tmp_path_factory.mktemp("empty")),
    )


def _devices(hardware_plan):
    return {
        device.semantic_name: device
        for site in hardware_plan.site_hardware
        for device in site.devices
    }


def test_both_ends_of_every_3650_link_have_measured_ports(synthetic):
    """Bind all 38 distinct endpoints to the exact build and planned module state."""
    devices = {d.name: d for d in synthetic.topology.devices}
    hardware = _devices(synthetic.hardware_plan)
    switches = {name for name, d in devices.items() if d.model == _MODEL}
    assert switches == {"MLS3", "MLS4", "MLS7"}
    endpoints = set()
    for link in synthetic.topology.links:
        if switches.isdisjoint((link.device_a, link.device_b)):
            continue
        for name, port in ((link.device_a, link.port_a), (link.device_b, link.port_b)):
            assert (name, port) not in endpoints
            endpoints.add((name, port))
            modules = hardware[name].module_plan if name in hardware else []
            measured = backend_verified_port_inventory(
                devices[name].model,
                backend_version=MEASURED_BACKEND_VERSION,
                installed_modules=[
                    module_state_token(m.module, m.slot) for m in modules
                ],
            )
            assert measured.backend_verified and measured.permits([port]), (name, port)
            if name in switches:
                assert len(measured.ports) == 29
    assert len(endpoints) == 38
    assert Counter(devices[name].model for name, _ in endpoints) == {
        _MODEL: 21,
        "2811": 1,
        "3560-24PS": 2,
        "7960": 12,
        "AccessPoint-PT": 2,
    }


def test_product_with_empty_store_cannot_admit_the_twelve_phones(product, synthetic):
    """The product blocks before topology despite a complete port inventory."""
    assert not product.valid and product.topology is None
    assert product.hardware_plan.status is HardwarePlanStatus.PARTIALLY_RESOLVED
    actual = _devices(product.hardware_plan)
    assumed = _devices(synthetic.hardware_plan)
    phones = {
        d.name
        for d in synthetic.topology.devices
        if d.model == "7960" and d.requires_poe
    }
    switches = {d.id: name for name, d in actual.items() if d.selected_model == _MODEL}
    required = {
        (switches[b.device_id], b.device_port, b.endpoint_port)
        for site in product.hardware_plan.site_hardware
        for b in site.endpoint_bindings
        if b.device_id in switches and b.endpoint_model == "7960"
    }
    assert required == {
        (link.device_a, link.port_a, link.port_b)
        for link in synthetic.topology.links
        if link.device_b in phones and link.device_a in switches.values()
    }
    demand = Counter(name for name, _, _ in required)
    assert demand == {"MLS3": 11, "MLS4": 1}
    for name, count in demand.items():
        switch = actual[name]
        assert switch.selection_status is DeviceCandidateStatus.NEEDS_VERIFICATION
        assert switch.poe_capacity is None and not switch.poe_authorized_bindings
        assert any(
            switch.id in warning and "PoE" in warning
            for warning in product.hardware_plan.warnings
        )
        assert assumed[name].selection_status is DeviceCandidateStatus.COMPATIBLE
        assert assumed[name].poe_capacity >= count
    assert actual["MLS7"].selection_status is DeviceCandidateStatus.COMPATIBLE


def test_removing_only_synthetic_3650_delivery_blocks_both_access_switches(
    product, synthetic
):
    """Isolate the 3650 gap from the separate 3560 delivery requirements."""
    (baseline,) = (c for c in product.hardware.switch_candidates if c.model == _MODEL)
    assert baseline.capabilities.supports_poe is CapabilityStatus.UNKNOWN
    candidates = [
        baseline if candidate.model == _MODEL else candidate
        for candidate in synthetic.hardware.switch_candidates
    ]
    plan = ReferenceHardwarePlanner().plan(
        synthetic.enterprise,
        cp_scale_physical_design(),
        [*synthetic.hardware.router_candidates, *candidates],
    )
    assert plan.status is HardwarePlanStatus.PARTIALLY_RESOLVED
    assert {
        name
        for name, d in _devices(plan).items()
        if d.selection_status is not DeviceCandidateStatus.COMPATIBLE
    } == {"MLS3", "MLS4"}
