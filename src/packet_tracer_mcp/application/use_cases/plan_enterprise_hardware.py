"""Plan enterprise hardware using a supplied catalog or deferred evidence source.

The composition retains both sets of candidates so that callers can inspect
the evidence used in selection. HardwarePlanner owns the selection rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...domain.enterprise.models.capabilities import DeviceCapabilities
from ...domain.enterprise.models.enterprise_plan import EnterprisePlan
from ...domain.enterprise.models.hardware import HardwareCandidate, HardwarePlan
from ...domain.enterprise.services.hardware_planner import (
    HardwarePlanner,
    HardwarePlanningPolicy,
)
from ...domain.models.plans import TopologyPlan
from ..ports.enterprise_catalog import (
    CapabilitySnapshotReader,
    EnterpriseCatalogFactory,
    EnterpriseHardwareCatalog,
)


@dataclass(frozen=True)
class EnterpriseHardwareComposition:
    """El plan y la evidencia con la que se decidio, juntos.

    Los candidatos viajan con el resultado porque el criterio de cierre de
    TD-HARDWARE-001 habla de la evidencia *usada por* el resolver. Devolver solo
    el plan haria que esa evidencia fuera irrecuperable justo cuando hay que
    registrarla.
    """

    plan: HardwarePlan
    switch_candidates: list[HardwareCandidate] = field(default_factory=list)
    router_candidates: list[HardwareCandidate] = field(default_factory=list)
    packet_tracer_version: str | None = None


def resolve_topology_capabilities(
    topology: TopologyPlan,
    catalog: EnterpriseHardwareCatalog,
    packet_tracer_version: str | None,
) -> tuple[dict[str, DeviceCapabilities], list[str]]:
    """Read each model once. Retain an unknown row on missing or conflicting identity."""
    categories = {device.model: device.category for device in topology.devices}
    profiles: dict[str, DeviceCapabilities] = {}
    issues: list[str] = []
    for model, category in sorted(categories.items()):
        profile = catalog.capabilities_for(model, packet_tracer_version)
        if profile is None or profile.model != model or profile.category != category:
            issues.append(f"Capability catalog identity unavailable for {model}.")
            profile = DeviceCapabilities(model=model, category=category)
        profiles[model] = profile
    return profiles, issues


def plan_enterprise_hardware(
    catalog_factory: EnterpriseCatalogFactory,
    /,
    enterprise_plan: EnterprisePlan,
    *,
    packet_tracer_version: str | None = None,
    policy: HardwarePlanningPolicy | None = None,
    capability_store: CapabilitySnapshotReader | None = None,
    capability_catalog: EnterpriseHardwareCatalog | None = None,
) -> EnterpriseHardwareComposition:
    """Compone evidencia de capacidad y planificacion fisica en un HardwarePlan."""
    catalog = capability_catalog
    if catalog is None:
        catalog = catalog_factory(
            packet_tracer_version,
            capability_store=capability_store,
        )
    switch_candidates = catalog.hardware_candidates("switch", packet_tracer_version)
    router_candidates = catalog.hardware_candidates("router", packet_tracer_version)
    plan = HardwarePlanner().plan(
        enterprise_plan,
        switch_candidates,
        router_candidates,
        policy or HardwarePlanningPolicy(),
    )
    return EnterpriseHardwareComposition(
        plan=plan,
        switch_candidates=switch_candidates,
        router_candidates=router_candidates,
        packet_tracer_version=packet_tracer_version,
    )
