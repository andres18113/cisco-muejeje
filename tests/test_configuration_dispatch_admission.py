"""Distinguish E5 admission refusals from interrupted configuration sends."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters.cli.service_qualification import _configuration_runtime
from packet_tracer_mcp.application.server_service_qualification.fixtures import (
    configure_web_fixture,
)
from packet_tracer_mcp.application.server_service_qualification.ledgered_transport import (
    LedgeredTransport,
)
from packet_tracer_mcp.application.server_service_qualification.operation_budget import (
    OperationLedger,
    OperationRefused,
)
from packet_tracer_mcp.application.use_cases.apply_configuration import (
    ConfigurationApplicator,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationPlan,
    DeviceConfigurationPlan,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
    RuntimeConfigurationTarget,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DirtyState,
    DispatchFact,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    STAGE_DEFINITIONS,
    QualificationStage,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from packet_tracer_mcp.infrastructure.execution.product_channel import (
    ChannelSubstitutionRefused,
    FixedChannelProductTransport,
)
from tests.test_configuration_dispatch import (
    MAX_ENDPOINT_CALLS_PER_SEND,
    _endpoint,
    _hostname,
    _native,
    _response,
)


class _Transport:
    receipt = True

    def __init__(self):
        self.calls = []

    def send(self, code):
        self.calls.append("send")
        return self.receipt

    def send_and_wait(self, code, timeout):
        self.calls.append("send_and_wait")
        return _response(_native("b"))


def _bound(allowance):
    engine = _Transport()
    ledger = OperationLedger(
        max_operations=allowance, max_seconds=30, clock=lambda: 0.0
    )
    bound = LedgeredTransport(ledger, engine, lambda _: None, lambda: 0.0)
    return engine, ledger, bound


def _actions(kind, allowance):
    if kind == "ios":
        return [_hostname(f"x{i}", f"R{i}") for i in (1, 2, 3)]
    if kind == "native":
        prefix = [_endpoint("a")] if allowance else []
        return [*prefix, _native("b"), _endpoint("c")]
    return [_endpoint(f"x{i:03d}") for i in range(2 * MAX_ENDPOINT_CALLS_PER_SEND + 1)]


def _application(actions, kind, bound):
    model = "2911" if kind == "ios" else "PC-PT"
    inventory = tuple(
        RuntimeConfigurationTarget(
            device_name=item.device_name, model=model, interfaces=["FastEthernet0"]
        )
        for item in actions
    )
    runtime = (
        PacketTracerEnterpriseConfigurationRuntime(
            lambda: [row.model_dump(mode="json") for row in inventory],
            bound.send,
            bound.send_and_wait,
            ios_readiness=lambda _: True,
        )
        if kind == "ios"
        else _configuration_runtime(bound, inventory_rows=inventory)
    )
    plan = ConfigurationPlan(
        id="config",
        source_topology_id="top",
        source_topology_hash="hash",
        devices=[
            DeviceConfigurationPlan(
                device_id=item.device_id,
                device_name=item.device_name,
                model=model,
                site_id="hq",
                action_ids=[item.id],
            )
            for item in actions
        ],
        actions=actions,
    )
    return ConfigurationApplicator(runtime).apply(
        plan, actual_source_topology_hash="hash"
    )


@pytest.mark.parametrize("allowance", [0, 1])
@pytest.mark.parametrize("kind", ["ios", "endpoints", "native"])
def test_ledger_refusal_preserves_the_prefix_and_blocks_the_tail(kind, allowance):
    """No denied operation crosses the channel or creates transport uncertainty."""
    engine, ledger, bound = _bound(allowance)
    actions = _actions(kind, allowance)
    result = _application(actions, kind, bound)
    assert engine.calls == ["send"] * allowance
    assert ledger.used == allowance
    assert ledger.refused_calls == 1
    denied = ledger.entries[-1]
    assert denied.seq == 0 and denied.refused == "operation_budget_exhausted"
    assert denied.call == ("send_and_wait" if kind == "native" else "send")
    assert result.status is ConfigurationApplicationStatus.FAILED
    assert result.failure_code is ConfigurationFailureCode.SESSION_FAILED
    assert not result.execution_journal.transport_unknown
    assert result.dirty_state is (DirtyState.UNKNOWN if allowance else DirtyState.CLEAN)
    size = MAX_ENDPOINT_CALLS_PER_SEND if kind == "endpoints" else 1
    batch = f"R{allowance + 1}:10" if kind == "ios" else f"endpoints:60:{allowance}"
    assert [row.action_id for row in result.action_results] == [
        item.id for item in actions
    ]
    for index, row in enumerate(result.action_results):
        entry = result.execution_journal.entries[index]
        assert entry.batch_id == row.batch_id
        assert entry.dispatch is row.dispatch
        if index < size * allowance:
            assert row.status is ActionExecutionStatus.APPLIED and row.batch_id
        elif index < size * (allowance + 1):
            assert row.batch_id == batch
            assert row.dispatch is DispatchFact.NOT_SUBMITTED
            assert row.status is ActionExecutionStatus.FAILED
            assert row.failure_code is ConfigurationFailureCode.SESSION_FAILED
        else:
            assert row.status is ActionExecutionStatus.DEPENDENCY_BLOCKED
            assert row.dispatch is DispatchFact.NOT_SUBMITTED
            assert not row.batch_id


@pytest.mark.parametrize("kind", ["ios", "endpoints", "native"])
def test_the_last_admitted_call_can_still_run(kind):
    """Spend the exact available allowance once, with no synthetic refusal."""
    engine, ledger, bound = _bound(3)
    result = _application(_actions(kind, 1), kind, bound)
    assert ledger.used == len(engine.calls) == 3
    assert ledger.refused_calls == 0
    assert result.status is ConfigurationApplicationStatus.APPLIED
    assert all(
        row.status is ActionExecutionStatus.APPLIED for row in result.action_results
    )
    assert not result.execution_journal.transport_unknown


@pytest.mark.parametrize("target", [_endpoint("b"), _native("b")])
def test_typed_refusal_is_catchable_with_its_original_reason(target):
    """Keep the caller's OperationRefused branch reachable on either channel."""
    engine, ledger, bound = _bound(0)
    runtime = _configuration_runtime(bound)
    with pytest.raises(OperationRefused) as exc:
        runtime.apply_actions([target])
    assert exc.value.reason == "operation_budget_exhausted"
    assert ledger.refused_calls == 1
    assert not engine.calls
    assert exc.value.mutations[0].dispatch is DispatchFact.NOT_SUBMITTED


@pytest.mark.parametrize("target", [_endpoint("b"), _native("b")])
def test_channel_substitution_is_refused_before_the_transport(target):
    """Keep the fixed-channel exception and never dispatch to a substitute."""
    engine = _Transport()
    fixed = FixedChannelProductTransport("bound", engine)
    runtime = PacketTracerEnterpriseConfigurationRuntime(
        lambda: [],
        lambda code: fixed.send_payload(code, "other"),
        lambda code, timeout: fixed.send_and_wait(code, timeout, "other"),
    )
    with pytest.raises(ChannelSubstitutionRefused) as exc:
        runtime.apply_actions([target])
    assert not engine.calls
    assert exc.value.mutations[0].dispatch is DispatchFact.NOT_SUBMITTED
    assert "other" not in exc.value.mutations[0].message


def _web_fixture(stage, allowance):
    engine, ledger, bound = _bound(allowance)
    stopped = []
    execution = SimpleNamespace(
        ledger=ledger,
        bound=bound,
        record=SimpleNamespace(limitations=[]),
        e5_accepted=False,
        definition=STAGE_DEFINITIONS[stage],
        run=SimpleNamespace(
            boundaries=SimpleNamespace(
                configuration_runtime=_configuration_runtime,
                service_runtime=lambda _: pytest.fail("E6 must remain unreachable"),
            )
        ),
        stop=stopped.append,
    )
    return engine, execution, stopped


def test_web_fixture_stops_on_the_budget_reason_before_enabling_services():
    """D-WEB handles the original ledger refusal and never reaches E6."""
    engine, execution, stopped = _web_fixture(QualificationStage.D_WEB, 0)
    assert not configure_web_fixture(execution)
    assert stopped == ["operation_refused:operation_budget_exhausted"]
    assert execution.ledger.refused_calls == 1
    assert not engine.calls


@pytest.mark.parametrize(
    "stage",
    [QualificationStage.Q1, QualificationStage.D_WEB, QualificationStage.SP4_PROBE],
)
def test_web_fixture_keeps_the_lost_receipt_diagnostic(stage):
    """An interrupted fixture reaches its own failure branch before E6."""
    engine, execution, stopped = _web_fixture(stage, 10)
    execution.ledger.bind_effect_guard(lambda purpose, deadline: "")
    engine.receipt = False
    assert not configure_web_fixture(execution)
    assert not execution.e5_accepted
    assert stopped == ["outcome_unknown:e5_endpoints"]
    assert execution.record.limitations == ["e5_endpoint_dispatch:unknown"]
    assert engine.calls == ["send"]
    [entry] = execution.ledger.entries
    assert entry.dispatch == DispatchFact.ACCEPTANCE_UNKNOWN.value


@pytest.mark.parametrize("during", ["inventory", "readiness", "submission"])
def test_ios_propagates_the_original_exception_at_each_gate(during):
    """The exact object reaches callers, with no synthetic batch before readiness."""
    refusal = OperationRefused("effects_halted:lost_scope")
    contacts = []

    def enter(gate, result):
        contacts.append(gate)
        if during == gate:
            raise refusal
        return result

    runtime = PacketTracerEnterpriseConfigurationRuntime(
        lambda: enter("inventory", [{"device_name": "R1", "model": "2911"}]),
        lambda _: enter("submission", True),
        lambda *_: pytest.fail("No waited command is needed"),
        ios_readiness=lambda _: enter("readiness", True),
    )
    with pytest.raises(OperationRefused) as exc:
        runtime.apply_actions([_hostname("a", "R1")])
    assert exc.value is refusal
    assert contacts[-1] == during
    (row,) = refusal.mutations
    assert row.batch_id == ("R1:10" if during == "submission" else "")
    assert row.failure_code is ConfigurationFailureCode.SESSION_FAILED
    assert row.dispatch is DispatchFact.NOT_SUBMITTED
    assert refusal.reason not in row.message
