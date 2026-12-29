"""Resource acquisition and per-run observation contracts for one CP-SCALE session."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ...domain.enterprise.models.cp_scale_realtime import CPScaleRealtimeState
from ...domain.enterprise.models.cp_scale_topology import (
    CPScaleCanonicalStageProjection,
)
from .cp_scale_stage import CPScaleDhcpStatisticsTarget, CPScaleObservationRecord
from .enterprise_runtime import ConfigurationRuntime, ControlPlaneRuntime, VoiceRuntime
from .physical_topology import PhysicalTopologyRuntime


@dataclass(frozen=True)
class CPScaleBridgeStatus:
    """Named transport facts, not a mutable bag of run data."""

    connected: bool
    last_poll_ago: float | None = None
    last_poll_reported: bool = False
    unauth_recent: bool | None = None
    unauth_count: int | None = None
    unauth_paths: tuple[str, ...] | None = None
    client_headers: tuple[tuple[str, str], ...] | None = None
    token_id: str | None = None
    file_bridge_alive: bool | None = None


@dataclass(frozen=True)
class CPScaleCleanupRealtime:
    """Capture the realtime readback after the cleanup attempt."""

    verified: bool
    error: str = ""
    state: CPScaleRealtimeState | None = None


class CPScaleRunObservationPort(Protocol):
    """Request observations relative to the current canonical stage."""

    def activate(self, projection: CPScaleCanonicalStageProjection) -> None:
        """Set the stage used by subsequent readbacks."""

    def before_delta(
        self, projection: CPScaleCanonicalStageProjection
    ) -> CPScaleObservationRecord:
        """Read the network immediately before the next physical change."""

    def dhcp_target(
        self, projection: CPScaleCanonicalStageProjection
    ) -> CPScaleDhcpStatisticsTarget | None:
        """Select the counters for this stage, when the target is unique."""

    def dhcp_baseline(
        self, target: CPScaleDhcpStatisticsTarget | None
    ) -> CPScaleObservationRecord:
        """Read the selected counters or record the missing target."""

    def cleanup_realtime(self) -> CPScaleCleanupRealtime:
        """Read and assess the post-cleanup realtime state."""


@dataclass(frozen=True)
class CPScaleRuntimeResources:
    """Keep the three application runtimes bound to one session."""

    configuration: ConfigurationRuntime
    control_plane: ControlPlaneRuntime
    voice: VoiceRuntime


class CPScaleSessionPort(Protocol):
    """Expose the lifetime of a single governed connection."""

    @property
    def physical(self) -> PhysicalTopologyRuntime | None:
        """Return the physical runtime once the connection has started."""

    @property
    def connected(self) -> bool:
        """Report whether the session is connected."""

    @property
    def channel(self) -> str:
        """Identify the selected transport."""

    def start(self) -> bool:
        """Acquire the session and report whether it started."""

    def status(self) -> CPScaleBridgeStatus:
        """Read connection facts for publication."""

    def acquire_runtimes(self) -> CPScaleRuntimeResources:
        """Return the application runtimes owned by the active session."""

    def close(self) -> None:
        """Release resources acquired by this session."""
