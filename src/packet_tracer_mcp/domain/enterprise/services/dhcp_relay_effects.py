"""Bind the two relay effects of a complete Server-PT DHCP cohort."""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from ..models.capabilities import CapabilityStatus
from ..models.configuration import (
    ConfigurationAction,
    ConfigurationPlan,
    ConfigureDhcpRelay,
    DeviceConfigurationPlan,
    VerificationKind,
)
from ..models.configuration_runtime import RuntimeConfigurationTarget
from ..models.deployment import (
    DeploymentManifest,
    EnvironmentFingerprint,
    IdentityMethod,
    deployment_manifest_semantic_hash,
    validate_manifest_environment,
)
from ..models.service_plan import ServicePlan
from ..models.service_qualification import is_exact_packet_tracer_build
from .configuration_compiler import configuration_plan_semantic_hash
from .dhcp_cohort_policy import DhcpCohortScope, derive_dhcp_cohort_scope
from .service_compiler import service_plan_semantic_hash

_RELAY_CAPABILITY = "supports_dhcp_relay"


def admits_unknown_relay(
    action: ConfigurationAction, status: CapabilityStatus, matched_ids: Collection[str]
) -> bool:
    """Apply a checked binding only to its UNKNOWN relay actions."""
    return (
        status is CapabilityStatus.UNKNOWN
        and isinstance(action, ConfigureDhcpRelay)
        and action.id in matched_ids
    )


@dataclass(frozen=True)
class _RelayEffect:
    action_id: str
    gateway_action_id: str
    device_id: str
    model: str
    interface: str


@dataclass(frozen=True)
class DhcpRelayEffectBinding:
    """One matched relay pair bound to an exact deployment and compiled plans."""

    configuration_hash: str
    service_plan_hash: str
    manifest_record_hash: str
    relays: tuple[_RelayEffect, _RelayEffect]

    def validate_e5(
        self,
        configuration: ConfigurationPlan,
        manifest: DeploymentManifest | None,
        environment: EnvironmentFingerprint | None,
        *,
        action_ids: Collection[str],
        targets: Mapping[str, RuntimeConfigurationTarget],
    ) -> frozenset[str]:
        """Return matched relay IDs using targets resolved from fresh inventory."""
        if (
            configuration.semantic_hash != self.configuration_hash
            or configuration_plan_semantic_hash(configuration)
            != self.configuration_hash
        ):
            raise ValueError("DHCP relay binding does not match the E5 plan.")
        if (
            manifest is None
            or _manifest_record_hash(manifest) != self.manifest_record_hash
        ):
            raise ValueError("DHCP relay binding does not match the deployment record.")
        validate_manifest_environment(manifest, environment)
        selected_relays = {
            action.id
            for action in configuration.actions
            if isinstance(action, ConfigureDhcpRelay) and action.id in action_ids
        }
        if selected_relays != {relay.action_id for relay in self.relays} or any(
            relay.gateway_action_id not in action_ids for relay in self.relays
        ):
            raise ValueError(
                "DHCP relay binding requires both helpers and their gateways."
            )
        for relay in self.relays:
            binding = manifest.binding_for(relay.device_id)
            target = targets.get(relay.device_id)
            if (
                target is None
                or target.model != relay.model
                or relay.interface not in target.interfaces
                or (
                    binding.identity_method is IdentityMethod.RUNTIME_ID
                    and not target.runtime_identifier_stable
                )
            ):
                raise ValueError(
                    "DHCP relay runtime target, model or interface differs."
                )
        return frozenset(selected_relays)


def bind_dhcp_relay_effects(
    configuration: ConfigurationPlan,
    services: ServicePlan,
    manifest: DeploymentManifest,
    *,
    server_id: str,
    expected_scope: DhcpCohortScope,
    packet_tracer_version: str,
) -> DhcpRelayEffectBinding:
    """Match the caller's trusted cohort scope and bind its compiled relay effects.

    This check establishes correspondence with the supplied reference. The
    caller owns the provenance of that reference before using it as authority.
    """
    if (
        not configuration.semantic_hash
        or configuration_plan_semantic_hash(configuration)
        != configuration.semantic_hash
        or not services.semantic_hash
        or service_plan_semantic_hash(services) != services.semantic_hash
        or services.source_configuration_id != configuration.id
        or services.source_topology_hash != configuration.source_topology_hash
        or not manifest.physical_topology_hash
        or manifest.physical_topology_hash != configuration.source_topology_hash
        or not manifest.deployment_id
        or deployment_manifest_semantic_hash(manifest) != manifest.semantic_hash
    ):
        raise ValueError(
            "DHCP relay binding requires intact plans and deployment identity."
        )
    environment = manifest.environment_fingerprint
    if (
        not is_exact_packet_tracer_build(packet_tracer_version)
        or manifest.backend != "packet_tracer"
        or manifest.backend_version != packet_tracer_version
        or environment.bridge_transport != "file"
    ):
        raise ValueError(
            "DHCP relay binding requires the reference build and file channel."
        )
    validate_manifest_environment(manifest, environment)
    scope = derive_dhcp_cohort_scope(configuration, services, server_id)
    if scope != expected_scope:
        raise ValueError(
            "DHCP relay binding does not match the reference cohort scope."
        )

    server = manifest.binding_for(server_id)
    if server.model != scope.server_model or scope.server_interface not in server.ports:
        raise ValueError(
            "DHCP cohort server model or interface differs in the manifest."
        )
    devices = {device.device_id: device for device in configuration.devices}
    if len(devices) != len(configuration.devices) or len(
        {device.device_name.casefold() for device in devices.values()}
    ) != len(devices):
        raise ValueError("DHCP relay binding requires unambiguous planned devices.")
    actions = [
        action
        for action in configuration.actions
        if isinstance(action, ConfigureDhcpRelay)
        and action.server_address == scope.server_address
    ]
    first, second = actions  # The cohort projection requires exactly two.
    if first.id == second.id or (first.device_id, first.interface) == (
        second.device_id,
        second.interface,
    ):
        raise ValueError("DHCP relay binding requires two distinct helper targets.")
    return DhcpRelayEffectBinding(
        configuration_hash=configuration.semantic_hash,
        service_plan_hash=services.semantic_hash,
        manifest_record_hash=_manifest_record_hash(manifest),
        relays=(
            _bind_relay(first, devices[first.device_id], configuration, manifest),
            _bind_relay(second, devices[second.device_id], configuration, manifest),
        ),
    )


def _bind_relay(
    action: ConfigureDhcpRelay,
    device: DeviceConfigurationPlan,
    configuration: ConfigurationPlan,
    manifest: DeploymentManifest,
) -> _RelayEffect:
    if (
        action.required_capability != _RELAY_CAPABILITY
        or not action.critical
        or action.depends_on != [action.gateway_action_id]
        or action.apply_dependencies != action.depends_on
        or action.device_name != device.device_name
    ):
        raise ValueError("DHCP relay binding requires the exact gateway dependency.")
    readbacks = [
        item
        for item in configuration.verification_expectations
        if item.action_id == action.id and item.kind is VerificationKind.DHCP_RELAY
    ]
    if len(readbacks) != 1 or any(
        item.device_id != action.device_id
        or item.device_name != action.device_name
        or item.required_query != "show_ip_interface"
        or item.expected
        != {"interface": action.interface, "server_address": action.server_address}
        for item in readbacks
    ):
        raise ValueError("DHCP relay binding requires its exact helper readback.")
    target = manifest.binding_for(action.device_id)
    has_runtime_identity = (
        target.identity_method is IdentityMethod.RUNTIME_ID
        and target.runtime_identifier
    ) or (
        target.identity_method is IdentityMethod.COMPOSITE_FINGERPRINT
        and target.runtime_fingerprint
    )
    if (
        target.model != device.model
        or action.interface not in target.ports
        or not has_runtime_identity
        or any(
            other.semantic_device_id != action.device_id
            and (
                other.deployed_name.casefold() == target.deployed_name.casefold()
                or (
                    target.identity_method is IdentityMethod.RUNTIME_ID
                    and other.runtime_identifier == target.runtime_identifier
                )
            )
            for other in manifest.bindings
        )
    ):
        raise ValueError(
            "DHCP relay manifest lacks the bound model, interface or identity."
        )
    return _RelayEffect(
        action.id,
        action.gateway_action_id,
        action.device_id,
        device.model,
        action.interface,
    )


def _manifest_record_hash(manifest: DeploymentManifest) -> str:
    # The semantic hash omits runtime IDs. Bind this deployment's exact record.
    return hashlib.sha256(manifest.model_dump_json().encode("utf-8")).hexdigest()
