"""Keep accepted configuration sends distinct from lost and unsent batches."""

from __future__ import annotations

from collections.abc import Sequence
from traceback import format_exception

import pytest

from packet_tracer_mcp.application.cp_scale_live.endpoint_dhcp_reassertion import (
    retryable_endpoint_dhcp_absence,
)
from packet_tracer_mcp.application.ports import enterprise_runtime
from packet_tracer_mcp.application.use_cases.apply_configuration import (
    ConfigurationApplicator,
)
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    _GatedConfigurationRuntime,
    _MutationGate,
)
from packet_tracer_mcp.application.use_cases.execute_enterprise_reference import (
    configuration_application_contradiction,
)
from packet_tracer_mcp.application.use_cases.qualify_cp_scale_live import (
    canonical_configuration_retryable_operational_unknown,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationAction,
    ConfigurationPhase,
    ConfigurationPlan,
    CreateVlan,
    DeviceConfigurationPlan,
    VerificationExpectation,
    VerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
    RuntimeActionMutation,
    RuntimeConfigurationTarget,
    RuntimeVerification,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DirtyState,
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.infrastructure.generator.configuration_renderer import (
    PacketTracerIosRenderer,
)
from tests.test_configuration_application import (
    FakeConfigurationRuntime,
    _compiled,
    _phone_voice_action,
    _supported_capabilities,
)
from tests.test_configuration_dispatch import (
    MAX_ENDPOINT_CALLS_PER_SEND,
    _Channel,
    _endpoint,
    _hostname,
    _native,
    _response,
)

_PRIVATE_DETAIL = "private transport diagnostic"


class _FaultChannel(_Channel):
    def __init__(self, fault: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.fault = fault
        self.sends: list[str] = []
        self.endpoints = 0

    def _is_ready(self, device: str) -> bool:
        if self.fault == f"ready:{device}":
            raise OSError(_PRIVATE_DETAIL)
        return super()._is_ready(device)

    def configure_ios(self, device: str, ios_payload: str) -> bool:
        self.sends.append(device)
        if self.fault == device:
            raise TimeoutError(_PRIVATE_DETAIL)
        return super().configure_ios(device, ios_payload)

    def _send(self, payload: str) -> bool:
        self.endpoints += 1
        self.sends.append(f"batch:{self.endpoints}")
        if self.fault == self.sends[-1]:
            raise TimeoutError(_PRIVATE_DETAIL)
        return super()._send(payload)

    def _send_and_wait(self, script: str, timeout: float) -> str | None:
        self.sends.append("native")
        return super()._send_and_wait(script, timeout)


class _Runtime:
    def __init__(self, channel: _FaultChannel, plan: ConfigurationPlan) -> None:
        self.dispatcher = channel.dispatcher()
        self.plan = plan
        self.reads = 0

    def inventory(self) -> list[RuntimeConfigurationTarget]:
        return [
            RuntimeConfigurationTarget(device_name=item.device_name, model=item.model)
            for item in self.plan.devices
        ]

    def apply_actions(
        self, actions: Sequence[ConfigurationAction]
    ) -> list[RuntimeActionMutation]:
        return self.dispatcher.apply(actions)

    def verify(
        self, expectations: Sequence[VerificationExpectation]
    ) -> list[RuntimeVerification]:
        self.reads += 1
        return [
            RuntimeVerification(
                expectation_id=item.id,
                status=ActionExecutionStatus.VERIFIED,
                fresh_evidence=True,
            )
            for item in expectations
        ]

    def wait_for_voice_access_forwarding(
        self, expectations: Sequence[VerificationExpectation]
    ) -> list[RuntimeVerification]:
        raise AssertionError("No forwarding poll is expected")


def _run(channel, actions, *, verify_first=False, gate=None):
    plan = ConfigurationPlan(
        id="config",
        source_topology_id="top",
        source_topology_hash="hash",
        devices=[
            DeviceConfigurationPlan(
                device_id=item.device_id,
                device_name=item.device_name,
                model="2911",
                site_id="hq",
                action_ids=[item.id],
            )
            for item in actions
        ],
        actions=actions,
        verification_expectations=[
            VerificationExpectation(
                id="verify-a",
                action_id="a",
                kind=VerificationKind.HOSTNAME,
                device_id="R1",
                device_name="R1",
            )
        ]
        if verify_first
        else [],
    )
    runtime = _Runtime(channel, plan)
    subject = _GatedConfigurationRuntime(runtime, gate) if gate is not None else runtime
    result = ConfigurationApplicator(subject).apply(
        plan, actual_source_topology_hash="hash"
    )
    assert not retryable_endpoint_dhcp_absence(plan, result)
    assert not canonical_configuration_retryable_operational_unknown(plan, result)
    assert _PRIVATE_DETAIL not in result.model_dump_json()
    return result, runtime


def _assert_unknown(result, identifier: str, batch_id: str) -> None:
    assert result.status is ConfigurationApplicationStatus.FAILED
    assert result.failure_code is ConfigurationFailureCode.OUTCOME_UNKNOWN
    assert configuration_application_contradiction(result)
    assert result.dirty_state is DirtyState.UNKNOWN
    assert result.execution_journal.transport_unknown is True
    row = next(item for item in result.action_results if item.action_id == identifier)
    assert row.status is ActionExecutionStatus.UNKNOWN
    assert row.failure_code is ConfigurationFailureCode.OUTCOME_UNKNOWN
    assert row.batch_id == batch_id
    assert row.dispatch is DispatchFact.ACCEPTANCE_UNKNOWN
    assert row.result is ResultFact.NOT_OBSERVED
    assert row.attempted is None
    assert row.received_mutation is not None
    assert row.received_mutation.applied is False
    entry = next(
        item
        for item in result.execution_journal.entries
        if item.action_id == identifier
    )
    assert entry.dispatch == row.dispatch
    assert entry.result == row.result
    assert entry.batch_id == batch_id


def test_direct_dispatch_raises_with_ordered_partial_results() -> None:
    """Signal the cut to callers that historically stopped on an exception."""
    channel = _FaultChannel("R2")
    actions = [_hostname("c", "R3"), _hostname("b", "R2"), _hostname("a", "R1")]
    with pytest.raises(RuntimeError) as raised:
        channel.dispatcher().apply(actions)
    error = raised.value
    assert isinstance(error, enterprise_runtime.ConfigurationDispatchInterrupted)
    assert _PRIVATE_DETAIL not in "".join(format_exception(error))
    assert [row.action_id for row in error.mutations] == ["c", "b", "a"]
    unsent, lost, accepted = error.mutations
    assert accepted.applied and accepted.batch_id == "R1:10"
    assert lost.dispatch is DispatchFact.ACCEPTANCE_UNKNOWN
    assert unsent.dispatch is DispatchFact.NOT_SUBMITTED
    assert channel.sends == ["R1", "R2"]


def test_interruption_blocks_dependent_and_independent_later_phases() -> None:
    """Keep the prefix without letting its status release a later mutation."""
    channel = _FaultChannel("R2")
    actions = [
        _hostname("a", "R1"),
        _hostname("b", "R2"),
        _hostname("c", "R3"),
        _endpoint("d", depends_on=["a"]),
        _endpoint("e"),
    ]
    result, runtime = _run(channel, actions, verify_first=True)
    assert channel.sends == ["R1", "R2"]
    assert runtime.reads == 0
    assert result.action_results[0].status is ActionExecutionStatus.APPLIED
    assert result.execution_journal.entries[0].batch_id == "R1:10"
    _assert_unknown(result, "b", "R2:10")
    for row in result.action_results[2:]:
        assert row.dispatch is DispatchFact.NOT_SUBMITTED
        assert row.status is ActionExecutionStatus.DEPENDENCY_BLOCKED


@pytest.mark.parametrize("prefix", [False, True])
def test_lost_last_send_cannot_publish_success_even_without_expectations(
    prefix,
) -> None:
    """The final request can be uncertain even when no unsent suffix remains."""
    channel = _FaultChannel("R2")
    actions = [_hostname("a", "R1")] if prefix else []
    result, _ = _run(channel, [*actions, _hostname("b", "R2")])
    assert channel.sends == (["R1", "R2"] if prefix else ["R2"])
    _assert_unknown(result, "b", "R2:10")


def test_endpoint_cut_preserves_whole_batches_and_skips_the_tail() -> None:
    """Every call sharing the lost response carries the same uncertain batch."""
    size = MAX_ENDPOINT_CALLS_PER_SEND
    actions = [_endpoint(f"{i:03d}") for i in range(2 * size + 1)]
    channel = _FaultChannel("batch:2")
    result, _ = _run(channel, actions)
    assert channel.sends == ["batch:1", "batch:2"]
    assert all(
        item.status is ActionExecutionStatus.APPLIED
        and item.batch_id == "endpoints:60:0"
        for item in result.action_results[:size]
    )
    for action in actions[size : 2 * size]:
        _assert_unknown(result, action.id, "endpoints:60:1")
    assert result.action_results[-1].dispatch is DispatchFact.NOT_SUBMITTED


@pytest.mark.parametrize("fails_at", ["R1", "R2"])
def test_readiness_exception_precedes_the_send(fails_at) -> None:
    """A failed readiness check never turns into an uncertain submission."""
    channel = _FaultChannel(f"ready:{fails_at}")
    result, _ = _run(
        channel, [_hostname("a", "R1"), _hostname("b", "R2"), _hostname("c", "R3")]
    )
    assert channel.sends == ([] if fails_at == "R1" else ["R1"])
    row = result.action_results[len(channel.sends)]
    assert row.status is ActionExecutionStatus.FAILED
    assert row.failure_code is ConfigurationFailureCode.SESSION_FAILED
    assert row.dispatch is DispatchFact.NOT_SUBMITTED
    assert not result.execution_journal.transport_unknown
    assert result.dirty_state is (
        DirtyState.UNKNOWN if channel.sends else DirtyState.CLEAN
    )
    assert result.action_results[-1].status is ActionExecutionStatus.DEPENDENCY_BLOCKED


def test_explicit_rejection_retains_its_original_scope() -> None:
    """A negative reply is not a lost reply and does not cancel other devices."""
    channel = _FaultChannel("", refused={"R1"})
    result, _ = _run(channel, [_hostname("a", "R1"), _hostname("b", "R2")])
    assert channel.sends == ["R1", "R2"]
    assert [row.status for row in result.action_results] == [
        ActionExecutionStatus.FAILED,
        ActionExecutionStatus.APPLIED,
    ]
    assert not result.execution_journal.transport_unknown


@pytest.mark.parametrize("body", [None, TimeoutError(_PRIVATE_DETAIL)])
@pytest.mark.parametrize("suffix", [False, True])
def test_an_unanswered_native_guard_never_authorizes_the_next_send(
    body, suffix
) -> None:
    """Keep the native row and propagate its uncertainty through the caller."""
    channel = _FaultChannel("", body=body)
    result, _ = _run(channel, [_native("a"), *([_endpoint("b")] if suffix else [])])
    assert channel.sends == ["native"]
    _assert_unknown(result, "a", "endpoints:60:0" if suffix else "endpoints:60")
    if suffix:
        assert result.action_results[1].dispatch is DispatchFact.NOT_SUBMITTED


def test_an_accepted_guard_without_an_observed_effect_cannot_admit_followups() -> None:
    """Do not relabel an accepted but unreadable reply as a missing dispatch."""
    action = _native("a")
    channel = _FaultChannel(
        "", body=_response(action, post=None, call_error=_PRIVATE_DETAIL)
    )
    result, _ = _run(channel, [action, _endpoint("b")])
    assert channel.sends == ["native"]
    assert result.status is ConfigurationApplicationStatus.FAILED
    assert result.execution_journal.transport_unknown
    row = result.action_results[0]
    assert row.dispatch is DispatchFact.ACCEPTED
    assert row.result is ResultFact.CORRELATED
    assert row.attempted is True
    assert row.received_mutation is not None
    assert row.received_mutation.applied is True
    assert row.status is ActionExecutionStatus.APPLIED
    assert row.failure_code is ConfigurationFailureCode.OUTCOME_UNKNOWN


def test_two_ios_phases_in_one_direct_dispatch_preserve_the_first(monkeypatch) -> None:
    """Capture a partial device even before control returns to the device loop."""
    channel = _FaultChannel("")
    monkeypatch.setattr(
        channel,
        "render_device_batches",
        PacketTracerIosRenderer().render_device_batches,
    )
    send = channel.configure_ios

    def interrupt_second(device, payload):
        if channel.sends:
            channel.fault = device
        return send(device, payload)

    monkeypatch.setattr(channel, "configure_ios", interrupt_second)
    vlan = CreateVlan(
        id="b",
        device_id="R1",
        device_name="R1",
        site_id="hq",
        phase=ConfigurationPhase.L2_DEFINITIONS,
        vlan_id=9,
    )
    with pytest.raises(enterprise_runtime.ConfigurationDispatchInterrupted) as exc:
        channel.dispatcher().apply([_hostname("a", "R1"), vlan, _endpoint("c")])
    accepted, lost, skipped = exc.value.mutations
    assert channel.sends == ["R1", "R1"]
    assert accepted.applied and accepted.batch_id == "R1:10"
    assert lost.batch_id == "R1:20"
    assert lost.operation is vlan.operation
    assert lost.dispatch is DispatchFact.ACCEPTANCE_UNKNOWN
    assert skipped.dispatch is DispatchFact.NOT_SUBMITTED


def test_closed_enterprise_gate_still_refuses_before_any_send() -> None:
    """Never infer a transport loss from a preflight refusal."""
    channel = _FaultChannel("")
    gate = _MutationGate()
    gate.close(_PRIVATE_DETAIL)
    result, _ = _run(channel, [_hostname("a", "R1"), _endpoint("b")], gate=gate)
    assert channel.events == []
    assert channel.sends == []
    assert all(
        row.dispatch is DispatchFact.NOT_SUBMITTED for row in result.action_results
    )
    assert (
        result.action_results[0].failure_code is ConfigurationFailureCode.SESSION_FAILED
    )
    assert result.dirty_state is DirtyState.CLEAN
    assert not result.execution_journal.transport_unknown


@pytest.mark.parametrize("deferred", [True, False])
def test_voice_signal_interruption_cannot_release_any_followup(deferred) -> None:
    """Stop verification and forwarding reads on either signal dispatch path."""
    topology, plan = _compiled()
    phone = _phone_voice_action(plan)
    channel = _FaultChannel(phone.device_name)
    lifecycle = []

    class _SignalRuntime(FakeConfigurationRuntime):
        def apply_actions(self, actions):
            if any(
                item.id == phone.id and item.voice_vlan_id is not None
                for item in actions
            ):
                self.events.append(("signal", [item.id for item in actions]))
                return channel.dispatcher().apply(actions)
            return super().apply_actions(actions)

    runtime = _SignalRuntime(topology)
    applicator = ConfigurationApplicator(runtime)
    result = applicator.apply(
        plan,
        actual_source_topology_hash=plan.source_topology_hash,
        capabilities=_supported_capabilities(),
        defer_voice_signal_until_bootstrap=deferred,
    )
    if deferred:
        assert (
            result.voice_signal_barrier.signal_status is ActionExecutionStatus.INTENDED
        )
        result = applicator.complete_deferred_voice_signals(
            plan, result, lifecycle_observer=lifecycle.append
        )
    assert result.voice_signal_barrier.signal_status is ActionExecutionStatus.FAILED
    assert channel.sends == [phone.device_name]
    assert runtime.events[-1][0] == "signal"
    assert lifecycle == []
    assert not result.voice_signal_barrier.post_signal_convergence_results
    _assert_unknown(result, phone.id, f"{phone.device_name}:10")


def test_malformed_guard_is_accepted_without_proving_a_setter_attempt() -> None:
    """Keep a bad response distinct from a missing response."""
    channel = _FaultChannel("", body="{")
    result, _ = _run(channel, [_native("a"), _endpoint("b")])
    assert channel.sends == ["native"]
    assert result.status is ConfigurationApplicationStatus.FAILED
    assert result.execution_journal.transport_unknown
    row = result.action_results[0]
    assert row.dispatch is DispatchFact.ACCEPTED
    assert row.status is ActionExecutionStatus.APPLIED
    assert row.attempted is None
    assert row.failure_code is ConfigurationFailureCode.RESPONSE_MALFORMED
