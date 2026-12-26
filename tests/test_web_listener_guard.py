"""Generated scripts must not access a disabled Server-PT page handle."""

import pytest
from test_service_mutation_script_harness import (
    _enable_http,
    _needs_node,
    _run,
    _set_content,
    _StubPacketTracer,
)
from test_service_runtime_observation import _expectation

from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceEvidenceKind,
    ServiceType,
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import ObservationFact
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)


@pytest.mark.parametrize("protocol", [ServiceType.HTTP, ServiceType.HTTPS])
@pytest.mark.parametrize("flag", [False, None, 1, "true", "throws", True])
def test_only_the_selected_live_listener_allows_page_access(protocol, flag):
    """Even a truthy non-boolean flag must leave the page untouched."""
    _needs_node()
    secure = protocol is ServiceType.HTTPS
    stub = _StubPacketTracer()
    process = stub.state["process"]
    process.update(enabled=True, https=True)
    process["https" if secure else "enabled"] = flag
    if flag == "throws":
        stub.state["failing"] = ["isHttpsEnabled" if secure else "isEnabled"]
    action = _set_content("expected").model_copy(update={"service_type": protocol})
    mutation = _run(stub, [action])[0]
    assert mutation.attempted is (flag is True)
    assert bool(_page_calls(stub)) is (flag is True)
    if flag is not True:
        assert stub.state["process"]["pages"] == {}
    runtime = PacketTracerEnterpriseServiceRuntime(list, stub.send_and_wait)
    row = runtime.verify(
        _expectation(
            ServiceVerificationKind.DIRECT_SERVICE_STATE,
            ServiceEvidenceKind.DIRECT_STATE,
            {"service_type": protocol.value, "marker": "expected"},
        )
    )
    assert bool(_page_calls(stub)) is (flag is True)
    if flag is True:
        assert row.observation is ObservationFact.OBSERVED
    elif flag is False:
        assert row.observation is ObservationFact.CONTRADICTED
        assert row.observed["enabled"] is False
    else:
        assert row.observation is ObservationFact.MALFORMED
        if flag == "throws":
            assert row.cause == "listener_read_failed"


def _page_calls(stub):
    return [s for s in stub.log if s.startswith(("getPage:", "setPageContents:"))]


def test_failed_enable_in_same_batch_does_not_expose_page():
    """Do not trust a prior enable operation in the same script."""
    _needs_node()
    stub = _StubPacketTracer(setter_noop=True)
    _, write = _run(stub, [_enable_http(), _set_content("expected")])
    assert write.attempted is False
    assert not _page_calls(stub)


@pytest.mark.parametrize("protocol", [ServiceType.HTTP, ServiceType.HTTPS])
@pytest.mark.parametrize("reads", [1, 2])
def test_unreadable_flag_stops_the_next_page_call(protocol, reads):
    """Recheck before the write and again before the post-read."""
    _needs_node()
    getter = "isHttpsEnabled" if protocol is ServiceType.HTTPS else "isEnabled"
    stub = _StubPacketTracer(fail_after={getter: reads})
    stub.state["process"].update(https=True, enabled=True)
    action = _set_content("expected").model_copy(update={"service_type": protocol})
    mutation = _run(stub, [action])[0]
    assert len(_page_calls(stub)) == reads
    assert mutation.attempted is (reads == 2)
    assert mutation.postcondition.value == "unobserved"
    assert mutation.cause == "page_listener_unavailable"
