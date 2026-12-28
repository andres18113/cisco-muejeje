"""Decide whether a paired state-only record can support a separate mail grant."""

import re
from collections.abc import Callable
from dataclasses import dataclass, is_dataclass, replace
from hashlib import sha256
from typing import Protocol

from packet_tracer_mcp.application.server_service_qualification.contracts import (
    Q3ProductContract,
)
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    _e5_closure,
)
from packet_tracer_mcp.application.use_cases.foundational_evidence import (
    derive_service_foundational_statuses,
)
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    SERVER_PT_BUILD,
)
from packet_tracer_mcp.application.use_cases.service_path_admission import (
    path_admission,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationPlan,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationApplicationResult,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    DeploymentManifest,
    deployment_manifest_semantic_hash,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    EnablePop3Service,
    EnableSmtpService,
    EnsureEmailAccount,
    ServiceCapabilityRecords,
    ServicePlan,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    ServiceRunRecord,
    SourceTreeIdentity,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import (
    ServiceApplicationResult,
)
from packet_tracer_mcp.domain.enterprise.services.qualification_product_evidence import (
    e5_foundation_cause,
    service_result_cause,
)
from packet_tracer_mcp.domain.enterprise.services.service_capability_resolution import (
    provenance_by_key,
)


@dataclass(frozen=True, kw_only=True)
class RoutedMailReadback:
    """Current host evidence for one grant, before either account is read.

    The trusted observer retains the underlying facts and checks both PCs
    against the same server. A reachable address and enabled listeners
    establish no SMTP or POP3 transaction, authentication or receipt.
    """

    grant_digest: str
    challenge: str
    profiles: bool
    addresses: bool
    gateways: bool
    vlan_forwarding: bool
    bidirectional_paths: bool
    ip_reachability: bool
    smtp_enabled: bool
    pop3_enabled: bool

    def accepts(self, grant_digest: str, challenge: str) -> bool:
        """Reject stale, misbound or incomplete network observations."""
        return (
            type(self.grant_digest) is str
            and self.grant_digest == grant_digest
            and type(self.challenge) is str
            and self.challenge == challenge
            and all(
                value is True
                for value in (
                    self.profiles,
                    self.addresses,
                    self.gateways,
                    self.vlan_forwarding,
                    self.bidirectional_paths,
                    self.ip_reachability,
                    self.smtp_enabled,
                    self.pop3_enabled,
                )
            )
        )


def private_mail_domain(scope: str) -> str:
    """Return the measured two-label spelling for an isolated IP-only fixture."""
    if not re.fullmatch(r"sp3c-a[123]-[0-9]{2,6}", scope):
        raise ValueError("Unknown mail campaign.")
    suffix = sha256(scope.encode()).hexdigest()[:12]
    return (
        "x"
        + suffix.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
        + ".com"
    )


def mail_setup_episode(scope: str, pair: tuple[str, str] | None) -> int:
    """Keep routed labels exclusive to the single approved pair for each scenario."""
    if pair is None and not scope.startswith(("sp3c-a2-", "sp3c-a3-")):
        return 1
    matched = re.fullmatch(r"sp3c-a([23])-[0-9]{2,6}", scope)
    if matched and type(pair) is tuple and all(type(name) is str for name in pair):
        episode = int(matched[1])
        expected = ("user04", "user01") if episode == 2 else ("user07", "user01")
        if pair == expected:
            return episode
    raise ValueError("Invalid private routed mail scope or pair.")


def _journal_matches(
    result: ConfigurationApplicationResult | ServiceApplicationResult, plan_id: str
) -> bool:
    journal = result.execution_journal
    if (
        journal is None
        or journal.plan_id != plan_id
        or journal.deployment_id != result.deployment_id
        or journal.preflight_errors
        or journal.transport_unknown
        or journal.cleanup_undid_mutations
        or journal.cleanup_status.value != "not_attempted"
        or journal.dirty_state != result.dirty_state
    ):
        return False
    effects = [a for a in result.action_results if a.status.value != "skipped"]
    return len(effects) == len(journal.entries) and all(
        entry.ordinal == ordinal
        and entry.action_id == row.action_id
        and entry.operation == row.operation
        and entry.disposition == row.disposition
        and entry.dispatch == row.dispatch
        and entry.result == row.result
        and entry.residual_change is row.residual_change
        and entry.cause == row.cause
        and entry.batch_id == row.batch_id
        for ordinal, (entry, row) in enumerate(
            zip(journal.entries, effects, strict=True), 1
        )
    )


def _addresses_match(
    result: ConfigurationApplicationResult, plan: ConfigurationPlan
) -> bool:
    """Bind fresh foundational observations to the planned addresses."""
    addresses = {
        a.id: a for a in plan.actions if isinstance(a, SetEndpointStaticAddress)
    }
    if any(
        not (
            (row.status.value == "applied" and row.failure_code.value == "none")
            or (
                row.action_id not in addresses
                and row.status.value == "skipped"
                and row.failure_code.value == "out_of_scope"
            )
        )
        for row in result.action_results
    ):
        return False
    expected = sorted((e.id, e.action_id) for e in plan.verification_expectations)
    if (
        sorted((v.expectation_id, v.action_id) for v in result.verification_results)
        != expected
    ):
        return False
    for row in result.verification_results:
        action = addresses.get(row.action_id)
        if action is None:
            continue
        if row.convergence is None:
            return False
        details = row.convergence.details
        observed = details.get("last_observation")
        if not (
            details.get("device_name") == action.device_name
            and details.get("interface") == action.interface
            and isinstance(observed, dict)
            and observed.get("ipv4") == action.ipv4
            and observed.get("netmask") == action.netmask
        ):
            return False
    return True


def _actions_match(record: ServiceRunRecord, fixture: Q3ProductContract) -> bool:
    result = record.service_result
    actions = {a.id: a for a in fixture.service_plan.actions}
    if (
        result is None
        or sorted(record.selected_action_ids) != sorted(actions)
        or service_result_cause(result, set(actions))
    ):
        return False
    limits = []
    for row in result.action_results:
        action = actions[row.action_id]
        cause = ""
        if isinstance(action, EnsureEmailAccount):
            if row.transition.value != "changed":
                return False
            cause = "footprint_partial:email_account_credential"
        elif isinstance(action, ConfigureEmailClient):
            cause = "footprint_partial:email_client_password"
        elif not isinstance(action, (EnablePop3Service, EnableSmtpService)):
            return False
        if cause:
            limits.append(f"residue_unknown:{row.action_id}:{cause}")
        reasserted = (
            not cause
            and row.status.value == "reasserted"
            and row.operation.value == "set_value"
            and row.disposition.value == "reasserted"
            and row.transition.value == "unchanged"
            and row.footprint.value == "covered"
            and row.residual_change is False
        )
        if not (
            (row.status.value == "applied" or reasserted)
            and row.received_mutation is not None
            and row.received_mutation.operation == row.operation
            and row.operation.value
            == (
                "ensure_present"
                if isinstance(action, EnsureEmailAccount)
                else "set_value"
            )
            and row.footprint.value == ("partial" if cause else "covered")
            and row.residual_change is False
            and row.attempted is True
            and row.dispatch.value == "accepted"
            and row.result.value == "correlated"
            and row.postcondition.value == "satisfied"
            and row.failure_code.value == "none"
            and row.cause == cause
        ):
            return False
    return sorted(result.limitations) == sorted(limits) and set(limits) <= set(
        record.limitations
    )


def _readbacks_match(record: ServiceRunRecord, fixture: Q3ProductContract) -> bool:
    result = record.service_result
    if result is None:
        return False
    clients = sorted(
        (a.host_device_id, a.host_device_name, a.host_model)
        for a in fixture.service_plan.actions
        if isinstance(a, ConfigureEmailClient)
    )
    checks = sorted(
        (e.id, e.service_id) for e in fixture.service_plan.verification_expectations
    )
    service_ids = sorted({sid for _, sid in checks})
    smtp = next(
        s.id for s in fixture.service_plan.services if s.service_type.value == "smtp"
    )
    direct = {
        e.id
        for e in fixture.service_plan.verification_expectations
        if not e.client_device_id
    }
    if not (
        sorted(record.selected_clients) == [cid for cid, _, _ in clients]
        and sorted(
            (x.client_device_id, x.deployed_name, x.model) for x in record.clients
        )
        == clients
        and sorted(record.selected_service_ids) == service_ids
        and sorted(
            (x.expectation_id, x.service_id) for x in result.verification_results
        )
        == checks
        and all(
            (
                set(x.observed) == {"enabled"}
                and x.observed["enabled"] is True
                and x.claim_level == "direct_service_state"
                and x.evidence_method == "structured_service_getters"
                and x.limitations
                == (["credential_claim:unverified"] if x.service_id == smtp else [])
                if x.expectation_id in direct
                else not x.observed
                and x.claim_level == "direct_client_state"
                and x.evidence_method == "structured_email_client_getters"
                and x.limitations == ["password_not_read"]
            )
            and x.evidence_kind.value == "direct_state"
            and not x.cause
            and x.fresh_evidence is True
            and x.observation.value == "observed"
            and x.status.value == "verified"
            and x.failure_code.value == "none"
            for x in result.verification_results
        )
    ):
        return False
    services = sorted(
        (a.service_id, a.service_type.value)
        for a in fixture.service_plan.actions
        if isinstance(a, (EnableSmtpService, EnablePop3Service))
    )
    if sorted(
        (x.service_id, x.required, sorted(x.selected_clients)) for x in record.services
    ) != sorted(
        (s.id, s.required, sorted(s.client_device_ids))
        for s in fixture.service_plan.services
    ):
        return False
    for outcomes in (record.services, result.services):
        if not (
            sorted((x.service_id, x.service_type.value) for x in outcomes) == services
            and all(
                x.application_status.value == "applied"
                and x.direct_readback_status.value == "verified"
                and x.behavioral_status.value == "unknown"
                and x.usability_status.value == "applied"
                for x in outcomes
            )
        ):
            return False
    expected = {
        e.client_device_id: (e.service_id, e.id)
        for e in fixture.service_plan.verification_expectations
        if e.client_device_id
    }
    return all(
        len(x.results) == 1
        and all(
            r.required is True
            and r.status.value == "verified"
            and r.service_type.value == "smtp"
            and len(r.checks) == 1
            and key == r.service_id
            and expected.get(x.client_device_id) == (key, r.checks[0].expectation_id)
            and r.checks[0].kind.value == "email_client_state"
            and r.checks[0].required is True
            and r.checks[0].observation.value == "observed"
            and r.checks[0].failure_code.value == "none"
            and r.checks[0].claim_level == "direct_client_state"
            and r.limitations == r.checks[0].limitations == ["password_not_read"]
            and not r.checks[0].cause
            and r.checks[0].fresh_evidence is True
            and r.checks[0].status.value == "verified"
            for key, r in x.results.items()
        )
        for x in record.clients
    )


def _routed_setup_matches(
    cfg: ConfigurationApplicationResult,
    fixture: Q3ProductContract,
    pair: tuple[str, str],
) -> bool:
    """Recheck the plan and the applied E5 closure without claiming live reachability."""
    plan = fixture.service_plan
    services = {service.service_type.value: service for service in plan.services}
    if len(plan.services) != 2 or services.keys() != {"smtp", "pop3"}:
        return False
    smtp, pop3 = services["smtp"], services["pop3"]
    clients = {
        a.username: a for a in plan.actions if isinstance(a, ConfigureEmailClient)
    }
    sender, recipient = (clients.get(name) for name in pair)
    if not (
        sender
        and recipient
        and smtp.protocol == pop3.protocol == "tcp"
        and smtp.ports == [25]
        and pop3.ports == [110]
        and smtp.host_device_id == pop3.host_device_id
        and smtp.address == pop3.address == sender.smtp_server == recipient.pop3_server
        and {sender.host_device_id, recipient.host_device_id}
        <= set(smtp.client_device_ids)
    ):
        return False

    # State-only POP3 has no client list. Its selected recipient uses the
    # very same server and bidirectional IP path compiled for that PC.
    refused, routes = path_admission(
        fixture.configuration_plan, plan, plan.services, links=fixture.topology.links
    )
    submission = routes.get((smtp.id, sender.host_device_id))
    retrieval = routes.get((smtp.id, recipient.host_device_id))
    if refused or not retrieval:
        return False
    if sender.site_id == recipient.site_id:
        if submission is not None or not retrieval.single_gateway:
            return False
    elif not (
        submission
        and submission.single_gateway
        and retrieval.forward
        and retrieval.reverse
    ):
        return False

    required = _e5_closure(
        fixture.configuration_plan,
        plan,
        plan.services,
        extra_action_ids=sorted(
            {key for route in routes.values() for key in route.action_ids}
        ),
    )
    applied = {
        row.action_id for row in cfg.action_results if row.status.value == "applied"
    }
    endpoints = {
        action.id
        for action in fixture.configuration_plan.actions
        if isinstance(action, SetEndpointStaticAddress)
    }
    checks = [row for row in cfg.verification_results if row.action_id in required]
    return required == applied == {row.action_id for row in checks} and all(
        row.fresh_evidence is True
        and (row.action_id in endpoints or row.status.value == "verified")
        for row in checks
    )


def paired_mail_setup(
    record: ServiceRunRecord,
    fixture: Q3ProductContract,
    manifest: DeploymentManifest,
    *,
    catalog_hash: str,
    private_routed_pair: tuple[str, str] | None = None,
) -> bool:
    """Validate the complete pinned setup without authorizing any operation."""
    try:
        episode = mail_setup_episode(
            manifest.deployment_id.removeprefix("qualification/"), private_routed_pair
        )
    except ValueError:
        return False
    cfg = record.configuration_result
    srv = record.service_result
    foundations = {
        r.configuration_action_id
        for r in fixture.service_plan.foundational_requirements
        if r.configuration_action_id
    }
    version = manifest.backend_version
    return (
        record.bound is True
        and len(record.clients) == (2, 6, 9)[episode - 1]
        and record.completed_at is not None
        and record.persisted_stage is not None
        and record.persisted_stage.value == "completed"
        and record.status.value == "partial"
        and record.refusal_code.value == "none"
        and not record.persist_error
        and not record.blocked_reason
        and not record.e5_effect_uncertain
        and not record.nonces
        and record.identity_matches(
            deployment_id=manifest.deployment_id,
            manifest_hash=manifest.semantic_hash,
            configuration_semantic_hash=fixture.configuration_plan.semantic_hash,
            environment_fingerprint_hash=manifest.environment_fingerprint.semantic_hash,
        )
        and record.physical_topology_hash == manifest.physical_topology_hash
        and record.configuration_plan_id == fixture.configuration_plan.id
        and record.service_semantic_hash == fixture.service_plan.semantic_hash
        and record.capability_snapshot.catalog_hash == catalog_hash
        and record.capability_snapshot.provenance_by_key
        == provenance_by_key(fixture.service_capabilities)
        and record.capability_snapshot.packet_tracer_version == version
        and record.packet_tracer_version == version
        and record.foundational_statuses.keys() == foundations
        and cfg is not None
        and srv is not None
        and cfg.status.value in ("applied", "partial", "verified")
        and srv.service_plan_id == fixture.service_plan.id
        and record.foundational_statuses
        == derive_service_foundational_statuses(fixture.service_plan, cfg)
        and not e5_foundation_cause(
            cfg,
            record.foundational_statuses,
            {a.id for a in fixture.configuration_plan.actions},
        )
        and cfg.config_semantic_hash
        == record.configuration_semantic_hash
        == srv.source_configuration_hash
        and srv.service_semantic_hash == record.service_semantic_hash
        and srv.status.value == "partial"
        and all(
            x.failure_code.value == "none"
            and not x.preflight_errors
            and x.deployment_id == record.deployment_id
            and x.source_topology_hash == record.physical_topology_hash
            and x.runtime_context.backend_version == version
            and x.runtime_context.backend == manifest.backend
            and x.runtime_context.environment_fingerprint
            == manifest.environment_fingerprint
            and x.runtime_context.capability_snapshot_hash == catalog_hash
            for x in (cfg, srv)
        )
        and _journal_matches(cfg, fixture.configuration_plan.id)
        and _journal_matches(srv, fixture.service_plan.id)
        and _addresses_match(cfg, fixture.configuration_plan)
        and (
            private_routed_pair is None
            or _routed_setup_matches(cfg, fixture, private_routed_pair)
        )
        and _actions_match(record, fixture)
        and _readbacks_match(record, fixture)
    )


class _MailSetupProfile(Protocol):
    """Read the selected deployment and private mail options without a CLI dependency."""

    @property
    def manifest(self) -> DeploymentManifest: ...

    @property
    def service_plan(self) -> ServicePlan: ...

    @property
    def private_a1(self) -> bool: ...

    @property
    def private_routed_pair(self) -> tuple[str, str] | None: ...


def _devices(manifest: DeploymentManifest) -> list[tuple[str, str, str]]:
    return sorted(
        (b.semantic_device_id, b.deployed_name, b.model) for b in manifest.bindings
    )


def mail_clients(
    fixture: _MailSetupProfile, request: MailRequest
) -> tuple[ConfigureEmailClient, ConfigureEmailClient]:
    """Resolve the single approved pair without accepting caller-supplied addresses."""
    clients = [
        a for a in fixture.service_plan.actions if isinstance(a, ConfigureEmailClient)
    ]
    by_id = {a.host_device_id: a for a in clients}
    pair = fixture.private_routed_pair
    scope = fixture.manifest.deployment_id.removeprefix("qualification/")
    episode = mail_setup_episode(scope, pair)
    expected_count = (2, 6, 9)[episode - 1]
    if type(request) is MailRequest and len(clients) == len(by_id) == expected_count:
        sender = by_id.get(request.sender_device_id)
        recipient = by_id.get(request.recipient_device_id)
        if (
            sender
            and recipient
            and sender != recipient
            and sender.smtp_server == recipient.smtp_server
            and (
                pair is None
                or (
                    not fixture.private_a1
                    and request.deployment_id == fixture.manifest.deployment_id
                    and request.mode == "dispatch_and_observe"
                    and (sender.username, recipient.username) == pair
                    and sender.smtp_server
                    == sender.pop3_server
                    == recipient.pop3_server
                )
            )
        ):
            return sender, recipient
    raise ValueError("Invalid mail pair")


def account_binding(
    sender: ConfigureEmailClient, recipient: ConfigureEmailClient
) -> tuple[str, str, str]:
    """Derive the physical sender and both account pins from setup."""
    return (
        sender.host_device_name,
        sha256(sender.mail_id.encode()).hexdigest(),
        sha256(recipient.mail_id.encode()).hexdigest(),
    )


@dataclass(frozen=True)
class MailSetupAuthority:
    """Check one setup and its account pins without granting dispatch or replay rights.

    Reconstruct the canonical product contract before reading one deployment
    record. The record reader returns the parsed bytes, path and their digest.
    Never reuse a prior admission or expose private provider diagnostics.
    """

    rebuild: Callable[[int, str, bool, tuple[str, str] | None], Q3ProductContract]
    read_setup: Callable[[str, str], tuple[ServiceRunRecord, str, str]]
    catalog_hash: Callable[[ServiceCapabilityRecords], str]

    def verify_setup(
        self,
        fixture: _MailSetupProfile,
        manifest: DeploymentManifest,
        *,
        run_id: str,
        record_sha256: str,
        source_sha: str,
        source_tree: str,
    ) -> bool:
        """Reconstruct the exact selected contract and verify the pinned public receipt."""
        try:
            scope = re.fullmatch(
                r"qualification/([a-z0-9][a-z0-9-]{0,63})", manifest.deployment_id
            )
            env = manifest.environment_fingerprint
            if not (
                scope
                and (not scope[1].startswith("sp3c-a1-") or fixture.private_a1 is True)
                and re.fullmatch("[0-9a-f]{64}", record_sha256)
                and all(
                    re.fullmatch("[0-9a-f]{40}", value)
                    for value in (source_sha, source_tree)
                )
                and env.backend == manifest.backend == "packet_tracer"
                and env.backend_version == manifest.backend_version == SERVER_PT_BUILD
                and env.bridge_transport == "http"
                and env.runtime_mode == "logical-workspace"
                and deployment_manifest_semantic_hash(manifest)
                == manifest.semantic_hash
            ):
                return False
            pair = fixture.private_routed_pair
            episode = mail_setup_episode(scope[1], pair)
            expected = self.rebuild(episode, scope[1], fixture.private_a1, pair)
            # Fixture timestamps vary per composition. The deployed manifest is
            # separately pinned by its own hash and the exact public receipt.
            planned = fixture.manifest.model_copy(
                update={"created_at": expected.manifest.created_at}
            )
            if not (
                is_dataclass(fixture)
                and replace(fixture, manifest=planned) == expected
                and _devices(manifest) == _devices(expected.manifest)
                and manifest.physical_topology_hash
                == expected.manifest.physical_topology_hash
            ):
                return False
            record, _, digest = self.read_setup(manifest.deployment_id, run_id)
            return (
                digest == record_sha256
                and record.run_id == run_id
                and record.run_label == scope[1].upper()
                and record.source_tree
                == SourceTreeIdentity(sha=source_sha, tree=source_tree, dirty=False)
                and record.packet_tracer_version == SERVER_PT_BUILD
                and record.transport == "http"
                and paired_mail_setup(
                    record,
                    expected,
                    manifest,
                    catalog_hash=self.catalog_hash(expected.service_capabilities),
                    private_routed_pair=pair,
                )
            )
        except Exception:
            # Provider and validation diagnostics may contain sensitive material.
            return False

    def verify_grant(
        self,
        grant: AccountGrant,
        fixture: _MailSetupProfile,
        manifest: DeploymentManifest,
        *,
        source_sha: str,
        source_tree: str,
        session_digest: str,
    ) -> bool:
        """Bind account permissions to the two exact clients on the owned session.

        The host must independently observe the current session and source.
        This checks the setup and membership only, never a mail password.
        """
        try:
            if not (
                type(grant) is AccountGrant
                and grant.valid()
                and grant.session == session_digest
                and grant.manifest == manifest.semantic_hash
                and grant.request.deployment_id == manifest.deployment_id
                and self.verify_setup(
                    fixture,
                    manifest,
                    run_id=grant.request.configuration_run_id,
                    record_sha256=grant.record,
                    source_sha=source_sha,
                    source_tree=source_tree,
                )
            ):
                return False
            return account_binding(*mail_clients(fixture, grant.request)) == (
                grant.sender_name,
                grant.sender_account,
                grant.recipient_account,
            )
        except Exception:
            return False
