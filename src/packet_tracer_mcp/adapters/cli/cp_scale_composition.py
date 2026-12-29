"""Wire CP-SCALE compilation and probe discovery to the chosen Packet Tracer build."""

from functools import partial
from pathlib import Path

from ...application.use_cases.capability_discovery import CapabilityDiscoveryService
from ...application.use_cases.compose_cp_scale_canonical import (
    compose_cp_scale_canonical as compose_canonical,
)
from ...application.use_cases.compose_enterprise_reference import (
    EnterpriseReferenceComposition,
)
from ...domain.enterprise.models.control_plane import ControlPlaneCapabilityProfile
from ...infrastructure.catalog.control_plane_capabilities import (
    packet_tracer_control_plane_capabilities,
)
from ...infrastructure.catalog.enterprise_capabilities import (
    EnterpriseCapabilityAdapter,
    packet_tracer_enterprise_capability_adapter,
)
from ...infrastructure.catalog.enterprise_topology import (
    PacketTracerTopologyCatalogAdapter,
)
from ...infrastructure.catalog.voice_capabilities import voice_capability_profiles
from ...infrastructure.execution.cp_scale_live_session import PacketTracerCPScaleSession
from ...infrastructure.execution.probe_runtime import PacketTracerBridgeProbeRuntime
from ...infrastructure.persistence.capability_snapshot_store import (
    CapabilitySnapshotStore,
)


def compose_cp_scale_canonical(
    *,
    packet_tracer_version: str,
    capability_store: CapabilitySnapshotStore | None = None,
    capability_catalog: EnterpriseCapabilityAdapter | None = None,
    control_plane_capabilities: dict[str, ControlPlaneCapabilityProfile] | None = None,
) -> EnterpriseReferenceComposition:
    """Resolve the exact build's catalogs while preserving explicit evidence bindings."""
    if capability_catalog is None:
        capability_catalog = packet_tracer_enterprise_capability_adapter(
            packet_tracer_version, store=capability_store
        )
    if control_plane_capabilities is None:
        control_plane_capabilities = packet_tracer_control_plane_capabilities(
            packet_tracer_version
        )
    return compose_canonical(
        packet_tracer_version=packet_tracer_version,
        capability_catalog=capability_catalog,
        topology_catalog=PacketTracerTopologyCatalogAdapter(),
        control_plane_capabilities=control_plane_capabilities,
        voice_profiles=partial(
            voice_capability_profiles, packet_tracer_version=packet_tracer_version
        ),
    )


class CPScaleCapabilityAdapters:
    """Delay opening both stores until the owned session needs a capability."""

    def __init__(self, governed_root: Path) -> None:
        """Bind the output root without accessing either catalog."""
        self.root = governed_root
        self._store: CapabilitySnapshotStore | None = None
        self._verified_store: CapabilitySnapshotStore | None = None

    @property
    def store(self) -> CapabilitySnapshotStore:
        """Use the same runtime store for discovery and composition."""
        if self._store is None:
            self._store = CapabilitySnapshotStore(self.root / "data" / "capabilities")
        return self._store

    @property
    def verified_store(self) -> CapabilitySnapshotStore:
        """Keep the verified call evidence separate from current runtime probes."""
        if self._verified_store is None:
            self._verified_store = CapabilitySnapshotStore(
                self.root / "docs" / "reference" / "cp-scale" / "call-capabilities"
            )
        return self._verified_store

    def compose(self, *, packet_tracer_version: str) -> EnterpriseReferenceComposition:
        """Compile against the runtime and verified evidence for this build."""
        catalog = packet_tracer_enterprise_capability_adapter(
            packet_tracer_version,
            store=self.store,
            verified_store=self.verified_store,
        )
        return compose_cp_scale_canonical(
            packet_tracer_version=packet_tracer_version,
            capability_catalog=catalog,
        )

    def discovery(
        self, session: PacketTracerCPScaleSession, version: str
    ) -> CapabilityDiscoveryService:
        """Bind probes to the active transport, leaving session cleanup with its owner."""
        transport = session.transport
        runtime = PacketTracerBridgeProbeRuntime(
            transport.send_and_wait,
            packet_tracer_version=version,
            send=transport.send,
            transport_channel=transport.bridge_transport,
        )
        catalog = EnterpriseCapabilityAdapter()
        return CapabilityDiscoveryService(
            runtime=runtime,
            snapshots=self.store,
            identity_for=catalog.identity_for,
            access_ports_for=catalog.access_ports_for,
        )
