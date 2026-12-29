"""The sole transport-close owner, allocated before acquisition can fail."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ...application.cp_scale_live.run_contracts import CPScaleBridgeStatus

if TYPE_CHECKING:
    from ...application.cp_scale_live.session import CPScaleRuntimeResources
    from ...application.ports.physical_topology import PhysicalTopologyRuntime
    from .live_bridge import PacketTracerHttpTransport


class PacketTracerCPScaleSession:
    """Own the single channel and its lazily acquired physical and service runtimes."""

    def __init__(
        self,
        *,
        transport_factory: Callable[[], PacketTracerHttpTransport],
        physical_factory: Callable[
            [PacketTracerHttpTransport], PhysicalTopologyRuntime
        ],
        runtime_factory: Callable[
            [PacketTracerHttpTransport, PhysicalTopologyRuntime],
            CPScaleRuntimeResources,
        ],
    ) -> None:
        """Bind factories without opening a channel."""
        self._transport_factory = transport_factory
        self._physical_factory = physical_factory
        self._runtime_factory = runtime_factory
        self._transport: PacketTracerHttpTransport | None = None
        self._physical: PhysicalTopologyRuntime | None = None
        self._runtimes: CPScaleRuntimeResources | None = None
        self._started = False
        self._closed = False

    def start(self) -> bool:
        """Acquire the channel before constructing its physical runtime."""
        if self._closed:
            raise RuntimeError("A closed session cannot be acquired again.")
        if self._started:
            return True
        if self._transport is None:
            self._transport = self._transport_factory()
        if not self._transport.start(timeout_seconds=10.0):
            return False
        self._physical = self._physical_factory(self._transport)
        self._started = True
        return True

    @property
    def physical(self) -> PhysicalTopologyRuntime | None:
        """Return the acquired physical runtime if present."""
        return self._physical

    @property
    def transport(self) -> PacketTracerHttpTransport:
        """Return the transport owned by this session."""
        # Concrete composition may bind observation adapters; application uses
        # only status/connected/channel through its session port.
        if self._transport is None:
            raise RuntimeError("Session transport has not been acquired.")
        return self._transport

    @property
    def connected(self) -> bool:
        """Report the current transport connection state."""
        return self.transport.is_connected

    @property
    def channel(self) -> str:
        """Return the bound channel name."""
        return self.transport.bridge_transport

    def status(self) -> CPScaleBridgeStatus:
        """Project the transport readings into a bridge status."""
        value = self.transport.status_dict()
        return CPScaleBridgeStatus(
            bool(value.get("connected")),
            value.get("last_poll_ago"),
            "last_poll_ago" in value,
            value.get("unauth_recent"),
            value.get("unauth_count"),
            tuple(value["unauth_paths"]) if "unauth_paths" in value else None,
            tuple(value["client_headers"].items())
            if "client_headers" in value
            else None,
            value.get("token_id"),
            value.get("file_bridge_alive"),
        )

    def acquire_runtimes(self) -> CPScaleRuntimeResources:
        """Create the remaining runtimes once for the open session."""
        if self._closed or not self._started or self._physical is None:
            raise RuntimeError("Runtime acquisition requires an open session.")
        if self._runtimes is None:
            self._runtimes = self._runtime_factory(self.transport, self._physical)
        return self._runtimes

    def close(self) -> None:
        """Stop the acquired transport at most once, including after partial startup."""
        if self._closed:
            return
        self._closed = True
        if self._transport is not None:
            self._transport.stop()
