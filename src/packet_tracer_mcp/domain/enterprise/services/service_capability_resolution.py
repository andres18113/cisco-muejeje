"""One resolution of service capability, shared by every consumer.

Compilation, admission and execution have to agree about what the build
supports. Before this module each of them reached into the capability mapping
with its own key, and the one that mattered most was wrong: a client
expectation resolved the SERVER's profile, so a PC-PT was credited with the
Server-PT's behavioural evidence. "The DNS service is behaviourally supported"
and "this PC can be driven to resolve a name" are separate claims about
separate processes on separate models.

Two questions, two keys, one answer each:

- applying an action resolves `"<host_model>:<action_type>"` first. Only an
  absent operation permits fallback to the service profile of the same host
  model. A conflicting record at an explicit key resolves UNKNOWN.
- observing an expectation resolves `"<target_model>:<kind>"`, where the target
  is the CLIENT for a client expectation. A client expectation with no record
  is UNKNOWN. It never falls back to the server profile, because that fallback
  is the defect this module exists to remove.

Readiness stays a property of the service family, so it is read from the
profile in both cases: whether Packet Tracer exposes any registered
observation for NTP is not a fact about the PC that would run it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..models.capabilities import CapabilityStatus
from ..models.evidence import CapabilityReadiness
from ..models.service_plan import (
    CapabilityProvenance,
    ClientOperationCapability,
    ConfigureServerDhcpPool,
    EnableServerDhcp,
    ServiceAction,
    ServiceCapabilityProfile,
    ServiceDefinition,
    ServiceEvidenceKind,
    ServiceType,
    ServiceVerificationExpectation,
    ServiceVerificationKind,
)

SP4_MEASURED_CHANNEL = "file"
_NATIVE_BINDING_KEY = "Server-PT:dhcp_native_default_binding"


def _native_binding(records: Mapping[str, object]) -> ClientOperationCapability | None:
    """Return only an exact recorded native scope, never a generic DHCP grant."""
    value = operation_for(records, _NATIVE_BINDING_KEY)
    return (
        value
        if value is not None
        and value.support is CapabilityStatus.SUPPORTED
        and value.provenance is CapabilityProvenance.RECORDED_RUN
        and value.native_policy_scope is not None
        and value.build == value.packet_tracer_version
        and value.transport == "file"
        and bool(value.executed_sha and value.run_id)
        else None
    )


_RELAY_BINDING_KEY = "Server-PT:dhcp_relay_named_pool_binding"


def _relay_binding(records: Mapping[str, object]) -> ClientOperationCapability | None:
    """Return only an exact recorded relay named-pool binding."""
    value = operation_for(records, _RELAY_BINDING_KEY)
    return (
        value
        if value is not None
        and value.support is CapabilityStatus.SUPPORTED
        and value.provenance is CapabilityProvenance.RECORDED_RUN
        and value.build == value.packet_tracer_version
        and value.transport == "file"
        and bool(value.build and value.executed_sha and value.run_id)
        else None
    )


def _named_physical_pool(name: object) -> bool:
    return isinstance(name, str) and bool(name) and name != "serverPool"


@dataclass(frozen=True)
class CapabilityResolution:
    """What the catalog says about one operation on one target model."""

    key: str
    support: CapabilityStatus
    provenance: str = ""
    readiness: CapabilityReadiness | None = None
    source: str = ""

    @property
    def is_supported(self) -> bool:
        """Whether the operation may be attempted at all."""
        return self.support is CapabilityStatus.SUPPORTED


def profile_for(
    records: Mapping[str, object],
    *,
    model: str,
    service_type: ServiceType,
) -> ServiceCapabilityProfile | None:
    """Return the service profile for one model, if the catalog has one."""
    candidate = records.get(f"{model}:{service_type.value}")
    return (
        candidate
        if isinstance(candidate, ServiceCapabilityProfile)
        and candidate.service_type is service_type
        else None
    )


def operation_for(
    records: Mapping[str, object],
    key: str,
) -> ClientOperationCapability | None:
    """Return evidence only when the record identifies this model and operation."""
    candidate = records.get(key)
    if not isinstance(candidate, ClientOperationCapability) or candidate.key != key:
        return None
    model, _, operation = key.rpartition(":")
    if not model or not operation:
        return None
    if candidate.model != model or candidate.operation != operation:
        return None
    return candidate


def resolve_action_capability(
    records: Mapping[str, object],
    action: ServiceAction,
) -> CapabilityResolution:
    """Resolve applying one action on the model that actually hosts it."""
    key = f"{action.host_model}:{action.action_type.value}"
    native = _native_binding(records)
    if native is not None and action.service_type is ServiceType.DHCP:
        supported = (
            action.host_model == "Server-PT"
            and isinstance(action, (ConfigureServerDhcpPool, EnableServerDhcp))
            and action.effective_pool_name == "serverPool"
            and (
                not isinstance(action, ConfigureServerDhcpPool)
                or not action.pool_name_explicit
            )
        )
        if supported:
            return CapabilityResolution(
                key=key,
                support=CapabilityStatus.SUPPORTED,
                provenance=native.provenance.value,
                source=native.source,
            )
    relay = _relay_binding(records)
    if (
        relay is not None
        and action.service_type is ServiceType.DHCP
        and action.host_model == "Server-PT"
        and isinstance(action, (ConfigureServerDhcpPool, EnableServerDhcp))
        and _named_physical_pool(action.effective_pool_name)
        and (
            not isinstance(action, ConfigureServerDhcpPool)
            or action.effective_pool_name == action.pool_name
        )
    ):
        return CapabilityResolution(
            key=key,
            support=CapabilityStatus.SUPPORTED,
            provenance=relay.provenance.value,
            source=relay.source,
        )
    operation = operation_for(records, key)
    if operation is not None:
        return CapabilityResolution(
            key=key,
            support=operation.support,
            provenance=operation.provenance.value,
            source=operation.source,
        )
    if key in records:
        return CapabilityResolution(key=key, support=CapabilityStatus.UNKNOWN)
    profile = profile_for(
        records, model=action.host_model, service_type=action.service_type
    )
    if profile is None:
        return CapabilityResolution(key=key, support=CapabilityStatus.UNKNOWN)
    return CapabilityResolution(
        key=key,
        support=profile.action_application_support.get(
            action.action_type.value, profile.application_support
        ),
        provenance=profile.provenance.value,
        source=profile.source,
    )


def resolve_verification_capability(
    records: Mapping[str, object],
    expectation: ServiceVerificationExpectation,
    service: ServiceDefinition,
) -> CapabilityResolution:
    """Resolve observing one expectation on the model that performs it."""
    target_model = expectation.target_model or service.host_model
    key = f"{target_model}:{expectation.kind.value}"
    native = _native_binding(records)
    if native is not None and service.service_type is ServiceType.DHCP:
        supported = expectation.expected.get(
            "effective_pool_name"
        ) == "serverPool" and (
            expectation.kind is ServiceVerificationKind.DHCP_SERVER_STATE
            or (
                expectation.kind is ServiceVerificationKind.DHCP_LEASE
                and expectation.expected.get("state_only") is True
            )
        )
        if supported:
            return CapabilityResolution(
                key=key,
                support=CapabilityStatus.SUPPORTED,
                provenance=native.provenance.value,
                source=native.source,
            )
    relay = _relay_binding(records)
    if (
        relay is not None
        and service.service_type is ServiceType.DHCP
        and service.host_model == "Server-PT"
        and _named_physical_pool(expectation.expected.get("effective_pool_name"))
        and (
            expectation.kind is ServiceVerificationKind.DHCP_SERVER_STATE
            or (
                expectation.kind is ServiceVerificationKind.DHCP_LEASE
                and expectation.expected.get("state_only") is True
            )
        )
    ):
        return CapabilityResolution(
            key=key,
            support=CapabilityStatus.SUPPORTED,
            provenance=relay.provenance.value,
            source=relay.source,
        )
    profile = profile_for(
        records, model=service.host_model, service_type=service.service_type
    )
    readiness = (
        profile.capability_readiness.get("behavioral_verification")
        if profile is not None
        and expectation.evidence_kind is not ServiceEvidenceKind.DIRECT_STATE
        else None
    )
    if (
        expectation.kind
        in {
            ServiceVerificationKind.HTTPS_FETCH,
            ServiceVerificationKind.HTTPS_BY_HOSTNAME,
        }
        and expectation.expected.get("verify_by_name") is True
    ):
        # The probe established the HTTPS client primitive. The composed
        # name request additionally requires this PC's own IP and DNS proof.
        key = f"{target_model}:sp4_https_client"
    operation = operation_for(records, key)
    if expectation.kind is ServiceVerificationKind.NSLOOKUP or key.endswith(
        ":sp4_https_client"
    ):
        if (
            operation is None
            or target_model != "PC-PT"
            or service.host_model != "Server-PT"
            or operation.provenance is not CapabilityProvenance.RECORDED_RUN
            or not operation.build
            or operation.packet_tracer_version != operation.build
            or operation.transport != SP4_MEASURED_CHANNEL
            or not operation.executed_sha
            or not operation.run_id
        ):
            return CapabilityResolution(key=key, support=CapabilityStatus.UNKNOWN)
    if operation is not None:
        return CapabilityResolution(
            key=key,
            support=operation.support,
            provenance=operation.provenance.value,
            readiness=readiness,
            source=operation.source,
        )
    if key in records or expectation.client_device_id:
        # A profile can fill only an absent host observation. It cannot
        # override a conflicting record or speak for a client.
        return CapabilityResolution(
            key=key, support=CapabilityStatus.UNKNOWN, readiness=readiness
        )
    if profile is None:
        return CapabilityResolution(key=key, support=CapabilityStatus.UNKNOWN)
    support = (
        profile.direct_readback_support
        if expectation.evidence_kind is ServiceEvidenceKind.DIRECT_STATE
        else profile.behavioral_verification_support
    )
    return CapabilityResolution(
        key=key,
        support=support,
        provenance=profile.provenance.value,
        readiness=readiness,
        source=profile.source,
    )


def provenance_by_key(records: Mapping[str, object]) -> dict[str, str]:
    """Return the provenance level the catalog declares for every record."""
    levels: dict[str, str] = {}
    for key, record in records.items():
        provenance = getattr(record, "provenance", None)
        if provenance is not None:
            levels[key] = str(getattr(provenance, "value", provenance))
    return dict(sorted(levels.items()))
