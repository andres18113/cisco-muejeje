"""Rehearse the SP-4 probe against the production qualification coordinator."""

import pytest
from service_qualification_engine import (
    FORWARDING_ROWS,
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


@pytest.mark.parametrize("listening,learning", [(2, 1), (5, 7), (13, 14), (15, 17)])
def test_probe_waits_for_the_whole_vlan(exercise, listening, learning):
    """Two complete LIS samples can precede learning and eventual forwarding."""
    sequence = [dict.fromkeys(FORWARDING_ROWS, "LIS")] * listening
    sequence += [dict.fromkeys(FORWARDING_ROWS, "LRN")] * learning
    result, record, _, item = exercise(stp_sequence=sequence)
    assert result.outcome is QualificationOutcome.COMPLETED, record.primary_failure
    history = record.measurements[0].facts["forwarding"]["sample_history"]
    assert [[row["state"] for row in sample["rows"]] for sample in history] == [
        list(rows.values()) for rows in [*sequence, FORWARDING_ROWS]
    ]
    assert (
        len(item.transport.calls)
        <= stage_definition(STAGE).experiments[0].planned_operations
    )


@pytest.mark.parametrize("port", FORWARDING_ROWS)
def test_probe_never_bypasses_a_stuck_port(exercise, port):
    """A partial forwarding observation still excludes every dependent call."""
    result, record, state, item = exercise(stp_rows={**FORWARDING_ROWS, port: "LIS"})
    assert result.outcome is QualificationOutcome.STOPPED
    assert record.primary_failure == "sp4:access_not_forwarding"
    history = record.measurements[0].facts["forwarding"]["sample_history"]
    facts = record.measurements[0].facts["forwarding"]
    assert 2 < len(history) <= 120
    assert not facts["extension"]["authorized"]
    assert facts["channel_calls"] <= 181
    assert history[-1]["elapsed_ms"] <= 120_000
    assert not any("nslookup" in row["command"] for row in state["terminal_commands"])
    assert not item.scripts("createClient(")


@pytest.mark.parametrize(
    "sample_ms,finish_ms,admitted",
    [(29_869, 31_626, True), (118_242, 119_999, True), (118_244, 120_001, False)],
)
def test_probe_bounds_forwarding_and_auxiliary_read_together(
    exercise, monkeypatch, sample_ms, finish_ms, admitted
):
    """Replay P3 with complete FWD rows and a later simulation clock response."""
    from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
        PacketTracerEnterpriseConfigurationRuntime as Runtime,
    )

    observe = Runtime.observe_access_forwarding

    def delayed_observation(runtime, *args, **kwargs):
        start = runtime._clock()
        execute = runtime._forwarding_ios.execute
        read = runtime._simulation_time_text

        def delayed_sample(*args, **kwargs):
            result = execute(*args, **kwargs)
            runtime._sleeper(start + sample_ms / 1000 - runtime._clock())
            return result

        def delayed_auxiliary():
            result = read()
            runtime._sleeper(start + finish_ms / 1000 - runtime._clock())
            return result

        monkeypatch.setattr(runtime._forwarding_ios, "execute", delayed_sample)
        monkeypatch.setattr(runtime, "_simulation_time_text", delayed_auxiliary)
        return observe(runtime, *args, **kwargs)

    monkeypatch.setattr(Runtime, "observe_access_forwarding", delayed_observation)
    result, record, state, item = exercise()
    facts = record.measurements[0].facts["forwarding"]
    (sample,) = facts["sample_history"]
    assert sample["elapsed_ms"] == pytest.approx(sample_ms, abs=1)
    assert [row["state"] for row in sample["rows"]] == ["FWD"] * 3
    assert facts["sample_after_deadline"] is False
    assert facts["elapsed_ms"] == pytest.approx(finish_ms, abs=1)
    assert facts["auxiliary_read_after_deadline"] is (not admitted)
    if admitted:
        assert result.outcome is QualificationOutcome.COMPLETED, record.primary_failure
        assert not facts["deadline_cause"]
    else:
        assert facts["deadline_cause"] == "auxiliary_read_after_deadline"
        assert result.outcome is QualificationOutcome.STOPPED
        assert record.primary_failure == "sp4:access_not_forwarding"
        assert not any(
            "nslookup" in row["command"] for row in state["terminal_commands"]
        )
        assert not item.scripts("createClient(")
