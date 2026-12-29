"""Node-only characterization of E9 HTTP diagnostics outside product authority."""

import json
from dataclasses import replace

import pytest
from native_dhcp_product_flow import run_native_product

from packet_tracer_mcp.adapters.cli.service_qualification import (
    _native_dhcp_http_intent,
    dhcp_product_contract,
)
from packet_tracer_mcp.application.use_cases.apply_services import ServiceApplicator
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionApplicationResult,
    decide_mutation,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    EnvironmentFingerprint,
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import ServiceEntryRefusal
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    EnableServerDhcp,
    ServiceVerificationKind,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)
from packet_tracer_mcp.infrastructure.execution.dhcp_lease_reader import reader_context
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)
from packet_tracer_mcp.infrastructure.execution.service_qualification_probes import (
    PacketTracerDhcpCensusProbes,
)
from tests.service_qualification_engine import (
    SIM_SHA,
    SIM_TREE,
    NodeEngine,
    NodeEngineTransport,
    require_node,
)

BUILD = "9.0.1.0858"
SERVER = "Q3-DEFAULT-SERVER-01"
CLIENTS = ("Q3-DEFAULT-PC-01", "Q3-DEFAULT-PC-02")
PORT = "FastEthernet0"


def _contract():
    intent = _native_dhcp_http_intent(2, 99)
    base = dhcp_product_contract(
        BUILD,
        "e9-http-negative",
        2,
        intent_override=intent,
        preserve_reference_topology=True,
        capabilities_override=packet_tracer_service_capabilities(BUILD),
    )
    http = build_deployment_manifest(
        base.topology,
        list(base.inventory),
        deployment_id=base.manifest.deployment_id,
        fingerprint=EnvironmentFingerprint(
            backend_version=BUILD, bridge_transport="http"
        ),
    )
    return replace(base, manifest=http), intent


def test_http_product_stays_closed(tmp_path):
    """A9 must still reject this exact E9 projection before any operation."""
    require_node()
    contract, intent = _contract()
    engine = NodeEngine(tmp_path, receiver="fresh", queue="coalesce")
    try:
        transport = NodeEngineTransport(engine)
        result = run_native_product(
            tmp_path,
            contract,
            intent,
            transport,
            run_id="e9-http-negative",
            channel="http",
        )
        assert result.refusal_code is ServiceEntryRefusal.SERVICE_PATH_UNSUPPORTED
        assert transport.calls == []
    finally:
        engine.close()


def _prepare_synthetic_pool(contract, e5, e6):
    """Exercise the existing generated actions on Node without running a product."""
    endpoints = [
        a
        for a in contract.configuration_plan.actions
        if isinstance(a, SetEndpointStaticAddress | SetEndpointDhcp)
    ]
    assert len(endpoints) == 3
    endpoint_rows = e5.apply_actions(endpoints)
    assert len(endpoint_rows) == 3 and all(r.applied for r in endpoint_rows)
    actions = [
        a
        for a in contract.service_plan.actions
        if isinstance(a, ConfigureServerDhcpPool | EnableServerDhcp)
    ]
    assert len(actions) == 2
    decisions = {}
    for action in actions:
        [mutation] = e6.apply_actions([action])
        decision = decide_mutation(mutation)
        assert decision.frontier and not decision.sticky, decision.cause
        decisions[action.id] = decision
    return decisions


def _assert_group_readback(contract, e6, decisions, end, tail_kind):
    """Compare a raw runtime read with the applicator's grouped read projection."""
    checks = [
        e
        for e in contract.service_plan.verification_expectations
        if e.kind is ServiceVerificationKind.DHCP_LEASE
    ]
    alone = [e6.verify(e) for e in checks]
    assert all(r.evidence_method == "native_dhcp_usable_state" for r in alone)
    statuses = {
        identifier: ActionApplicationResult(
            action_id=identifier, status=decision.status
        )
        for identifier, decision in decisions.items()
    }
    names = {
        item.semantic_device_id: item.deployed_name
        for item in contract.manifest.bindings
    }
    results, limits = ServiceApplicator(e6)._verify(
        contract.service_plan,
        statuses,
        contract.service_capabilities,
        names,
        decisions,
        only_ids={
            e.id
            for e in contract.service_plan.verification_expectations
            if e.service_id == checks[0].service_id
        },
    )
    group = [r for r in results if r.expectation_id in {e.id for e in checks}]
    assert len(group) == 2
    assert all(r.evidence_method == "native_dhcp_group_state" for r in group)
    expected = {
        "native": ("unknown", "native_pool_scan_incomplete"),
        "throw": ("unknown", "native_pool_scan_incomplete"),
        "repeat": ("unobservable", "native_group_scan_shape"),
        "null": ("verified", ""),
    }
    assert all((row.status.value, row.cause) == expected[end] for row in group)
    traces = [
        json.loads(row.observed["group_trace_json"])
        for row in group
        if row.observed.get("group_trace_json")
    ]
    [trace] = traces
    snapshot = trace[0]["lease_snapshot"]
    assert not snapshot.get("reader_provenance")
    assert snapshot["entries"][-1]["return_kind"] == tail_kind
    assert not limits


@pytest.mark.parametrize(
    ("end", "field_fault"),
    [
        ("native", False),
        ("native", True),
        ("null", False),
        ("throw", False),
        ("repeat", False),
    ],
)
def test_indexed_readings_keep_raw_http_observations(tmp_path, end, field_fault):
    """Use the Node double exclusively and retain the original HTTP reader scope."""
    require_node()
    contract, _ = _contract()
    context = reader_context(
        {
            "backend": "packet_tracer",
            "build": BUILD,
            "channel": "http",
            "clean": True,
            "source_sha": SIM_SHA,
            "source_tree": SIM_TREE,
        }
    )
    assert context is None
    engine = NodeEngine(
        tmp_path,
        receiver="fresh",
        queue="coalesce",
        dhcp_default_pool="native",
        default_pool_realigns_on_address=True,
        dhcp_native_start_behavior="coupled_candidate",
        dhcp_native_max_behavior="resize_candidate",
        dhcp_mode_acquires=True,
        dhcp_retry_on_server_enable=True,
        dhcp_table_end=end,
        dhcp_lease_field_throws="serverPool" if field_fault else "",
    )
    try:
        for device in contract.topology.devices:
            engine.seed_device(device.name, device.model)
        transport = NodeEngineTransport(engine)

        def inventory():
            return [row.model_dump(mode="json") for row in contract.inventory]

        e5 = PacketTracerEnterpriseConfigurationRuntime(
            inventory,
            transport.send,
            transport.send_and_wait,
            convergence_interval_seconds=0,
        )
        e6 = PacketTracerEnterpriseServiceRuntime(
            inventory,
            transport.send_and_wait,
            dispatch_and_wait=transport.dispatch_and_wait,
            convergence_interval_seconds=0,
            lease_reader_context=context,
            sleeper=lambda _seconds: None,
        )
        probes = PacketTracerDhcpCensusProbes(
            dispatch_and_wait=transport.dispatch_and_wait, lease_reader_context=context
        )

        def raw_window():
            reading = probes.read_dhcp_lease_calibration(
                SERVER, PORT, (("serverPool", 4),)
            )
            assert reading.observed
            [pool] = reading.payload["pools"]
            assert pool["reader_provenance"] == {}
            assert [item["index"] for item in pool["entries"]] == [0, 1, 2, 3]
            assert all("end_semantics" not in item for item in pool["entries"])
            return pool

        empty = raw_window()
        assert empty["rows"] == []
        decisions = _prepare_synthetic_pool(contract, e5, e6)
        tail_kind = {
            "native": "throw",
            "throw": "throw",
            "repeat": "object",
            "null": "null",
        }[end]
        for _ in range(2):
            clients = probes.read_dhcp_clients([(pc, PORT) for pc in CLIENTS])
            assert clients.observed
            assert sorted(r["ipv4"] for r in clients.payload["clients"]) == [
                "192.0.2.100",
                "192.0.2.101",
            ]
            pool = raw_window()
            kinds = [item["return_kind"] for item in pool["entries"]]
            assert kinds[:2] == ["object", "field_throw" if field_fault else "object"]
            assert kinds[2:] == [tail_kind] * 2
            assert pool["termination"] == ("null" if end == "null" else "error")
        _assert_group_readback(contract, e6, decisions, end, tail_kind)
        assert not engine.snapshot()["dhcp_runs"]
    finally:
        engine.close()
