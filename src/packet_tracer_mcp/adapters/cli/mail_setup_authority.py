"""Read-only admission of one paired A1 public setup for private mail trials.

The caller supplies the independently authorized source and receipt. A positive
answer binds the setup only. It grants no permission to dispatch or read mail.
"""

import hashlib
import re
from dataclasses import replace

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import Sp3aFixture, sp3a_fixture
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    SERVER_PT_BUILD,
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
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    ServiceRunRecord,
    SourceTreeIdentity,
)
from packet_tracer_mcp.domain.enterprise.services.service_capability_resolution import (
    provenance_by_key,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)


def _devices(manifest: DeploymentManifest) -> list[tuple[str, str, str]]:
    return sorted(
        (b.semantic_device_id, b.deployed_name, b.model) for b in manifest.bindings
    )


def _actions_match(record: ServiceRunRecord, fixture: Sp3aFixture) -> bool:
    result = record.service_result
    actions = {a.id: a for a in fixture.service_plan.actions}
    if (
        result is None
        or sorted(record.selected_action_ids) != sorted(actions)
        or sorted(row.action_id for row in result.action_results) != sorted(actions)
    ):
        return False
    limits = []
    for row in result.action_results:
        action = actions[row.action_id]
        cause = ""
        if isinstance(action, EnsureEmailAccount):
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
            and row.attempted is True
            and row.dispatch.value == "accepted"
            and row.result.value == "correlated"
            and row.postcondition.value == "satisfied"
            and row.failure_code.value == "none"
            and row.cause == cause
        ):
            return False
    return sorted(result.limitations) == sorted(limits)


def _readbacks_match(record: ServiceRunRecord, fixture: Sp3aFixture) -> bool:
    result = record.service_result
    if result is None:
        return False
    clients = sorted(
        (a.host_device_id, a.host_device_name)
        for a in fixture.service_plan.actions
        if isinstance(a, ConfigureEmailClient)
    )
    checks = sorted(
        (e.id, e.service_id) for e in fixture.service_plan.verification_expectations
    )
    service_ids = sorted({sid for _, sid in checks})
    if not (
        sorted(record.selected_clients) == [cid for cid, _ in clients]
        and sorted((x.client_device_id, x.deployed_name) for x in record.clients)
        == clients
        and sorted(record.selected_service_ids) == service_ids
        and sorted(
            (x.expectation_id, x.service_id) for x in result.verification_results
        )
        == checks
        and all(
            x.fresh_evidence is True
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
            r.status.value == "verified"
            and r.service_type.value == "smtp"
            and len(r.checks) == 1
            and key == r.service_id
            and expected.get(x.client_device_id) == (key, r.checks[0].expectation_id)
            and r.checks[0].kind.value == "email_client_state"
            and r.checks[0].required is True
            and r.checks[0].observation.value == "observed"
            and r.checks[0].failure_code.value == "none"
            and r.checks[0].fresh_evidence is True
            and r.checks[0].status.value == "verified"
            for key, r in x.results.items()
        )
        for x in record.clients
    )


def _paired(
    record: ServiceRunRecord, fixture: Sp3aFixture, manifest: DeploymentManifest
) -> bool:
    cfg = record.configuration_result
    srv = record.service_result
    digest = capability_snapshot_hash(fixture.service_capabilities)
    return (
        record.bound is True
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
        and record.capability_snapshot.catalog_hash == digest
        and record.capability_snapshot.provenance_by_key
        == provenance_by_key(fixture.service_capabilities)
        and bool(record.foundational_statuses)
        and all(x.value == "verified" for x in record.foundational_statuses.values())
        and cfg is not None
        and srv is not None
        and cfg.config_semantic_hash
        == record.configuration_semantic_hash
        == srv.source_configuration_hash
        and srv.service_semantic_hash == record.service_semantic_hash
        and srv.status.value == "partial"
        and all(
            x.failure_code.value == "none"
            and not x.preflight_errors
            and x.execution_journal is not None
            and x.execution_journal.transport_unknown is False
            and x.deployment_id == record.deployment_id
            and x.source_topology_hash == record.physical_topology_hash
            and x.runtime_context.capability_snapshot_hash == digest
            for x in (cfg, srv)
        )
        and _actions_match(record, fixture)
        and _readbacks_match(record, fixture)
    )


def verify_mail_setup(
    store: ServiceRunRecordStore,
    fixture: Sp3aFixture,
    manifest: DeploymentManifest,
    *,
    run_id: str,
    record_sha256: str,
    source_sha: str,
    source_tree: str,
) -> bool:
    """Reconstruct the two-PC contract and verify the pinned public receipt."""
    try:
        scope = re.fullmatch(
            r"qualification/([a-z0-9][a-z0-9-]{0,63})", manifest.deployment_id
        )
        env = manifest.environment_fingerprint
        if not (
            scope
            and re.fullmatch("[0-9a-f]{64}", record_sha256)
            and all(
                re.fullmatch("[0-9a-f]{40}", value)
                for value in (source_sha, source_tree)
            )
            and env.backend == manifest.backend == "packet_tracer"
            and env.backend_version == manifest.backend_version == SERVER_PT_BUILD
            and env.bridge_transport == "http"
            and env.runtime_mode == "logical-workspace"
            and deployment_manifest_semantic_hash(manifest) == manifest.semantic_hash
        ):
            return False
        expected = sp3a_fixture(1, SERVER_PT_BUILD, scope[1])
        # Fixture timestamps vary per composition. The deployed manifest is
        # separately pinned by its own hash and the exact public receipt.
        planned = fixture.manifest.model_copy(
            update={"created_at": expected.manifest.created_at}
        )
        if not (
            replace(fixture, manifest=planned) == expected
            and _devices(manifest) == _devices(expected.manifest)
            and manifest.physical_topology_hash
            == expected.manifest.physical_topology_hash
        ):
            return False
        record, _, digest = store.load_evidence(manifest.deployment_id, run_id)
        return (
            digest == record_sha256
            and record.run_id == run_id
            and record.run_label == scope[1].upper()
            and record.source_tree
            == SourceTreeIdentity(sha=source_sha, tree=source_tree, dirty=False)
            and record.packet_tracer_version == SERVER_PT_BUILD
            and record.transport == "http"
            and _paired(record, expected, manifest)
        )
    except Exception:
        # Provider and validation diagnostics may contain sensitive material.
        return False


def mail_clients(
    fixture: Sp3aFixture, request: MailRequest
) -> tuple[ConfigureEmailClient, ConfigureEmailClient]:
    """Resolve the single approved pair without accepting caller-supplied addresses."""
    clients = [
        a for a in fixture.service_plan.actions if isinstance(a, ConfigureEmailClient)
    ]
    by_id = {a.host_device_id: a for a in clients}
    if type(request) is MailRequest and len(clients) == len(by_id) == 2:
        sender = by_id.get(request.sender_device_id)
        recipient = by_id.get(request.recipient_device_id)
        if (
            sender
            and recipient
            and sender != recipient
            and sender.smtp_server == recipient.smtp_server
        ):
            return sender, recipient
    raise ValueError("Invalid mail pair")


def account_binding(
    sender: ConfigureEmailClient, recipient: ConfigureEmailClient
) -> tuple[str, str, str]:
    """Derive the physical sender and both account pins from setup."""
    return (
        sender.host_device_name,
        hashlib.sha256(sender.mail_id.encode()).hexdigest(),
        hashlib.sha256(recipient.mail_id.encode()).hexdigest(),
    )


def verify_mail_grant(
    grant: AccountGrant,
    store: ServiceRunRecordStore,
    fixture: Sp3aFixture,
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
            and verify_mail_setup(
                store,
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
