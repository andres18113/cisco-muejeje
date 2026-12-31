"""Reglas de validación de cables y enlaces."""

from __future__ import annotations

from ...shared.enums import PortSpeed
from ..catalog.cables import CABLE_TYPES, infer_cable
from ..catalog.devices import get_ports_by_speed, get_valid_ports, resolve_model
from ..models.errors import ErrorCode, PlanError
from ..models.plans import TopologyPlan

MISSING_LINK = "planner.missing_link."

_GIG = PortSpeed.GIGABIT_ETHERNET
_FAST = PortSpeed.FAST_ETHERNET
TEMPLATE_PORT_SPEEDS = {
    ("router", "router"): (_GIG, _GIG),
    ("router", "switch"): (_GIG, _GIG),
    ("router", "cloud"): (_GIG, _FAST),
    ("switch", "pc"): (_FAST, _FAST),
    ("switch", "laptop"): (_FAST, _FAST),
    ("switch", "accesspoint"): (_FAST, _FAST),
    ("switch", "server"): (_FAST, _FAST),
}


def _missing_links(plan: TopologyPlan, used: dict[str, str]) -> list[PlanError]:
    """Recheck only attempted links. Unconnected devices may be intentional."""
    if not plan.metadata:
        return []
    issues = []
    devices = {d.name: d for d in plan.devices}
    wired = {frozenset((link.device_a, link.device_b)) for link in plan.links}
    for peer in plan.devices:
        name = plan.metadata.get(MISSING_LINK + peer.name)
        if not name or name == peer.name or peer.wireless:
            continue
        source = devices.get(name)
        if not source or frozenset((name, peer.name)) in wired:
            continue
        speeds = TEMPLATE_PORT_SPEEDS.get((source.category, peer.category))
        if not speeds:
            continue
        for device, other, speed in (
            (source, peer, speeds[0]),
            (peer, source, speeds[1]),
        ):
            model = resolve_model(device.model)
            if not model or any(
                f"{device.name}:{p.full_name}" not in used
                for p in get_ports_by_speed(model, speed)
            ):
                continue
            issues.append(
                PlanError(
                    code=ErrorCode.INSUFFICIENT_PORTS,
                    device=device.name,
                    message=f"Falta el enlace a {other.name}. No hay puertos {speed.value} libres.",
                    suggestion="Revisar el modelo del equipo o reducir los enlaces solicitados.",
                )
            )
            break
    return issues


def validate_links(plan: TopologyPlan) -> tuple[list[PlanError], list[PlanError]]:
    """Valida enlaces. Retorna (errors, warnings)."""
    errors: list[PlanError] = []
    warnings: list[PlanError] = []
    port_usage: dict[str, str] = {}

    for link in plan.links:
        desc = f"{link.device_a}:{link.port_a} ↔ {link.device_b}:{link.port_b}"

        dev_a = plan.device_by_name(link.device_a)
        dev_b = plan.device_by_name(link.device_b)

        if dev_a is None:
            errors.append(
                PlanError(
                    code=ErrorCode.DEVICE_NOT_FOUND,
                    device=link.device_a,
                    message=f"Link referencia dispositivo inexistente '{link.device_a}'.",
                )
            )
            continue
        if dev_b is None:
            errors.append(
                PlanError(
                    code=ErrorCode.DEVICE_NOT_FOUND,
                    device=link.device_b,
                    message=f"Link referencia dispositivo inexistente '{link.device_b}'.",
                )
            )
            continue

        # Puertos válidos
        _check_port(errors, dev_a.name, dev_a.model, link.port_a)
        _check_port(errors, dev_b.name, dev_b.model, link.port_b)

        # Puertos duplicados
        for key, label in [
            (f"{link.device_a}:{link.port_a}", desc),
            (f"{link.device_b}:{link.port_b}", desc),
        ]:
            if key in port_usage:
                errors.append(
                    PlanError(
                        code=ErrorCode.PORT_ALREADY_USED,
                        device=key.split(":")[0],
                        message=f"Puerto {key} ya en uso por {port_usage[key]}.",
                        suggestion="Usar otro puerto disponible o agregar un switch.",
                    )
                )
            else:
                port_usage[key] = label

        # Cable válido
        if link.cable not in CABLE_TYPES:
            errors.append(
                PlanError(
                    code=ErrorCode.INVALID_CABLE_TYPE,
                    message=f"Tipo de cable '{link.cable}' desconocido en {desc}.",
                    suggestion=f"Cables válidos: {list(CABLE_TYPES.keys())}",
                )
            )

        # Sugerir cable correcto
        expected = infer_cable(dev_a.category, dev_b.category)
        if link.cable != expected:
            warnings.append(
                PlanError(
                    code=ErrorCode.INVALID_CABLE_TYPE,
                    message=f"Cable '{link.cable}' en {desc} podría no ser correcto.",
                    suggestion=f"Cable sugerido: '{expected}'",
                )
            )

    warnings.extend(_missing_links(plan, port_usage))
    return errors, warnings


def _check_port(errors: list[PlanError], dev_name: str, model_name: str, port: str):
    """Verifica que un puerto exista en el modelo."""
    valid = get_valid_ports(model_name)
    if valid and port not in valid:
        errors.append(
            PlanError(
                code=ErrorCode.INVALID_PORT,
                device=dev_name,
                message=f"Puerto '{port}' no existe en modelo {model_name}.",
                suggestion=f"Puertos válidos: {sorted(valid)}",
            )
        )
