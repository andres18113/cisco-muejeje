"""SP-4 offline product coverage with simulated native observations."""

from __future__ import annotations

import json
from collections import Counter, defaultdict

import pytest
from service_entry_fixture import (
    EndpointObserver,
    IsolationPreflight,
    ManifestStore,
    RecordingServiceRuntime,
)
from sp1_routed_fixture import compose, topology_payload, with_services
from test_apply_enterprise_services import _Harness
from test_sp1_routed_scale import _PlanRouters, _ScaleConfigurationRuntime

from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    TransportSelection,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import ObservationFact
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)

REQUESTS = Counter(
    nslookup=2,
    http_fetch=1,
    https_fetch=1,
    http_by_hostname=1,
    https_by_hostname=1,
)


@pytest.fixture(scope="module", params=[2, 20, 200])
def size(request):
    """Select an exact client count, independent of plan contents."""
    return request.param


@pytest.fixture(scope="module", params=[False, True], ids=["local", "routed"])
def workload(request, size):
    """Place all clients on one VLAN or divide them across two sites."""
    routed = request.param
    base = topology_payload(
        sites=2 if routed else 1,
        users=size // 2 if routed else size,
        address_space="10.0.0.0/14",
    )
    if not routed:
        for server in base["sites"][0]["endpoints"][1:]:
            server["segment_role"] = "data"
    bare = compose(base, services=False)
    payload = with_services(base, bare)
    services = payload["sites"][0]["services"]
    dns, http = services
    dns["nslookup"] = True
    http["verify_by_name"] = True
    services.append(dict(http, name="secure", service_type="https"))
    expected = set(dns["client_device_ids"])
    assert len(expected) == size
    hosts = {dns["host_device_id"], http["host_device_id"]}
    segments = {
        action.segment_id
        for action in bare.configuration.actions
        if action.device_id in expected | hosts
        and action.action_type.value == "set_endpoint_static"
    }
    assert len(segments) == (3 if routed else 1)
    return compose(payload), expected, routed


@pytest.mark.parametrize("ready", [True, False], ids=["forwarding", "denied"])
def test_every_client_request_is_ordered_or_explicitly_blocked(
    tmp_path, workload, ready, monkeypatch
):
    """Require all six client requests once or none behind a denied path."""
    plans, expected, routed = workload
    configuration = _ScaleConfigurationRuntime(targets=plans.inventory)
    configuration.routers = _PlanRouters(plans.configuration)
    if not ready:
        configuration.forwarding.forwards_at = None
    runtime = RecordingServiceRuntime(targets=plans.inventory)
    store = ServiceRunRecordStore(tmp_path)
    harness = _Harness(
        configuration=configuration,
        services=runtime,
        manifest_store=ManifestStore(manifest=plans.manifest),
        record_store=store,
        preflight=IsolationPreflight(),
        observer=EndpointObserver(),
        transport=TransportSelection(channel="file"),
        intent=json.dumps(plans.payload),
    )
    observed = defaultdict(list)
    verify = runtime.verify

    def capture(row):
        if row.client_device_id:
            observed[row.client_device_id].append(row)
        return verify(row)

    monkeypatch.setattr(runtime, "verify", capture)
    result = harness.run()
    assert result.clients, (result.status, result.refusal_code, result.blocked_reason)
    assert (result.status.value == "verified") is ready, result.blocked_reason
    assert configuration.forwarding.calls
    if routed and ready:
        assert configuration.routed_episodes
    stored = store.load(result.deployment_id, result.run_id)
    assert stored.clients == result.clients
    assert Counter(client.client_device_id for client in result.clients) == Counter(
        expected
    )
    assert set(observed) <= expected
    for client in result.clients:
        checks = [
            row
            for service in client.results.values()
            for row in service.checks
            if row.kind.value in REQUESTS
        ]
        assert Counter(row.kind.value for row in checks) == REQUESTS
        assert len({row.expectation_id for row in checks}) == len(checks)
        actual = observed[client.client_device_id]
        traffic = [row for row in actual if row.kind.value in REQUESTS]
        if not ready:
            assert not traffic
            assert all(
                row.status is ActionExecutionStatus.DEPENDENCY_BLOCKED
                and row.observation is ObservationFact.NOT_ATTEMPTED
                and row.cause
                and row.failure_code.value
                for row in checks
            )
            continue
        assert Counter(row.id for row in traffic) == Counter(
            row.expectation_id for row in checks
        )
        seen = set()
        for row in actual:
            assert set(row.depends_on) <= seen
            seen.add(row.id)
        ordered = [r.kind.value for r in traffic]
        assert ordered[0] == "http_fetch"
        answer, negative = [r for r in traffic if r.kind.value == "nslookup"]
        assert answer.expected.get("must_resolve", True)
        assert negative.expected["must_resolve"] is False
        for scheme in ("http", "https"):
            named = ordered.index(scheme + "_by_hostname")
            assert named > ordered.index("nslookup")
            assert named > ordered.index(scheme + "_fetch")


def test_routed_lookup_requires_the_clients_own_gateway_readback(workload):
    """Lookup-only service requests cannot rely on a web service gateway."""
    plans, expected, routed = workload
    rows = plans.services.verification_expectations
    (dns,) = [
        service
        for service in plans.services.services
        if service.service_type.value == "dns"
    ]
    gateways = {
        row.client_device_id: row.id
        for row in rows
        if row.kind.value == "client_gateway" and row.service_id == dns.id
    }
    assert set(gateways) == (expected if routed else set())
    for row in rows:
        if row.kind.value == "nslookup" and routed:
            assert gateways[row.client_device_id] in row.depends_on
