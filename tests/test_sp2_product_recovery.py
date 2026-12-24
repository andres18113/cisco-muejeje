"""Private SP-2 product candidates recover before dependent service traffic."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from packet_tracer_mcp.domain.enterprise.models.execution import ResultFact
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_CAPACITY_CLIENTS,
    SP2_MIXED_CLIENTS,
    MeasurementConclusion,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    ServiceRunRecord,
)
from packet_tracer_mcp.infrastructure.persistence import service_run_record_store
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    RunRecordPersistenceError,
    ServiceRunRecordStore,
)
from packet_tracer_mcp.infrastructure.persistence.sp2_capacity_product_evidence import (
    verify_product_checks,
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
    assert "router_arp" not in run.measurement(f"M-SP2-{stage}-FINAL").facts
    if stage == "MIXED":
        verify_product_checks(record, product.facts)
    events = [
        row
        for row in record.operational_readiness
        if row.get("phase") == "dhcp_recovery"
    ]
    assert [row["event"] for row in events] == [
        "start_intent",
        "start_outcome",
        "start_settled",
    ] * len(clients) + ["recovery_confirmed"]
    # The private profile keeps its complete censuses as qualification evidence.
    assert events[-1]["complete_censuses"] == len(clients) + 1
    assert events[-1]["short_reads"] == 0
    assert len({row["action"]["nonce"] for row in events[:-1:3]}) == len(clients)
    assert all(row["outcome"] == "dispatched" for row in events[1::3])
    assert len(
        [item for item in run.record.engine_residue if item.startswith("claim:")]
    ) == len(clients)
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
    assert product.outcome_unknown
    assert [
        item.outcome
        for item in run.record.releases
        if item.resource.startswith("claim:")
    ] == ["unknown"]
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
    arp = run.measurement("M-SP2-MIXED-FINAL").facts["router_arp"]
    assert {row["query"] for row in arp} == {"qualification_show_arp"}
    assert len({row["device"] for row in arp}) == len(arp) == 3
    assert all("show arp" in row["output"] for row in arp)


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
    record = ServiceRunRecord.model_validate_json(
        Path(product.facts["product_record_path"]).read_bytes()
    )
    assert record.persist_error == "recovery write failed"
    assert len(product.facts["recovery_censuses"]) == 1
    assert not any(
        "p.dhcpRun(__if)" in script or "m.createClient()" in script
        for script in scripts
    )


def test_unknown_preceding_e6_effect_withholds_recovery(tmp_path):
    """Losing an earlier mutation result cannot authorize a new start."""
    dropped = False

    def lose_http_enable(script, outcome):
        nonlocal dropped
        if '"HttpServer"' in script and "p.setEnable(true)" in script:
            dropped = True
            return replace(outcome, result=ResultFact.LOST, body=None)
        return outcome

    run = _run(tmp_path, engine_config=E8_STATE, rewrite=lose_http_enable)

    assert dropped
    assert not run.snapshot["dhcp_runs"]
    assert run.measurement("M-SP2-MIXED-PRODUCT").outcome_unknown


def test_recovery_record_conflict_blocks_all_future_writes(tmp_path, monkeypatch):
    """A conflicted intent blocks DHCP and leaves the other bytes intact."""
    original_replace = service_run_record_store.os.replace
    changed_path = None
    competing_bytes = None
    scripts: list[str] = []

    def replace(source, destination):
        nonlocal changed_path, competing_bytes
        target = Path(destination)
        if changed_path is None and target.name.endswith("-product.json"):
            candidate = ServiceRunRecord.model_validate_json(Path(source).read_bytes())
            if candidate.stages[-1].outcome == "dhcp_recovery":
                competing = ServiceRunRecord.model_validate_json(target.read_bytes())
                competing.run_label = "competing writer"
                competing_bytes = competing.model_dump_json().encode()
                target.write_bytes(competing_bytes)
                changed_path = target
                denied = PermissionError("Windows access denied during replacement")
                denied.winerror = 5
                raise denied
        original_replace(source, destination)

    monkeypatch.setattr(service_run_record_store.os, "replace", replace)
    run = _run(
        tmp_path,
        engine_config=E8_STATE,
        before_call=lambda _index, script: scripts.append(script),
    )
    product = run.measurement("M-SP2-MIXED-PRODUCT")

    assert changed_path is not None
    assert changed_path.read_bytes() == competing_bytes
    assert product.conclusion is MeasurementConclusion.INCONCLUSIVE
    assert not product.facts["product_record_path"]
    assert (
        "changed during replacement"
        in product.facts["product_summary"]["persist_error"]
    )
    assert not any(
        "p.dhcpRun(__if)" in script or "m.createClient()" in script
        for script in scripts
    )


def test_grouped_readback_cannot_verify_a_mac_other_than_the_census(tmp_path):
    """Later observations cannot erase the first contradictory grouped sample."""
    name = "BR1-DEFAULT-PC-01"
    reads = 0

    def replace_group_mac(script, outcome):
        nonlocal reads
        if "var group=" not in script or not outcome.body:
            return outcome
        payload = json.loads(outcome.body)
        for client in payload.get("clients", ()):
            if client.get("device_name") != name:
                continue
            reads += 1
            if reads > 1:
                return outcome
            mac = client["mac"]
            client["mac"] = "0011.2233.4455"
            for entry in payload.get("entries", ()):
                row = entry.get("row") or {}
                if row.get("macAddress") == mac:
                    row["macAddress"] = client["mac"]
        return replace(outcome, body=json.dumps(payload))

    run = _run(tmp_path, engine_config=E8_STATE, rewrite=replace_group_mac)

    product = run.measurement("M-SP2-MIXED-PRODUCT")
    client = product.facts["clients"][name]
    assert product.conclusion is MeasurementConclusion.INCONCLUSIVE
    assert reads >= 3
    assert client["lease"]["cause"] == "dhcp_recovery_lease_identity_changed"
    assert client["checks"]["http_fetch"] != "verified"


@pytest.mark.parametrize("changed", ["mac", "port"])
def test_shared_census_contradiction_after_a_known_start_stops_later_starts(
    tmp_path, changed
):
    """Keep a later census from accepting a changed pinned identity."""
    reads = 0

    def contradict_second_census(script, outcome):
        nonlocal reads
        marker = "lease_time:__lease" if changed == "mac" else "var __req="
        if marker not in script or not outcome.body:
            return outcome
        reads += 1
        # The clients are also read once before the pools exist.
        if reads != (3 if changed == "mac" else 2):
            return outcome
        payload = json.loads(outcome.body)
        if changed == "mac":
            payload["clients"][0]["mac"] = "0011.2233.4455"
        else:
            row = next(
                entry["row"]
                for pool in payload["pools"]
                for entry in pool["entries"]
                if entry.get("row")
            )
            row["port"] = "FastEthernet1"
        return replace(outcome, body=json.dumps(payload))

    run = _run(tmp_path, engine_config=E8_STATE, rewrite=contradict_second_census)

    assert len(run.snapshot["dhcp_runs"]) == 1
    assert (
        run.measurement("M-SP2-MIXED-PRODUCT").conclusion
        is MeasurementConclusion.INCONCLUSIVE
    )


def test_recovery_starts_are_in_the_effect_closure_before_e5(tmp_path, monkeypatch):
    """A governing rejection sees each proposed start and blocks the product."""
    from packet_tracer_mcp.application.server_service_qualification.workflows import (
        sp2_mixed_product,
    )

    observed = []

    def refuse(_contract, _run, closure):
        observed.extend(
            item
            for item in closure.service_actions
            if item.action_type == "acquire_dhcp_lease"
        )
        return "test_recovery_scope_not_authorized"

    monkeypatch.setattr(sp2_mixed_product, "_recovery_effect_refusal", refuse)
    run = _run(tmp_path, engine_config=E8_STATE)
    product = run.measurement("M-SP2-MIXED-PRODUCT")

    assert {item.device_name for item in observed} == set(SP2_MIXED_CLIENTS)
    assert (
        product.facts["product_summary"]["refusal_code"] == "effect_scope_not_admitted"
    )
    assert run.switching.engine_product_calls == 0
    assert not run.snapshot["dhcp_runs"]


def test_terminal_pool_row_must_keep_the_planned_client_port(tmp_path):
    """Keep matching IP and MAC from hiding a contradictory physical port."""
    scans = 0

    def replace_terminal_port(script, outcome):
        nonlocal scans
        if "var __req=" not in script or not outcome.body:
            return outcome
        scans += 1
        if scans != 2:
            return outcome
        payload = json.loads(outcome.body)
        pool = next(
            item for item in payload["pools"] if item["requested"] == "BR1_DATA"
        )
        row = next(item["row"] for item in pool["entries"] if item.get("row"))
        row["port"] = "FastEthernet1"
        return replace(outcome, body=json.dumps(payload))

    run = _run(tmp_path, rewrite=replace_terminal_port)

    assert scans == 2
    assert (
        run.measurement("M-SP2-MIXED-PRODUCT").conclusion
        is MeasurementConclusion.SUPPORTED_IN_SAMPLE
    )
    assert (
        run.measurement("M-SP2-MIXED-FINAL").conclusion
        is MeasurementConclusion.INCONCLUSIVE
    )
