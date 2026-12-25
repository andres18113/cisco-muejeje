"""Exercise the SP-4 fixture controls over the counted offline engine."""

from types import SimpleNamespace

import pytest
from service_qualification_engine import FakeClock, NodeEngine, NodeEngineTransport

from packet_tracer_mcp.adapters.cli.service_qualification import _service_runtime
from packet_tracer_mcp.adapters.cli.sp4_fixtures import sp4_fixture
from packet_tracer_mcp.application.server_service_qualification.ledgered_transport import (
    LedgeredTransport,
)
from packet_tracer_mcp.application.server_service_qualification.operation_budget import (
    OperationLedger,
)
from packet_tracer_mcp.application.server_service_qualification.sp4_controls import (
    prepare_listeners,
    run_controls,
    verify_listeners,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind as Kind,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import (
    ObservationFact,
    ServiceApplicationResult,
    ServiceVerificationResult,
)
from packet_tracer_mcp.infrastructure.execution.service_qualification_probes import (
    PacketTracerQualificationProbes,
)


@pytest.fixture(scope="module", params=[1, 2])
def fixture(request):
    """Cover both disposable layouts and their complete client sets."""
    return sp4_fixture(request.param, "9.0.1.0858", "control-test")


@pytest.fixture
def lab(tmp_path, fixture):
    """Provision listeners and PCs without configuring a DNS response."""
    engine = NodeEngine(tmp_path)
    try:
        for host in fixture.web_hosts.values():
            engine.seed_device(host, "Server-PT")
        for pc in fixture.clients:
            engine.seed_device(pc, "PC-PT")
        clock = FakeClock()
        wire = NodeEngineTransport(engine)
        ledger = OperationLedger(max_operations=200, max_seconds=600, clock=clock)
        ledger.reserve(20, 60)
        ledger.bind_effect_guard(lambda *_: "")
        bound = LedgeredTransport(ledger, wire, clock.sleep, clock)
        execution = SimpleNamespace(
            bound=bound,
            ledger=ledger,
            probes=PacketTracerQualificationProbes(
                run_id="offline",
                nonce="controls",
                send=bound.send,
                dispatch_and_wait=bound.dispatch_and_wait,
            ),
            run=SimpleNamespace(
                boundaries=SimpleNamespace(service_runtime=_service_runtime)
            ),
            record=SimpleNamespace(releases=[], engine_residue=[]),
        )
        yield execution, engine, wire
    finally:
        engine.close()


@pytest.fixture
def product(fixture):
    """Supply the verified web rows and negative lookup from this exact plan."""
    plan = fixture.contract.service_plan
    rows = []
    for e in plan.verification_expectations:
        if (
            e.kind in {Kind.HTTPS_FETCH, Kind.HTTPS_BY_HOSTNAME}
            and e.host_device_name == fixture.web_hosts["https"]
        ):
            target = e.expected.get("hostname", e.expected.get("address"))
            facts = dict(
                marker="fresh-product-marker",
                released="released",
                owner_device=e.client_device_name,
                client_mode="https",
                request_started=True,
                selected_url=f"https://{target}/",
            )
        elif e.kind is Kind.NSLOOKUP and e.expected.get("must_resolve") is False:
            facts = dict(
                hostname=e.expected["hostname"],
                client=e.client_device_name,
                lookup_result="name_not_found",
            )
        else:
            continue
        rows.append(
            ServiceVerificationResult(
                expectation_id=e.id,
                service_id=e.service_id,
                evidence_kind=e.evidence_kind,
                status=ActionExecutionStatus.VERIFIED,
                fresh_evidence=True,
                observation=ObservationFact.OBSERVED,
                observed=facts,
            )
        )
    return ServiceApplicationResult(
        service_plan_id=plan.id,
        service_semantic_hash=plan.semantic_hash,
        source_topology_hash=plan.source_topology_hash,
        source_configuration_hash=plan.source_configuration_hash,
        status=ConfigurationApplicationStatus.VERIFIED,
        verification_results=rows,
    )


@pytest.mark.parametrize("mode", ["error_page", "unchanged"])
def test_controls_are_observations_not_a_claim_of_refusal(lab, fixture, product, mode):
    """Count each real request and prove the disabled IP control comes last."""
    execution, engine, wire = lab
    engine.configure(fetch_failure=mode)
    facts = {}
    assert not prepare_listeners(execution, fixture, facts)
    assert not verify_listeners(execution, fixture, facts)
    assert not run_controls(execution, fixture, product, facts)
    rows = facts["controls"]
    assert [row["pc"] for row in rows if row["case"] == "HTTPS-06"] == list(
        fixture.clients
    )
    assert all(row["marker"] == "fresh-product-marker" for row in rows)
    assert all(row["conclusion"] == "marker_not_observed_in_window" for row in rows)
    assert all(row["result"]["observed"]["released"] == "released" for row in rows)
    assert len(execution.record.releases) == len(rows)
    assert not execution.record.engine_residue
    assert not engine.snapshot()["live_clients"]
    scripts = [js for _, js in wire.calls]
    starts = [i for i, js in enumerate(scripts) if "createClient(" in js]
    assert len(starts) == len(rows) == 3
    assert all("missing-" in scripts[i] for i in starts[: len(fixture.clients)])
    assert not any("DnsServer" in script for script in scripts)
    if "both" in fixture.web_hosts:
        assert rows[-1]["case"] == "HTTPS-07"
        disable = max(
            i for i, js in enumerate(scripts) if "setHttpsEnable(false)" in js
        )
        assert starts[-2] < disable < starts[-1]
        assert "missing-" not in scripts[starts[-1]]
    assert len(wire.calls) == execution.ledger.used


@pytest.mark.parametrize("fault", ["wrong_mode", "release", "no_go", "lost", "marker"])
def test_unusable_negative_never_passes(lab, fixture, product, fault, monkeypatch):
    """Unobserved and contradictory requests both stop dependent controls."""
    execution, engine, wire = lab
    facts = {}
    assert not prepare_listeners(execution, fixture, facts)
    assert not verify_listeners(execution, fixture, facts)
    if fault == "release":
        engine.configure(delete_client_throws=True)
    elif fault == "no_go":
        engine.configure(go_returns=False)
    elif fault == "lost":
        wire.lose.add(len(wire.calls) + 2)
    else:
        runtime = _service_runtime(execution.bound)
        verify = runtime.verify

        def corrupt(expectation):
            result = verify(expectation)
            if fault == "marker":
                result.trace[1].marker_present = True
            else:
                result.observed["client_mode"] = "http"
            return result

        monkeypatch.setattr(runtime, "verify", corrupt)
        monkeypatch.setattr(
            execution.run.boundaries, "service_runtime", lambda _: runtime
        )
    assert run_controls(execution, fixture, product, facts)
    assert len(facts["controls"]) == 1
    assert len(execution.record.releases) == 1
    assert bool(execution.record.engine_residue) == (fault == "release")


@pytest.mark.parametrize("fault", ["stale", "wrong_pc", "duplicate", "no_negative"])
def test_no_control_without_matching_positive(lab, fixture, product, fault):
    """A peer cannot lend its registered product marker or DNS result."""
    execution, _, wire = lab
    facts = {}
    assert not prepare_listeners(execution, fixture, facts)
    assert not verify_listeners(execution, fixture, facts)
    rows = product.verification_results
    first = next(
        r for r in rows if r.observed.get("owner_device") == fixture.clients[0]
    )
    if fault == "stale":
        first.fresh_evidence = False
    elif fault == "wrong_pc":
        first.observed["owner_device"] = fixture.clients[-1]
    elif fault == "duplicate":
        rows.append(first)
    else:
        rows.remove(
            next(r for r in rows if r.observed.get("client") == fixture.clients[0])
        )
    assert run_controls(execution, fixture, product, facts)
    assert not any("createClient(" in js for _, js in wire.calls)


def test_uncertain_toggle_or_readback_stops(lab, fixture):
    """Losing the toggle or its independent readback never proves listener state."""
    execution, _, wire = lab
    wire.lose.add(1)
    facts = {}
    assert prepare_listeners(execution, fixture, facts)
    assert len(wire.calls) == 1
    wire.lose.add(2)
    assert verify_listeners(execution, fixture, facts)
