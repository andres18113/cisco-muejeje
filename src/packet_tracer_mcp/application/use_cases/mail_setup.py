"""Decide whether a paired state-only record can support a separate mail grant."""

from packet_tracer_mcp.application.server_service_qualification.contracts import (
    Q3ProductContract,
)
from packet_tracer_mcp.application.use_cases.foundational_evidence import (
    derive_service_foundational_statuses,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationPlan,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationApplicationResult,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import DeploymentManifest
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    EnablePop3Service,
    EnableSmtpService,
    EnsureEmailAccount,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    ServiceRunRecord,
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


def paired_mail_setup(
    record: ServiceRunRecord,
    fixture: Q3ProductContract,
    manifest: DeploymentManifest,
    *,
    catalog_hash: str,
) -> bool:
    """Validate the complete pinned setup without authorizing any operation."""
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
        and _actions_match(record, fixture)
        and _readbacks_match(record, fixture)
    )
