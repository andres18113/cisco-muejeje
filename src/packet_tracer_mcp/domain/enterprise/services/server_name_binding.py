"""Validate static clients and their requested DNS records before any effects."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence

from ..models.configuration import (
    ConfigurationIssue,
    ConfigurationIssueCode,
    ConfigurationIssueSeverity,
    SetEndpointStaticAddress,
)
from ..models.requirements import ServiceRequirement
from ..models.service_plan import ServiceDefinition, ServiceType


def server_name_issues(
    services: Sequence[ServiceDefinition],
    requirements: Mapping[str, ServiceRequirement],
    foundations: Mapping[str, object],
) -> list[ConfigurationIssue]:
    """Require one exact lookup for each selected client and server name.

    Keep the declared target identity even when equal address records collapse
    into one DNS action. A second service cannot override a binding by sorting
    later, and a legacy ping cannot satisfy a lookup request.
    """
    issues: list[ConfigurationIssue] = []

    def refuse(code: ConfigurationIssueCode, subject: str, reason: str) -> None:
        issues.append(
            ConfigurationIssue(
                severity=ConfigurationIssueSeverity.ERROR,
                code=code,
                subject=subject,
                message=reason,
            )
        )

    named_hosts = {
        service.host_device_id
        for service in services
        if requirements[service.id].verify_by_name
    }
    records: dict[str, set[tuple[str, str]]] = defaultdict(set)
    lookups: dict[tuple[str, str], set[str]] = defaultdict(set)
    for service in services:
        requirement = requirements[service.id]
        # Either protocol can supply the shared page. The run appends
        # " MCP4-" and a 16-character nonce within the 4096-character limit.
        if (
            service.service_type in {ServiceType.HTTP, ServiceType.HTTPS}
            and service.host_device_id in named_hosts
            and len(requirement.http_content) > 4074
        ):
            refuse(
                ConfigurationIssueCode.HTTP_CONTENT_UNSAFE,
                service.id,
                "A shared page with name verification can contain at most 4074 characters before its run marker.",
            )
        if service.service_type is ServiceType.DNS:
            for record in requirement.dns_records:
                name = record.hostname.casefold()
                records[name].add((record.address, record.target_device_id))
                if requirement.nslookup:
                    for client_id in service.client_device_ids:
                        lookups[(client_id, name)].add(service.id)
        if not (requirement.nslookup or requirement.verify_by_name):
            continue
        if not service.client_device_ids:
            refuse(
                ConfigurationIssueCode.SERVICE_CLIENT_MISSING,
                service.id,
                "Name verification requires a selected client.",
            )
        for client_id in service.client_device_ids:
            client = foundations.get(client_id)
            if not isinstance(client, SetEndpointStaticAddress):
                refuse(
                    ConfigurationIssueCode.FOUNDATIONAL_CONFIGURATION_MISSING,
                    client_id,
                    "Name verification requires a fixed client address.",
                )
            elif requirement.nslookup and client.dns_server != service.address:
                refuse(
                    ConfigurationIssueCode.DNS_AUTHORITY_CONFLICT,
                    client_id,
                    "The client's configured resolver differs from the lookup service.",
                )
        if requirement.nslookup and not requirement.dns_records:
            refuse(
                ConfigurationIssueCode.DEPENDENCY_MISSING,
                service.id,
                "A lookup requires a positive DNS record.",
            )

    for (client_id, name), providers in lookups.items():
        if len(providers) > 1:
            refuse(
                ConfigurationIssueCode.DNS_AUTHORITY_CONFLICT,
                client_id,
                f"More than one lookup service claims {name}.",
            )
    for service in services:
        requirement = requirements[service.id]
        name = requirement.hostname.casefold()
        # Legacy HTTP requests by name remain when only the DNS method
        # changes. Validate any lookup used by these clients too.
        if not requirement.verify_by_name and not (
            service.service_type is ServiceType.HTTP
            and any(
                (client_id, name) in lookups for client_id in service.client_device_ids
            )
        ):
            continue
        if any(
            address != service.address or (target and target != service.host_device_id)
            for address, target in records[name]
        ):
            refuse(
                ConfigurationIssueCode.DNS_RECORD_CONFLICT,
                service.id,
                f"The DNS records for {name} disagree with the selected server.",
            )
        for client_id in service.client_device_ids:
            if requirement.verify_by_name and (client_id, name) not in lookups:
                refuse(
                    ConfigurationIssueCode.DEPENDENCY_MISSING,
                    service.id,
                    f"Client {client_id} has no nslookup for {name}.",
                )
    return issues
