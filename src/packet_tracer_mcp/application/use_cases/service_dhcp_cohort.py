"""Match a service invocation to one complete reviewed DHCP cohort."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ...domain.enterprise.models.deployment import DeploymentManifest
from ...domain.enterprise.models.service_plan import (
    AcquireDhcpLease,
    ServiceCapabilityRecords,
    ServicePlan,
    ServiceType,
)
from ...domain.enterprise.services.dhcp_cohort_grant import ServerPtDhcpCohortGrant
from ...domain.enterprise.services.dhcp_relay_effects import (
    DhcpRelayEffectBinding,
    bind_dhcp_relay_effects,
)
from ...domain.enterprise.services.service_compiler import service_plan_semantic_hash
from .compose_enterprise_reference import EnterpriseReferenceComposition


@dataclass(frozen=True)
class MatchedDhcpCohort:
    """One compiled and bound cohort and its invocation-local capabilities."""

    grant: ServerPtDhcpCohortGrant
    composition: EnterpriseReferenceComposition
    capabilities: ServiceCapabilityRecords
    relays: DhcpRelayEffectBinding


def match_dhcp_cohort(
    grants: Sequence[ServerPtDhcpCohortGrant],
    compose: Callable[[ServiceCapabilityRecords], EnterpriseReferenceComposition],
    capabilities: ServiceCapabilityRecords,
    manifest: DeploymentManifest,
    channel: str,
) -> MatchedDhcpCohort | None:
    """Compile isolated copies and return the sole exact match, if any."""
    if channel != "file":
        return None
    matched = None
    for grant in grants:
        if grant.build != manifest.backend_version:
            continue
        projected = grant.project_capabilities(capabilities)
        composition = compose(projected)
        configuration, services = composition.configuration, composition.services
        if composition.issues or configuration is None or services is None:
            continue
        servers = {
            service.host_device_id
            for service in services.services
            if service.service_type is ServiceType.DHCP
        }
        if len(servers) != 1 or any(
            isinstance(action, AcquireDhcpLease) for action in services.actions
        ):
            continue
        try:
            binding = bind_dhcp_relay_effects(
                configuration,
                services,
                manifest,
                server_id=next(iter(servers)),
                expected_scope=grant.scope,
                packet_tracer_version=grant.build,
            )
        except ValueError:
            continue
        if matched is not None:
            raise ValueError("Multiple grants match the same complete DHCP cohort.")
        matched = MatchedDhcpCohort(grant, composition, projected, binding)
    return matched


def require_complete_dhcp_projection(
    compiled: ServicePlan, selected: ServicePlan, expected_hash: str
) -> None:
    """Refuse changes to any DHCP definition, action or expectation at selection."""
    definitions = [
        item for item in compiled.services if item.service_type is ServiceType.DHCP
    ]
    identifiers = {item.id for item in definitions}
    if (
        compiled.semantic_hash != expected_hash
        or service_plan_semantic_hash(compiled) != expected_hash
        or selected.semantic_hash != expected_hash
        or [item for item in selected.services if item.service_type is ServiceType.DHCP]
        != definitions
        or [item for item in selected.actions if item.service_type is ServiceType.DHCP]
        != [item for item in compiled.actions if item.service_type is ServiceType.DHCP]
        or [
            item
            for item in selected.verification_expectations
            if item.service_id in identifiers
        ]
        != [
            item
            for item in compiled.verification_expectations
            if item.service_id in identifiers
        ]
    ):
        raise ValueError(
            "The selected E6 plan does not contain the complete granted DHCP cohort."
        )
