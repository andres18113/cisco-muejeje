"""Project the committed mail lab's logical router ports out of physical census."""

from __future__ import annotations

from collections.abc import Sequence

from ....domain.enterprise.models.configuration import (
    ConfigureSubinterface,
    VerificationKind,
)
from ....domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceDeviceObservation,
)
from ..sp3a_fixtures import Sp3aFixture


def _logical_ports(f: Sp3aFixture) -> dict[str, dict[str, str]]:
    """Bind each subinterface to its exact deployed parent and E5 expectation."""
    plan = f.configuration_plan
    bindings = {b.deployed_name: b for b in f.manifest.bindings}
    expected = {v.action_id: v for v in plan.verification_expectations}
    if (
        not bindings
        or len(bindings) != len(f.manifest.bindings)
        or len(bindings) != len(f.topology.devices)
        or {(b.semantic_device_id, b.deployed_name, b.model) for b in bindings.values()}
        != {(d.id, d.name, d.model) for d in f.topology.devices}
        or len({a.id for a in plan.actions}) != len(plan.actions)
        or len(expected) != len(plan.verification_expectations)
    ):
        raise ValueError("Ambiguous device or action in the mail configuration.")
    ports: dict[str, dict[str, str]] = {name: {} for name in bindings}
    for action in plan.actions:
        if not isinstance(action, ConfigureSubinterface):
            continue
        device = bindings.get(action.device_name)
        check = expected.get(action.id)
        parent = action.parent_interface
        logical = f"{parent}.{action.vlan_id}"
        if (
            device is None
            or device.semantic_device_id != action.device_id
            or action.encapsulation != "dot1Q"
            or type(action.vlan_id) is not int
            or not 1 <= action.vlan_id <= 4094
            or not parent
            or "." in parent
            or device.ports.count(parent) != 1
            or logical in device.ports
            or logical in ports[action.device_name]
            or check is None
            or check.kind is not VerificationKind.L3_INTERFACE
            or check.device_id != action.device_id
            or check.device_name != action.device_name
            or check.required_query != "show_ip_interface_brief"
            or check.expected.get("interface") != logical
            or check.expected.get("ipv4") != action.ipv4
            or check.expected.get("administrative_up") is not True
        ):
            raise ValueError("Unbound or repeated mail subinterface.")
        ports[action.device_name][logical] = parent
    return ports


def project(
    f: Sp3aFixture,
    observations: Sequence[PhysicalWorkspaceDeviceObservation],
    configured: bool,
) -> tuple[PhysicalWorkspaceDeviceObservation, ...]:
    """Drop only E5 subinterfaces on surviving devices after verified setup.

    The caller owns proof of E5 completion and compares the result, including
    links and every physical port, against its original workspace observation.
    No device is recreated or inferred during incremental removal.
    """
    if type(configured) is not bool:
        raise ValueError("Missing configuration state.")
    current = tuple(observations)
    if not configured:
        return current
    logical = _logical_ports(f)
    models = {d.name: d.model for d in f.topology.devices}
    if len({d.name.casefold() for d in current}) != len(current):
        raise ValueError("Duplicate workspace device.")
    projected = []
    for device in current:
        if device.backend_managed:
            if device.name in logical:
                raise ValueError("Managed device shadows a mail device.")
            projected.append(device)
            continue
        ports = device.ports
        wanted = logical.get(device.name)
        if (
            wanted is None
            or models[device.name] != device.model
            or any(not port or port.strip() != port for port in ports)
            or len({port.casefold() for port in ports}) != len(ports)
            or {port for port in ports if "." in port} != wanted.keys()
            or not set(wanted.values()).issubset(ports)
        ):
            raise ValueError("Unexpected mail device, parent or subinterface census.")
        physical = [port for port in ports if port not in wanted]
        projected.append(
            device.model_copy(update={"ports": physical}) if wanted else device
        )
    return tuple(projected)
