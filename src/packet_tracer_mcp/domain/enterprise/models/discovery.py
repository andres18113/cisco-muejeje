"""Contratos E3.5 para descubrimiento de capacidades de Packet Tracer.

Estos modelos describen observaciones y resultados; no importan el bridge ni
asumen que una observación parcial prueba una capacidad lógica.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import Enum, StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag

from .capabilities import CapabilityStatus, EvidenceSource

PROBE_SCHEMA_VERSION = 2
SNAPSHOT_SCHEMA_VERSION = 2


def semantic_fingerprint(payload: object) -> str:
    """Hash semantico: estable, ordenado y libre de datos de sesion."""
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def semantic_inventory_fingerprint(items: list[object]) -> str:
    """Fingerprint de inventario independiente del orden de enumeracion runtime."""
    normalized = [_canonical_inventory_value(item) for item in items]
    ordered = sorted(
        normalized,
        key=lambda item: json.dumps(
            item, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ),
    )
    return semantic_fingerprint({"inventory": ordered})


def _canonical_inventory_value(value: object) -> object:
    if isinstance(value, dict):
        return {
            str(key): _canonical_inventory_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (list, tuple, set)):
        normalized = [_canonical_inventory_value(item) for item in value]
        return sorted(
            normalized,
            key=lambda item: json.dumps(
                item, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ),
        )
    return value


class DiscoverySource(StrEnum):
    """Identify how a runtime observation was acquired."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    RUNTIME_ENUMERATION = "runtime_enumeration"
    CONTROLLED_CREATE_PROBE = "controlled_create_probe"
    OBSERVED_SEED = "observed_seed"


class CapabilityBackend(StrEnum):
    """Backend que produjo la evidencia; no todos los laboratorios son PT."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    PACKET_TRACER = "packet_tracer"
    CML = "cml"
    EVE_NG = "eve_ng"
    GNS3 = "gns3"
    IOS_XE = "ios_xe"


class ModelIdentityStatus(StrEnum):
    """Report whether runtime and catalog identities agree."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    CATALOG_MATCHED = "catalog_matched"
    RUNTIME_ONLY = "runtime_only"
    CATALOG_ONLY = "catalog_only"
    UNRESOLVED_IDENTITY = "unresolved_identity"


class ProbeLevel(StrEnum):
    """Distinguish inventory discovery from physical and logical probes."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    DISCOVERY = "discovery"
    PHYSICAL = "physical"
    LOGICAL = "logical"


class DetailLevel(StrEnum):
    """Select the detail returned in a discovery report."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    COMPACT = "compact"
    NORMAL = "normal"
    DEBUG = "debug"


class ProbeExecutionStatus(StrEnum):
    """Record the outcome of executing a capability probe."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    VERIFIED = "verified"
    VERIFY_FAILED = "verify_failed"
    EXECUTION_ERROR = "execution_error"
    TIMEOUT = "timeout"
    BRIDGE_ERROR = "bridge_error"
    PACKET_TRACER_ERROR = "packet_tracer_error"
    SKIPPED = "skipped"
    PREREQUISITE_MISSING = "prerequisite_missing"


class ProbeSafety(StrEnum):
    """Classify the changes a probe may make to its target."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    SAFE = "safe"
    MUTATING = "mutating"
    DESTRUCTIVE_TO_PROBE_DEVICE = "destructive_to_probe_device"


class ProbeCost(StrEnum):
    """Describe relative probe execution cost."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    CHEAP = "cheap"
    NORMAL = "normal"
    EXPENSIVE = "expensive"


class CleanupStatus(StrEnum):
    """Record whether the session required and completed cleanup."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    CLEAN = "clean"
    DIRTY_SESSION = "dirty_session"
    NOT_REQUIRED = "not_required"


class Layer3ProbeStrategy(StrEnum):
    """Cómo alcanza un modelo una dirección IPv4 propia.

    Un switch L2 y un multilayer soportan ambos VLANs, así que la estrategia no
    puede deducirse de `supports_vlan`: se declara por modelo.
    """

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    ROUTED_PHYSICAL_INTERFACE = "routed_physical_interface"
    SVI = "svi"
    NONE = "none"


class MultilayerDimension(StrEnum):
    """Propiedades que un cierre multilayer debe poder distinguir."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    SVI_CONFIGURATION = "svi_configuration"
    SVI_ADDRESS_READBACK = "svi_address_readback"
    SVI_ADMIN_STATE = "svi_admin_state"
    SVI_OPERATIONAL_STATE = "svi_operational_state"
    IP_ROUTING = "ip_routing"
    ENDPOINT_GATEWAY = "endpoint_gateway"
    INTERVLAN_FORWARDING = "intervlan_forwarding"


class BackendVersionProvenance(StrEnum):
    """Cómo se supo la versión del backend que produjo una evidencia.

    El file-bridge no expone hoy una versión verificable, así que una snapshot
    puede quedar sin versión. Eso no la invalida dentro de su propia sesión,
    pero dos versiones distintas de Packet Tracer producirían snapshots
    indistinguibles, de modo que no puede reutilizarse entre sesiones.
    """

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    DIRECTLY_OBSERVED = "directly_observed"
    DECLARED_ENVIRONMENT = "declared_environment"
    UNKNOWN = "unknown"


_INVENTORY_PARTS = 2


def encode_inventory_observation(
    semantic_fingerprint_value: str,
    backend_managed: list[str],
) -> str:
    """Huella de inventario con la parte backend-managed separada.

    Packet Tracer materializa objetos por su cuenta (hoy, el Power Distribution
    Device) y los conserva después de que el probe borre los suyos. Contarlos
    junto al resto hacía imposible restaurar; ignorarlos del todo escondía que
    un objeto preexistente del usuario hubiera desaparecido. Se guardan aparte
    para poder exigir cosas distintas de cada mitad.
    """
    ordered = ";".join(sorted(set(backend_managed)))
    return f"{semantic_fingerprint_value}|{ordered}"


def decode_inventory_observation(value: str) -> tuple[str, frozenset[str]]:
    """Devuelve (huella semántica, identidades backend-managed)."""
    if not value:
        return "", frozenset()
    parts = value.split("|", 1)
    if len(parts) != _INVENTORY_PARTS:
        # Huella heredada, sin mitad backend-managed.
        return value, frozenset()
    semantic, managed = parts
    return semantic, frozenset(item for item in managed.split(";") if item)


def inventory_restoration_matches(initial: str, final: str) -> bool:
    """La mitad semántica debe coincidir; la backend-managed sólo puede crecer.

    Un objeto backend-managed nuevo es una consecuencia de la sesión que el
    probe no puede revertir, y no invalida la restauración. La desaparición o
    el cambio de uno preexistente sí: nadie autorizó tocarlo.
    """
    initial_semantic, initial_managed = decode_inventory_observation(initial)
    final_semantic, final_managed = decode_inventory_observation(final)
    if initial_semantic != final_semantic:
        return False
    return initial_managed <= final_managed


class InventoryRestoration(StrEnum):
    """Clasificación explícita de `inventory_restored` frente a la mutación.

    El booleano opcional almacenado no distingue "no había nada que
    restaurar" de "no se pudo medir". Esa diferencia decide si una sesión
    puede reutilizarse, así que se expone como un valor propio en vez de
    dejarla implícita en un `None`.
    """

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    RESTORED = "restored"
    NOT_RESTORED = "not_restored"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"


def classify_inventory_restoration(
    inventory_restored: bool | None,
    *,
    mutated: bool,
) -> InventoryRestoration:
    """Deriva la clasificación; nunca convierte `None` en restauración."""
    if inventory_restored is True:
        return InventoryRestoration.RESTORED
    if inventory_restored is False:
        return InventoryRestoration.NOT_RESTORED
    return (
        InventoryRestoration.UNKNOWN if mutated else InventoryRestoration.NOT_APPLICABLE
    )


# Sólo una restauración probada, o la ausencia de algo que restaurar, permiten
# reutilizar. UNKNOWN bloquea: una sesión mutada sin restauración observada no
# es una sesión limpia.
_REUSABLE_RESTORATIONS = frozenset(
    {
        InventoryRestoration.RESTORED,
        InventoryRestoration.NOT_APPLICABLE,
    }
)


class ProbeIsolationLevel(StrEnum):
    """Specify which runtime resources the next probe may reuse."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    SHARED_DEVICE = "shared_device"
    RESET_REQUIRED = "reset_required"
    FRESH_DEVICE_REQUIRED = "fresh_device_required"
    FRESH_SESSION_REQUIRED = "fresh_session_required"


class LivePathIdentitySemantics(StrEnum):
    """Lexical path rules carried by persisted LIVE evidence."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    WINDOWS = "windows"
    POSIX = "posix"


class ActiveWorkspaceIdentityMethod(StrEnum):
    """Legacy source retained only to deserialize historical evidence."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    SCRIPT_MODULE_SELF_COMMAND_LINE = "script_module_self_command_line"


class ActiveWorkspaceBindingEvidence(BaseModel):
    """Legacy, non-authoritative Script Module launch metadata."""

    method: ActiveWorkspaceIdentityMethod
    pre_qualification_path: str | None = None
    post_integrity_path: str | None = None
    pre_qualification_instance_id: str | None = None
    post_integrity_instance_id: str | None = None
    pre_qualification_module_id: str | None = None
    post_integrity_module_id: str | None = None
    pre_qualification_module_name: str | None = None
    post_integrity_module_name: str | None = None


class ProbeEnvironment(BaseModel):
    """Hechos estables que pueden cambiar la validez de una observacion."""

    backend: CapabilityBackend = CapabilityBackend.PACKET_TRACER
    backend_version: str = ""
    transport_channel: str = ""
    extension_version: str = ""
    platform: str = ""
    capability_snapshot_version: str = str(SNAPSHOT_SCHEMA_VERSION)
    runtime_mode: str = ""
    relevant_facts: dict[str, str] = Field(default_factory=dict)

    def semantic_fingerprint(self) -> str:
        """Hash the environment facts that determine observation validity."""
        return semantic_fingerprint(self.model_dump(mode="json"))


class LiveSessionSafetyMode(StrEnum):
    """Identify the workspace protection contract governing a session."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    GUARDED_PTS_COPY = "guarded_pts_copy"
    EPHEMERAL_UNTITLED_WORKSPACE = "ephemeral_untitled_workspace"


class LiveSessionSafetyEvidence(BaseModel):
    """Auditable outer-session admission evidence for one LIVE mutation."""

    path_identity_semantics: LivePathIdentitySemantics | None = None
    canonical_path: str | None = None
    canonical_pre_run_sha256: str | None = None
    canonical_observed_post_run_sha256: str | None = None
    canonical_verified_sha256: str | None = None
    disposable_path: str | None = None
    disposable_pre_run_sha256: str | None = None
    disposable_post_run_sha256: str | None = None
    # Retained for historical snapshot compatibility. Packet Tracer does not
    # expose the active Script Module .pts path through getCommandLineArg().
    active_workspace_binding: ActiveWorkspaceBindingEvidence | None = None
    unexpected_canonical_modification: bool | None = None
    disposable_modified: bool | None = None
    restoration_attempted: bool = False
    restoration_verified: bool | None = None
    runtime_healthy: bool | None = None
    crash_detected: bool | None = None
    integrity_verified: bool = False
    session_reusable: bool = False
    positive_claim_allowed: bool = False
    failure_reasons: list[str] = Field(default_factory=list)

    @property
    def mode(self) -> LiveSessionSafetyMode:
        """Identify the original guarded-copy evidence format."""
        return LiveSessionSafetyMode.GUARDED_PTS_COPY


class EphemeralUntitledWorkspaceSafetyEvidence(BaseModel):
    """Record the facts required to admit an ephemeral workspace."""

    model_config = ConfigDict(strict=True)

    mode: LiveSessionSafetyMode = LiveSessionSafetyMode.EPHEMERAL_UNTITLED_WORKSPACE
    initial_device_count: int | None = None
    final_device_count: int | None = None
    initial_link_count: int | None = None
    final_link_count: int | None = None
    initial_saved_filename: str | None = None
    final_saved_filename: str | None = None
    authorized_file_operations: tuple[str, ...] | None = None
    attempted_file_operations: tuple[str, ...] | None = None
    denied_file_operations: tuple[str, ...] | None = None
    invoked_file_operations: tuple[str, ...] | None = None
    completed_file_operations: tuple[str, ...] | None = None
    indeterminate_file_operations: tuple[str, ...] | None = None
    initial_inventory_fingerprint: str = ""
    final_inventory_fingerprint: str = ""
    fixture_removed: bool | None = None
    initial_realtime: bool | None = None
    final_realtime: bool | None = None
    packet_tracer_pids_before: tuple[int, ...] | None = None
    packet_tracer_pids_after: tuple[int, ...] | None = None
    bridge_healthy_before: bool | None = None
    bridge_healthy_after: bool | None = None
    mailbox_entries_before: tuple[str, ...] | None = None
    mailbox_entries_after: tuple[str, ...] | None = None
    source_branch_before: str = ""
    source_branch_after: str = ""
    source_head_before: str = ""
    source_head_after: str = ""
    source_tree_before: str = ""
    source_tree_after: str = ""
    worktree_clean_before: bool | None = None
    worktree_clean_after: bool | None = None
    runtime_healthy: bool | None = None
    crash_detected: bool | None = None
    integrity_verified: bool = False
    session_reusable: bool = False
    positive_claim_allowed: bool = False
    failure_reasons: list[str] = Field(default_factory=list)


def _live_session_safety_discriminator(value: object) -> str | None:
    if isinstance(value, EphemeralUntitledWorkspaceSafetyEvidence):
        return "ephemeral"
    if isinstance(value, LiveSessionSafetyEvidence):
        return "guarded"
    if isinstance(value, dict):
        mode = value.get("mode")
        if (
            isinstance(mode, str)
            and mode == LiveSessionSafetyMode.EPHEMERAL_UNTITLED_WORKSPACE.value
        ):
            return "ephemeral"
        if "mode" not in value:
            return "guarded"
    return None


LiveSessionSafetyAdmissionEvidence = Annotated[
    Annotated[EphemeralUntitledWorkspaceSafetyEvidence, Tag("ephemeral")]
    | Annotated[LiveSessionSafetyEvidence, Tag("guarded")],
    Discriminator(_live_session_safety_discriminator),
]


class ProbeContext(BaseModel):
    """Proveniencia y condiciones de confianza de un resultado de probe."""

    probe_id: str
    probe_version: str = "1"
    backend: CapabilityBackend = CapabilityBackend.PACKET_TRACER
    backend_version: str = ""
    device_model: str
    environment_fingerprint: str = ""
    initial_inventory_hash: str = ""
    final_inventory_hash: str = ""
    inventory_restored: bool | None = None
    isolation_level: ProbeIsolationLevel = ProbeIsolationLevel.SHARED_DEVICE
    mutations: list[str] = Field(default_factory=list)
    cleanup_status: CleanupStatus = CleanupStatus.NOT_REQUIRED
    result_status: CapabilityStatus = CapabilityStatus.UNKNOWN
    execution_status: ProbeExecutionStatus = ProbeExecutionStatus.SKIPPED
    probe_fingerprint: str = ""
    live_session_safety: LiveSessionSafetyAdmissionEvidence | None = None

    @property
    def restoration(self) -> InventoryRestoration:
        """Classify restoration in light of the recorded mutations."""
        return classify_inventory_restoration(
            self.inventory_restored,
            mutated=bool(self.mutations),
        )

    @property
    def reusable(self) -> bool:
        """Require acceptable cleanup, restoration and session admission."""
        live_safety_valid = True
        if self.live_session_safety is not None:
            # Local import avoids a model/rule import cycle while keeping the
            # actual admission policy out of this passive model module.
            from ..rules.live_session_safety import (
                validate_live_session_positive_admission,
            )

            live_safety_valid = validate_live_session_positive_admission(
                self.live_session_safety,
            ).is_valid
        return (
            self.cleanup_status is not CleanupStatus.DIRTY_SESSION
            and self.restoration in _REUSABLE_RESTORATIONS
            and live_safety_valid
        )


class DeviceInitializationState(StrEnum):
    """Report the latest observed readiness state of a probe device."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    CREATED = "created"
    CONFIGURATION_READY = "configuration_ready"
    OPERATIONAL_READY = "operational_ready"
    NOT_FOUND = "not_found"
    TIMEOUT = "timeout"


class CapabilityVerificationMethod(StrEnum):
    """Identify the observation supporting a capability decision."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    DIRECT_RUNTIME_API = "direct_runtime_api"
    CLI_PLUS_READBACK = "cli_plus_readback"
    OBJECT_STATE = "object_state"
    SIMULATION_TRACE = "simulation_trace"
    MANUAL_VERIFIED = "manual_verified"
    UNOBSERVABLE = "unobservable"


class DeviceInitializationResult(BaseModel):
    """Retain readiness evidence for a device initialization attempt."""

    state: DeviceInitializationState = DeviceInitializationState.CREATED
    attempts: int = 0
    elapsed_ms: int = 0
    power: bool | None = None
    command_prompt: bool = False
    terminal_available: bool = False
    terminal_kind: str = "unavailable"
    booting: bool | None = None
    configuration_channel: bool = False
    components_seen: list[str] = Field(default_factory=list)
    failure_reason: str = ""


class RuntimePortDescriptor(BaseModel):
    """Describe one port reported by the runtime."""

    name: str
    interface_type: str = ""
    speed: str = ""
    slot: str = ""
    module: str | None = None
    physical: bool = True
    logical: bool = False
    # `getPower()` and `isPowerOn()` are separate observations on PT's port
    # object.  Neither is powered-device delivery: a fresh, unlinked 3560 port
    # reports both as true.  Keep the dimensions separate and leave delivery
    # unobserved until a governed powered-device control exists.
    power_admin_enabled: bool | None = None
    power_runtime_on: bool | None = None
    power_delivery_active: bool | None = None
    power_observation_complete: bool = False
    poe_status: CapabilityStatus = CapabilityStatus.UNKNOWN
    access_capable: CapabilityStatus = CapabilityStatus.UNKNOWN
    uplink_capable: CapabilityStatus = CapabilityStatus.UNKNOWN
    evidence_source: EvidenceSource = EvidenceSource.PACKET_TRACER_RUNTIME


class RuntimeModuleDescriptor(BaseModel):
    """Describe one module reported by the runtime."""

    name: str
    slot: str | None = None
    installed: bool = False
    resulting_ports: list[RuntimePortDescriptor] = Field(default_factory=list)
    evidence_source: EvidenceSource = EvidenceSource.PACKET_TRACER_RUNTIME
    # Packet Tracer devuelve un código numérico de slot, no un tipo nombrado.
    slot_type_code: str = ""
    port_count: int = 0
    # El getter de nombre existe y responde, pero devuelve "None" incluso para
    # un módulo que expone puertos. Enumerar un slot y nombrar lo que contiene
    # son observaciones distintas y se registran por separado.
    identity_observable: bool = False


class DeviceIdentity(BaseModel):
    """Associate runtime identifiers with a catalog identity when known."""

    canonical_id: str | None = None
    runtime_id: str | None = None
    display_name: str = ""
    aliases: list[str] = Field(default_factory=list)
    category: str | None = None
    packet_tracer_version: str | None = None
    status: ModelIdentityStatus = ModelIdentityStatus.UNRESOLVED_IDENTITY


class RuntimeDeviceDescriptor(BaseModel):
    """Collect the identity and capabilities of an observed device."""

    identity: DeviceIdentity
    discovery_source: DiscoverySource
    ports: list[RuntimePortDescriptor] = Field(default_factory=list)
    modules: list[RuntimeModuleDescriptor] = Field(default_factory=list)
    observed: bool = False
    warnings: list[str] = Field(default_factory=list)


class RuntimeDeviceObservation(BaseModel):
    """Respuesta estructurada del runtime para un dispositivo temporal."""

    found: bool = False
    runtime_id: str | None = None
    display_name: str = ""
    category: str | None = None
    ports: list[RuntimePortDescriptor] = Field(default_factory=list)
    modules: list[RuntimeModuleDescriptor] = Field(default_factory=list)
    initialization: DeviceInitializationResult | None = None
    error: str = ""


class CapabilityProbeResult(BaseModel):
    """Associate one capability result with its context and evidence."""

    probe_id: str
    model: str
    capability: str
    status: CapabilityStatus = CapabilityStatus.UNKNOWN
    execution_status: ProbeExecutionStatus
    evidence_source: EvidenceSource
    configured: bool = False
    verified: bool = False
    observed_value: int | None = None
    raw_summary: str = ""
    failure_reason: str = ""
    duration_ms: int = 0
    packet_tracer_version: str | None = None
    verification_method: CapabilityVerificationMethod | None = None
    context: ProbeContext | None = None
    # Un probe compuesto observa varias propiedades en una sola construcción.
    # Colapsarlas en el status perdería exactamente lo que hay que distinguir:
    # una SVI configurada pero sin line protocol no es lo mismo que una SVI
    # ausente, ni que un forwarding que falla.
    dimensions: dict[str, str] = Field(default_factory=dict)

    def evidence(self):
        """Convierte sólo resultados verificados en evidencia reusable."""
        from .capabilities import CapabilityEvidence

        if self.execution_status is not ProbeExecutionStatus.VERIFIED:
            return None
        poe_safety_missing = (
            self.capability == "supports_poe"
            and self.status is not CapabilityStatus.UNKNOWN
            and (self.context is None or self.context.live_session_safety is None)
        )
        if self.context is not None and not self.context.reusable:
            return None
        if poe_safety_missing:
            # Preserve the diagnostic observation while ensuring a decided
            # pre-hardening result cannot escape as positive evidence.
            return CapabilityEvidence(
                capability=self.capability,
                status=CapabilityStatus.UNKNOWN,
                source=self.evidence_source,
                source_detail=self.probe_id,
                packet_tracer_version=self.packet_tracer_version,
                verified=False,
                observed_value=None,
                notes=(
                    f"{self.raw_summary} Claim capped at UNKNOWN: LIVE session "
                    "safety evidence is absent."
                ).strip(),
                dimensions={},
            )
        return CapabilityEvidence(
            capability=self.capability,
            status=self.status,
            source=self.evidence_source,
            source_detail=self.probe_id,
            packet_tracer_version=self.packet_tracer_version,
            verified=self.verified,
            observed_value=self.observed_value,
            notes=self.raw_summary,
            dimensions=dict(self.dimensions),
        )


class ProbeDefinition(BaseModel):
    """Specify prerequisites, isolation and safety for a capability probe."""

    id: str
    probe_version: str = "1"
    capability: str
    supported_categories: list[str] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    safety: ProbeSafety = ProbeSafety.SAFE
    requires_power_cycle: bool = False
    requires_fresh_device: bool = False
    isolation_level: ProbeIsolationLevel | None = None
    cost: ProbeCost = ProbeCost.CHEAP

    @property
    def effective_isolation_level(self) -> ProbeIsolationLevel:
        """Migra flags E3.5 sin convertirlos en una segunda fuente de verdad."""
        if self.isolation_level is not None:
            return self.isolation_level
        if self.requires_fresh_device:
            return ProbeIsolationLevel.FRESH_DEVICE_REQUIRED
        if self.requires_power_cycle:
            return ProbeIsolationLevel.RESET_REQUIRED
        return ProbeIsolationLevel.SHARED_DEVICE

    def semantic_fingerprint(
        self,
        model: str,
        relevant_inputs: dict[str, object] | None = None,
    ) -> str:
        """Hash the probe definition and its relevant inputs for one model."""
        return semantic_fingerprint(
            {
                "probe_id": self.id,
                "probe_version": self.probe_version,
                "capability": self.capability,
                "target_model": model,
                "supported_categories": sorted(self.supported_categories),
                "prerequisites": sorted(self.prerequisites),
                "safety": self.safety.value,
                "isolation_level": self.effective_isolation_level.value,
                "cost": self.cost.value,
                "relevant_inputs": relevant_inputs or {},
            }
        )


class ProbeRequest(BaseModel):
    """Select the devices and capabilities to inspect."""

    models: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    probe_level: ProbeLevel = ProbeLevel.PHYSICAL
    detail_level: DetailLevel = DetailLevel.COMPACT
    force: bool = False
    packet_tracer_version: str | None = None


class ProbeSession(BaseModel):
    """Retain the identity, mutations and cleanup of one probe session."""

    session_id: str
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    packet_tracer_version: str | None = None
    created_devices: list[str] = Field(default_factory=list)
    mutations: list[str] = Field(default_factory=list)
    cleanup_status: CleanupStatus = CleanupStatus.NOT_REQUIRED
    warnings: list[str] = Field(default_factory=list)


class ProbeSessionResult(BaseModel):
    """Collect runtime observations, results and cleanup records."""

    session: ProbeSession
    devices: list[RuntimeDeviceDescriptor] = Field(default_factory=list)
    results: list[CapabilityProbeResult] = Field(default_factory=list)
    cleanup_deleted: list[str] = Field(default_factory=list)
    cleanup_failed: list[str] = Field(default_factory=list)

    def compact_summary(self) -> dict[str, int | str | list[str]]:
        """Count models, outcomes and execution failures in the session."""
        statuses = {status.value: 0 for status in CapabilityStatus}
        for result in self.results:
            statuses[result.status.value] += 1
        return {
            "probe_session_id": self.session.session_id,
            "models": len(self.devices),
            "capabilities_checked": len(self.results),
            **statuses,
            "errors": sum(
                result.execution_status
                not in {ProbeExecutionStatus.VERIFIED, ProbeExecutionStatus.SKIPPED}
                for result in self.results
            ),
            "cleanup_status": self.session.cleanup_status.value,
            "cleanup_failed": self.cleanup_failed,
        }


class CapabilitySnapshot(BaseModel):
    """Bind session evidence to backend and inventory provenance."""

    schema_version: int = SNAPSHOT_SCHEMA_VERSION
    probe_schema_version: int = PROBE_SCHEMA_VERSION
    packet_tracer_version: str | None = None
    backend_version_provenance: BackendVersionProvenance = (
        BackendVersionProvenance.UNKNOWN
    )
    backend: CapabilityBackend = CapabilityBackend.PACKET_TRACER
    environment_fingerprint: str = ""
    probe_fingerprints: dict[str, str] = Field(default_factory=dict)
    initial_inventory_hash: str = ""
    final_inventory_hash: str = ""
    inventory_restored: bool | None = None
    session: ProbeSessionResult

    @property
    def restoration(self) -> InventoryRestoration:
        """Classify inventory restoration for this session."""
        return classify_inventory_restoration(
            self.inventory_restored,
            mutated=bool(self.session.session.mutations),
        )

    @property
    def reusable(self) -> bool:
        """Require safe restoration and reusable evidence for every result."""
        return (
            self.session.session.cleanup_status is not CleanupStatus.DIRTY_SESSION
            and self.restoration in _REUSABLE_RESTORATIONS
            and all(
                result.context is None or result.context.reusable
                for result in self.session.results
            )
        )

    def stable_hash(self) -> str:
        """Hash the evidence after normalizing session-specific values."""
        payload = self.model_dump(mode="json")
        session = payload["session"]["session"]
        session["started_at"] = ""
        session["session_id"] = ""
        session["created_devices"] = ["<probe>" for _ in session["created_devices"]]
        payload["session"]["cleanup_deleted"] = [
            "<probe>" for _ in payload["session"]["cleanup_deleted"]
        ]
        payload["session"]["cleanup_failed"] = [
            "<probe>" for _ in payload["session"]["cleanup_failed"]
        ]
        # This optional extension keeps the legacy schema contract.  Omit only
        # an absent value so historical hashes survive load/re-serialization.
        for result in payload["session"]["results"]:
            context = result.get("context")
            if context is not None and context.get("live_session_safety") is None:
                context.pop("live_session_safety", None)
            elif context is not None:
                safety = context["live_session_safety"]
                # Exact paths remain persisted for audit, but are per-run
                # coordinates rather than semantic capability inputs.
                if "canonical_path" in safety:
                    safety["canonical_path"] = "<canonical.pts>"
                    safety["disposable_path"] = "<disposable.pts>"
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def compact_summary(self) -> dict[str, int | str | list[str]]:
        """Add version and identity to the session summary."""
        summary = self.session.compact_summary()
        summary["packet_tracer_version"] = self.packet_tracer_version or "unknown"
        summary["snapshot_hash"] = self.stable_hash()
        return summary

    def blocking_unknowns(self) -> dict[str, list[str]]:
        """Group unresolved model, PoE and layer 3 capabilities."""
        blocking = {"poe": [], "layer3": [], "model_identity": []}
        for device in self.session.devices:
            identity = device.identity
            model = (
                identity.canonical_id or identity.runtime_id or identity.display_name
            )
            if identity.status is ModelIdentityStatus.UNRESOLVED_IDENTITY:
                blocking["model_identity"].append(model)
        for result in self.session.results:
            if result.status is not CapabilityStatus.UNKNOWN:
                continue
            if result.capability in {"supports_poe", "layer3"}:
                key = "poe" if result.capability == "supports_poe" else "layer3"
                if result.model not in blocking[key]:
                    blocking[key].append(result.model)
        return {key: value for key, value in blocking.items() if value}


class SnapshotDiff(BaseModel):
    """List inventory and capability changes between two snapshots."""

    models_added: list[str] = Field(default_factory=list)
    models_removed: list[str] = Field(default_factory=list)
    ports_changed: list[str] = Field(default_factory=list)
    capabilities_changed: list[str] = Field(default_factory=list)
    modules_changed: list[str] = Field(default_factory=list)


class CapabilityConflict(BaseModel):
    """Record competing sources and the selected evidence."""

    model: str
    capability: str
    winner: EvidenceSource
    evidence_sources: list[EvidenceSource] = Field(default_factory=list)
    message: str


class CatalogGapReport(BaseModel):
    """Group unmatched identities and missing capability evidence."""

    known: list[str] = Field(default_factory=list)
    runtime_only: list[str] = Field(default_factory=list)
    catalog_only: list[str] = Field(default_factory=list)
    alias_mismatches: list[str] = Field(default_factory=list)
    capability_gaps: dict[str, list[str]] = Field(default_factory=dict)


class E4ReadinessState(StrEnum):
    """Describe whether a selection requirement can be met."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    READY = "ready"
    PARTIAL = "partial"
    BLOCKED = "blocked"


class E4ReadinessReport(BaseModel):
    """Report role readiness and the capabilities that prevent selection."""

    model_identity: E4ReadinessState
    port_inventory: E4ReadinessState
    module_support: E4ReadinessState
    access_switch_selection: E4ReadinessState
    poe_selection: E4ReadinessState
    distribution_l3: E4ReadinessState
    core_l3: E4ReadinessState
    edge_router: E4ReadinessState
    blocking_unknowns: dict[str, list[str]] = Field(default_factory=dict)
    p01_status: str = "still_pending"
    non_poe_e4: E4ReadinessState = E4ReadinessState.PARTIAL
    full_poe_e4: E4ReadinessState = E4ReadinessState.PARTIAL
    required_capabilities_by_role: dict[str, list[str]] = Field(default_factory=dict)
    blockers_by_role: dict[str, list[str]] = Field(default_factory=dict)

    @property
    def e4_ready(self) -> bool:
        """E4 base puede continuar si el escenario no-PoE está completamente listo."""
        return self.non_poe_e4 is E4ReadinessState.READY
