"""Compose project export, clipboard preparation and saved project access."""

from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from ...application.dto.responses import ExportResponse
from ...application.use_cases.export_artifacts import export_artifacts_uc
from ...domain.models.plans import TopologyPlan
from ...infrastructure.execution.deploy_executor import DeployExecutor
from ...infrastructure.execution.manual_executor import ManualExecutor
from ...infrastructure.persistence.project_repository import ProjectRepository


def _write_project(
    plan: TopologyPlan, output_dir: str, project_name: str | None
) -> dict:
    return ManualExecutor(output_dir=output_dir).execute(
        plan, project_name=project_name
    )


def export_plan(
    plan: TopologyPlan, project_name: str, output_dir: str = "projects"
) -> ExportResponse:
    """Export without touching the clipboard or any active deployment."""
    return export_artifacts_uc(
        plan, output_dir, project_name=project_name, write=_write_project
    )


def prepare_deployment(
    plan: TopologyPlan, project_name: str, output_dir: str = "projects"
) -> dict:
    """Prepare the clipboard and files for a manual deployment."""
    return DeployExecutor(output_dir=output_dir).execute(
        plan, project_name=project_name
    )


def register_project_tools(mcp: FastMCP) -> None:
    """Register explicit file and clipboard operations after generation."""

    @mcp.tool()
    def pt_export(
        plan_json: str,
        project_name: str = "topology",
        output_dir: str = "projects",
    ) -> str:
        """
        Exporta el plan a archivos: script JS, configs CLI y JSON.

        Parámetros:
        - plan_json: JSON del plan
        - project_name: Nombre del proyecto
        - output_dir: Directorio de salida
        """
        plan = TopologyPlan.model_validate_json(plan_json)
        result = export_plan(plan, project_name, output_dir)

        lines = [
            f"Archivos exportados en {result.project_dir}:",
        ]
        for key, path in result.files.items():
            lines.append(f"  - {key}: {path}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # DEPLOY (clipboard + instrucciones)
    # ------------------------------------------------------------------
    @mcp.tool()
    def pt_deploy(
        plan_json: str,
        project_name: str = "topology",
        output_dir: str = "projects",
    ) -> str:
        """
        Despliega un plan en Packet Tracer.

        Copia el script al portapapeles de Windows, exporta los archivos de
        configuracion, y genera instrucciones paso a paso.

        Uso: despues de pt_full_build o pt_plan_topology, pasa el plan JSON
        aqui para preparar todo para Packet Tracer.

        Parámetros:
        - plan_json: JSON del plan (output de pt_plan_topology o pt_full_build)
        - project_name: Nombre del proyecto
        - output_dir: Directorio de salida
        """
        plan = TopologyPlan.model_validate_json(plan_json)
        result = prepare_deployment(plan, project_name, output_dir)

        parts: list[str] = []

        if result["clipboard"]:
            parts.append("SCRIPT COPIADO AL PORTAPAPELES")
            parts.append("Pega directamente en Packet Tracer > Extensions > Scripting")
        else:
            parts.append("ARCHIVOS EXPORTADOS (no se pudo copiar al portapapeles)")
            parts.append(
                f"Abre {result['project_dir']}/topology.js y copia su contenido"
            )

        parts.append("")
        parts.append(f"Proyecto: {result['project_dir']}")
        parts.append(f"Dispositivos: {result['devices_count']}")
        parts.append(f"Enlaces: {result['links_count']}")
        parts.append("")

        for key, path in result["files"].items():
            parts.append(f"  {key}: {path}")

        parts.append("")
        parts.append(result["instructions"])

        return "\n".join(parts)

    # ------------------------------------------------------------------
    # PROYECTOS
    # ------------------------------------------------------------------
    @mcp.tool()
    def pt_list_projects(output_dir: str = "projects") -> str:
        """
        Lista los proyectos guardados.

        Parámetros:
        - output_dir: directorio base de proyectos
        """
        repo = ProjectRepository(base_dir=output_dir)
        projects = repo.list_projects()
        if not projects:
            return "No hay proyectos guardados."
        return json.dumps(projects, indent=2, ensure_ascii=False)

    @mcp.tool()
    def pt_load_project(project_name: str, output_dir: str = "projects") -> str:
        """
        Carga un proyecto guardado.

        Parámetros:
        - project_name: nombre del proyecto
        - output_dir: directorio base de proyectos
        """
        repo = ProjectRepository(base_dir=output_dir)
        plan = repo.load_plan(project_name)
        return plan.model_dump_json(indent=2)
