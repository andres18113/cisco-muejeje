"""Cross-check the sealed mixed product's required checks and lease attribution."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationFailureCode,
)
from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from ...domain.enterprise.models.service_plan import (
    ServiceEvidenceKind,
    ServiceType,
    ServiceVerificationKind,
)
from ...domain.enterprise.models.service_qualification import (
    SP2_MIXED_SERVER_IPV4,
    Sp2MixedRunParameters,
    sp2_mixed_run_parameters,
    sp2_mixed_topology_intent,
)
from ...domain.enterprise.models.service_run_record import ServiceRunRecord
from ...domain.enterprise.models.service_runtime import (
    ObservationFact,
    ServiceVerificationResult,
)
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
_SERVER_ADDRESS = SP2_MIXED_SERVER_IPV4


def verify_product_checks(
    product: ServiceRunRecord, facts: Mapping[str, Any], *, capacity: bool = False
) -> None:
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
    prefix, separator, run_id = product.deployment_id.partition("/")
    if prefix != "qualification" or not separator or not run_id:
        raise ValueError("The durable product is not bound to its qualification run.")
    parameters = sp2_mixed_run_parameters(run_id, capacity=capacity)
    gateways = {
        f"{site['name'].lower()}-data": site["segments"][0]["gateway"]
        for site in sp2_mixed_topology_intent(capacity=capacity)["sites"]
    }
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
                    or not _fresh_observation(row)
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
                else:
                    _verify_client_observation(
                        check.kind,
                        row,
                        client.deployed_name,
                        parameters,
                        gateways[subject["segment"]],
                    )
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
            or not _fresh_observation(row)
            or facts["server_states"].get(server_id) != row.status.value
            or row.evidence_kind is not ServiceEvidenceKind.DIRECT_STATE
            or row.evidence_method != "dhcp_server_configuration_readback"
            or row.claim_level != "stored_dhcp_configuration"
            or row.observed.get("interface") != authority.interface
            or row.observed.get("effective_pool_name") != authority.effective_pool_name
            or row.observed.get("pool_name") != authority.effective_pool_name
            or row.observed.get("requested_pool_name") != authority.pool_name
            or row.observed.get("observed_enabled") is not True
            or row.observed.get("expected_enabled") is not True
            or row.observed.get("physical_pool_count") != len(authorities)
        ):
            raise ValueError(
                "The DHCP server state differs from the durable verification."
            )
        server_checks.add(server_id)
    if server_checks != facts["server_states"].keys():
        raise ValueError("Qualification covers a different set of DHCP server checks.")


def _fresh_observation(row: ServiceVerificationResult) -> bool:
    return (
        row.status is ActionExecutionStatus.VERIFIED
        and row.observation is ObservationFact.OBSERVED
        and row.fresh_evidence is True
        and row.failure_code is ConfigurationFailureCode.NONE
        and not row.cause
    )


def _verify_client_observation(
    kind: ServiceVerificationKind,
    row: ServiceVerificationResult,
    device: str,
    parameters: Sp2MixedRunParameters,
    gateway: str,
) -> None:
    if kind in {_KIND.HTTP_FETCH, _KIND.HTTP_BY_HOSTNAME}:
        target = _SERVER_ADDRESS if kind is _KIND.HTTP_FETCH else parameters.hostname
        _verify_http_observation(
            row,
            device,
            target,
            parameters.marker,
            by_name=kind is _KIND.HTTP_BY_HOSTNAME,
        )
        return
    negative_token = hashlib.sha256(row.service_id.encode("utf-8")).hexdigest()[:8]
    method, expected = {
        _KIND.CLIENT_GATEWAY: (
            "typed_client_getter:HostIpProcess.getDefaultGateway",
            {"gateway": gateway},
        ),
        _KIND.CLIENT_DNS_SERVER: (
            "typed_client_getter:DnsClient.getServerIp",
            {"server_address": _SERVER_ADDRESS},
        ),
        _KIND.DNS_RESOLUTION: (
            "typed_pc_ping_hostname_fresh_output",
            {"hostname": parameters.hostname, "address": _SERVER_ADDRESS},
        ),
        _KIND.DNS_NEGATIVE_CONTROL: (
            "typed_pc_ping_hostname_negative_control",
            {"hostname": f"missing-{negative_token}.example.local", "resolved": False},
        ),
    }[kind]
    if (
        row.evidence_kind is not ServiceEvidenceKind.BEHAVIORAL
        or row.evidence_method != method
        or any(
            type(row.observed.get(key)) is not type(value) or row.observed[key] != value
            for key, value in expected.items()
        )
    ):
        raise ValueError("A required client observation differs from its fixture.")


def _verify_http_observation(
    row: ServiceVerificationResult,
    device: str,
    target: str,
    marker: str,
    *,
    by_name: bool,
) -> None:
    observed = row.observed
    kind = (
        ServiceEvidenceKind.COMPOSED_BEHAVIORAL
        if by_name
        else ServiceEvidenceKind.BEHAVIORAL
    )
    if (
        row.evidence_kind is not kind
        or row.evidence_method != "http_client_fresh_content"
        or observed.get("owner_device") != device
        or observed.get("target") != target
        or observed.get("selected_url") != f"http://{target}/"
        or observed.get("selected_path") != "/"
        or observed.get("scheme") != "http"
        or observed.get("marker") != marker
        or observed.get("released") != "released"
        or any(
            observed.get(field) is not True
            for field in (
                "selected_url_is_input",
                "owner_read",
                "go_result",
                "request_started",
            )
        )
    ):
        raise ValueError("HTTP evidence identifies another request, owner or page.")
    if row.trace:
        start, inspect = row.trace[0], row.trace[-1]
        if (
            all(
                step.performed
                and step.dispatch == DispatchFact.ACCEPTED
                and step.result == ResultFact.CORRELATED
                for step in (start, inspect)
            )
            and (start.label, start.outcome) == ("start", "request_started")
            and not start.marker_present
            and inspect.index > start.index
            and (inspect.label, inspect.outcome) == ("inspect", "content_read")
            and inspect.content_changed
            and inspect.marker_present
            and inspect.content_length >= len(marker)
        ):
            return
    raise ValueError("HTTP evidence lacks a correlated fetch of the run's page.")


def _verify_lease(
    row: ServiceVerificationResult, lease: Mapping[str, Any], pool: str
) -> None:
    mac = normalized_mac(str(row.observed.get("client_mac", "")))
    if (
        row.evidence_kind is not ServiceEvidenceKind.BEHAVIORAL
        or row.evidence_method != "native_dhcp_group_state"
        or row.claim_level != "attributed_to_effective_server_pool"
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
    stable = row.observed["stable_samples"]
    samples = row.observed["samples"]
    readings = json.loads(str(row.observed["client_readings_json"]))
    if (
        type(stable) is not int
        or type(samples) is not int
        or not 2 <= stable <= samples
        or not isinstance(readings, list)
        or len(readings) < stable
    ):
        raise ValueError("The durable lease did not retain two stable samples.")
    for sample, observed in enumerate(readings[-stable:], start=samples - stable + 1):
        if (
            not isinstance(observed, dict)
            or type(observed.get("sample")) is not int
            or observed["sample"] != sample
            or observed.get("mode") is not True
            or observed.get("reading") != "assigned"
            or observed.get("join") != "exact"
            or observed.get("ipv4") != lease["client_ipv4"]
            or normalized_mac(str(observed.get("mac", ""))) != mac
        ):
            raise ValueError("An apparent stable lease sample differs from its client.")
