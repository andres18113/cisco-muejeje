"""Classify service facts independently of optional evidence and terminal storage."""

from itertools import permutations

import pytest
from test_apply_enterprise_services import _harness

from packet_tracer_mcp.application.ports.service_run_record import (
    RunRecordPersistenceError,
)
from packet_tracer_mcp.application.use_cases import apply_enterprise_services as entry
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus as Action,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationApplicationStatus as Application,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationFailureCode as Failure,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ClientCheckOutcome,
    ClientCheckRow,
    ClientServiceOutcome,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal as Refusal,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceRunStatus as Run,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceStage as Stage,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceType,
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import (
    ObservationFact,
    ServiceApplicationResult,
)


def _check(status, *, required):
    return ClientCheckRow(
        expectation_id="dns",
        kind=ServiceVerificationKind.DNS_RESOLUTION,
        status=status,
        required=required,
    )


def _client(status, *, required):
    return ClientServiceOutcome(
        client_device_id=status.value,
        results={
            "dns": ClientCheckOutcome(
                service_id="dns",
                service_type=ServiceType.DNS,
                status=status,
                required=required,
            )
        },
    )


def _service(status, failure):
    return ServiceApplicationResult(
        service_plan_id="plan",
        service_semantic_hash="service",
        source_topology_hash="topology",
        source_configuration_hash="configuration",
        status=status,
        failure_code=failure,
    )


@pytest.mark.parametrize(
    "required,expected",
    [
        ((), Action.UNKNOWN),
        ((Action.UNKNOWN,), Action.UNKNOWN),
        ((Action.VERIFIED,), Action.VERIFIED),
        ((Action.FAILED, Action.DEPENDENCY_BLOCKED), Action.FAILED),
        ((Action.UNKNOWN, Action.VERIFIED), Action.PARTIAL),
        *(
            ((value,), Action.PARTIAL)
            for value in Action
            if value not in {Action.UNKNOWN, Action.FAILED, Action.VERIFIED}
        ),
    ],
)
def test_optional_checks_neither_promote_nor_demote(required, expected):
    """Every optional action status is neutral in every placement."""
    for optional in Action:
        rows = [_check(s, required=True) for s in required] + [
            _check(optional, required=False)
        ]
        for order in permutations(rows):
            assert entry._aggregate_required(order) is expected


@pytest.mark.parametrize(
    "status,failure,required,expected",
    [
        (Application.FAILED, Failure.SESSION_FAILED, Action.VERIFIED, Run.FAILED),
        (
            Application.VERIFIED,
            Failure.POSTCONDITION_UNSATISFIED,
            Action.VERIFIED,
            Run.FAILED,
        ),
        (Application.SKIPPED, Failure.SESSION_FAILED, Action.FAILED, Run.UNKNOWN),
        (Application.APPLIED, Failure.OUTCOME_UNKNOWN, Action.FAILED, Run.UNKNOWN),
        (Application.PARTIAL, Failure.NONE, Action.FAILED, Run.FAILED),
        (Application.PARTIAL, Failure.NONE, Action.VERIFIED, Run.PARTIAL),
        (Application.SKIPPED, Failure.NONE, Action.UNKNOWN, Run.PARTIAL),
        (Application.VERIFIED, Failure.NONE, Action.UNKNOWN, Run.UNKNOWN),
        (Application.VERIFIED, Failure.NONE, Action.VERIFIED, Run.VERIFIED),
        (Application.APPLIED, Failure.NONE, None, Run.PARTIAL),
    ],
)
def test_run_precedence_is_independent_of_optional_clients(
    status, failure, required, expected
):
    """Keep the E6 verdict and required client evidence distinct."""
    result = _service(status, failure)
    clients = [_client(required, required=True)] if required else []
    for optional in Action:
        for order in permutations([*clients, _client(optional, required=False)]):
            assert (
                entry._overall_status(order, result, e5_effect_uncertain=False)
                is expected
            )
            assert (
                entry._overall_status(order, result, e5_effect_uncertain=True)
                is Run.UNKNOWN
            )


@pytest.mark.parametrize(
    "provisional", [Run.VERIFIED, Run.PARTIAL, Run.FAILED, Run.UNKNOWN]
)
@pytest.mark.parametrize("storage_fault", [False, True])
def test_public_entry_preserves_the_observation_when_completion_fails(
    tmp_path, monkeypatch, provisional, storage_fault
):
    """Check write-ahead, the attempted verdict and the last durable boundary."""
    harness = _harness(tmp_path)
    if provisional is Run.PARTIAL:
        harness.services.behavior_status = Action.UNOBSERVABLE
        harness.services.behavior_observation = ObservationFact.INCONCLUSIVE
    if provisional is Run.FAILED:
        client = next(
            item.semantic_device_id
            for item in harness.manifest_store.manifest.bindings
            if "user_pc" in item.semantic_device_id
        )
        harness.services.failing_clients = frozenset({client})
    uncertain = provisional is Run.UNKNOWN
    harness.configuration.raise_after_dispatch = uncertain
    writes = []
    store = harness.record_store
    complete = store.complete
    boundaries = []
    advance = store.advance

    def record_boundary(record):
        boundaries.append(
            (
                record.persisted_stage,
                record.stages[-1].outcome,
                bool(harness.configuration.applied),
                bool(harness.services.applied),
            )
        )
        return advance(record)

    monkeypatch.setattr(store, "advance", record_boundary)

    def record_completion(record):
        writes.append(record.model_copy(deep=True))
        if storage_fault:
            raise RunRecordPersistenceError("offline completion failure")
        return complete(record)

    monkeypatch.setattr(store, "complete", record_completion)
    response = harness.run()
    expected = [
        (Stage.CONFIGURATION_APPLY, "started", False, False),
        (Stage.CONFIGURATION_APPLY, "completed", True, False),
    ]
    if not uncertain:
        expected.extend(
            [
                (Stage.FOUNDATIONAL_EVIDENCE, "started", True, False),
                (Stage.FOUNDATIONAL_EVIDENCE, "completed", True, False),
                (Stage.SERVICE_APPLY, "started", True, False),
                (Stage.SERVICE_APPLY, "completed", True, True),
                (Stage.RELEASE, "started", True, True),
                (Stage.RELEASE, "completed", True, True),
            ]
        )
    assert boundaries == expected
    assert len(writes) == 1
    (attempted,) = writes
    assert attempted.status is provisional
    assert attempted.stages[-1].outcome == provisional.value
    assert (
        attempted.clients == response.clients
        and attempted.services == response.services
    )
    assert attempted.releases == response.releases
    assert bool(harness.services.applied) is not uncertain
    assert response.e5_effect_uncertain is uncertain
    assert response.refusal_code is (
        Refusal.E5_EFFECT_UNCERTAIN if uncertain else Refusal.NONE
    )
    assert response.status is (Run.UNKNOWN if storage_fault else provisional)
    limitations = set(attempted.limitations)
    if storage_fault:
        limitations.add("persist_error:complete")
    assert response.limitations == sorted(limitations)
    assert ("persist_error:complete" in response.limitations) is storage_fault
    stored = store.load(response.deployment_id, response.run_id)
    expected_stage = (
        Stage.CONFIGURATION_APPLY
        if uncertain
        else Stage.RELEASE
        if storage_fault
        else Stage.COMPLETED
    )
    assert stored.persisted_stage is response.persisted_stage is expected_stage
    assert (stored.completed_at is None) is storage_fault
    assert stored.service_result == response.service_result
    assert stored.configuration_result == response.configuration_result
    compact = response.compact_summary()
    assert compact["status"] == response.status.value
    assert compact["refusal_code"] == response.refusal_code.value
    assert compact["blocked_reason"] == attempted.blocked_reason
    assert compact["limitations"] == response.limitations
    assert compact["persisted_stage"] == expected_stage.value


@pytest.mark.parametrize("failed_stage", [False, True])
def test_pre_persistence_decision_honors_the_explicit_e5_refusal(failed_stage):
    """The refusal itself outranks absent E6 facts and an explicit failure."""
    result = (
        _service(Application.FAILED, Failure.APPLICATION_FAILED)
        if failed_stage
        else None
    )
    for refusal in (Refusal.E5_EFFECT_UNCERTAIN, Refusal.E5_CONTRADICTION):
        expected = Run.UNKNOWN if refusal is Refusal.E5_EFFECT_UNCERTAIN else Run.FAILED
        assert (
            entry._overall_status(
                [], result, e5_effect_uncertain=False, refusal_code=refusal
            )
            is expected
        )
