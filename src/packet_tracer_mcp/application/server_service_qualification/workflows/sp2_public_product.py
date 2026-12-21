"""Qualify the registered SP-2 product over an owned qualification fixture."""

from __future__ import annotations

from ....domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
    ServiceStage,
    ServiceStageResult,
)
from ....domain.enterprise.models.service_qualification import (
    MeasurementConclusion,
    QualificationRecord,
    QualificationStage,
    ReleaseRecord,
)
from ....domain.enterprise.services.service_qualification_evidence import Assessment
from ..contracts import Sp2PublicProductContract
from ..execution import Execution
from ..fixtures import diagnostic_start
from ..sp2_product_observations import (
    observe_sp2_terminal,
    sp2_client_accepted,
    sp2_client_facts,
    sp2_fixture_mismatch,
    sp2_product_run,
)


def run_sp2_public_product(execution: Execution) -> None:
    """Run one public profile and leave terminal and cleanup to finalization."""
    contract = execution.product_contract
    boundaries = execution.run.boundaries
    observe_manifest = boundaries.sp2_public_manifest
    invoke = boundaries.sp2_public_product_entry
    if (
        not isinstance(contract, Sp2PublicProductContract)
        or observe_manifest is None
        or invoke is None
    ):
        execution.stop("sp2_public_contract_or_entry_absent")
        return
    if mismatch := sp2_fixture_mismatch(execution, contract):
        execution.stop(mismatch)
        return

    definition = execution.definition
    capacity = definition.stage is QualificationStage.SP2_PUBLIC_CAPACITY
    product_spec, terminal_spec = definition.experiments
    run = sp2_product_run(
        execution, contract, label="PUBLIC-CAPACITY" if capacity else "PUBLIC-MIXED"
    )

    def observe_terminal() -> None:
        observe_sp2_terminal(execution, contract, run)
        measurement = execution.measurement(terminal_spec.id)
        if measurement.conclusion is not MeasurementConclusion.SUPPORTED_IN_SAMPLE:
            execution.stop("sp2_public_terminal_incomplete")

    execution.register_terminal(
        (terminal_spec.id,), terminal_spec.procedure, observe_terminal
    )
    if not diagnostic_start(execution):
        return
    ids = (product_spec.id,)
    if not execution.selected(definition.step_ids[0]) or not execution.begin(
        ids, product_spec.procedure
    ):
        return
    accepted = False
    with (
        execution.ledger.ordinary_limit(
            operations=product_spec.planned_operations, leave_seconds=240
        ),
        execution.procedure(ids),
    ):
        with execution.ledger.purpose_of("sp2:public:bind_fixture"):
            manifest = observe_manifest(execution.bound, contract)
        with execution.ledger.effect_of("sp2:public:registered_product"):
            try:
                product = invoke(
                    execution.bound, manifest, execution.record.run_id, capacity
                )
            except (Exception, KeyboardInterrupt):
                execution.record.engine_residue.append("claim:product:unobserved")
                raise
        _record_receiver_claims(execution.record, product)
        rows = (
            {
                item.expectation_id: item
                for item in product.service_result.verification_results
            }
            if product.service_result is not None
            else {}
        )
        clients = sp2_client_facts(contract, rows)
        citations = [
            (read.step, read.subject, read.outcome)
            for read in product.admission.reads
            if read.subject in {"dhcp_cohort_grant", "dhcp_cohort_seal"}
        ]
        injected = "device_capability_catalog:injected" in product.limitations
        journal = (
            product.service_result.execution_journal if product.service_result else None
        )
        unknown = (
            product.status is ServiceRunStatus.UNKNOWN
            or product.e5_effect_uncertain
            or bool(journal and journal.transport_unknown)
        )
        matched_citation = citations == [
            ("A11", "dhcp_cohort_grant", contract.grant_id),
            ("A11", "dhcp_cohort_seal", contract.grant_seal),
        ]
        accepted = (
            product.status is ServiceRunStatus.VERIFIED
            and product.refusal_code is ServiceEntryRefusal.NONE
            and product.stage is ServiceStage.COMPLETED
            and product.persisted_stage is ServiceStage.COMPLETED
            and bool(product.record_path)
            and not product.persist_error
            and not unknown
            and not injected
            and product.deployment_id == manifest.deployment_id
            and product.transport == "file"
            and product.packet_tracer_version == manifest.backend_version
            and product.capability_snapshot.catalog_hash == contract.catalog_hash
            and matched_citation
            and set(clients) == set(run.clients)
            and all(sp2_client_accepted(item) for item in clients.values())
        )
        execution.conclude(
            product_spec.id,
            Assessment(
                MeasurementConclusion.SUPPORTED_IN_SAMPLE
                if accepted
                else MeasurementConclusion.INCONCLUSIVE,
                facts={
                    "entry_surface": "registered_mcp_product",
                    "product_summary": product.compact_summary(),
                    "product_record_path": product.record_path,
                    "product_device_catalog_injected": injected,
                    "cohort_grant_id": contract.grant_id if matched_citation else "",
                    "cohort_seal": contract.grant_seal if matched_citation else "",
                    "clients": clients,
                },
                causes=[] if accepted else ["sp2_public_product_not_verified"],
                outcome_unknown=unknown,
            ),
        )
    execution.finish(product_spec.procedure)
    if not accepted:
        execution.stop("sp2_public_product_not_verified")


def _record_receiver_claims(
    record: QualificationRecord, product: ServiceStageResult
) -> None:
    """Keep receiver claim residue distinct from restored workspace fixtures."""
    recovery = [
        row
        for row in product.operational_readiness
        if row.get("phase") == "dhcp_recovery"
    ]
    outcomes = {
        row["expectation_id"]: row
        for row in recovery
        if row.get("event") == "start_outcome"
    }
    for intent in (row for row in recovery if row.get("event") == "start_intent"):
        result = outcomes.get(intent["expectation_id"], {})
        cause = (result.get("mutation") or {}).get("cause")
        outcome = result.get("outcome")
        retained = outcome == "dispatched" or cause in {
            "subject_claimed",
            "subject_claim_unreadable",
            "own_claim_replayed",
        }
        if outcome == "refused" and not retained:
            continue
        action = intent["action"]
        resource = f"claim:{action['host_device_name']}:{action['interface']}"
        record.releases.append(
            ReleaseRecord(
                resource=resource,
                kind="claim",
                outcome="retained_until_process_retirement" if retained else "unknown",
                detail="The run does not remove receiver claims.",
            )
        )
        record.engine_residue.append(
            resource + (":retained" if retained else ":unobserved")
        )
