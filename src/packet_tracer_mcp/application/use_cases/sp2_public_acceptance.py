"""Verify the cited product evidence for one registered SP-2 workload."""

from collections import Counter, defaultdict

from ...domain.enterprise.models.configuration import (
    ConfigurationPlan,
    ConfigureDhcpRelay,
    VerificationKind,
)
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
    FieldVerificationStatus,
)
from ...domain.enterprise.models.deployment import DeploymentBinding, DeploymentManifest
from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from ...domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
    ServiceStage,
)
from ...domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    ServicePlan,
    ServiceType,
    ServiceVerificationExpectation,
    ServiceVerificationKind,
)
from ...domain.enterprise.models.service_qualification import (
    SP2_CAPACITY_SITE_CLIENTS,
    SP2_MIXED_CLIENT_KINDS,
    SP2_MIXED_SITE_CLIENTS,
    is_full_sha,
)
from ...domain.enterprise.models.service_run_record import ServiceRunRecord
from ...domain.enterprise.models.service_runtime import (
    ServiceVerificationResult,
)
from ...infrastructure.execution.dhcp_lease_reader import LeaseReaderContext
from .dhcp_recovery_census import DhcpRecoveryCensusTarget
from .sp2_public_dhcp_evidence import (
    LeaseSubject,
    authority_matches,
    lease_group_matches,
    lease_identity,
)
from .sp2_public_forwarding_evidence import forwarding_subjects_match

_KIND = ServiceVerificationKind
_CLIENT_READBACKS = {
    _KIND.CLIENT_GATEWAY: (
        "typed_client_getter:HostIpProcess.getDefaultGateway",
        ("gateway",),
    ),
    _KIND.CLIENT_DNS_SERVER: (
        "typed_client_getter:DnsClient.getServerIp",
        ("server_address",),
    ),
    _KIND.DNS_RESOLUTION: (
        "typed_pc_ping_hostname_fresh_output",
        ("hostname", "address"),
    ),
    _KIND.DNS_NEGATIVE_CONTROL: (
        "typed_pc_ping_hostname_negative_control",
        ("hostname",),
    ),
}


def sp2_public_record_findings(
    record: ServiceRunRecord,
    manifest: DeploymentManifest,
    configuration: ConfigurationPlan,
    services: ServicePlan,
    *,
    capacity: bool,
) -> tuple[str, ...]:
    """Require exact authority, client and forwarding evidence in the cited record."""
    e5, e6 = record.configuration_result, record.service_result
    if (
        not record.bound
        or record.status is not ServiceRunStatus.VERIFIED
        or record.refusal_code is not ServiceEntryRefusal.NONE
        or record.persisted_stage is not ServiceStage.COMPLETED
        or record.completed_at is None
        or record.persist_error
        or record.e5_effect_uncertain
        or e5 is None
        or e6 is None
        or e6.status is not ConfigurationApplicationStatus.VERIFIED
        or e5.execution_journal is None
        or e6.execution_journal is None
        or e5.execution_journal.transport_unknown
        or e6.execution_journal.transport_unknown
        or any(not release.resolved for release in record.releases)
    ):
        return ("product_not_durably_verified",)
    if (
        record.source_tree.dirty is not False
        or not is_full_sha(record.source_tree.sha)
        or not is_full_sha(record.source_tree.tree)
        or record.deployment_id != manifest.deployment_id
        or record.manifest_hash != manifest.semantic_hash
        or record.environment_fingerprint_hash
        != manifest.environment_fingerprint.semantic_hash
        or record.packet_tracer_version != manifest.backend_version
        or record.transport != "file"
        or record.physical_topology_hash != manifest.physical_topology_hash
        or record.physical_topology_hash != e5.source_topology_hash
        or record.physical_topology_hash != e6.source_topology_hash
        or record.configuration_semantic_hash != configuration.semantic_hash
        or record.configuration_semantic_hash != e5.config_semantic_hash
        or record.configuration_semantic_hash != e6.source_configuration_hash
        or record.service_semantic_hash != services.semantic_hash
        or record.service_semantic_hash != e6.service_semantic_hash
    ):
        return ("product_evidence_identity_mismatch",)

    bindings = {item.semantic_device_id: item for item in manifest.bindings}
    pool_actions = [
        item for item in services.actions if isinstance(item, ConfigureServerDhcpPool)
    ]
    hosts = {pool.host_device_id for pool in pool_actions}
    if len(hosts) != 1 or len(bindings) != len(manifest.bindings):
        return ("dhcp_server_identity_mismatch",)
    host_id = next(iter(hosts))
    try:
        census = DhcpRecoveryCensusTarget.from_plan(
            services,
            host_id,
            {key: item.deployed_name for key, item in bindings.items()},
        )
    except ValueError:
        return ("dhcp_cohort_binding_mismatch",)
    server = bindings.get(host_id)
    if (
        server is None
        or server.model != "Server-PT"
        or census.interface not in server.ports
    ):
        return ("dhcp_server_identity_mismatch",)

    site_clients = SP2_CAPACITY_SITE_CLIENTS if capacity else SP2_MIXED_SITE_CLIENTS
    groups = {site.casefold(): clients for site, clients in site_clients.items()}
    authorities = {item.service_id: item for item in record.dhcp_authorities}
    dhcp_services = {
        item.id: item
        for item in services.services
        if item.service_type is ServiceType.DHCP
    }
    if (
        len(pool_actions) != len(groups)
        or len(authorities) != len(record.dhcp_authorities)
        or authorities.keys() != dhcp_services.keys()
        or {item.site_id.casefold() for item in dhcp_services.values()} != groups.keys()
        or sum(pool.effective_pool_name == "serverPool" for pool in pool_actions) != 1
    ):
        return ("dhcp_authority_set_mismatch",)
    for pool in pool_actions:
        service = dhcp_services.get(pool.service_id)
        authority = authorities.get(pool.service_id)
        if (
            service is None
            or authority is None
            or any(
                identifier not in bindings for identifier in service.client_device_ids
            )
        ):
            return ("dhcp_authority_membership_mismatch",)
        members = [bindings[key].deployed_name for key in service.client_device_ids]
        if (
            Counter(members) != Counter(groups[service.site_id.casefold()])
            or Counter(authority.client_device_ids)
            != Counter(service.client_device_ids)
            or Counter(authority.action_ids) != Counter(service.action_ids)
            or set(authority.expectation_ids)
            != set(service.verification_expectation_ids)
            or authority.server_device_id != host_id
            or (authority.segment_id, authority.interface, authority.pool_name)
            != (pool.segment_id, pool.interface, pool.pool_name)
            or authority.effective_pool_name != pool.effective_pool_name
            or authority.pool_name_explicit != pool.pool_name_explicit
            or (pool.effective_pool_name == "serverPool")
            != (service.site_id.casefold() == "hq")
        ):
            return ("dhcp_authority_membership_mismatch",)

    findings = []
    if not _client_evidence_matches(record, services, census, bindings, pool_actions):
        findings.append("client_evidence_incomplete_or_conflicting")
    if not _forwarding_evidence_matches(
        record, configuration, services, pool_actions, bindings
    ):
        findings.append("relay_or_forwarding_evidence_incomplete")
    return tuple(findings)


def _client_evidence_matches(
    record: ServiceRunRecord,
    plan: ServicePlan,
    census: DhcpRecoveryCensusTarget,
    bindings: dict[str, DeploymentBinding],
    pool_actions: list[ConfigureServerDhcpPool],
) -> bool:
    """Join every client and server readiness row to its compiled expectation."""
    assert record.service_result is not None
    reported = {item.service_id: item for item in record.services}
    if len(reported) != len(record.services) or reported.keys() != {
        item.id for item in plan.services
    }:
        return False
    for item in plan.services:
        outcome = reported[item.id]
        if (
            outcome.service_type is not item.service_type
            or outcome.required != item.required
            or Counter(outcome.selected_clients) != Counter(item.client_device_ids)
            or (
                item.required
                and outcome.usability_status is not ActionExecutionStatus.VERIFIED
            )
        ):
            return False

    rows = record.service_result.verification_results
    observed = {row.expectation_id: row for row in rows}
    if len(observed) != len(rows) or set(observed) != {
        item.id for item in plan.verification_expectations
    }:
        return False

    pools = {pool.effective_pool_name: pool for pool in pool_actions}
    server_states = Counter()
    checks: dict[str, dict[str, ServiceVerificationExpectation]] = defaultdict(dict)
    for expectation in plan.verification_expectations:
        row = observed[expectation.id]
        if row.service_id != expectation.service_id or (
            expectation.required
            and (
                row.status is not ActionExecutionStatus.VERIFIED
                or not row.fresh_evidence
                or row.failure_code is not ConfigurationFailureCode.NONE
                or row.cause
                or row.evidence_kind is not expectation.evidence_kind
            )
        ):
            return False
        if expectation.client_device_id:
            checks[expectation.client_device_id][expectation.id] = expectation
        elif expectation.kind is ServiceVerificationKind.DHCP_SERVER_STATE:
            name = expectation.expected.get("effective_pool_name")
            pool = pools.get(name)
            if (
                pool is None
                or not expectation.required
                or pool.service_id != expectation.service_id
                or not authority_matches(row, pool, pools)
            ):
                return False
            server_states[name] += 1
    if server_states != Counter(name for name, _window in census.pool_windows):
        return False

    client_ids = Counter(client.client_device_id for client in record.clients)
    if (
        client_ids != Counter(checks.keys())
        or Counter(record.selected_clients) != client_ids
        or Counter(client.deployed_name for client in record.clients)
        != Counter(census.client_pools.keys())
    ):
        return False
    seen_ips, seen_macs = set(), set()
    ports = dict(census.clients)
    leases: dict[str, list[LeaseSubject]] = defaultdict(list)
    for client in record.clients:
        name = client.deployed_name
        binding = bindings.get(client.client_device_id)
        if (
            binding is None
            or binding.deployed_name != name
            or client.model != binding.model
            or binding.model != "PC-PT"
            or ports[name] not in binding.ports
        ):
            return False
        expected = checks[client.client_device_id]
        rendered = [
            (service, check)
            for service in client.results.values()
            for check in service.checks
        ]
        if Counter(check.expectation_id for _, check in rendered) != Counter(
            expected.keys()
        ) or not set(SP2_MIXED_CLIENT_KINDS) <= {
            item.kind for item in expected.values() if item.required
        }:
            return False
        for service, check in rendered:
            item = expected[check.expectation_id]
            row = observed[item.id]
            if (
                service.service_id != item.service_id
                or service.service_type is not reported[item.service_id].service_type
                or (
                    item.required
                    and service.status is not ActionExecutionStatus.VERIFIED
                )
                or check.kind is not item.kind
                or check.required != item.required
                or (
                    check.status,
                    check.observation,
                    check.fresh_evidence,
                    check.claim_level,
                    check.failure_code,
                    check.cause,
                )
                != (
                    row.status,
                    row.observation,
                    row.fresh_evidence,
                    row.claim_level,
                    row.failure_code,
                    row.cause,
                )
            ):
                return False
            if item.kind is _KIND.DHCP_LEASE:
                pool = census.client_pools[name]
                identity = lease_identity(row, pool)
                if identity is None:
                    return False
                address, mac = identity
                if address in seen_ips or mac in seen_macs:
                    return False
                seen_ips.add(address)
                seen_macs.add(mac)
                leases[pool.effective_pool_name].append(
                    LeaseSubject(row, name, ports[name], address, mac)
                )
            elif not _client_values_match(item, row, name):
                return False
    context = LeaseReaderContext(
        record.source_tree.sha,
        record.source_tree.tree,
        record.packet_tracer_version,
        record.transport,
    )
    return (
        len(seen_ips) == len(record.clients)
        and leases.keys() == pools.keys()
        and all(
            lease_group_matches(subjects, pools[name], pools, context)
            for name, subjects in leases.items()
        )
    )


def _client_values_match(
    expectation: ServiceVerificationExpectation,
    row: ServiceVerificationResult,
    deployed_name: str,
) -> bool:
    """Compare client observations to the compiled request and resolved owner."""
    kind = expectation.kind
    if kind in {_KIND.HTTP_FETCH, _KIND.HTTP_BY_HOSTNAME}:
        return _http_evidence_matches(expectation, row, deployed_name)
    if kind not in _CLIENT_READBACKS:
        return True
    method, keys = _CLIENT_READBACKS[kind]
    return (
        row.evidence_method == method
        and all(
            isinstance(expectation.expected.get(key), str)
            and bool(expectation.expected[key])
            and row.observed.get(key) == expectation.expected[key]
            for key in keys
        )
        and (
            kind is not _KIND.DNS_NEGATIVE_CONTROL
            or (
                expectation.expected.get("must_resolve") is False
                and row.observed.get("resolved") is False
            )
        )
    )


def _http_evidence_matches(
    expectation: ServiceVerificationExpectation,
    row: ServiceVerificationResult,
    deployed_name: str,
) -> bool:
    """Require the correlated request and fresh marker from its owned client."""
    target_key = "address" if expectation.kind is _KIND.HTTP_FETCH else "hostname"
    target = expectation.expected.get(target_key)
    marker = expectation.expected.get("marker")
    observed = row.observed
    if (
        not isinstance(target, str)
        or not target
        or not isinstance(marker, str)
        or not marker
        or row.evidence_method != "http_client_fresh_content"
        or row.claim_level != "independent_client_observation"
        or observed.get("owner_device") != deployed_name
        or observed.get("target") != target
        or observed.get("selected_url") != f"http://{target}/"
        or observed.get("selected_path") != "/"
        or observed.get("scheme") != "http"
        or observed.get("marker") != marker
        or observed.get("released") != "released"
        or not all(
            observed.get(field) is True
            for field in (
                "selected_url_is_input",
                "owner_read",
                "go_result",
                "request_started",
            )
        )
        or len(row.trace) < 2
        or any(step.label == "start" for step in row.trace[1:])
    ):
        return False
    start, inspect = row.trace[0], row.trace[-1]
    return (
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
    )


def _forwarding_evidence_matches(
    record: ServiceRunRecord,
    configuration: ConfigurationPlan,
    services: ServicePlan,
    pools: list[ConfigureServerDhcpPool],
    bindings: dict[str, DeploymentBinding],
) -> bool:
    """Require the expected E5 relay readbacks and both routed readiness gates."""
    assert record.configuration_result is not None
    local = next(
        pool.segment_id for pool in pools if pool.effective_pool_name == "serverPool"
    )
    remote = {pool.segment_id for pool in pools if pool.segment_id != local}
    relays = [
        item for item in configuration.actions if isinstance(item, ConfigureDhcpRelay)
    ]
    if Counter(item.segment_id for item in relays) != Counter(remote):
        return False
    relay_actions = {item.id for item in relays}
    expectations = {
        (item.id, item.action_id)
        for item in configuration.verification_expectations
        if item.kind is VerificationKind.DHCP_RELAY and item.action_id in relay_actions
    }
    readbacks = [
        item
        for item in record.configuration_result.verification_results
        if item.action_id in relay_actions
    ]
    if (
        len(expectations) != len(relays)
        or Counter((item.expectation_id, item.action_id) for item in readbacks)
        != Counter(expectations)
        or any(
            item.status is not ActionExecutionStatus.VERIFIED
            or item.evidence_method != "fresh_show_ip_interface_helper"
            or not item.fresh_evidence
            or any(
                item.fields.get(field) is not FieldVerificationStatus.VERIFIED
                for field in ("interface", "server_address")
            )
            for item in readbacks
        )
    ):
        return False

    return forwarding_subjects_match(record, configuration, services, bindings, pools)
