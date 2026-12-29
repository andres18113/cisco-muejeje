"""Facts a positive Voice result must keep when a slice stops early.

Each case fixes evidence that once came out wrong: an edge action naming
another port's access action, a window claimed though nothing opened it, and
failures or the operator's mode lost because a later step raised.  The exact
wait deadline is held here too, where one sample too many would hide.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from packet_tracer_mcp.application.use_cases.positive_voice_evidence import (
    ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN,
    GATE_TIMEOUT,
    UNOBSERVABLE,
    LifecycleJournal,
)
from packet_tracer_mcp.application.use_cases.positive_voice_foundation import (
    FoundationObserver,
)
from packet_tracer_mcp.application.use_cases.positive_voice_plan import VoiceSlicePlan
from packet_tracer_mcp.application.use_cases.positive_voice_stp import WaitBound
from packet_tracer_mcp.application.use_cases.qualify_positive_voice_slice import (
    PositiveVoiceSliceResult,
)
from packet_tracer_mcp.infrastructure.generator.control_plane_renderer import (
    PacketTracerControlPlaneRenderer,
)
from tests.test_edge_before_voice_vlan import _EdgeControlPlane, _run_edge
from tests.test_positive_voice_slice import (
    _busy_workspace,
    _CallControl,
    _Configuration,
    _empty_workspace,
    _link_result,
    _Mode,
    _ModeRuntime,
    _mutation,
    _Physical,
    _run,
)

PORT_1, PORT_2 = "FastEthernet0/1", "FastEthernet0/2"
SLICE_DEVICES = [
    "MCP-VOICEAB-test01_P2",
    "MCP-VOICEAB-test01_P1",
    "MCP-VOICEAB-test01_SW",
    "MCP-VOICEAB-test01_R",
]


def _plan() -> VoiceSlicePlan:
    return VoiceSlicePlan(
        token="test01",
        router_model="2811",
        switch_model="3560-24PS",
        phone_model="7960",
        phone_access_vlans=(931, 931),
    )


# --- Edge action provenance -------------------------------------------------


def test_an_edge_action_names_the_access_action_of_its_own_port():
    """Check that an edge action names the access action of its own port."""
    (second,) = _plan().edge_port_actions((PORT_2,))
    both = _plan().edge_port_actions((PORT_1, PORT_2))

    assert (second.id, second.interface) == ("voiceab/stp/edge/1", PORT_2)
    assert second.source_access_action_id == "voiceab/access/2"
    assert [item.source_access_action_id for item in both] == [
        "voiceab/access/1",
        "voiceab/access/2",
    ]


def test_the_corrected_source_changes_no_rendered_command():
    """Check that the corrected source changes no rendered command."""
    (action,) = _plan().edge_port_actions((PORT_2,))
    misattributed = action.model_copy(
        update={"source_access_action_id": "voiceab/access/1"}
    )
    renderer = PacketTracerControlPlaneRenderer()

    rendered = renderer.render_action(action)

    assert f"interface {PORT_2}" in rendered.ios_payload
    assert rendered == renderer.render_action(misattributed)


def test_an_edge_action_for_a_port_outside_the_plan_is_refused():
    """Check that an edge action for a port outside the plan is refused."""
    with pytest.raises(ValueError):
        _plan().edge_port_actions(("FastEthernet0/9",))


def test_the_edge_run_cites_an_access_action_it_applied_to_that_port():
    """Check that the edge run cites an access action it applied to that port."""
    _, configuration, control_plane, *_ = _run_edge()

    (edge,) = control_plane.applied
    applied = {item.id: item for item in configuration.applied}
    assert applied[edge.source_access_action_id].interface == edge.interface


# --- Window entry -----------------------------------------------------------


class _UnreadableWorkspace(_Physical):
    def observe_workspace(self):
        raise RuntimeError("bridge lost")


class _RefusedLinks(_Physical):
    def ensure_link(self, link):
        return _link_result(applied=False, message="refused")


class _RaisingBatch(_Configuration):
    """Return something that is not a mutation list for the first batch."""

    def apply_actions(self, actions):
        self.applied.extend(actions)
        return 5


class _UnusableBindings(_Configuration):
    """Fail only after the acquisition window, on the closing binding read."""

    def read_dhcp_bindings(self, device_name):
        return 5


@pytest.mark.parametrize(
    "arrange",
    [
        lambda: {"physical": _UnreadableWorkspace(_empty_workspace())},
        lambda: {"baseline": _busy_workspace()},
        lambda: {"physical": _Physical(_empty_workspace(), fail_on="SW")},
        lambda: {"physical": _RefusedLinks(_empty_workspace())},
        lambda: {"configuration": _RaisingBatch()},
    ],
    ids=["inventory", "busy", "device", "link", "early-raise"],
)
def test_a_slice_that_stopped_before_its_window_never_claims_one(arrange):
    """Check that a slice that stopped before its window never claims one."""
    call_control = _CallControl()

    result, *_ = _run(call_control=call_control, **arrange())

    assert call_control.expectations == []
    assert result.acquisition_started is False
    assert "ACQUISITION_WINDOW_RUN" not in {item.name for item in result.lifecycle}
    assert result.outcome == UNOBSERVABLE


class _RaisingRegistrations(_CallControl):
    def observe_registrations(self, expectations):
        self.expectations.extend(expectations)
        raise RuntimeError("table lost")


@pytest.mark.parametrize(
    "arrange",
    [
        dict,
        lambda: {"configuration": _UnusableBindings()},
        lambda: {"call_control": _RaisingRegistrations()},
    ],
    ids=["complete", "raised-later", "unreadable"],
)
def test_a_dispatched_window_stays_started_whatever_followed(arrange):
    """Check that a dispatched window stays started whatever followed."""
    result, _, _, call_control, *_ = _run(**arrange())

    assert len(call_control.expectations) == 2
    assert result.acquisition_started is True


def test_archived_evidence_without_the_field_still_decodes_as_started():
    """Check that archived evidence without the field still decodes as started."""
    assert PositiveVoiceSliceResult().acquisition_started is True


# --- What a raised measurement keeps ----------------------------------------


class _RefusedThenUnusable(_UnusableBindings):
    """Refuse one early action, then fail the closing read."""

    def __init__(self):
        super().__init__(
            mutations=lambda action_id: _mutation(
                action_id=action_id,
                applied=action_id != "voiceab/trunk/uplink",
                message="refused",
            )
        )


def test_a_raised_measurement_publishes_earlier_failures_first():
    """Check that a raised measurement publishes earlier failures first."""
    result, *_ = _run(configuration=_RefusedThenUnusable())

    assert result.errors[0] == "action_failed:voiceab/trunk/uplink: refused"
    assert result.errors[-1].startswith("positive_voice_raised: TypeError")
    assert len(result.errors) == 2


def test_a_completed_measurement_publishes_each_failure_once():
    """Check that a completed measurement publishes each failure once."""
    configuration = _Configuration(
        mutations=lambda action_id: _mutation(
            action_id=action_id, applied="trunk" not in action_id, message="refused"
        )
    )

    result, *_ = _run(configuration=configuration)

    assert result.errors == ("action_failed:voiceab/trunk/uplink: refused",)


def test_a_raised_measurement_keeps_the_boundary_that_closed_its_window():
    """Check that a raised measurement keeps the boundary that closed its window."""

    class _Unusable(type(_run_edge()[1])):
        def read_dhcp_bindings(self, device_name):
            return 5

    refusing = _EdgeControlPlane(
        mutations=lambda action_id: _mutation(action_id=action_id, applied=False)
    )

    result, *_ = _run_edge(configuration=_Unusable(), control_plane=refusing)

    assert result.errors[-1].startswith("positive_voice_raised")
    assert result.acquisition_started is False
    assert result.acquisition_boundary == (
        ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN
    )


@pytest.mark.parametrize("simulation", [True, False])
@pytest.mark.parametrize("failing", [_RaisingBatch, _UnusableBindings])
def test_a_raised_measurement_restores_the_original_mode(simulation, failing):
    """Check that a raised measurement restores the original mode."""
    mode = _ModeRuntime(state=_Mode(simulation_mode=simulation))

    result, physical, *_ = _run(mode=mode, configuration=failing())

    assert mode.set_calls == [simulation]
    assert result.realtime_restored is True
    assert physical.removed == SLICE_DEVICES


class _InterruptedBatch(_Configuration):
    def apply_actions(self, actions):
        raise KeyboardInterrupt


def test_an_interrupt_restores_the_mode_once_and_cleans_up_once():
    """Check that an interrupt restores the mode once and cleans up once."""
    physical = _Physical(_empty_workspace())
    mode = _ModeRuntime(state=_Mode(simulation_mode=True))

    with pytest.raises(KeyboardInterrupt):
        _run(physical=physical, mode=mode, configuration=_InterruptedBatch())

    assert mode.set_calls == [True]
    assert physical.removed == SLICE_DEVICES


class _InterruptedRestore(_ModeRuntime):
    def set_simulation_mode(self, on):
        super().set_simulation_mode(on)
        raise KeyboardInterrupt


def test_an_interrupted_mode_restore_still_removes_every_owned_device():
    """Check that an interrupted mode restore still removes every owned device."""
    physical = _Physical(_empty_workspace())

    with pytest.raises(KeyboardInterrupt):
        _run(physical=physical, mode=_InterruptedRestore())

    assert physical.removed == SLICE_DEVICES


def test_a_mode_nobody_read_is_never_written():
    """Check that a mode nobody read is never written."""

    class _Unreadable(_ModeRuntime):
        def read_simulation_state(self):
            raise RuntimeError("mode lost")

    mode = _Unreadable()

    result, *_ = _run(mode=mode, configuration=_RaisingBatch())

    assert mode.set_calls == []
    assert result.errors[0] == "simulation_state_unreadable: mode lost"


# --- The exact wait deadline ------------------------------------------------


class _ExactClock:
    """Advance only by sleeping, so a sample can land ON the deadline."""

    def __init__(self):
        self.now = 8.0
        self.sleeps: list[float] = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        if len(self.sleeps) > 5:
            raise AssertionError("the wait outlived its deadline")
        self.now += seconds


@pytest.mark.parametrize("wait", ["await_shared", "await_bootstrap"])
@pytest.mark.parametrize(
    ("timeout", "sleeps"), [(0.0, []), (4.0, [2.0, 2.0]), (3.0, [2.0, 1.0])]
)
def test_a_sample_on_the_exact_deadline_is_the_last_one(wait, timeout, sleeps):
    """Check that a sample on the exact deadline is the last one."""
    clock, reads = _ExactClock(), []
    observer = FoundationObserver(
        configuration=SimpleNamespace(read_trunk=lambda *_: reads.append(clock.now)),
        call_control=object(),
        switch_name="SW",
        router_name="R",
        bound=WaitBound(
            timeout_seconds=timeout,
            interval_seconds=2.0,
            clock=clock,
            sleeper=clock.sleep,
        ),
    )

    _, ended = getattr(observer, wait)(LifecycleJournal(), [])

    assert (ended.status, ended.samples) == (GATE_TIMEOUT, len(sleeps) + 1)
    assert ended.duration_ms == int(timeout * 1000)
    assert clock.sleeps == sleeps
    assert reads[-1] == 8.0 + timeout
