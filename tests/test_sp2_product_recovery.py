"""Private SP-2 product candidates recover before dependent service traffic."""

from pathlib import Path

import pytest

from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_CAPACITY_CLIENTS,
    SP2_MIXED_CLIENTS,
    MeasurementConclusion,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    ServiceRunRecord,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    RunRecordPersistenceError,
    ServiceRunRecordStore,
)
from tests.test_sp2_mixed_acquisition_stage import E8_STATE
from tests.test_sp2_mixed_product_stage import _run


@pytest.mark.parametrize(
    ("stage", "clients"),
    [("MIXED", SP2_MIXED_CLIENTS), ("CAPACITY", SP2_CAPACITY_CLIENTS)],
)
def test_product_recovers_the_entire_cohort_and_verifies_its_services(
    tmp_path, stage, clients
):
    """Every intended client can recover and then prove its dependent services."""
    run = _run(tmp_path, stage=f"SP2-{stage}-PRODUCT", engine_config=E8_STATE)

    product = run.measurement(f"M-SP2-{stage}-PRODUCT")
    assert product.conclusion is MeasurementConclusion.SUPPORTED_IN_SAMPLE, (
        product.causes
    )
    assert (
        run.measurement(f"M-SP2-{stage}-FINAL").conclusion
        is MeasurementConclusion.SUPPORTED_IN_SAMPLE
    )
    assert {row["device"] for row in run.snapshot["dhcp_runs"]} == set(clients)
    assert len(run.snapshot["dhcp_runs"]) == len(clients)
    record = ServiceRunRecord.model_validate_json(
        Path(product.facts["product_record_path"]).read_bytes()
    )
    events = [
        row
        for row in record.operational_readiness
        if row.get("phase") == "dhcp_recovery"
    ]
    assert [row["event"] for row in events] == ["start_intent", "start_outcome"] * len(
        clients
    )
    assert len({row["action"]["nonce"] for row in events[::2]}) == len(clients)
    assert all(row["outcome"] == "dispatched" for row in events[1::2])
    assert all(
        set(item["checks"].values()) == {"verified"}
        for item in product.facts["clients"].values()
    )


def test_unknown_recovery_stops_starts_and_dependent_requests(tmp_path):
    """An ambiguous DHCP call cannot admit the next effect or any client traffic."""
    scripts: list[str] = []
    run = _run(
        tmp_path,
        engine_config={**E8_STATE, "dhcp_acquire_throws": True},
        before_call=lambda _index, script: scripts.append(script),
    )

    product = run.measurement("M-SP2-MIXED-PRODUCT")
    assert product.conclusion is MeasurementConclusion.INCONCLUSIVE
    assert len(product.facts["recovery_censuses"]) == 1
    assert len(run.snapshot["dhcp_runs"]) == 0
    assert sum("p.dhcpRun(__if)" in script for script in scripts) == 1
    assert not any(
        "m.createClient()" in script or 'cp.enterCommand("ping ' in script
        for script in scripts
    )
    assert all(
        "verified" not in client["checks"].values()
        for client in product.facts["clients"].values()
    )


def test_unpersisted_recovery_intent_stops_before_dispatch(tmp_path):
    """Write-ahead failure cannot let the pending acquisition reach the engine."""

    class UnwritableRecoveryIntent(ServiceRunRecordStore):
        def advance(self, record):
            if record.stages[-1].outcome == "dhcp_recovery":
                raise RunRecordPersistenceError("recovery write failed")
            return super().advance(record)

    scripts: list[str] = []
    run = _run(
        tmp_path,
        engine_config=E8_STATE,
        before_call=lambda _index, script: scripts.append(script),
        boundary_overrides={
            "native_product_record_store_factory": lambda: UnwritableRecoveryIntent(
                tmp_path / "recovery-records"
            )
        },
    )

    product = run.measurement("M-SP2-MIXED-PRODUCT")
    assert product.conclusion is MeasurementConclusion.INCONCLUSIVE
    assert len(product.facts["recovery_censuses"]) == 1
    assert not any(
        "p.dhcpRun(__if)" in script or "m.createClient()" in script
        for script in scripts
    )
