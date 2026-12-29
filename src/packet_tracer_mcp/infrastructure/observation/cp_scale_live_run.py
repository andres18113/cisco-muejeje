"""Session observations for stage boundaries and cleanup; no acceptance policy."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from ...application.ports.cp_scale_session import CPScaleCleanupRealtime
from ...application.ports.cp_scale_stage import (
    CPScaleDhcpStatisticsTarget,
    CPScaleObservationRecord,
)
from ...domain.enterprise.models.cp_scale_realtime import (
    CP_SCALE_REALTIME_FIELDS,
    CPScaleRealtimeState,
)
from ...domain.enterprise.models.cp_scale_topology import (
    CPScaleCanonicalStage,
    CPScaleCanonicalStageProjection,
)
from ...domain.enterprise.services.cp_scale_observation import realtime_boundary_error
from ..execution.ios_terminal import ControlledIosExecutor
from ..execution.simulation_trace_runtime import SimulationTraceRuntime
from .cp_scale_live import (
    _dhcp_server_statistics_point,
    _network_state_observation,
    _stp_network_device_evidence,
    _voice_dhcp_statistics_target,
    _voice_window_state,
)


@dataclass
class CPScaleActiveProjection:
    """Hold the current projection for the next trunk observation."""

    projection: CPScaleCanonicalStageProjection | None = None


def cleanup_realtime_state(
    value: dict[str, object] | None,
) -> CPScaleRealtimeState | None:
    """Keep the original field presence when decoding a cleanup reading."""
    if value is None:
        return None
    return CPScaleRealtimeState(
        value.get("observed"),
        value.get("simulation_mode"),
        value.get("frames"),
        value.get("sim_time"),
        value.get("current_index"),
        value.get("message"),
        value.get("mode"),
        tuple(name for name in CP_SCALE_REALTIME_FIELDS if name in value),
    )


class PacketTracerCPScaleRunObservations:
    """Read bounded observations through the active Packet Tracer transport."""

    def __init__(self, transport, active: CPScaleActiveProjection) -> None:
        """Bind the transport and the current stage reference."""
        self.transport = transport
        self.active = active

    def activate(self, projection: CPScaleCanonicalStageProjection) -> None:
        """Select the projection that authorizes trunk readback."""
        self.active.projection = projection

    def before_delta(
        self, projection: CPScaleCanonicalStageProjection
    ) -> CPScaleObservationRecord:
        """Capture network state before the physical delta is applied."""
        return CPScaleObservationRecord(
            "network_state",
            projection.stage,
            "coordinator",
            "observed",
            _network_state_observation(
                ControlledIosExecutor(self.transport.send_and_wait),
                projection,
                boundary="before_physical_delta",
            ),
        )

    def dhcp_target(
        self, projection: CPScaleCanonicalStageProjection
    ) -> CPScaleDhcpStatisticsTarget | None:
        """Resolve the unique voice pool and its control scope, when available."""
        target = _voice_dhcp_statistics_target(
            projection.configuration, projection.voice
        )
        return CPScaleDhcpStatisticsTarget(**target) if target is not None else None

    def dhcp_baseline(
        self, target: CPScaleDhcpStatisticsTarget | None
    ) -> CPScaleObservationRecord:
        """Capture DHCP counters or the reason the target was unavailable."""
        if target is None:
            evidence = {
                "voice": None,
                "control": None,
                "failure_reason": "A unique Floor-1 voice DHCP statistics target with a control scope was unavailable.",
            }
        else:
            evidence = _dhcp_server_statistics_point(
                ControlledIosExecutor(self.transport.send_and_wait), asdict(target)
            )
        return CPScaleObservationRecord(
            "dhcp_baseline",
            CPScaleCanonicalStage.ROUTER4_SWITCH10,
            "coordinator",
            "observed",
            evidence,
        )

    def cleanup_realtime(self) -> CPScaleCleanupRealtime:
        """Read the final simulation state and report any boundary failure."""
        try:
            raw = _voice_window_state(
                SimulationTraceRuntime(self.transport.send_and_wait)
            )
            state = cleanup_realtime_state(raw)
            error = realtime_boundary_error(state, "after cleanup")
            return CPScaleCleanupRealtime(not error, error, state)
        except Exception as exc:
            return CPScaleCleanupRealtime(False, f"{type(exc).__name__}: {exc}")

    def trunk_transition(self, device_name: str) -> dict[str, object]:
        """Read the transition only when a canonical stage is active."""
        if self.active.projection is None:
            return {
                "device_name": device_name,
                "authoritative": False,
                "failure_reason": "NO_ACTIVE_CANONICAL_PROJECTION",
            }
        return _stp_network_device_evidence(
            ControlledIosExecutor(self.transport.send_and_wait),
            self.active.projection,
            device_name,
        )
