"""Default qualification decisions for the isolated mail host.

Only reviewed, operation-specific public evidence belongs here. Keep this
inventory separate from the immutable service setup snapshots. The absence
of a recorded public trial leaves that operation unavailable.
"""

import re
from dataclasses import dataclass
from datetime import datetime

from packet_tracer_mcp.domain.enterprise.models.capabilities import CapabilityStatus
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    CapabilityProvenance,
    ClientOperationCapability,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    BASELINE_PACKET_TRACER_VERSION,
)

_QUALIFICATIONS = tuple(
    ClientOperationCapability(
        key=f"{model}:{operation}",
        model=model,
        operation=operation,
        support=CapabilityStatus.SUPPORTED,
        provenance=CapabilityProvenance.RECORDED_RUN,
        source="docs/reference/server-pt/evidence/sp3b6c/sp3b6c-a1-01.json",
        packet_tracer_version="9.0.1.0858",
        build="9.0.1.0858",
        executed_sha="c62d8cef835a42dbc2f8ecf44cc76e33ca6157ff",
        transport=channel,
        run_id="2026-12-26T20-21-20Z-8bdbff3f",
    )
    for model, operation, channel in (
        ("PC-PT", "pt_request_mail_dispatch", "http"),
        ("Server-PT", "pt_request_mail_observe", "http"),
        ("MCP", "pt_mail_status", "stored"),
    )
)


@dataclass(frozen=True)
class MailCapabilities:
    """Independent admission decisions. A combined request requires both rights."""

    dispatch: bool = False
    observe: bool = False
    status: bool = False
    dispatch_only: bool = False


def _run_id(value: str) -> bool:
    """Check the timestamp and suffix emitted by generate_run_id."""
    if type(value) is not str or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}Z-[a-f0-9]{8}", value
    ):
        return False
    try:
        datetime.strptime(value[:-9], "%Y-%m-%dT%H-%M-%SZ")
    except ValueError:
        return False
    return True


def _qualified(build: str, model: str, operation: str, channel: str) -> bool:
    key = f"{model}:{operation}"
    rows = [
        row
        for row in _QUALIFICATIONS
        if type(row) is ClientOperationCapability and getattr(row, "key", None) == key
    ]
    if len(rows) != 1:
        return False
    row = rows[0]
    return (
        getattr(row, "model", None) == model
        and getattr(row, "operation", None) == operation
        and row.build == row.packet_tracer_version == build
        and row.transport == channel
        and row.support is CapabilityStatus.SUPPORTED
        and row.provenance is CapabilityProvenance.RECORDED_RUN
        and row.native_policy_scope is None
        and type(row.source) is str
        and bool(row.source.strip())
        and row.source.isprintable()
        and type(row.executed_sha) is str
        and re.fullmatch("[0-9a-f]{40}", row.executed_sha) is not None
        and _run_id(row.run_id)
    )


def mail_capabilities(build: str, transport: str) -> MailCapabilities:
    """Resolve the host-pinned build and actual PT transport without probing PT.

    The caller must also authorize the selected operation, setup and owner.
    Stored status has its own provenance and never requires a running bridge.
    """
    if type(build) is not str or build != BASELINE_PACKET_TRACER_VERSION:
        return MailCapabilities()
    http = type(transport) is str and transport == "http"
    return MailCapabilities(
        dispatch=http
        and _qualified(build, "PC-PT", "pt_request_mail_dispatch", "http"),
        observe=http
        and _qualified(build, "Server-PT", "pt_request_mail_observe", "http"),
        status=_qualified(build, "MCP", "pt_mail_status", "stored"),
        dispatch_only=http
        and _qualified(build, "PC-PT", "pt_request_mail_dispatch_only", "http"),
    )
