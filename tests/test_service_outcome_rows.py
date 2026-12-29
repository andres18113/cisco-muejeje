"""Characterize selected service and client outcomes before terminal persistence."""

import pytest
from test_service_product_scale import _reporting_fixture

from packet_tracer_mcp.application.use_cases import apply_enterprise_services as entry
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus as Action,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationFailureCode as Failure,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal as Refusal,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import ServiceRunStatus
from packet_tracer_mcp.domain.enterprise.models.service_runtime import (
    ObservationFact,
    ServiceOutcome,
)


def test_client_evidence_keeps_plan_order_and_contradictions():
    """Neither the order of arrival nor another client's success changes a result."""
    clients, service, plan, result = _reporting_fixture(3)
    service.client_device_ids.reverse()
    disputed = result.verification_results[1]
    disputed.status = Action.FAILED
    disputed.observation = ObservationFact.CONTRADICTED
    disputed.cause = "wrong_address"
    disputed.claim_level = "dns_answer"
    disputed.failure_code = Failure.POSTCONDITION_UNSATISFIED
    disputed.limitations = ["unverified", "limited", "limited"]
    result.verification_results.pop()
    result.verification_results.reverse()

    rows = entry._client_rows(
        plan, result, plan.services, {clients[0]: "PC01"}, {clients[0]: "PC-PT"}
    )
    assert [row.client_device_id for row in rows] == clients
    assert [(row.deployed_name, row.model) for row in rows] == [
        ("PC01", "PC-PT"),
        ("", ""),
        ("", ""),
    ]
    failed, verified, partial = [row.results[service.id] for row in rows]
    assert (failed.status, verified.status, partial.status) == (
        Action.FAILED,
        Action.VERIFIED,
        Action.PARTIAL,
    )
    assert [check.expectation_id for check in failed.checks] == [
        check.id for check in plan.verification_expectations[:5]
    ]
    bad = failed.checks[1]
    assert bad.observation is ObservationFact.CONTRADICTED and bad.fresh_evidence
    assert (bad.cause, bad.claim_level) == ("wrong_address", "dns_answer")
    assert bad.failure_code is Failure.POSTCONDITION_UNSATISFIED
    assert bad.limitations == ["unverified", "limited", "limited"]
    assert failed.limitations == ["limited", "unverified"]
    assert partial.checks[-1].cause == "not_executed"
    assert (
        entry._overall_status(rows, result, e5_effect_uncertain=False)
        is ServiceRunStatus.FAILED
    )


@pytest.mark.parametrize(
    "refusal,expected,cause",
    [
        (Refusal.CAPABILITY_UNKNOWN, Action.SKIPPED, "run_refused:capability_unknown"),
        (Refusal.EFFECT_HALTED, Action.PARTIAL, "not_executed"),
        (Refusal.E5_EFFECT_UNCERTAIN, Action.PARTIAL, "not_executed"),
        (Refusal.E5_CONTRADICTION, Action.PARTIAL, "not_executed"),
    ],
)
def test_withheld_checks_keep_the_relay_cause_and_refusal(refusal, expected, cause):
    """A later stop cannot replace the cause of checks withheld behind a relay."""
    clients, service, plan, _ = _reporting_fixture(2)
    relay = {clients[0]: "relay_unavailable"}
    first, second = entry._client_rows(
        plan, None, plan.services, {}, {}, refusal=refusal, withheld=relay
    )
    held = first.results[service.id]
    assert held.status is second.results[service.id].status is expected
    assert held.limitations == [f"run_refused:{refusal.value}"]
    for check in held.checks:
        assert check.status is Action.DEPENDENCY_BLOCKED
        assert check.cause == "relay_unavailable"
        assert check.failure_code is Failure.DEPENDENCY_BLOCKED
    assert {check.cause for check in second.results[service.id].checks} == {cause}

    first, _ = entry._client_rows(
        plan,
        None,
        plan.services,
        {},
        {},
        {service.id: ["no_reader"]},
        refusal=refusal,
        withheld=relay,
    )
    excluded = first.results[service.id]
    assert excluded.status is Action.SKIPPED
    assert {check.cause for check in excluded.checks} == {"service_ineligible"}
    assert excluded.limitations == [
        f"run_refused:{refusal.value}",
        "service_ineligible:no_reader",
    ]


def test_unobserved_and_excluded_services_keep_distinct_axes():
    """Report every selection, even when there are no planned client checks."""
    clients, service, plan, result = _reporting_fixture(2)
    unobserved = service.model_copy(update={"id": "unobserved"})
    excluded = service.model_copy(update={"id": "excluded", "required": False})
    plan.services = [unobserved, excluded, service]
    result.services = [
        ServiceOutcome(
            service_id=service.id,
            service_type=service.service_type,
            application_status=Action.VERIFIED,
            direct_readback_status=Action.PARTIAL,
            behavioral_status=Action.FAILED,
            usability_status=Action.UNKNOWN,
        )
    ]
    a, b, c = entry._service_outcomes(plan, result, [service, unobserved], {})
    assert [item.service_id for item in (a, b, c)] == [
        "unobserved",
        "excluded",
        service.id,
    ]
    assert all(item.selected_clients == clients for item in (a, b, c))
    assert a.application_status is a.usability_status is Action.UNKNOWN
    assert b.application_status is b.usability_status is Action.SKIPPED
    assert not b.required and b.limitations == ["service_ineligible:capability_unknown"]
    assert (
        c.application_status,
        c.direct_readback_status,
        c.behavioral_status,
        c.usability_status,
    ) == (Action.VERIFIED, Action.PARTIAL, Action.FAILED, Action.UNKNOWN)
    for row in entry._client_rows(plan, result, [unobserved], {}, {}):
        check = row.results[unobserved.id]
        assert check.status is Action.UNKNOWN and not check.checks
        assert check.limitations == ["no_client_check_planned"]
