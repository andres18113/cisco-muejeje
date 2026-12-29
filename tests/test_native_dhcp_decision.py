"""Exercise the DHCP window boundary through real grouped verification."""

import pytest
from test_native_dhcp_group_evidence import (
    MAC,
    _address,
    _assigned,
    _group_expectations,
    _row,
    _runtime,
    _scan,
    _ScriptedBridge,
    _verify_group,
)

from packet_tracer_mcp.domain.enterprise.models.service_runtime import ObservationFact


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("trigger", ["PC1", "PC2"])
@pytest.mark.parametrize(
    ("history", "fact", "cause", "stable"),
    [
        ("JJ", ObservationFact.OBSERVED, "", 2),
        ("JP", ObservationFact.INCONCLUSIVE, "native_lease_attribution_incomplete", 0),
        ("PJ", ObservationFact.INCONCLUSIVE, "native_lease_attribution_incomplete", 1),
        ("PP", ObservationFact.CONTRADICTED, "native_client_unassigned_in_window", 0),
    ],
)
def test_group_conclusion_survives_trigger_and_order(
    monkeypatch, reverse, trigger, history, fact, cause, stable
):
    """A pending port resets stability but keeps an earlier address observation."""
    expectations, group = _group_expectations(reverse=reverse)
    first, second = (_row(_address(i), MAC[f"PC{i + 1}"]) for i in range(2))
    peer = _assigned("PC1", 0)
    scans = {
        "J": _scan(group, {"PC1": peer, "PC2": _assigned("PC2", 1)}, [first, second]),
        "P": _scan(group, {"PC1": peer, "PC2": ("", MAC["PC2"], True)}, [first]),
    }
    bridge = _ScriptedBridge([scans[step] for step in history])
    results = _verify_group(
        _runtime(monkeypatch, bridge, samples=2), expectations, trigger
    )
    assert len(bridge.scripts) == 2
    assert results["PC1"].observation is ObservationFact.OBSERVED
    target = results["PC2"]
    assert (target.observation, target.cause) == (fact, cause)
    assert target.observed["stable_samples"] == stable
    assert target.observed["group_trace_ref"] == expectations[trigger].id
    assert [
        name for name, row in results.items() if row.observed["group_trace_json"]
    ] == [trigger]


@pytest.mark.parametrize(
    ("stable", "pending", "conclusion"),
    [
        (
            0,
            False,
            (ObservationFact.CONTRADICTED, "native_client_unassigned_in_window"),
        ),
        (
            0,
            True,
            (ObservationFact.INCONCLUSIVE, "native_lease_attribution_incomplete"),
        ),
        (
            1,
            True,
            (ObservationFact.INCONCLUSIVE, "native_lease_attribution_incomplete"),
        ),
        (2, True, (ObservationFact.OBSERVED, "")),
        (3, True, (ObservationFact.OBSERVED, "")),
    ],
)
def test_failures_outrank_any_client_window(stable, pending, conclusion):
    """Keep the group decision and the first client's reason independent."""
    from packet_tracer_mcp.domain.enterprise.services.native_dhcp_observation import (
        native_lease_observation,
    )

    window = dict(stable_samples=stable, pending_attribution=pending)
    local = (ObservationFact.INCONCLUSIVE, "native_client_identity_unobserved", 1)
    assert native_lease_observation(**window) == conclusion
    assert native_lease_observation(**window, local_failure=local) == local[:2]
    for group in [
        (ObservationFact.CONTRADICTED, "native_selected_identity_duplicate"),
        (ObservationFact.ACCEPTANCE_UNKNOWN, "native_group_scan_unobserved"),
        (ObservationFact.MALFORMED, "native_group_scan_shape"),
    ]:
        for prior in (None, local):
            assert (
                native_lease_observation(
                    **window, group_failure=group, local_failure=prior
                )
                == group
            )
