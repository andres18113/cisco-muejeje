"""Rehearse the SP-4 probe against the production qualification coordinator."""

import pytest
from service_qualification_engine import (
    DiagnosticStageRun,
    authorization_args,
    request_args,
)

from packet_tracer_mcp.adapters.cli.service_qualification import _request
from packet_tracer_mcp.application.server_service_qualification.coordinator import (
    run_qualification,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    ExecutionMode,
    MeasurementConclusion,
    QualificationOutcome,
    stage_definition,
)

STAGE = "SP4-P"


@pytest.fixture
def exercise(tmp_path):
    """Run one isolated stage per example with no host transport."""
    runs = []

    def run(**config):
        options = dict(
            dns_server_stub=True, lookup_body="opaque sample", page_tables="shared"
        )
        item = DiagnosticStageRun(tmp_path, STAGE, options | config)
        runs.append(item)
        assert item.boundaries.execution_mode is ExecutionMode.OFFLINE_SIMULATION
        args = request_args(STAGE) + authorization_args(STAGE)
        result = run_qualification(
            _request(args),
            item.boundaries,
            experimental_capabilities=frozenset(
                stage_definition(STAGE).experimental_capabilities
            ),
        )
        assert result.record is not None, result.refusals
        record = item.record()
        state = item.engine.snapshot()
        assert (
            record.restoration_proven
            and not state["devices"]
            and not state["live_clients"]
        )
        assert len(item.transport.calls) <= 600
        assert not any(
            row["command"].startswith("ping ") for row in state["terminal_commands"]
        )
        return result, record, state, item

    yield run
    for item in runs:
        item.close()


def test_measurement_is_not_product_acceptance(exercise):
    """Capture all three opaque samples and two released HTTPS reads."""
    result, record, state, item = exercise(terminal_response_delay_reads=2)
    assert result.outcome is QualificationOutcome.COMPLETED, record.primary_failure
    (measurement,) = record.measurements
    assert measurement.conclusion is MeasurementConclusion.INCONCLUSIVE
    assert list(measurement.facts["lookups"]) == ["GOOD", "MISSING", "STOPPED"]
    assert [
        r["command"] for r in state["terminal_commands"] if "nslookup" in r["command"]
    ] == ["nslookup web.sp4.test", "nslookup missing.sp4.test", "nslookup web.sp4.test"]
    assert measurement.facts["dns_restored"] is True
    assert [row["http_enabled"] for row in measurement.facts["web"]] == [True, False]
    assert [row.outcome for row in record.releases if row.kind == "client"] == [
        "released"
    ] * 2
    print(
        "probe operations", len(item.transport.calls), "simulated seconds", item.clock()
    )


@pytest.mark.parametrize(
    ("config", "count"),
    [
        ({"stp_rows": {}}, 0),
        ({"lookup_body": ""}, 1),
        ({"lookup_body": "% Invalid input detected."}, 1),
        ({"terminals": False}, 0),
        ({"serve_nothing": True}, 3),
        ({"fetch_content_override": "prior marker"}, 3),
    ],
)
def test_refusal_stops_dependent_work(exercise, config, count):
    """A failed prerequisite cannot silently turn into a successful measurement."""
    result, record, state, item = exercise(**config)
    assert result.outcome is QualificationOutcome.STOPPED and record.primary_failure
    assert (
        sum("nslookup" in row["command"] for row in state["terminal_commands"]) == count
    )
    if count < 3:
        assert not item.scripts("createClient(")
