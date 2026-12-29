"""Check service measurements and deployment identity before inventory reads."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from ...domain.enterprise.models.capabilities import CapabilityStatus
from ...domain.enterprise.models.configuration import (
    ConfigurationIssue,
    ConfigurationIssueCode,
    ConfigurationIssueSeverity,
)
from ...domain.enterprise.models.deployment import (
    DeploymentIdentityError,
    DeploymentManifest,
    EnvironmentFingerprint,
    validate_manifest_environment,
)
from ...domain.enterprise.models.intent import EnterpriseIntent
from ...domain.enterprise.models.service_entry import (
    AdmissionRefusal,
    ServiceEntryRefusal,
)
from ...domain.enterprise.models.service_plan import ServiceCapabilityRecords
from ...domain.enterprise.services.service_compiler import ServiceCompiler
from ...domain.models.plans import TopologyPlan
from ...measurements.service_capabilities import packet_tracer_service_capabilities

#: The only channel a secret-bearing script may travel on (R-SEC-01): a POST
#: body over the authenticated loopback bridge, never a request file on disk.
SECRET_CHANNEL = "http"


def select_service_catalog(
    intent: EnterpriseIntent,
    version: str,
    channel: str,
    capability_catalog: Callable[[str], ServiceCapabilityRecords] | None,
) -> ServiceCapabilityRecords | AdmissionRefusal:
    """Select once, retaining the measured build and mail-channel constraints."""
    mail_configuration = ServiceCompiler.mail_configuration_pair(
        [
            (str(index), service)
            for index, site in enumerate(intent.sites)
            for service in site.services
        ]
    )
    if mail_configuration and channel != SECRET_CHANNEL:
        return AdmissionRefusal(
            step="A7",
            code=ServiceEntryRefusal.SECRET_TRANSPORT_UNAVAILABLE,
            detail="Mail configuration requires authenticated HTTP. No fallback is permitted.",
        )
    measured = packet_tracer_service_capabilities(
        version,
        mail_configuration_channel=channel if mail_configuration else "",
        named_services=any(
            service.nslookup or service.verify_by_name
            for site in intent.sites
            for service in site.services
        ),
    )
    capabilities = (
        measured if capability_catalog is None else capability_catalog(version)
    )
    if mail_configuration and any(
        capabilities.get(key) != measured.get(key)
        for key in (
            "Server-PT:smtp",
            "Server-PT:pop3",
            "PC-PT:configure_email_client",
            "PC-PT:email_client_state",
        )
    ):
        return AdmissionRefusal(
            step="A7",
            code=ServiceEntryRefusal.CAPABILITY_UNKNOWN,
            detail="Mail setup records differ from the authenticated HTTP measurement.",
        )
    # Recorded Server-PT operation bindings are exact-build evidence. A supplied
    # catalog, including an injected one, cannot carry them across builds.
    foreign_bindings = sorted(
        key
        for key in (
            "Server-PT:dhcp_native_default_binding",
            "Server-PT:dhcp_relay_named_pool_binding",
            "PC-PT:nslookup",
            "PC-PT:sp4_https_client",
        )
        if getattr(capabilities.get(key), "support", None) is CapabilityStatus.SUPPORTED
        and {
            getattr(capabilities[key], "build", ""),
            getattr(capabilities[key], "packet_tracer_version", ""),
        }
        != {version}
    )
    if foreign_bindings:
        return AdmissionRefusal(
            step="A7",
            code=ServiceEntryRefusal.CAPABILITY_UNKNOWN,
            detail="Recorded operation bindings do not match the deployed build: "
            + ", ".join(foreign_bindings),
        )

    return capabilities


def service_policy_refusal(
    issues: Sequence[ConfigurationIssue],
) -> AdmissionRefusal | None:
    """Keep the first policy error ahead of general composition failures."""
    if not issues:
        return None
    first = next(
        item for item in issues if item.severity is ConfigurationIssueSeverity.ERROR
    )
    codes = {
        ConfigurationIssueCode.DNS_SERVER_ADDRESS_REQUIRED: (
            ServiceEntryRefusal.DNS_SERVER_ADDRESS_REQUIRED
        ),
        ConfigurationIssueCode.DNS_AUTHORITY_CONFLICT: (
            ServiceEntryRefusal.DNS_AUTHORITY_CONFLICT
        ),
        ConfigurationIssueCode.DHCP_AUTHORITY_CONFLICT: (
            ServiceEntryRefusal.DHCP_AUTHORITY_CONFLICT
        ),
        ConfigurationIssueCode.DHCP_RELAY_REQUIRED: (
            ServiceEntryRefusal.DHCP_RELAY_REQUIRED
        ),
    }
    return AdmissionRefusal(
        step="A7",
        code=codes.get(first.code, ServiceEntryRefusal.COMPOSITION_FAILED),
        detail=first.message,
    )


def deployment_identity_refusal(
    topology: TopologyPlan,
    manifest: DeploymentManifest,
    environment_fingerprint: EnvironmentFingerprint,
    channel: str,
) -> AdmissionRefusal | None:
    """Require the actual deployment, observed environment and fixed channel."""
    if topology.physical_identity_hash != manifest.physical_topology_hash:
        return AdmissionRefusal(
            step="A8",
            code=ServiceEntryRefusal.TARGET_IDENTITY_MISMATCH,
            detail="The composed physical topology hash does not match the deployment.",
        )
    try:
        validate_manifest_environment(manifest, environment_fingerprint)
    except DeploymentIdentityError as exc:
        return AdmissionRefusal(
            step="A8",
            code=ServiceEntryRefusal.ENVIRONMENT_FINGERPRINT_MISMATCH,
            detail=str(exc),
        )
    # A matching manifest and observation cannot authorize a different A5
    # binding. Legacy fingerprints can omit the channel. They grant nothing
    # here and still pass through the operation-specific checks below.
    observed_channel = environment_fingerprint.bridge_transport
    if observed_channel and observed_channel != channel:
        return AdmissionRefusal(
            step="A8",
            code=ServiceEntryRefusal.ENVIRONMENT_FINGERPRINT_MISMATCH,
            detail="The fixed transport differs from the observed deployment channel.",
        )

    return None
