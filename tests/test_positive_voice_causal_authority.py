"""Check that a causal verdict requires observable, admitted acquisition."""

from dataclasses import replace

import pytest

from packet_tracer_mcp.application.use_cases.positive_voice_evidence import (
    NOT_ESTABLISHED,
    UNOBSERVABLE,
    YES,
)
from tests import test_access_preparation_before_voice_vlan as access
from tests import test_bootstrap_before_voice_vlan as bootstrap
from tests import test_edge_before_voice_vlan as edge
from tests import test_positive_voice_partial_evidence as fixtures
from tests import test_positive_voice_slice as base
from tests import test_trunk_before_voice_vlan as trunk


def _edge():
    return edge._run_edge(
        stp_sequence=[
            edge._paired_stp("BLK", "BLK", edge=True),
            edge._paired_stp("LIS", "FWD", edge=True),
            edge._paired_stp("FWD", "FWD", edge=True),
        ],
        call_control=edge._SplitCallControl(),
    )[0]


def _retrigger():
    return fixtures._measure(fixtures._retrigger_runtimes(), base._SVI_RETRIGGER)


@pytest.mark.parametrize("last", ["LIS", "FWD"])
def test_closed_window_cannot_refute_the_role_of_forwarding(last):
    """Keep a measured STP difference separate from any DHCP conclusion."""
    result, _, _, _, calls, _ = edge._run_edge(
        stp_sequence=[
            edge._paired_stp("BLK", "BLK", edge=True),
            edge._paired_stp("LIS", "FWD", edge=True),
            edge._paired_stp(last, "LIS", edge=True),
        ],
        gate_timeout_seconds=2.0,
        gate_interval_seconds=1.0,
    )
    assert not result.acquisition_started
    assert not calls.expectations
    assert (
        result.acquisition_boundary
        == edge.ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
    )
    assert result.edge_stp_effect_observed == YES
    assert result.causal_experiment_result == UNOBSERVABLE
    assert result.stp_timing_controls_dhcp_acquisition == NOT_ESTABLISHED


@pytest.mark.parametrize("missing", [2, 3])
def test_unobserved_realtime_read_blocks_the_causal_claim(monkeypatch, missing):
    """Retain independent endpoint and STP observations under a failed mode read."""

    class MissingMode(base._ModeRuntime):
        reads = 0

        def read_simulation_state(self):
            self.reads += 1
            return base._Mode(observed=self.reads != missing)

    monkeypatch.setattr(edge, "_ModeRuntime", MissingMode)
    result = _edge()
    assert result.acquisition_started
    assert (result.realtime_before, result.realtime_after) == (
        missing != 2,
        missing != 3,
    )
    assert result.intervention_matching_binding == YES
    assert result.edge_stp_effect_observed == YES
    assert result.outcome == result.causal_experiment_result == UNOBSERVABLE
    assert result.stp_timing_controls_dhcp_acquisition == NOT_ESTABLISHED


@pytest.mark.parametrize(
    "measure",
    [
        _edge,
        lambda: trunk._run_trunk_order()[0],
        lambda: bootstrap._run()[0],
        lambda: access._run()[0],
        lambda: base._gated_result(False, True),
        _retrigger,
    ],
    ids=["edge", "trunk", "bootstrap", "access", "gated", "retrigger"],
)
def test_every_comparison_requires_an_observable_window(measure):
    """Invalidate each prerequisite independently on an otherwise complete run."""
    result = measure()
    assert result.realtime_before and result.realtime_after
    assert result.acquisition_started and not result.acquisition_boundary
    assert result.causal_experiment_result not in {
        UNOBSERVABLE,
        NOT_ESTABLISHED,
        "NOT_FWD_GATED",
        "PARTIAL_OR_DIVERGENT",
    }
    for change in (
        {"acquisition_started": False},
        {"acquisition_boundary": "interrupted"},
        {"realtime_before": False},
        {"realtime_after": False},
    ):
        incomplete = replace(result, **change)
        assert incomplete.outcome == UNOBSERVABLE
        assert incomplete.causal_experiment_result == UNOBSERVABLE


def test_first_forwarding_time_alone_does_not_authorize_a_comparison():
    """Refuse a stale gate even when its original timing evidence survives."""
    result = _edge()
    assert result.stp_timing_controls_dhcp_acquisition == YES
    for name in ("control_stp_port_gate", "intervention_stp_port_gate"):
        expired = replace(getattr(result, name), status="TIMEOUT")
        invalid = replace(result, **{name: expired})
        assert invalid.causal_experiment_result == UNOBSERVABLE


def test_missing_sccp_read_cannot_simulate_failed_acquisition():
    """Distinguish an observed registration failure from an unread registration."""
    result = bootstrap._run(control_addressed=True)[0]
    assert result.voice_bootstrap_controls_acquisition == YES
    control, intervention = result.phones
    incomplete = replace(
        result, phones=(replace(control, registration=UNOBSERVABLE), intervention)
    )
    assert incomplete.control_matching_binding == YES
    assert incomplete.causal_experiment_result == UNOBSERVABLE
