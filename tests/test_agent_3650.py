"""Keep all canonical 3650 roles and links mandatory during isolated probes."""

from packet_tracer_mcp.domain.catalog.agent_devices import agent_device_type
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
)
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)


def test_mandatory_3650_access_and_distribution_links():
    """Pin the exact 19 physical links without inferring native PoE or connectivity."""
    plan = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    assert plan.valid
    devices = {d.name: d for d in plan.topology.devices}
    switches = {name: d for name, d in devices.items() if d.model == "3650-24PS"}
    assert {name: d.role.value for name, d in switches.items()} == {
        "MLS3": "access_switch",
        "MLS4": "access_switch",
        "MLS7": "distribution_switch",
    }
    assert all(d.site_id == "multilayer-branch" for d in switches.values())
    for switch in switches.values():
        model = resolve_model(switch.model)
        assert model is not None and model.category == "switch"
        assert agent_device_type(model) == 16

    gig = "GigabitEthernet1/0/"
    expected = [
        ("MLS7", gig + "1", "MLS3", gig + "1", "cross"),
        ("MLS7", gig + "2", "MLS6", "GigabitEthernet0/1", "cross"),
        ("MLS7", gig + "3", "MLS5", "GigabitEthernet0/1", "cross"),
        ("MLS7", gig + "4", "MLS4", gig + "1", "cross"),
        ("Router0", "FastEthernet0/0", "MLS7", gig + "5", "straight"),
    ]
    assert devices["Router0"].model == "2811"
    assert devices["MLS5"].model == devices["MLS6"].model == "3560-24PS"
    for switch, phone_ports, ap_port in (
        ("MLS3", (2, 3, *range(5, 14)), 4),
        ("MLS4", (2,), 3),
    ):
        prefix = f"MULTILAYER-BRANCH-MULTILAYER-CAMPUS-ACCESS-{switch}"
        ap = f"{prefix}-AP-01"
        assert devices[ap].model == "AccessPoint-PT"
        expected.append((switch, gig + str(ap_port), ap, "Port 0", "straight"))
        for index, port in enumerate(phone_ports, 1):
            phone = f"{prefix}-PHONE-{index:02d}"
            assert devices[phone].model == "7960" and devices[phone].requires_poe
            expected.append((switch, gig + str(port), phone, "Switch", "straight"))
    actual = [
        (link.device_a, link.port_a, link.device_b, link.port_b, link.cable)
        for link in plan.topology.links
        if link.device_a in switches or link.device_b in switches
    ]
    assert len(actual) == 19
    assert sorted(actual) == sorted(expected)
