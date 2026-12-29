"""Share command readiness and transport selection within a single MCP session."""

from collections.abc import Callable
from dataclasses import dataclass

from ...infrastructure.execution.transport_health import TransportSelection

TIMEOUT_MESSAGE = (
    "No response from PT (timeout). Check pt_bridge_status — PT must be open "
    "with the MCP Control Center extension."
)


@dataclass(frozen=True)
class ToolChannel:
    """Use the registry's bridge and retain the channel chosen by each operation."""

    check: Callable[[], str | None]
    send_and_wait: Callable[..., str | None]
    select: Callable[..., TransportSelection]
