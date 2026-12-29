"""Composicion offline del producto: intent semantico -> planes compilados.

Puro y sin runtime. No abre un bridge, no toca Packet Tracer y no muta nada.
Existe para que la mitad determinista del producto sea una sola funcion en vez
de una cadena que cada llamador vuelva a ensamblar a mano -- que es exactamente
lo que pasaba: la cadena completa solo existia como `_product_chain()` dentro de
`tests/test_stage3a4_product_composition.py`, y una cadena que solo vive en un
test no es una superficie de producto.

El manifiesto de despliegue es opcional y esa opcionalidad es el punto:

- sin manifiesto -> se compone hasta trafico. Es lo que puede saberse antes de
  desplegar, y es lo que una superficie de inspeccion offline debe poder pedir.
- con manifiesto -> ademas configuracion y plano de control, porque la
  orientacion DCE/DTE la decide el cable y solo se conoce leyendola del
  despliegue.

Sin manifiesto observado el compilador no emite reloj serial en vez de
adivinarlo, y esa decision vive en `configuration_compiler`, no aqui.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...domain.catalog.enterprise_topology import (
    PacketTracerTopologyCatalogAdapter,
)
from ...domain.enterprise.models.capabilities import DeviceCapabilities
from ...domain.enterprise.models.compilation import EnterpriseCompileSummary
from ...domain.enterprise.models.configuration import (
    ConfigurationIssue,
    ConfigurationIssueSeverity,
    ConfigurationPlan,
    ConfigurationPolicy,
)
from ...domain.enterprise.models.control_plane import (
    ControlPlaneCapabilityProfile,
    ControlPlaneIntent,
    ControlPlanePlan,
)
from ...domain.enterprise.models.deployment import DeploymentManifest
from ...domain.enterprise.models.enterprise_plan import EnterprisePlan
from ...domain.enterprise.models.hardware import HardwarePlan
from ...domain.enterprise.models.intent import EnterpriseIntent
from ...domain.enterprise.models.link_performance import TrafficAttributionResult
from ...domain.enterprise.models.service_plan import (
    ServiceCapabilityRecords,
    ServicePlan,
)
from ...domain.enterprise.models.voice_plan import (
    VoiceCapabilityProfile,
    VoiceIntent,
    VoicePlan,
)
from ...domain.enterprise.services.enterprise_designer import EnterpriseDesigner
from ...domain.enterprise.services.hardware_planner import (
    HardwarePlanningPolicy,
    TrunkRequirementProfile,
)
from ...domain.enterprise.services.service_policy import derive_service_policy
from ...domain.enterprise.services.traffic_attribution import (
    attribute_enterprise_traffic,
)
from ...domain.models.plans import TopologyPlan
from ..ports.enterprise_catalog import (
    CapabilitySnapshotReader,
    EnterpriseCatalogFactory,
    EnterpriseHardwareCatalog,
)
from .compile_configuration import compile_enterprise_configuration
from .compile_control_plane import compile_enterprise_control_plane
from .compile_enterprise import compile_enterprise_topology
from .compile_services import compile_enterprise_services
from .compile_voice import compile_enterprise_voice
from .plan_enterprise_hardware import (
    EnterpriseHardwareComposition,
    plan_enterprise_hardware,
    resolve_topology_capabilities,
)


@dataclass(frozen=True)
class EnterpriseReferenceComposition:
    """Lo que se pudo componer, y por que se detuvo si se detuvo."""

    enterprise: EnterprisePlan | None = None
    hardware: EnterpriseHardwareComposition | None = None
    topology: TopologyPlan | None = None
    topology_summary: EnterpriseCompileSummary | None = None
    traffic: TrafficAttributionResult | None = None
    configuration: ConfigurationPlan | None = None
    voice: VoicePlan | None = None
    control_plane: ControlPlanePlan | None = None
    #: E6, composed only when the caller asks for it. The product entry
    #: point does; every pre-existing caller does not, and for them this
    #: stays None and nothing about their composition changes.
    services: ServicePlan | None = None
    #: La resolucion de capacidades con la que se compilo E5, publicada para
    #: que quien aplique use EXACTAMENTE la misma. Resolverla dos veces dejaria
    #: que compilacion y aplicacion discrepen sobre que soporta el build.
    capabilities: dict[str, DeviceCapabilities] = field(default_factory=dict)
    voice_capabilities: dict[str, VoiceCapabilityProfile] = field(default_factory=dict)
    #: The EXACT service capability resolution E6 was compiled with,
    #: published for the same reason as `capabilities`: whoever applies
    #: must use this one, not a second resolution that could disagree.
    service_capabilities: ServiceCapabilityRecords = field(default_factory=dict)
    #: The configuration policy actually used, so a caller can see the
    #: client DNS server that reached E5 rather than infer it.
    configuration_policy: ConfigurationPolicy | None = None
    #: Typed policy issues are retained so the product entry preserves their code.
    service_policy_issues: list[ConfigurationIssue] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    # CP-SCALE stage projections reuse the profiles bound to their parent.
    control_plane_capabilities: dict[str, ControlPlaneCapabilityProfile] = field(
        default_factory=dict
    )

    @property
    def valid(self) -> bool:
        """Compuesto hasta donde se pidio, sin incidencias."""
        return not self.issues

    @property
    def hardware_plan(self) -> HardwarePlan | None:
        """The selected hardware plan, when hardware was planned."""
        return self.hardware.plan if self.hardware is not None else None

    def compact_summary(self) -> dict[str, object]:
        """Return the stable report shape; consumers depend on these keys."""
        return {
            "valid": self.valid,
            "sites": len(self.enterprise.sites) if self.enterprise else 0,
            "devices": len(self.topology.devices) if self.topology else 0,
            "links": len(self.topology.links) if self.topology else 0,
            "workload_endpoints": (
                self.topology_summary.workload_endpoints if self.topology_summary else 0
            ),
            "access_points": (
                self.topology_summary.access_points if self.topology_summary else 0
            ),
            "physical_topology_hash": (
                self.topology.physical_identity_hash if self.topology else ""
            ),
            "configuration_actions": (
                len(self.configuration.actions) if self.configuration else 0
            ),
            "voice_actions": len(self.voice.actions) if self.voice else 0,
            "control_plane_actions": (
                len(self.control_plane.actions) if self.control_plane else 0
            ),
            "issues": list(self.issues),
        }


def compose_enterprise_reference(
    catalog_factory: EnterpriseCatalogFactory,
    /,
    intent: EnterpriseIntent,
    *,
    packet_tracer_version: str | None = None,
    capability_store: CapabilitySnapshotReader | None = None,
    capability_catalog: EnterpriseHardwareCatalog | None = None,
    deployment_manifest: DeploymentManifest | None = None,
    control_plane_intent: ControlPlaneIntent | None = None,
    voice_intent: VoiceIntent | None = None,
    voice_capabilities: dict[str, VoiceCapabilityProfile] | None = None,
    policy: HardwarePlanningPolicy | None = None,
    configuration_policy: ConfigurationPolicy | None = None,
    services: bool = False,
    service_capabilities: ServiceCapabilityRecords | None = None,
) -> EnterpriseReferenceComposition:
    """Compone el producto offline y se detiene en la primera etapa invalida."""
    designed = EnterpriseDesigner().design(intent)
    if not designed.validation.is_valid or designed.plan is None:
        return EnterpriseReferenceComposition(
            issues=[
                f"E4 design: {issue.message}" for issue in designed.validation.errors
            ]
            or ["E4 design produced no plan."]
        )
    enterprise = designed.plan

    # Un solo adapter para toda la composicion: la seleccion de hardware y la
    # autorizacion de E5 tienen que leer la MISMA evidencia, de la misma
    # version exacta. Construir uno por consumidor abre la puerta a que
    # discrepen sin que nadie lo note.
    if capability_catalog is None:
        capability_catalog = catalog_factory(
            packet_tracer_version,
            capability_store=capability_store,
        )
    hardware = plan_enterprise_hardware(
        catalog_factory,
        enterprise,
        packet_tracer_version=packet_tracer_version,
        capability_catalog=capability_catalog,
        policy=policy,
    )
    selected_trunk_profile = (
        policy or HardwarePlanningPolicy()
    ).trunk_requirement_profile

    catalog = PacketTracerTopologyCatalogAdapter()
    compiled = compile_enterprise_topology(
        enterprise,
        hardware.plan,
        catalog.compilation_profile(),
        catalog.cable_for,
    )
    if not compiled.is_valid or compiled.plan is None:
        return EnterpriseReferenceComposition(
            enterprise=enterprise,
            hardware=hardware,
            topology_summary=compiled.summary,
            issues=[f"E5 compile: {issue.message}" for issue in compiled.issues]
            or ["E5 compilation produced no topology."],
        )
    topology = compiled.plan
    # A persisted physical identity can select the previous planning profile.
    # Both profiles use the same planner and compiler. Only an exact complete
    # physical hash match permits reconstruction; explicit policies never fall
    # back. Service composition also checks a physical tie: later scoped
    # hardware evidence cannot silently change a frozen verification contract.
    if (
        policy is None
        and deployment_manifest is not None
        and (
            compiled.plan.physical_identity_hash
            != deployment_manifest.physical_topology_hash
            or services
        )
    ):
        previous_hardware = plan_enterprise_hardware(
            catalog_factory,
            enterprise,
            packet_tracer_version=packet_tracer_version,
            capability_catalog=capability_catalog,
            policy=HardwarePlanningPolicy(
                trunk_requirement_profile=TrunkRequirementProfile.SEGMENT_COUNT_V1
            ),
        )
        previous = compile_enterprise_topology(
            enterprise,
            previous_hardware.plan,
            catalog.compilation_profile(),
            catalog.cable_for,
        )
        if (
            previous.is_valid
            and previous.plan is not None
            and previous.plan.physical_identity_hash
            == deployment_manifest.physical_topology_hash
        ):
            hardware, compiled, topology = previous_hardware, previous, previous.plan
            selected_trunk_profile = TrunkRequirementProfile.SEGMENT_COUNT_V1
    capabilities, catalog_issues = resolve_topology_capabilities(
        topology, capability_catalog, packet_tracer_version
    )
    if catalog_issues:
        return EnterpriseReferenceComposition(
            enterprise=enterprise,
            hardware=hardware,
            topology=topology,
            topology_summary=compiled.summary,
            capabilities=capabilities,
            issues=catalog_issues,
        )

    traffic = attribute_enterprise_traffic(enterprise, topology)
    if not traffic.is_valid:
        return EnterpriseReferenceComposition(
            enterprise=enterprise,
            hardware=hardware,
            topology=topology,
            traffic=traffic,
            topology_summary=compiled.summary,
            capabilities=capabilities,
            issues=[f"traffic: {issue.message}" for issue in traffic.issues],
        )

    if deployment_manifest is None:
        return EnterpriseReferenceComposition(
            enterprise=enterprise,
            hardware=hardware,
            topology=topology,
            traffic=traffic,
            topology_summary=compiled.summary,
            capabilities=capabilities,
        )

    derived_policy = derive_service_policy(
        intent,
        base_policy=configuration_policy,
        enterprise=enterprise,
        topology=topology,
    )
    resolved_policy = derived_policy.policy
    if (
        services
        and configuration_policy is None
        and resolved_policy.delegated_dhcp_segment_ids
        and selected_trunk_profile is TrunkRequirementProfile.SITE_HIERARCHY_V2
    ):
        resolved_policy = resolved_policy.model_copy(
            update={"trunk_verification_mode": "component_configuration"}
        )
    if not derived_policy.is_valid:
        return EnterpriseReferenceComposition(
            enterprise=enterprise,
            hardware=hardware,
            topology=topology,
            traffic=traffic,
            topology_summary=compiled.summary,
            capabilities=capabilities,
            configuration_policy=resolved_policy,
            service_policy_issues=list(derived_policy.issues),
            issues=[
                f"service policy: {item.message}" for item in derived_policy.issues
            ],
        )
    configuration = compile_enterprise_configuration(
        enterprise,
        topology,
        resolved_policy,
        capabilities=capabilities,
        deployment_manifest=deployment_manifest,
        traffic_by_link=traffic.contributions_by_link,
        packet_tracer_version=packet_tracer_version or "",
    )
    if not configuration.is_valid or configuration.plan is None:
        return EnterpriseReferenceComposition(
            enterprise=enterprise,
            hardware=hardware,
            topology=topology,
            traffic=traffic,
            topology_summary=compiled.summary,
            capabilities=capabilities,
            configuration_policy=resolved_policy,
            issues=[
                f"E5 configuration: {issue.message}" for issue in configuration.issues
            ]
            or ["Configuration compilation produced no plan."],
        )

    compiled_services: ServicePlan | None = None
    resolved_service_capabilities: ServiceCapabilityRecords = (
        service_capabilities if service_capabilities is not None else {}
    )
    if services:
        compiled_service_result = compile_enterprise_services(
            enterprise,
            topology,
            configuration.plan,
            capabilities=resolved_service_capabilities,
        )
        if not compiled_service_result.is_valid or compiled_service_result.plan is None:
            return EnterpriseReferenceComposition(
                enterprise=enterprise,
                hardware=hardware,
                topology=topology,
                traffic=traffic,
                topology_summary=compiled.summary,
                capabilities=capabilities,
                service_capabilities=resolved_service_capabilities,
                configuration=configuration.plan,
                configuration_policy=resolved_policy,
                issues=[
                    f"E6 services: {issue.message}"
                    for issue in compiled_service_result.issues
                    if issue.severity is ConfigurationIssueSeverity.ERROR
                ]
                or ["Service compilation produced no plan."],
            )
        compiled_services = compiled_service_result.plan

    compiled_voice: VoicePlan | None = None
    resolved_voice_capabilities = voice_capabilities or {}
    if voice_intent is not None:
        voice = compile_enterprise_voice(
            voice_intent,
            enterprise,
            topology,
            configuration.plan,
            capabilities=resolved_voice_capabilities,
        )
        if not voice.is_valid or voice.plan is None:
            return EnterpriseReferenceComposition(
                enterprise=enterprise,
                hardware=hardware,
                topology=topology,
                topology_summary=compiled.summary,
                traffic=traffic,
                capabilities=capabilities,
                voice_capabilities=resolved_voice_capabilities,
                configuration=configuration.plan,
                configuration_policy=resolved_policy,
                services=compiled_services,
                service_capabilities=resolved_service_capabilities,
                issues=[f"E7 voice: {issue.message}" for issue in voice.issues]
                or ["Voice compilation produced no plan."],
            )
        compiled_voice = voice.plan

    if control_plane_intent is None:
        return EnterpriseReferenceComposition(
            enterprise=enterprise,
            hardware=hardware,
            topology=topology,
            traffic=traffic,
            topology_summary=compiled.summary,
            capabilities=capabilities,
            voice_capabilities=resolved_voice_capabilities,
            configuration=configuration.plan,
            configuration_policy=resolved_policy,
            services=compiled_services,
            service_capabilities=resolved_service_capabilities,
            voice=compiled_voice,
        )

    control_plane = compile_enterprise_control_plane(
        control_plane_intent,
        topology,
        configuration.plan,
        traffic_flows=enterprise.traffic_flows,
    )
    if not control_plane.is_valid or control_plane.plan is None:
        return EnterpriseReferenceComposition(
            enterprise=enterprise,
            hardware=hardware,
            topology=topology,
            traffic=traffic,
            topology_summary=compiled.summary,
            capabilities=capabilities,
            voice_capabilities=resolved_voice_capabilities,
            configuration=configuration.plan,
            configuration_policy=resolved_policy,
            services=compiled_services,
            service_capabilities=resolved_service_capabilities,
            voice=compiled_voice,
            issues=[
                f"E9 control plane: {issue.message}" for issue in control_plane.issues
            ]
            or ["Control-plane compilation produced no plan."],
        )

    return EnterpriseReferenceComposition(
        enterprise=enterprise,
        hardware=hardware,
        topology=topology,
        topology_summary=compiled.summary,
        traffic=traffic,
        capabilities=capabilities,
        voice_capabilities=resolved_voice_capabilities,
        configuration=configuration.plan,
        configuration_policy=resolved_policy,
        services=compiled_services,
        service_capabilities=resolved_service_capabilities,
        voice=compiled_voice,
        control_plane=control_plane.plan,
    )
