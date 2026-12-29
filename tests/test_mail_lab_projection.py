"""Keep physical mail cleanup comparisons exact as routed devices disappear."""

from __future__ import annotations

import json

import pytest

from packet_tracer_mcp.adapters.cli.mail_lab.projection import project
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureSubinterface,
)
from packet_tracer_mcp.domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceDeviceObservation,
)


def _fixture(episode):
    """Use the product A2 and A3 plans and independently specify observed ports."""
    f = sp3a_fixture(episode, "9.0.1.0858", "mail-projection")
    managed = PhysicalWorkspaceDeviceObservation(
        name="Distribution", model="Power Distribution Device", backend_managed=True
    )
    devices = [managed] + [
        PhysicalWorkspaceDeviceObservation(
            name=b.deployed_name, model=b.model, ports=list(b.ports)
        )
        for b in f.manifest.bindings
    ]
    router = next(d for d in devices if d.name == "HQ-EDGE-RTR-01")
    # A real census can include physical ports that carry no topology link.
    router.ports.append("Uncabled")
    original = [d.model_copy(deep=True) for d in devices]
    parent = "GigabitEthernet0/0" if episode == 2 else "GigabitEthernet0/1"
    router.ports.insert(0, parent + ".50")
    router.ports.append(parent + ".10")
    return f, devices, original, router


@pytest.mark.parametrize("episode", [2, 3])
def test_only_project_planned_ports_of_remaining_devices(episode):
    """Full, partial and empty semantic graphs must keep the original identities."""
    f, devices, original, router = _fixture(episode)
    before = [d.model_copy(deep=True) for d in devices]
    for names in (
        {d.name for d in devices},
        {d.name for d in devices if d.name != router.name},
        {router.name},
        set(),
    ):
        remaining = [d for d in devices if d.backend_managed or d.name in names]
        projected = project(f, remaining, configured=True)
        assert type(projected) is tuple
        assert projected == tuple(
            d for d in original if d.backend_managed or d.name in names
        )
        assert projected[0] is devices[0]
        assert devices == before
    assert project(f, devices, configured=False) == tuple(devices)
    assert project(f, original, configured=False) == tuple(original)
    with pytest.raises(ValueError):
        project(f, devices, configured=json.loads("1"))


def test_physical_drift_is_not_normalized_away():
    """The external graph check must still see physical additions and losses."""
    f, devices, original, router = _fixture(2)
    router.ports.remove("Uncabled")
    router.ports.append("Other")
    projected = project(f, devices, configured=True)
    actual = next(d for d in projected if d.name == router.name)
    expected = next(d for d in original if d.name == router.name)
    assert "Other" in actual.ports and actual.identity_key() != expected.identity_key()


def test_static_mail_never_hides_a_port():
    """An E5 plan without subinterfaces cannot authorize any logical addition."""
    f = sp3a_fixture(1, "9.0.1.0858", "mail-projection")
    pc = PhysicalWorkspaceDeviceObservation(
        name=f.clients[0], model="PC-PT", ports=["FastEthernet0"]
    )
    assert project(f, [pc], True) == (pc,)
    pc.ports.append("FastEthernet0.10")
    with pytest.raises(ValueError):
        project(f, [pc], True)


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "wrong_parent",
        "duplicate",
        "missing",
        "missing_parent",
        "other_device",
        "duplicate_device",
        "physical_duplicate",
        "model",
        "managed_shadow",
        "unknown_device",
    ],
)
def test_never_conceal_a_changed_or_ambiguous_observation(fault):
    """A changed row must fail before graph identity deduplication can hide it."""
    f, devices, _, router = _fixture(3)
    if fault == "extra":
        router.ports.append("GigabitEthernet0/1.30")
    elif fault == "wrong_parent":
        router.ports[0] = "GigabitEthernet0/0.50"
    elif fault == "duplicate":
        router.ports.append(router.ports[0])
    elif fault == "missing":
        router.ports.pop()
    elif fault == "missing_parent":
        router.ports.remove("GigabitEthernet0/1")
    elif fault == "other_device":
        next(d for d in devices if d.model == "PC-PT").ports.append(router.ports[0])
    elif fault == "duplicate_device":
        devices.append(router.model_copy(deep=True))
    elif fault == "physical_duplicate":
        router.ports.append("Uncabled")
    elif fault == "model":
        router.model = "Other"
    elif fault == "managed_shadow":
        router.backend_managed = True
    else:
        router.name = "Unknown"
    with pytest.raises(ValueError):
        project(f, devices, configured=True)


@pytest.mark.parametrize(
    "fault",
    ["duplicate", "identity", "parent", "vlan", "encapsulation", "expected", "query"],
)
def test_validate_plan_before_projecting_even_if_router_was_removed(fault):
    """A stale fixture cannot create authority by losing its router row."""
    f, devices, _, _ = _fixture(2)
    plan = f.configuration_plan
    sub = next(a for a in plan.actions if isinstance(a, ConfigureSubinterface))
    check = next(v for v in plan.verification_expectations if v.action_id == sub.id)
    if fault == "duplicate":
        plan.actions.append(sub.model_copy())
    elif fault == "identity":
        sub.device_id += "/other"
    elif fault == "parent":
        sub.parent_interface = "Other"
    elif fault == "vlan":
        sub.vlan_id = 4095
    elif fault == "encapsulation":
        sub.encapsulation = "other"
    elif fault == "expected":
        check.expected["interface"] = "Other"
    else:
        check.required_query = "other"
    with pytest.raises(ValueError):
        project(f, devices[:1], configured=True)
