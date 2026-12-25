"""Exercise the registered deployment and keep separate negative fixture controls."""

from typing import Any

from ....domain.enterprise.models.configuration_runtime import ActionExecutionStatus
from ....domain.enterprise.models.service_entry import ServiceRunStatus, ServiceStage
from ....domain.enterprise.models.service_qualification import MeasurementConclusion
from ....domain.enterprise.services.service_qualification_evidence import Assessment
from ..contracts import Sp4Fixture
from ..execution import Execution
from ..fixtures import diagnostic_start
from ..sp4_controls import prepare_listeners, run_controls, verify_listeners


def _matches_fixture(ex: Execution, fixture: Sp4Fixture) -> bool:
    definition = ex.definition
    topology = fixture.topology
    return (
        fixture.clients == definition.selected_clients
        and fixture.device_capability_catalog is None
        and not fixture.device_capability_evidence
        and tuple((item.name, item.model) for item in topology.devices)
        == tuple((item.name, item.model) for item in definition.fixtures)
        and tuple(
            (x.device_a, x.port_a, x.device_b, x.port_b, x.cable)
            for x in topology.links
        )
        == tuple(
            (x.device_a, x.port_a, x.device_b, x.port_b, x.cable)
            for x in definition.links
        )
    )


def _measure(ex: Execution, fixture: Sp4Fixture, facts: dict[str, Any]) -> str:
    invoke = ex.run.boundaries.sp4_product_entry
    if invoke is None:
        return "registered_entry_absent"
    if reason := prepare_listeners(ex, fixture, facts):
        return reason
    with ex.ledger.effect_of("sp4:registered_product"):
        product = invoke(ex.bound, fixture, facts)
    facts["product_record_path"] = product.record_path
    facts["product_summary"] = product.compact_summary()
    facts["admission"] = product.admission.model_dump(mode="json")
    if not ex.run.transition("sp4:registered_result"):
        return "product_result_not_persisted"
    if (
        product.status is not ServiceRunStatus.VERIFIED
        or product.refused
        or product.stage is not ServiceStage.COMPLETED
        or product.persisted_stage is not ServiceStage.COMPLETED
        or not product.record_path
        or product.persist_error
        or product.e5_effect_uncertain
        or product.service_result is None
        or not facts.get("record_matches")
        or product.deployment_id != fixture.manifest.deployment_id
        or product.transport != "file"
        or product.packet_tracer_version != fixture.manifest.backend_version
    ):
        return "registered_product_unverified"
    rows = product.service_result.verification_results
    expected = fixture.service_plan.verification_expectations
    if (
        len(rows) != len(expected)
        or {row.expectation_id for row in rows} != {row.id for row in expected}
        or any(
            row.status is not ActionExecutionStatus.VERIFIED or not row.fresh_evidence
            for row in rows
        )
    ):
        return "product_coverage_mismatch"
    return verify_listeners(ex, fixture, facts) or run_controls(
        ex, fixture, product.service_result, facts
    )


def run_sp4_product(execution: Execution) -> None:
    """Qualify one fixed, owned topology using only the public product entry."""
    fixture = execution.product_contract
    if not isinstance(fixture, Sp4Fixture) or not _matches_fixture(execution, fixture):
        execution.stop("sp4:fixture_mismatch")
        return
    (spec,) = execution.definition.experiments
    ids = (spec.id,)
    if not diagnostic_start(execution) or not execution.begin(ids, spec.procedure):
        return
    with execution.procedure(ids):
        facts = execution.measurement(spec.id).facts
        reason = _measure(execution, fixture, facts)
        execution.conclude(
            spec.id,
            Assessment(
                MeasurementConclusion.INCONCLUSIVE
                if reason
                else MeasurementConclusion.SUPPORTED_IN_SAMPLE,
                facts=facts,
                causes=[reason] if reason else [],
            ),
        )
        if reason:
            execution.stop("sp4:" + reason)
    execution.finish(spec.procedure)
