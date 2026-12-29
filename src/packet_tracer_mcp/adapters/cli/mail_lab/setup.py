"""Apply the existing E5/E6 product once and verify the persisted setup."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from packet_tracer_mcp.adapters.service_session import (
    SessionControls,
    compose_service_session,
    observe_source_tree,
)
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    ServiceInvocationBinding,
    TransportSelection,
    apply_enterprise_services,
)
from packet_tracer_mcp.application.use_cases.mail_flow import Refused, require
from packet_tracer_mcp.application.use_cases.server_pt_process_evidence import (
    SERVER_PT_BUILD,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceRunStatus,
    ServiceStage,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    EnablePop3Service,
    EnableSmtpService,
    EnsureEmailAccount,
)
from packet_tracer_mcp.domain.enterprise.services.service_capability_resolution import (
    provenance_by_key,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
)
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
)
from packet_tracer_mcp.infrastructure.execution.runtime_inventory import (
    normalize_runtime_inventory,
)
from packet_tracer_mcp.infrastructure.execution.secret_resolver import (
    secret_environment_name,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)

from .identity import ROOT


class Secrets:
    """Prime the standard per-run resolver without leaking variables to child processes."""

    def __init__(self, refs):
        """Bind this invocation without touching the bridge."""
        names = [secret_environment_name(x) for x in refs]
        require(
            len(set(names)) == len(refs) and not set(names).intersection(os.environ),
            "credential scope collision",
        )
        self.values = {r: secrets.token_hex(8) for r in refs}
        require(len(set(self.values.values())) == len(refs), "credential alias")

    def load(self, resolver):
        """Load one credential at a time and erase the variable on every path."""
        for ref, value in self.values.items():
            key = secret_environment_name(ref)
            require(key not in os.environ, "credential scope changed")
            try:
                os.environ[key] = value
                resolver.resolve(ref)
            finally:
                os.environ.pop(key, None)

    def check(self, text):
        """Refuse a cleartext credential before any persistent write."""
        require(
            not any(secret in text for secret in self.values.values()),
            "credential in output",
        )


class GuardedStore(ServiceRunRecordStore):
    """Check every write before the production atomic store sees it."""

    def __init__(self, root, protected):
        """Bind this invocation without touching the bridge."""
        super().__init__(root)
        self.protected = protected

    def _write(self, record, **kwargs):
        self.protected.check(record.model_dump_json(indent=2))
        return super()._write(record, **kwargs)


def layout(f, n):
    """Allow only the exact configuration actions and account mapping."""
    rows = f.service_plan.actions
    clients = [a for a in rows if isinstance(a, ConfigureEmailClient)]
    accounts = [a for a in rows if isinstance(a, EnsureEmailAccount)]
    smtp = [a for a in rows if isinstance(a, EnableSmtpService)]
    pop = [a for a in rows if isinstance(a, EnablePop3Service)]
    devices = {d.name: d.model for d in f.topology.devices}
    addresses = {
        a.device_name: a
        for a in f.configuration_plan.actions
        if isinstance(a, SetEndpointStaticAddress)
    }
    require(
        len(rows) == 2 * n + 2
        and len(clients) == len(accounts) == n
        and len(smtp) == len(pop) == 1
        and len(set(f.clients)) == len(set(f.secret_refs)) == n
        and len({a.username for a in accounts}) == n
        and smtp[0].domain_name == f.domain
        and all(a.host_device_name == f.mail_host for a in [*accounts, *smtp, *pop])
        and devices.get(f.mail_host) == "Server-PT"
        and all(devices.get(x) == "PC-PT" for x in f.clients)
        and set(addresses) == {*f.clients, f.mail_host}
        and {a.host_device_name: a.secret_ref for a in clients}
        == dict(zip(f.clients, f.secret_refs, strict=True))
        and {(a.username, a.secret_ref) for a in accounts}
        == {(a.username, a.secret_ref) for a in clients}
        and all(
            a.mail_id == a.username + "@" + f.domain
            and a.smtp_server == a.pop3_server == addresses[f.mail_host].ipv4
            for a in clients
        ),
        "configuration scope mismatch",
    )
    return clients, addresses


def manifest_for(f, fixed):
    """Bind the observed environment and normalized inventory to this topology."""
    environment = fixed.observe_environment("http")
    require(
        environment.backend_version == SERVER_PT_BUILD
        and environment.bridge_transport == "http",
        "build_or_channel_changed",
    )
    expected = {x.device_name: x for x in f.inventory}
    raw = fixed.query_inventory(tuple(expected), "http")
    require(type(raw) is list and len(raw) == len(expected), "missing inventory")
    for row in raw:
        require(
            type(row) is dict and ("ports" in row) != ("interfaces" in row),
            "ambiguous inventory",
        )
        entries = row.get("ports", row.get("interfaces"))
        require(type(entries) is list and bool(entries), "missing ports")
        names = (
            [p.get("name") if type(p) is dict else None for p in entries]
            if "ports" in row
            else entries
        )
        require(
            all(type(n) is str and n.strip() == n and n for n in names)
            and len(names) == len(set(names)),
            "ambiguous ports",
        )
    actual = normalize_runtime_inventory(raw)
    require(
        len(actual) == len(expected)
        and {x.device_name for x in actual} == expected.keys()
        and all(
            x.model == expected[x.device_name].model
            and set(expected[x.device_name].interfaces) <= set(x.interfaces)
            for x in actual
        ),
        "inventory_mismatch",
    )
    return build_deployment_manifest(
        f.topology,
        actual,
        fingerprint=environment,
        deployment_id=f.manifest.deployment_id,
    )


def _lan20_exclusions(f):
    """Exclude unused distribution links only for a proven same-switch LAN."""
    from packet_tracer_mcp.domain.enterprise.models.configuration import (
        ConfigureAccessPort,
        ConfigureHostname,
        ConfigureSvi,
        ConfigureTrunk,
        CreateVlan,
    )

    if len(f.clients) != 20:
        return set()
    actions = f.configuration_plan.actions
    ports = [a for a in actions if isinstance(a, ConfigureAccessPort)]
    access = {(a.device_name, a.data_vlan_id) for a in ports}
    require(len(access) == 1 and len(ports) == len(f.clients) + 1, "local_access_scope")
    switch, vlan = next(iter(access))
    links = {(e.device_a, e.port_a, e.device_b) for e in f.topology.links}
    require(
        {
            peer
            for owner, port, peer in links
            if owner == switch and port in {a.interface for a in ports}
        }
        == {f.mail_host, *f.clients},
        "local_access_paths",
    )
    return {
        a.id
        for a in actions
        if isinstance(a, (ConfigureHostname, ConfigureTrunk))
        or (
            isinstance(a, (ConfigureSvi, CreateVlan))
            and a.device_name != switch
            and a.vlan_id == vlan
        )
    }


def axes(result, f, save):
    """Explain the product's bounded partial outcome at the configuration layer."""
    from packet_tracer_mcp.domain.enterprise.models.configuration import (
        ConfigureHostname,
        ConfigureStaticRoute,
    )

    status = ActionExecutionStatus
    cfg = result.configuration_result
    srv = result.service_result
    require(cfg is not None and srv is not None, "missing runtime")
    require(
        all(
            r.failure_code.value == "none"
            and not r.preflight_errors
            and r.execution_journal is not None
            and r.execution_journal.transport_unknown is False
            for r in (cfg, srv)
        )
        and not result.blocked_reason
        and result.foundational_statuses
        and all(x is status.VERIFIED for x in result.foundational_statuses.values()),
        "uncertain_execution",
    )
    endpoints = {
        a.device_name: a
        for a in f.configuration_plan.actions
        if isinstance(a, SetEndpointStaticAddress)
    }
    sites = {d.name: d.site_id for d in f.topology.devices}
    server_site = sites[f.mail_host]
    required = {
        (sites[c], endpoints[f.mail_host].segment_id)
        for c in f.clients
        if sites[c] != server_site
    }
    required.update(
        (server_site, endpoints[c].segment_id)
        for c in f.clients
        if sites[c] != server_site
    )
    plan = {a.id: a for a in f.configuration_plan.actions}
    actions = {a.action_id: a for a in cfg.action_results}
    readings = {v.action_id: v for v in cfg.verification_results}
    require(
        len(actions)
        == len(cfg.action_results)
        == len(readings)
        == len(cfg.verification_results)
        == len(plan)
        and plan.keys() == actions.keys() == readings.keys(),
        "e5_coverage",
    )
    omitted = set(result.e5_effect_scope.excluded)
    local = _lan20_exclusions(f)
    require(not local or omitted == local, "local_e5_coverage")
    routes = []
    for key, action in plan.items():
        row = actions[key]
        read = readings[key]
        if key in omitted:
            require(
                (
                    key in local
                    or isinstance(action, (ConfigureHostname, ConfigureStaticRoute))
                )
                and row.status is read.status is status.SKIPPED
                and row.failure_code.value == "out_of_scope",
                "unexpected E5 omission",
            )
            continue
        require(
            row.status is status.APPLIED
            and row.failure_code.value == "none"
            and read.fresh_evidence,
            "E5 application",
        )
        if isinstance(action, SetEndpointStaticAddress):
            fields = {k: v.value for k, v in read.fields.items()}
            require(
                read.status in (status.PARTIAL, status.VERIFIED)
                and fields.get("ipv4") == fields.get("netmask") == "verified"
                and all(
                    v == "verified" or (k in ("gateway", "dns") and v == "unobservable")
                    for k, v in fields.items()
                ),
                "endpoint proof",
            )
        else:
            require(read.status is status.VERIFIED, "missing infrastructure proof")
        if isinstance(action, ConfigureStaticRoute):
            routes.append((sites[action.device_name], action.destination_segment_id))
    save(
        "routes",
        dict(
            required=sorted(required), verified=sorted(routes), excluded=sorted(omitted)
        ),
    )
    require(required <= set(routes), "required forward or return route missing")
    expected = {a.id: a for a in f.service_plan.actions}
    require(
        len(srv.action_results) == len(expected)
        and {r.action_id for r in srv.action_results} == expected.keys(),
        "e6_coverage",
    )
    limits = set()
    for row in srv.action_results:
        action = expected[row.action_id]
        reason = ""
        if isinstance(action, EnsureEmailAccount):
            reason = "footprint_partial:email_account_credential"
        if isinstance(action, ConfigureEmailClient):
            reason = "footprint_partial:email_client_password"
        if reason:
            limits.add("residue_unknown:" + row.action_id + ":" + reason)
        reasserted = (
            isinstance(action, (EnablePop3Service, EnableSmtpService))
            and row.status is status.REASSERTED
            and row.operation.value == "set_value"
            and row.disposition.value == "reasserted"
            and row.transition.value == "unchanged"
            and row.footprint.value == "covered"
            and row.residual_change is False
        )
        require(
            (row.status is status.APPLIED or reasserted)
            and row.failure_code.value == "none"
            and row.dispatch.value == "accepted"
            and row.result.value == "correlated"
            and row.postcondition.value == "satisfied"
            and row.attempted is True
            and row.cause == reason,
            "uncertain E6 action",
        )
    require(
        set(srv.limitations) == limits and srv.status.value == "partial",
        "unexpected_service_limitation",
    )
    for outcomes in (result.services, srv.services):
        require(
            sorted(x.service_type.value for x in outcomes) == ["pop3", "smtp"]
            and all(
                x.application_status is status.APPLIED
                and x.direct_readback_status is status.VERIFIED
                and x.behavioral_status is status.UNKNOWN
                and x.usability_status is status.APPLIED
                for x in outcomes
            ),
            "unexpected service axes",
        )
    require(
        len(result.clients) == len(f.clients)
        and {x.deployed_name for x in result.clients} == set(f.clients)
        and all(
            len(x.results) == 1
            and all(
                r.status is status.VERIFIED
                and r.service_type.value == "smtp"
                and len(r.checks) == 1
                and r.checks[0].fresh_evidence
                and r.checks[0].status is status.VERIFIED
                for r in x.results.values()
            )
            for x in result.clients
        ),
        "client_coverage",
    )


class ServiceBoundary:
    """Run an optional DHCP transition exactly once between E5 and the first E6 dispatch."""

    def __init__(self, runtime, transition):
        """Share the existing service runtime, including its secret resolver."""
        self._inner = runtime
        self._transition = transition
        self.entered = False
        self.ready = False

    def inventory(self):
        """Retain the bound inventory reader."""
        return self._inner.inventory()

    def verify(self, expectation):
        """Use the same runtime for direct account readback."""
        return self._inner.verify(expectation)

    def apply_actions(self, actions):
        """Never activate DHCP twice or proceed after a failed transition."""
        if not self.entered:
            self.entered = True
            self._transition()
            self.ready = True
        require(self.ready, "address_transition_failed")
        return self._inner.apply_actions(actions)


def configure(f, manifest, fixed, wire, grant, directory, transition, record):
    """Call the same use case as pt_apply_enterprise_services, with an observed manifest."""
    protected = Secrets(f.secret_refs)
    store = GuardedStore(directory / "services", protected)

    class ExactManifest:
        def latest_by_deployment_id(self, identifier):
            return manifest if identifier == manifest.deployment_id else None

    def source():
        observed = observe_source_tree(ROOT)
        require(
            observed.dirty is False
            and (observed.sha, observed.tree) == (grant.source, grant.tree),
            "source changed",
        )
        return observed

    ports = dict(
        send_and_wait=fixed.send_and_wait,
        dispatch_and_wait=fixed.dispatch_and_wait,
        send_payload=fixed.send_payload,
        query_inventory=fixed.query_inventory,
        observe_environment=fixed.observe_environment,
        record_store_factory=lambda: store,
    )
    bind = compose_service_session(
        **ports,
        select_transport=lambda: TransportSelection("http", datetime.now(UTC), True),
        observe_source_tree=source,
        controls=SessionControls(wait_allowance=wire.left),
    )
    bindings: list[ServiceInvocationBinding] = []

    def session():
        require(not bindings, "duplicate binding")
        bound = bind()
        bindings.append(bound)
        protected.load(bound.secret_resolver)

        return replace(
            bound,
            runtimes=replace(
                bound.runtimes,
                services=ServiceBoundary(bound.runtimes.services, transition),
            ),
        )

    protected.check(f.intent_json)
    wire.setup = True
    try:
        result = apply_enterprise_services(
            f.intent_json,
            deployment_id=manifest.deployment_id,
            packet_tracer_version=SERVER_PT_BUILD,
            manifest_store_factory=ExactManifest,
            import_preflight=ImportIsolationPreflight(ROOT),
            record_store_factory=lambda: store,
            session_factory=session,
            run_label=grant.job,
        )
    finally:
        wire.setup = False

    protected.check(json.dumps(result.compact_summary()))
    record(
        "service_result",
        dict(
            stage=result.stage.value,
            status=result.status.value,
            refusal=result.refusal_code.value,
            e5_uncertain=result.e5_effect_uncertain,
            configuration=result.configuration_result.failure_code.value
            if result.configuration_result
            else None,
            service=result.service_result.failure_code.value
            if result.service_result
            else None,
        ),
    )
    if result.service_result is None:
        raise Refused("public_result_unverified")
    require(
        len(bindings) == 1
        and result.status is ServiceRunStatus.PARTIAL
        and not result.refused
        and result.stage is result.persisted_stage is ServiceStage.COMPLETED
        and not result.persist_error
        and not result.e5_effect_uncertain
        and result.deployment_id == manifest.deployment_id
        and result.packet_tracer_version == SERVER_PT_BUILD
        and result.transport == "http",
        "public_result_unverified",
    )
    path = store.path_for(result.deployment_id, result.run_id)
    require(Path(result.record_path) == path, "public record identity mismatch")
    stored, cited, record_digest = store.load_evidence(
        result.deployment_id, result.run_id
    )
    raw = path.read_bytes()
    protected.check(raw.decode("utf-8"))
    require(
        Path(cited) == path and hashlib.sha256(raw).hexdigest() == record_digest,
        "record_changed_during_validation",
    )
    fields = {
        "run_id",
        "run_label",
        "deployment_id",
        "packet_tracer_version",
        "transport",
        "status",
        "refusal_code",
        "blocked_reason",
        "capability_snapshot",
        "e5_effect_scope",
        "e5_effect_uncertain",
        "configuration_result",
        "foundational_statuses",
        "service_result",
        "clients",
        "services",
        "releases",
        "operational_readiness",
        "dirty_state",
        "persisted_stage",
    }
    digest = capability_snapshot_hash(f.service_capabilities)
    require(
        stored.model_dump(mode="json", include=fields)
        == result.model_dump(mode="json", include=fields)
        and stored.source_tree == bindings[0].source_tree
        and stored.manifest_hash == manifest.semantic_hash
        and stored.configuration_semantic_hash == f.configuration_plan.semantic_hash
        and stored.service_semantic_hash == f.service_plan.semantic_hash
        and stored.capability_snapshot.catalog_hash == digest
        and stored.capability_snapshot.provenance_by_key
        == provenance_by_key(f.service_capabilities)
        and all(
            r is not None and r.runtime_context.capability_snapshot_hash == digest
            for r in (stored.configuration_result, stored.service_result)
        ),
        "durable_record_mismatch",
    )
    axes(result, f, record)
    rows = result.service_result.verification_results
    requested = f.service_plan.verification_expectations
    require(
        len(rows) == len(requested) > 0
        and {x.expectation_id for x in rows} == {x.id for x in requested}
        and all(
            x.status is ActionExecutionStatus.VERIFIED and x.fresh_evidence
            for x in rows
        ),
        "missing_service_checks",
    )
    record(
        "durable",
        dict(
            record_sha256=record_digest,
            checks=len(rows),
            catalog_sha256=digest,
        ),
    )

    return bindings[0].secret_resolver, record_digest
