"""Check trunk and voice forwarding decisions from direct observations."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration import (
    VerificationExpectation,
    VerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    FieldVerificationStatus,
)
from packet_tracer_mcp.infrastructure.execution.ios_terminal import (
    IosCommandResult,
    OperationalQueryId,
)
from packet_tracer_mcp.infrastructure.execution.simulation_time_convergence import (
    BoundedPvstLearningExtension,
)
from packet_tracer_mcp.infrastructure.execution.trunk_convergence import (
    TrunkConvergence,
    trunk_cohort_may_continue,
    trunk_expectation_learning_target_ms,
    trunk_learning_target_ms,
)
from packet_tracer_mcp.infrastructure.execution.voice_access_forwarding import (
    VoiceForwardingSample,
    assess_voice_forwarding,
)

VERIFIED = FieldVerificationStatus.VERIFIED
FAILED = FieldVerificationStatus.FAILED


def _expectation(identifier: str = "t1", device: str = "SW") -> VerificationExpectation:
    return VerificationExpectation(
        id=identifier,
        action_id="a",
        device_id=device,
        device_name=device,
        kind=VerificationKind.TRUNK,
        expected={"interface": "GigabitEthernet0/1", "allowed_vlans": [10, 20]},
    )


def _observed(forwarding: FieldVerificationStatus = FAILED) -> dict[str, object]:
    return {
        "fields": {
            "interface": VERIFIED,
            "status": VERIFIED,
            "allowed_vlans": VERIFIED,
            "active_vlans": VERIFIED,
            "forwarding_vlans": forwarding,
        }
    }


def _boundary(*states: str, device: str = "SW") -> dict[str, object]:
    return {
        "authoritative": True,
        "device_name": device,
        "instances": [
            {
                "authoritative": True,
                "vlan_id": vlan,
                "forward_delay_seconds": 15,
                "ports": [{"interface": "Gi0/1", "row_present": True, "state": state}],
            }
            for vlan, state in zip((10, 20), states, strict=True)
        ],
    }


def test_a_trunk_learning_every_expected_vlan_earns_one_target():
    """Grant the qualified progress only for LRN on each expected VLAN."""
    target = trunk_expectation_learning_target_ms(
        _expectation(), _observed(), _boundary("LRN", "LRN")
    )

    assert target == 20000.0


@pytest.mark.parametrize("name", ["interface", "status", "active_vlans"])
def test_an_unproven_trunk_configuration_earns_nothing(name):
    """Refuse to wait for a trunk that is wrong in any configured dimension."""
    observed = _observed()
    observed["fields"][name] = FAILED

    assert (
        trunk_expectation_learning_target_ms(
            _expectation(), observed, _boundary("LRN", "LRN")
        )
        is None
    )


def _changed(change) -> dict[str, object]:
    boundary = deepcopy(_boundary("LRN", "LRN"))
    change(boundary, boundary["instances"][1])
    return boundary


@pytest.mark.parametrize(
    "boundary",
    [
        None,
        {},
        _boundary("LRN", "LRN", device="OTHER"),
        _boundary("LRN", "LIS"),
        _boundary("LRN", "BLK"),
        _boundary("LRN", "FWD"),
        _changed(lambda whole, _: whole.update(authoritative="yes")),
        _changed(lambda _, item: item.update(authoritative=False)),
        _changed(lambda _, item: item.update(vlan_id=30)),
        _changed(lambda _, item: item.update(forward_delay_seconds=9)),
        _changed(lambda _, item: item.update(ports=[])),
        _changed(lambda _, item: item["ports"][0].update(row_present=False)),
        _changed(lambda _, item: item["ports"][0].update(interface="Gi0/10")),
    ],
)
def test_a_boundary_that_does_not_prove_learning_earns_nothing(boundary):
    """Fail closed on a foreign, partial, unqualified or settled boundary."""
    assert (
        trunk_expectation_learning_target_ms(_expectation(), _observed(), boundary)
        is None
    )


def test_one_unready_trunk_denies_the_whole_cohort():
    """Require every pending trunk to earn it, and ignore verified ones."""
    expectations = [_expectation("t1", "A"), _expectation("t2", "B")]
    latest = {"t1": _observed(), "t2": _observed()}
    boundaries = {"A": _boundary("LRN", "LRN", device="A")}

    assert trunk_learning_target_ms(expectations, latest, boundaries) is None
    latest["t2"] = _observed(VERIFIED)
    assert trunk_learning_target_ms(expectations, latest, boundaries) == 20000.0
    latest["t1"] = _observed(VERIFIED)
    assert trunk_learning_target_ms(expectations, latest, boundaries) is None


def test_a_granted_cohort_may_settle_one_vlan_at_a_time():
    """Accept FWD beside LRN only inside a granted extension."""
    cohort = (_expectation(),)
    latest = {"t1": _observed()}
    settling = {"SW": _boundary("FWD", "LRN")}

    assert trunk_learning_target_ms(cohort, latest, settling) is None
    assert trunk_cohort_may_continue(cohort, latest, settling)
    assert not trunk_cohort_may_continue(
        cohort, latest, {"SW": _boundary("FWD", "BLK")}
    )
    assert not trunk_cohort_may_continue((), latest, settling)


def test_a_failed_device_read_discards_the_whole_round():
    """Retain no partial round when a later device fails to answer."""
    queried: list[str] = []

    def execute(device_name, query_id):
        queried.append(device_name)
        if device_name == "B":
            raise OSError("console lost")
        return IosCommandResult(device_name, query_id, executed=True)

    def wait_once(inspect):
        inspect()
        return SimpleNamespace(configuration_channel=False, attempts=1)

    results = TrunkConvergence(
        [_expectation("t2", "B"), _expectation("t1", "A")],
        SimpleNamespace(execute=execute),
        wait=wait_once,
        learning_extension=BoundedPvstLearningExtension(
            lambda: pytest.fail("no extension was earned"), interval_seconds=0
        ),
        observe_boundary=None,
        clock=lambda: 0.0,
    ).verify()

    assert queried == ["A", "B"]
    assert [item.expectation_id for item in results] == ["t2", "t1"]
    for item in results:
        assert item.status is ActionExecutionStatus.UNOBSERVABLE
        assert item.convergence.details["transitions"] == []
        assert item.convergence.details["round_failures"] == [
            {"sample_round": 1, "failure_reason": "OSError: console lost"}
        ]


def test_an_empty_trunk_request_reads_nothing():
    """Start no wait when no trunk is expected."""
    episode = TrunkConvergence(
        [],
        SimpleNamespace(),
        wait=lambda _inspect: pytest.fail("nothing to wait for"),
        learning_extension=BoundedPvstLearningExtension(
            lambda: pytest.fail("no clock read"), interval_seconds=0
        ),
        observe_boundary=None,
        clock=lambda: pytest.fail("no episode started"),
    )

    assert episode.verify() == []


def _voice_sample(states: dict[str, str], **overrides) -> VoiceForwardingSample:
    show = {
        "executed": True,
        "fresh_output_observed": True,
        "output_complete": True,
        "observed_device_name": "SW",
        "device_identity_provenance": "confirmed_unique",
        **overrides,
    }
    return VoiceForwardingSample(
        show=IosCommandResult("SW", OperationalQueryId.SHOW_SPANNING_TREE, **show),
        states=states,
        authoritative=not overrides,
        vlan_present=not overrides,
        sample_round=2,
        forward_delay_seconds=15,
    )


@pytest.mark.parametrize(
    "sample,dimension",
    [
        (VoiceForwardingSample(), "EXECUTION"),
        (_voice_sample({}, executed=False), "EXECUTION"),
        (_voice_sample({}, fresh_output_observed=False), "FRESHNESS"),
        (_voice_sample({}, output_complete=False), "COMPLETENESS"),
        (_voice_sample({}, observed_device_name="OTHER"), "IDENTITY"),
        (_voice_sample({"a": "FWD"}), "MISSING_INTERFACE"),
        (_voice_sample({"a": "FWD", "b": "LRN"}), "NON_FORWARDING"),
        (_voice_sample({"a": "FWD", "b": "FWD"}), "NONE"),
    ],
)
def test_the_most_fundamental_voice_failure_is_named(sample, dimension):
    """Order the failure dimensions from execution to port state."""
    verdict = assess_voice_forwarding(
        sample,
        device_name="SW",
        interfaces={"a": "Fa0/1", "b": "Fa0/2"},
        expected_count=2,
    )

    assert verdict.failure_dimension == dimension


@pytest.mark.parametrize(
    "states,terminal_round,expected",
    [
        ({"a": "LRN", "b": "FWD"}, 2, (True, 20000.0)),
        ({"a": "LRN", "b": "FWD"}, 3, (False, None)),
        ({"a": "LIS", "b": "FWD"}, 2, (False, None)),
        ({"a": "LRN"}, 2, (False, None)),
        ({"a": "FWD", "b": "FWD"}, 2, (False, None)),
    ],
)
def test_only_a_terminal_learning_sample_earns_the_voice_extension(
    states, terminal_round, expected
):
    """Deny a surviving earlier sample, a missing port and any other state."""
    sample = _voice_sample(states)

    assert (
        sample.learning_target_ms(
            device_name="SW", expected_count=2, terminal_round=terminal_round
        )
        == expected
    )
