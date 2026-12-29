"""Exercise the discovery contract without constructing a live bridge."""

from packet_tracer_mcp.application.use_cases.capability_discovery import (
    PacketTracerProbeRuntime,
)
from packet_tracer_mcp.infrastructure.execution.probe_runtime import (
    PacketTracerBridgeProbeRuntime,
)


def test_bridge_implements_the_public_discovery_port_without_eager_contact():
    """Read the current channel only when discovery requests the environment."""
    channels = iter(["http", "file"])
    contacts = []

    def send(script, timeout):
        contacts.append((script, timeout))
        raise AssertionError("Environment discovery cannot dispatch a probe.")

    runtime = PacketTracerBridgeProbeRuntime(
        send,
        packet_tracer_version="9.0.1.0858",
        transport_channel=lambda: next(channels),
        extension_version="probe-fixture",
    )
    assert PacketTracerProbeRuntime in type(runtime).__bases__
    assert runtime.discover_models() is None
    assert runtime.packet_tracer_version() == "9.0.1.0858"
    first, second = runtime.probe_environment(), runtime.probe_environment()
    assert (first.transport_channel, second.transport_channel) == ("http", "file")
    assert first.backend_version == second.backend_version == "9.0.1.0858"
    assert first.extension_version == second.extension_version == "probe-fixture"
    assert first.semantic_fingerprint() != second.semantic_fingerprint()
    assert not contacts
