"""Compose and bind the public SP-2 system qualification plans."""

from __future__ import annotations

import json

from ...application.server_service_qualification.contracts import (
    Sp2PublicProductContract,
)
from ...application.server_service_qualification.ledgered_transport import (
    LedgeredTransport,
)
from ...application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from ...application.use_cases.service_dhcp_cohort import match_dhcp_cohort
from ...domain.enterprise.models.deployment import (
    DeploymentManifest,
    EnvironmentFingerprint,
    build_deployment_manifest,
)
from ...domain.enterprise.models.intent import EnterpriseIntent
from ...domain.enterprise.models.service_plan import ServiceCapabilityRecords
from ...infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
    packet_tracer_service_capabilities,
)
from ...infrastructure.execution.product_channel import FixedChannelProductTransport
from ...infrastructure.execution.runtime_inventory import normalize_runtime_inventory
from .. import service_session
from .sp2_mixed_qualification import sp2_product_inputs


def sp2_public_contract(
    build: str, run_id: str, capacity: bool
) -> Sp2PublicProductContract | None:
    """Resolve the exact default-catalog grant before any fixture effect."""
    grants = service_session.server_pt_dhcp_cohort_grants()
    if not grants:
        return None
    inputs = sp2_product_inputs(build, run_id, capacity=capacity)
    # This deterministic model supplies the selector's scope inputs. The
    # product takes its deployment identity from a separate post-setup read.
    projected_inventory = normalize_runtime_inventory(
        [item.model_dump(mode="json") for item in inputs.inventory]
    )
    projected_manifest = build_deployment_manifest(
        inputs.topology,
        projected_inventory,
        fingerprint=EnvironmentFingerprint(
            backend_version=build, bridge_transport="file"
        ),
        deployment_id=inputs.manifest.deployment_id,
    )
    intent = EnterpriseIntent.model_validate(inputs.intent)
    records = packet_tracer_service_capabilities(build)

    def compose(service_records: ServiceCapabilityRecords):
        return compose_enterprise_reference(
            intent,
            packet_tracer_version=build,
            deployment_manifest=projected_manifest,
            services=True,
            service_capabilities=service_records,
        )

    if not compose(records).issues:
        return None
    match = match_dhcp_cohort(grants, compose, records, projected_manifest, "file")
    if match is None:
        return None
    resolved = match.composition
    if (
        resolved.topology != inputs.topology
        or resolved.configuration is None
        or resolved.services is None
    ):
        raise ValueError("The public SP-2 grant changed or lost the fixture plans.")
    return Sp2PublicProductContract(
        topology=inputs.topology,
        manifest=projected_manifest,
        inventory=inputs.inventory,
        configuration_plan=resolved.configuration,
        service_plan=resolved.services,
        device_capabilities=resolved.capabilities,
        service_capabilities=match.capabilities,
        intent_json=json.dumps(inputs.intent, sort_keys=True),
        grant_id=match.grant.grant_id,
        grant_seal=match.grant.sealed_evidence_sha256,
        catalog_hash=capability_snapshot_hash(match.capabilities),
    )


def observe_sp2_public_manifest(
    bound: LedgeredTransport, contract: Sp2PublicProductContract
) -> DeploymentManifest:
    """Bind the newly owned fixtures using reads on the admitted file channel."""
    context = bound.observation_context or {}
    build = contract.manifest.backend_version
    if context.get("channel") != "file" or context.get("build") != build:
        raise ValueError("The public SP-2 deployment has no admitted file channel.")
    fixed = FixedChannelProductTransport("file", bound)
    environment = fixed.observe_environment("file")
    if environment.backend_version != build:
        raise ValueError("The public SP-2 executable build changed after setup.")
    wanted = {item.device_name: item for item in contract.inventory}
    inventory = normalize_runtime_inventory(
        fixed.query_inventory(tuple(wanted), "file")
    )
    if (
        len(inventory) != len(wanted)
        or {item.device_name for item in inventory} != wanted.keys()
    ):
        raise ValueError("The public SP-2 inventory does not cover the exact fixture.")
    if any(
        item.model != wanted[item.device_name].model
        or not set(wanted[item.device_name].interfaces).issubset(item.interfaces)
        for item in inventory
    ):
        raise ValueError("The public SP-2 fixture model or port binding changed.")
    return build_deployment_manifest(
        contract.topology,
        inventory,
        fingerprint=environment,
        deployment_id=contract.manifest.deployment_id,
    )
