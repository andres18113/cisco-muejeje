"""Expose capability reports and probes on the registry session."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.capability_discovery import CapabilityDiscoveryService
from ...domain.enterprise.models.discovery import (
    CapabilitySnapshot,
    DetailLevel,
    ProbeLevel,
    ProbeRequest,
)
from ...infrastructure.catalog.devices import ALL_MODELS, resolve_model
from ...infrastructure.execution.bridge_preflight import BridgeReadinessPreflight
from ...infrastructure.persistence.capability_snapshot_store import (
    CapabilitySnapshotStore,
)
from .tool_channel import ToolChannel


@dataclass(frozen=True)
class _CapabilityTools:
    """Gate a probe before it selects its fixed command path."""

    bridge: ToolChannel
    discovery: Callable[..., CapabilityDiscoveryService]
    preflight: Callable[[], BridgeReadinessPreflight]
    stale_warning: Callable[[], str | None]
    snapshot_store: Callable[[], CapabilitySnapshotStore]

    def pt_probe_capabilities(
        self,
        models: list[str] | None = None,
        categories: list[str] | None = None,
        capabilities: list[str] | None = None,
        probe_level: str = "physical",
        detail_level: str = "compact",
        force: bool = False,
        packet_tracer_version: str = "",
    ) -> str:
        """Descubre capacidades usando devices temporales aislados y auto-limpiados.

        Crea sólo dispositivos con prefijo `__MCP_PROBE_`, nunca modifica devices
        existentes ni guarda el `.pkt`. El nivel `logical` puede ser más lento y
        sólo ejecuta probes internos registrados; no acepta JavaScript o IOS del
        usuario. La evidencia queda acotada a la versión de PT indicada/detectada.
        """
        try:
            level = ProbeLevel(probe_level.casefold())
            detail = DetailLevel(detail_level.casefold())
        except ValueError:
            return "ERROR: probe_level debe ser discovery, physical o logical; detail_level compact, normal o debug."
        service = self.discovery()
        selected_models = list(models or [])
        if categories and not selected_models:
            categories_normalized = {category.casefold() for category in categories}
            selected_models = [
                model
                for model in ("PC-PT", "2911", "2960-24TT", "3560-24PS")
                if (
                    (resolved := resolve_model(model)) is not None
                    and resolved.category.casefold() in categories_normalized
                )
            ]
        unknown = set(capabilities or []) - set(service.known_capabilities)
        if unknown:
            return f"ERROR: capabilities no registradas: {', '.join(sorted(unknown))}."
        request = ProbeRequest(
            models=selected_models,
            categories=categories or [],
            capabilities=capabilities or [],
            probe_level=level,
            detail_level=detail,
            force=force,
            packet_tracer_version=packet_tracer_version.strip() or None,
        )

        def _run_on_pinned_transport() -> tuple[CapabilitySnapshot, bool]:
            selection = self.bridge.select(require_command_path=True)
            if selection.selected is None:
                raise RuntimeError(
                    "No command path remained responsive when the probe operation started."
                )
            operation_channel = selection.selected.value
            operation_service = self.discovery(
                operation_channel=operation_channel,
                packet_tracer_version=request.packet_tracer_version,
            )
            return operation_service.run(request)

        try:
            readiness, executed = self.preflight().execute_if_ready(
                _run_on_pinned_transport
            )
        except RuntimeError as exc:
            return f"[ERROR] Probe no iniciado: {exc}"
        if not readiness.ready:
            return self.stale_warning() or readiness.render()
        # execute_if_ready calls the action exactly once on its ready branch.
        assert executed is not None
        snapshot, cached = executed
        payload = {"cached": cached, "summary": snapshot.compact_summary()}
        if detail is DetailLevel.NORMAL:
            payload["models"] = [
                item.model_dump(mode="json") for item in snapshot.session.devices
            ]
            payload["blocking_unknowns"] = snapshot.blocking_unknowns()
        elif detail is DetailLevel.DEBUG:
            payload["snapshot"] = snapshot.model_dump(mode="json")
        return json.dumps(payload, indent=2, ensure_ascii=False)

    def pt_capability_report(
        self,
        report: str = "summary",
        model: str = "",
        packet_tracer_version: str = "",
        detail_level: str = "compact",
    ) -> str:
        """Consulta evidencia E3.5 almacenada sin tocar Packet Tracer.

        `report` admite summary, model, unknown, readiness y catalog_gaps. Es una
        lectura del snapshot server-side; usarla antes de pedir probes adicionales.
        """
        try:
            detail = DetailLevel(detail_level.casefold())
        except ValueError:
            return "ERROR: detail_level debe ser compact, normal o debug."
        store = self.snapshot_store()
        snapshot = store.latest_runtime(packet_tracer_version.strip() or None)
        if snapshot is None:
            return json.dumps(
                {"summary": "No hay snapshots runtime para ese scope de versión."},
                ensure_ascii=False,
            )
        report_name = report.casefold()
        if report_name == "summary":
            payload = {
                "summary": snapshot.compact_summary(),
                "blocking_unknowns": snapshot.blocking_unknowns(),
            }
        elif report_name == "unknown":
            payload = {"blocking_unknowns": snapshot.blocking_unknowns()}
        elif report_name == "model":
            wanted = model.strip()
            payload = {
                "models": [
                    item.model_dump(mode="json")
                    for item in snapshot.session.devices
                    if not wanted
                    or wanted
                    in {
                        item.identity.canonical_id,
                        item.identity.runtime_id,
                        item.identity.display_name,
                    }
                ],
                "results": [
                    item.model_dump(mode="json")
                    for item in snapshot.session.results
                    if not wanted or item.model == wanted
                ],
            }
        elif report_name == "readiness":
            payload = (
                self.discovery().readiness_report(snapshot).model_dump(mode="json")
            )
        elif report_name == "catalog_gaps":
            payload = (
                self.discovery()
                .catalog_gap_report(
                    snapshot,
                    ALL_MODELS.keys(),
                )
                .model_dump(mode="json")
            )
        else:
            return "ERROR: report debe ser summary, model, unknown, readiness o catalog_gaps."
        if detail is DetailLevel.DEBUG:
            payload["snapshot_hash"] = snapshot.stable_hash()
        return json.dumps(payload, indent=2, ensure_ascii=False)


def register_capability_tools(
    mcp: FastMCP,
    bridge: ToolChannel,
    *,
    discovery: Callable[..., CapabilityDiscoveryService],
    preflight: Callable[[], BridgeReadinessPreflight],
    stale_warning: Callable[[], str | None],
    snapshot_store: Callable[[], CapabilitySnapshotStore],
) -> None:
    """Register capability handlers in the public catalog order."""
    tools = _CapabilityTools(
        bridge, discovery, preflight, stale_warning, snapshot_store
    )
    mcp.add_tool(tools.pt_probe_capabilities)
    mcp.add_tool(tools.pt_capability_report)
