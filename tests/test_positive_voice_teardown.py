"""Check teardown against independent observations and interrupted effects."""

import json
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.domain.enterprise.models.execution import MutationDisposition
from packet_tracer_mcp.infrastructure.execution.simulation_trace_runtime import (
    SimulationModeObservation,
    SimulationStateObservation,
    SimulationTraceRuntime,
)
from tests.test_positive_voice_evidence_facts import _InterruptedBatch, _RaisingBatch
from tests.test_positive_voice_slice import (
    _device_result,
    _empty_workspace,
    _ModeRuntime,
    _Physical,
    _run,
)


@pytest.mark.parametrize(
    "state",
    [
        SimulationStateObservation(observed=False),
        SimpleNamespace(simulation_mode=True),
        SimpleNamespace(observed=1, simulation_mode=True),
        SimpleNamespace(observed=True),
        SimpleNamespace(observed=True, simulation_mode=0),
        None,
    ],
)
def test_an_unread_mode_never_issues_a_setter_or_proves_realtime(state):
    """A missing reading cannot supply an original mode even on an early stop."""

    class Mode(_ModeRuntime):
        def read_simulation_state(self):
            return state

    for configuration in (None, _RaisingBatch()):
        mode = Mode()
        result, physical, *_ = _run(mode=mode, configuration=configuration)
        assert mode.set_calls == []
        assert not result.realtime_restored
        assert not result.realtime_before and not result.realtime_after
        assert result.errors and result.workspace_restored
        assert physical.removed == list(reversed(physical.created))


@pytest.mark.parametrize(
    ("reply", "confirmed"),
    [
        (SimulationModeObservation(observed=False), False),
        (SimulationModeObservation(observed=True, after=True), False),
        (SimulationModeObservation(observed=True, after=False), True),
        (SimpleNamespace(observed=True, after=0), False),
        (SimpleNamespace(observed=1, after=False), False),
        (SimpleNamespace(observed=True), False),
    ],
)
def test_only_a_confirmed_restoration_gets_credit(reply, confirmed):
    """An unreadable or contradictory reply never causes a second setter."""

    class Mode(_ModeRuntime):
        def set_simulation_mode(self, on):
            super().set_simulation_mode(on)
            return reply

    mode = Mode()
    result, physical, *_ = _run(mode=mode)
    assert mode.set_calls == [False]
    assert result.realtime_restored is confirmed
    assert result.workspace_restored
    assert physical.removed == physical.created[::-1]
    assert any("mode_restore" in error for error in result.errors) is not confirmed


@pytest.mark.parametrize("state", [True, False, None])
def test_a_command_only_setter_needs_a_fresh_read(state):
    """Compare a legacy command against one independent readback."""

    class Mode(_ModeRuntime):
        reads_after_write = 0

        def read_simulation_state(self):
            if not self.set_calls:
                return super().read_simulation_state()
            self.reads_after_write += 1
            if state is None:
                raise RuntimeError("no reading")
            return SimulationStateObservation(observed=True, simulation_mode=state)

    mode = Mode()
    result, *_ = _run(mode=mode)
    assert mode.set_calls == [False] and mode.reads_after_write == 1
    assert result.realtime_restored is (state is False)


@pytest.mark.parametrize("field", ["before", "after"])
@pytest.mark.parametrize("replacement", [None, 0, "false", [], {}])
def test_mode_reply_needs_two_real_booleans(field, replacement):
    """A missing field and a false-like JSON value both lack authority."""
    payload = {"before": True, "after": False}
    if replacement is None:
        del payload[field]
    else:
        payload[field] = replacement
    sent = []

    def reply(script, timeout):
        sent.append(script)
        return json.dumps(payload)

    result = SimulationTraceRuntime(reply).set_simulation_mode(False)
    assert len(sent) == 1
    assert result.observed is False


@pytest.mark.parametrize("position", [1, 2, 3, 4])
def test_interrupting_one_removal_still_visits_the_rest_once(position):
    """Never reissue the interrupted operation, even after losing its result."""
    stop = KeyboardInterrupt("stop")

    class Physical(_Physical):
        observations = 0

        def observe_workspace(self):
            self.observations += 1
            return super().observe_workspace()

        def remove_device(self, device):
            outcome = super().remove_device(device)
            if len(self.removed) == position:
                raise stop
            return outcome

    physical = Physical(_empty_workspace())
    with pytest.raises(KeyboardInterrupt) as raised:
        _run(physical=physical)
    assert raised.value is stop
    assert physical.removed == physical.created[::-1]
    assert physical.observations == 2


@pytest.mark.parametrize(
    "disposition",
    [
        MutationDisposition.UNKNOWN,
        MutationDisposition.FAILED,
        MutationDisposition.NO_OP,
    ],
)
def test_a_returned_removal_is_not_necessarily_an_applied_one(disposition):
    """Already absent, unconfirmed and failed actions are not removals."""

    class Physical(_Physical):
        def remove_device(self, device):
            result = super().remove_device(device)
            if len(self.removed) == 1:
                return _device_result(False).model_copy(
                    update={"disposition": disposition}
                )
            return result

    result, physical, *_ = _run(physical=Physical(_empty_workspace()))
    assert physical.removed == physical.created[::-1]
    assert list(result.removed) == physical.removed[1:]
    assert any("cleanup_failed" in e for e in result.errors) is (
        disposition != MutationDisposition.NO_OP
    )
    assert result.workspace_restored


def test_an_interrupted_measurement_needs_no_legacy_confirmation_for_an_unpublished_result():
    """Attempt restoration once and reserve the remaining work for cleanup."""

    class Mode(_ModeRuntime):
        reads = 0

        def read_simulation_state(self):
            self.reads += 1
            return super().read_simulation_state()

    mode = Mode()
    physical = _Physical(_empty_workspace())
    with pytest.raises(KeyboardInterrupt):
        _run(physical=physical, mode=mode, configuration=_InterruptedBatch())
    assert mode.set_calls == [False]
    assert mode.reads == 1
    assert physical.removed == physical.created[::-1]
