"""Completed observations survive a later read that raises, and judge nothing.

Each fault lands at one later step of the measured pass.  What finished before
it must equal what the undisturbed run publishes; what did not finish must stay
absent; and no phone outcome, success or causal effect may come out of a pass
that never ended.
"""

from __future__ import annotations

import pytest

from packet_tracer_mcp.application.use_cases.positive_voice_evidence import (
    ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET,
    UNOBSERVABLE,
)
from packet_tracer_mcp.application.use_cases.positive_voice_foundation import (
    PositiveVoiceFoundation,
)
from tests.test_positive_voice_slice import (
    _PAIRED_GATED,
    _RETRIGGER_SUCCESS_STP,
    _SVI_RETRIGGER,
    _Clock,
    _EndpointObservation,
    _Endpoints,
    _FoundationCallControl,
    _FoundationConfiguration,
    _ModeRuntime,
    _run,
    _stp,
    _SviTransitionEndpoints,
)


class _Unusable:
    """An answer that arrives, then raises as soon as a field is read."""

    def __getattr__(self, name):
        raise RuntimeError(f"late fault reading {name}")

    def __iter__(self):
        raise RuntimeError("late fault iterating")


class _FaultAt:
    """Replace the numbered answer of one runtime method with an unusable one."""

    def __init__(self, target, method, number):
        self.calls = 0
        original = getattr(target, method)

        def answer(*args):
            self.calls += 1
            real = original(*args)
            return _Unusable() if self.calls == number else real

        setattr(target, method, answer)


def _paired_runtimes(stp_sequence=("LIS", "FWD", "FWD")):
    return {
        "configuration": _FoundationConfiguration(
            stp_sequence=[_stp(state) for state in stp_sequence]
        ),
        "call_control": _FoundationCallControl(),
        "endpoints": _Endpoints(
            observation=_EndpointObservation(dhcp_enabled=False),
            observation_after_arm=_EndpointObservation(dhcp_enabled=True),
        ),
        "mode": _ModeRuntime(),
    }


def _retrigger_runtimes():
    return {
        **_paired_runtimes(),
        "configuration": _FoundationConfiguration(
            stp_sequence=list(_RETRIGGER_SUCCESS_STP)
        ),
        "endpoints": _SviTransitionEndpoints(),
    }


def _measure(runtimes, experiment, fault=None):
    """Run one experiment, with at most one unusable answer in it."""
    if fault is not None:
        surface, method, number = fault
        injected = _FaultAt(runtimes[surface], method, number)
    clock = _Clock()
    result, *_ = _run(
        **runtimes, **experiment, gate_clock=clock, gate_sleeper=clock.sleep
    )
    if fault is not None:
        assert injected.calls >= number
    return result


FACTS = ("realtime_before", "stp_gate", "voice_binding_ipv4s", "foundation")
ABSENT = {
    "realtime_before": False,
    "stp_gate": None,
    "voice_binding_ipv4s": None,
    "foundation": PositiveVoiceFoundation(),
}

#: The failing answer, and how many of FACTS had completed before it.
FAULTS = {
    "opening-mode": (("mode", "read_simulation_state", 2), 0),
    "pre-arm-flag": (("endpoints", "read_endpoint_address", 1), 2),
    "bindings": (("configuration", "read_dhcp_bindings", 1), 2),
    "closing-foundation": (("configuration", "read_trunk", 1), 3),
    "closing-mode": (("mode", "read_simulation_state", 3), 4),
    "first-phone": (("configuration", "read_access_port", 1), 4),
    "second-phone": (("configuration", "read_access_port", 2), 4),
}


@pytest.mark.parametrize(("fault", "completed"), FAULTS.values(), ids=FAULTS)
def test_a_late_fault_keeps_exactly_the_facts_completed_before_it(fault, completed):
    """Check that a late fault keeps exactly the facts completed before it."""
    undisturbed = _measure(_paired_runtimes(), _PAIRED_GATED)

    result = _measure(_paired_runtimes(), _PAIRED_GATED, fault)

    assert result.errors[-1].startswith("positive_voice_raised: RuntimeError: late")
    for position, name in enumerate(FACTS):
        assert getattr(undisturbed, name) != ABSENT[name]
        expected = getattr(undisturbed, name) if position < completed else ABSENT[name]
        assert getattr(result, name) == expected, name


@pytest.mark.parametrize("number", [1, 2], ids=["first", "second"])
def test_the_closing_realtime_reading_survives_a_phone_fault(number):
    """Check that the closing realtime reading survives a phone fault."""
    result = _measure(
        _paired_runtimes(),
        _PAIRED_GATED,
        ("configuration", "read_access_port", number),
    )

    assert result.realtime_after is True


@pytest.mark.parametrize(
    ("experiment", "fault"),
    [
        pytest.param(experiment, fault, id=f"{experiment}-{name}")
        for experiment in ("uniform", "gated", "retrigger")
        for name, (fault, _) in FAULTS.items()
        # The uniform run never reads an endpoint its registration answered for.
        if (experiment, name) != ("uniform", "pre-arm-flag")
    ],
)
def test_an_incomplete_pass_publishes_no_phone_and_no_success(experiment, fault):
    """Check that an incomplete pass publishes no phone and no success."""
    runtimes, options = {
        "uniform": (_paired_runtimes(), {}),
        "gated": (_paired_runtimes(), _PAIRED_GATED),
        "retrigger": (_retrigger_runtimes(), _SVI_RETRIGGER),
    }[experiment]

    result = _measure(runtimes, options, fault)

    assert result.phones == ()
    assert result.outcome == UNOBSERVABLE
    assert result.first_boundary_stage == result.foundation_ladder[0][0]
    assert result.first_boundary_status == UNOBSERVABLE
    assert result.matching_intervention_binding == UNOBSERVABLE
    assert "OBSERVED" not in result.causal_experiment_result
    assert "NO_ADDRESS" not in result.causal_experiment_result


def test_the_same_runtimes_undisturbed_still_succeed():
    """Check that the same runtimes undisturbed still succeed."""
    result = _measure(_paired_runtimes(), {})

    assert result.outcome == "SUCCESS"
    assert len(result.phones) == 2
    assert result.realtime_before is result.realtime_after is True


def test_a_kept_gate_names_the_step_that_really_stopped_the_experiment():
    """Check that a kept gate names the step that really stopped the experiment."""
    result = _measure(
        _paired_runtimes(), _PAIRED_GATED, ("endpoints", "read_endpoint_address", 1)
    )

    assert result.stp_gate.forwarding_observed is True
    assert result.causal_experiment_result == "FRESH_DHCP_TRIGGER_UNPROVEN"
    assert result.acquisition_started is False


def test_a_refused_gate_survives_a_later_fault_without_opening_anything():
    """Check that a refused gate survives a later fault without opening anything."""
    result = _measure(
        _paired_runtimes(stp_sequence=("LIS", "LIS")),
        {**_PAIRED_GATED, "gate_timeout_seconds": 0.0},
        ("configuration", "read_dhcp_bindings", 1),
    )

    assert result.stp_gate.forwarding_observed is False
    assert result.acquisition_boundary == ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
    assert result.acquisition_started is False
    assert result.causal_experiment_result == "STP_PRECONDITION_NOT_ESTABLISHED"


def test_a_retrigger_fault_keeps_the_gate_that_authorized_the_cycle():
    """Check that a retrigger fault keeps the gate that authorized the cycle."""
    result = _measure(
        _retrigger_runtimes(), _SVI_RETRIGGER, ("endpoints", "read_endpoint_address", 1)
    )

    assert result.stp_gate is not None
    assert result.stp_gate == result.intervention_stp_gate
    assert result.control_stp_gate.forwarding_observed is True


def test_an_unfinished_second_gate_is_not_replaced_by_the_control_one():
    """Check that an unfinished second gate is not replaced by the control one."""
    result = _measure(
        _retrigger_runtimes(),
        _SVI_RETRIGGER,
        ("configuration", "read_spanning_tree_observation", 2),
    )

    assert result.control_stp_gate.forwarding_observed is True
    assert result.intervention_stp_gate is None
    assert result.stp_gate is None


def test_a_refused_control_gate_is_published_as_the_deciding_one():
    """Check that a refused control gate is published as the deciding one."""
    runtimes = _retrigger_runtimes()
    runtimes["configuration"] = _FoundationConfiguration(stp_sequence=[_stp("LIS")])

    result = _measure(runtimes, {**_SVI_RETRIGGER, "gate_timeout_seconds": 0.0})

    assert result.stp_gate is not None
    assert result.stp_gate == result.control_stp_gate
    assert result.stp_gate.forwarding_observed is False
    assert result.intervention_stp_gate is None
