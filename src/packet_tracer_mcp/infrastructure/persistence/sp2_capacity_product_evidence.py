"""Cross-check the sealed mixed product's required checks and lease attribution."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from ...domain.enterprise.models.configuration_runtime import ActionExecutionStatus
from ...domain.enterprise.models.service_plan import (
    ServiceType,
    ServiceVerificationKind,
)
from ...domain.enterprise.models.service_run_record import ServiceRunRecord
from ...domain.enterprise.models.service_runtime import ServiceVerificationResult
from ...domain.enterprise.services.dhcp_lease_evidence import normalized_mac

_KIND = ServiceVerificationKind
_REQUIRED = {
    ServiceType.DHCP: {_KIND.DHCP_LEASE, _KIND.CLIENT_GATEWAY, _KIND.CLIENT_DNS_SERVER},
    ServiceType.DNS: {
        _KIND.CLIENT_DNS_SERVER,
        _KIND.DNS_RESOLUTION,
        _KIND.DNS_NEGATIVE_CONTROL,
    },
    ServiceType.HTTP: {_KIND.HTTP_FETCH, _KIND.HTTP_BY_HOSTNAME},
}
_MATCHED_FIELDS = (
    "status",
    "observation",
    "cause",
    "claim_level",
    "fresh_evidence",
    "failure_code",
)


def verify_product_checks(product: ServiceRunRecord, facts: Mapping[str, Any]) -> None:
    """Require an exact agreement between the qualification and durable product."""
    applied = product.service_result
    if (
        applied is None
        or applied.status.value != "verified"
        or (
            applied.execution_journal is not None
            and applied.execution_journal.transport_unknown
        )
    ):
        raise ValueError("The durable service application is unverified.")
    verification = {row.expectation_id: row for row in applied.verification_results}
    services = {row.service_id: row for row in product.services}
    authorities = {row.service_id: row for row in product.dhcp_authorities}
    if (
        len(verification) != len(applied.verification_results)
        or len(services) != len(product.services)
        or len(authorities) != len(product.dhcp_authorities)
        or len(authorities) != 3
        or set(authorities)
        != {
            key for key, row in services.items() if row.service_type is ServiceType.DHCP
        }
        or any(
            not row.required
            or row.usability_status is not ActionExecutionStatus.VERIFIED
            for row in services.values()
        )
        or len({row.server_device_id for row in authorities.values()}) != 1
        or len({row.effective_pool_name for row in authorities.values()}) != 3
    ):
        raise ValueError("The durable service or DHCP authority scope differs.")
    seen_checks: set[str] = set()
    dhcp_client_checks: dict[str, set[str]] = defaultdict(set)
    for client in product.clients:
        subject = facts["clients"][client.deployed_name]
        memberships = {
            key
            for key, service in services.items()
            if client.client_device_id in service.selected_clients
        }
        groups = client.results
        if (
            set(groups) != memberships
            or len(groups) != len(_REQUIRED)
            or {group.service_type for group in groups.values()} != _REQUIRED.keys()
        ):
            raise ValueError("A client lacks the required DHCP, DNS or HTTP service.")
        checks = {}
        for service_id, group in groups.items():
            service_type = services[service_id].service_type
            required = _REQUIRED[service_type]
            if (
                group.service_id != service_id
                or group.service_type is not service_type
                or not group.required
                or group.status is not ActionExecutionStatus.VERIFIED
                or len(group.checks) != len(required)
                or {check.kind for check in group.checks if check.required} != required
            ):
                raise ValueError(
                    "A durable client service has missing or failed required checks."
                )
            for check in group.checks:
                row = verification[check.expectation_id]
                if (
                    check.expectation_id in seen_checks
                    or check.status is not ActionExecutionStatus.VERIFIED
                    or row.service_id != service_id
                    or any(
                        getattr(row, field) != getattr(check, field)
                        for field in _MATCHED_FIELDS
                    )
                ):
                    raise ValueError(
                        "A required client check contradicts the durable verification."
                    )
                seen_checks.add(check.expectation_id)
                checks[check.kind.value] = check.status.value
                if service_type is ServiceType.DHCP:
                    dhcp_client_checks[service_id].add(check.expectation_id)
                if check.kind is _KIND.DHCP_LEASE:
                    authority = authorities[service_id]
                    if (
                        client.client_device_id not in authority.client_device_ids
                        or set(authority.client_device_ids)
                        != set(services[service_id].selected_clients)
                        or (subject["segment"], subject["intended_pool"])
                        != (authority.segment_id, authority.effective_pool_name)
                    ):
                        raise ValueError(
                            "The client is assigned to a different DHCP authority."
                        )
                    _verify_lease(row, subject["lease"], authority.effective_pool_name)
        if checks != subject["checks"]:
            raise ValueError(
                "Qualification checks differ from the durable client checks."
            )
    server_checks = set()
    for service_id, authority in authorities.items():
        ids = set(authority.expectation_ids)
        server_ids = ids - dhcp_client_checks[service_id]
        if not dhcp_client_checks[service_id] <= ids or len(server_ids) != 1:
            raise ValueError(
                "The authority lacks its complete server and client check set."
            )
        server_id = next(iter(server_ids))
        row = verification[server_id]
        if (
            row.service_id != service_id
            or row.status is not ActionExecutionStatus.VERIFIED
            or facts["server_states"].get(server_id) != row.status.value
        ):
            raise ValueError(
                "The DHCP server state differs from the durable verification."
            )
        server_checks.add(server_id)
    if server_checks != facts["server_states"].keys():
        raise ValueError("Qualification covers a different set of DHCP server checks.")


def _verify_lease(
    row: ServiceVerificationResult, lease: Mapping[str, Any], pool: str
) -> None:
    mac = normalized_mac(str(row.observed.get("client_mac", "")))
    if (
        row.claim_level != "attributed_to_effective_server_pool"
        or lease["claim_level"] != row.claim_level
        or not pool
        or not mac
        or normalized_mac(lease["client_mac"]) != mac
        or row.observed.get("effective_pool_name") != pool
        or lease["effective_pool_name"] != pool
        or any(
            not row.observed.get(field) or row.observed[field] != lease[field]
            for field in ("client_ipv4", "client_netmask")
        )
        or row.cause != lease["cause"]
    ):
        raise ValueError("The qualification and durable lease attribution differ.")
