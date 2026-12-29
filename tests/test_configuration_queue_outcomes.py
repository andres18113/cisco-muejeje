"""Exercise configuration delivery through the composed service transports."""

from __future__ import annotations

import pytest

from packet_tracer_mcp.adapters.cli.service_qualification import _configuration_runtime
from packet_tracer_mcp.application.ports.enterprise_runtime import (
    ConfigurationDispatchInterrupted,
)
from packet_tracer_mcp.application.server_service_qualification.ledgered_transport import (
    LedgeredTransport,
)
from packet_tracer_mcp.application.server_service_qualification.operation_budget import (
    OperationLedger,
)
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    TransportSelection,
)
from packet_tracer_mcp.domain.enterprise.models.execution import DispatchFact
from packet_tracer_mcp.infrastructure.execution.configuration_dispatch import (
    MAX_ENDPOINT_CALLS_PER_SEND,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    PacketTracerHttpTransport,
)
from tests.test_cold_http_acceptance_boundaries import _Callables, _compose
from tests.test_configuration_dispatch import _Channel, _endpoint, _native


def _actions():
    return [_endpoint(f"pc{i:03d}") for i in range(2 * MAX_ENDPOINT_CALLS_PER_SEND + 1)]


def _assert_cut(runtime):
    actions = _actions()
    with pytest.raises(ConfigurationDispatchInterrupted) as cut:
        runtime.apply_actions(actions)
    results = cut.value.mutations
    assert [row.action_id for row in results] == [action.id for action in actions]
    limit = MAX_ENDPOINT_CALLS_PER_SEND
    assert all(row.applied for row in results[:limit])
    assert {row.dispatch for row in results[limit:-1]} == {
        DispatchFact.ACCEPTANCE_UNKNOWN
    }
    assert results[-1].dispatch is DispatchFact.NOT_SUBMITTED


def test_missing_http_receipt_stops_the_service_runtime(tmp_path, monkeypatch):
    """Drive the product HTTP sender against an accepted then unanswered POST."""
    http = PacketTracerHttpTransport(
        port=0, token="offline-configuration-only-01234567890123456789"
    )
    calls = []

    def post(url, payload, timeout):
        calls.append((url, payload.count("configurePcIp(")))
        return (200, "queued") if len(calls) == 1 else (None, None)

    monkeypatch.setattr(http, "_http_post", post)

    class Product(_Callables):
        def select(self):
            return TransportSelection(channel="http")

        def send_payload(self, script, channel):
            assert channel == "http"
            return http.send(script)

    runtime = _compose(Product(), tmp_path)().runtimes.configuration
    _assert_cut(runtime)
    assert calls == [("/queue", MAX_ENDPOINT_CALLS_PER_SEND)] * 2


@pytest.mark.parametrize("raised", [False, True])
def test_ledger_uncertainty_is_preserved_on_qualification_handoff(raised):
    """Keep the counted result and configuration report consistent on failure."""

    class Transport:
        calls = 0

        def send(self, script):
            self.calls += 1
            if self.calls == 2:
                if raised:
                    raise TimeoutError("lost")
                return False
            return True

    transport = Transport()
    ledger = OperationLedger(max_operations=5, max_seconds=30, clock=lambda: 0.0)
    counted = LedgeredTransport(ledger, transport, lambda _: None, lambda: 0.0)
    _assert_cut(_configuration_runtime(counted))
    assert transport.calls == 2
    assert ledger.used == 2
    assert ledger.entries[-1].dispatch == DispatchFact.ACCEPTANCE_UNKNOWN.value


def test_excessive_nesting_in_a_native_reply_keeps_the_prefix_and_stops():
    """Preserve the native acceptance fact when JSON cannot be decoded."""
    channel = _Channel(body="[" * 10000)
    before, native, after = channel.dispatcher().apply(
        [_endpoint("a"), _native("b"), _endpoint("c")]
    )
    assert before.applied
    assert native.dispatch is DispatchFact.ACCEPTED
    assert native.cause == "native_mode_response_malformed"
    assert after.dispatch is DispatchFact.NOT_SUBMITTED
    assert [name for name, _ in channel.events] == ["send", "native"]
