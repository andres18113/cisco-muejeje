"""Keep E4 evidence and CP-SCALE session ownership stable across the port move."""

import hashlib
import json
from unittest.mock import Mock

import pytest

from packet_tracer_mcp.application.use_cases import deploy_enterprise_topology
from packet_tracer_mcp.application.use_cases.qualify_port_inventories import (
    PortInventoryMeasurement,
    PortInventoryQualificationResult,
    PortInventoryTarget,
)
from packet_tracer_mcp.infrastructure.catalog import (
    measured_port_inventories as catalog,
)
from packet_tracer_mcp.infrastructure.execution.cp_scale_live_session import (
    PacketTracerCPScaleSession,
)


def test_all_measured_port_records_keep_their_order_and_exact_contents():
    """Pin the full legacy catalog, including measured order, sources and module state."""
    records = catalog.MEASURED_PORT_INVENTORIES
    document = json.dumps(
        [row.model_dump(mode="json") for row in records], sort_keys=True
    )
    assert hashlib.sha256(document.encode()).hexdigest() == (
        "1d53446946a8ae3e095cfe64e7f1230ab030b2fbc53214885246f81f826a5c63"
    )
    assert (
        deploy_enterprise_topology.backend_verified_port_inventory
        is catalog.backend_verified_port_inventory
    )
    target = PortInventoryTarget("2811", " NM-4A/S ", " 1 ")
    assert target.module_state == ("NM-4A/S@1",)
    sample = PortInventoryMeasurement(target, True, True, "2811", ("Serial1/0",), False)
    assert not PortInventoryQualificationResult((sample,)).usable_measurements


def test_session_owns_transport_before_a_failed_physical_acquisition():
    """A failed physical factory still leaves a single owner of the HTTP transport."""
    channel = Mock()
    channel.start.return_value = True
    physical = Mock(side_effect=RuntimeError("physical unavailable"))
    runtimes = Mock()
    session = PacketTracerCPScaleSession(
        transport_factory=lambda: channel,
        physical_factory=physical,
        runtime_factory=runtimes,
    )
    with pytest.raises(RuntimeError, match="physical unavailable"):
        session.start()
    with pytest.raises(RuntimeError, match="requires an open session"):
        session.acquire_runtimes()
    session.close()
    session.close()
    channel.start.assert_called_once_with(timeout_seconds=10.0)
    channel.stop.assert_called_once_with()
    physical.assert_called_once_with(channel)
    runtimes.assert_not_called()


def test_legacy_imports_use_the_same_catalog_and_physical_port():
    """Old consumers and the deployer share the exact types and measured data."""
    from packet_tracer_mcp.application.ports.physical_topology import (
        PhysicalTopologyRuntime,
    )
    from packet_tracer_mcp.domain.catalog import measured_port_inventories as measured
    from packet_tracer_mcp.domain.enterprise.models import (
        port_qualification as qualification,
    )

    assert PhysicalTopologyRuntime is deploy_enterprise_topology.PhysicalTopologyRuntime
    assert catalog.MEASURED_PORT_INVENTORIES is measured.MEASURED_PORT_INVENTORIES
    assert (
        catalog.backend_verified_port_inventory
        is measured.backend_verified_port_inventory
    )
    assert catalog.module_state_token is qualification.module_state_token
    assert (
        PortInventoryQualificationResult
        is qualification.PortInventoryQualificationResult
    )
    assert PortInventoryMeasurement is qualification.PortInventoryMeasurement
    assert PortInventoryTarget is qualification.PortInventoryTarget


def test_missing_physical_runtime_cannot_start_dependent_runtimes():
    """A malformed factory cannot confer authority to mutate through later runtimes."""
    channel = Mock()
    channel.start.return_value = True
    runtimes = Mock()
    session = PacketTracerCPScaleSession(
        transport_factory=lambda: channel,
        physical_factory=Mock(return_value=None),
        runtime_factory=runtimes,
    )
    try:
        session.start()
        with pytest.raises(RuntimeError, match="requires an open session"):
            session.acquire_runtimes()
    finally:
        session.close()
    runtimes.assert_not_called()
    channel.stop.assert_called_once_with()
