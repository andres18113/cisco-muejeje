"""Compose project export, clipboard preparation and saved project access."""

from __future__ import annotations

import json
from dataclasses import dataclass

from mcp.server.fastmcp import FastMCP

from ...application.dto.responses import ExportResponse
from ...application.use_cases.export_artifacts import export_artifacts_uc
from ...domain.models.plans import TopologyPlan
from ...infrastructure.execution.deploy_executor import DeployExecutor
from ...infrastructure.execution.manual_executor import ManualExecutor
from ...infrastructure.persistence.project_repository import ProjectRepository
from ...shared.utils import safe_name_component
from .tool_channel import ToolChannel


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


@dataclass(frozen=True)
class _LiveProjects:
    """Open and save projects in the active Packet Tracer session."""

    bridge: ToolChannel

    def pt_save_project(self, filename: str, directory: str = "") -> str:
        """
        Guarda la topologia activa de Packet Tracer como archivo .pkt.

        Cierra el ciclo: hasta ahora el MCP construia la topologia pero guardarla
        requeria Ctrl+S a mano.

        Parametros:
        - filename: nombre del archivo (se le agrega .pkt si falta)
        - directory: carpeta destino. Vacio = carpeta de guardado de PT.
        """
        err = self.bridge.check()
        if err:
            return err

        name = safe_name_component(filename.strip(), "topology")
        if not name.lower().endswith(".pkt"):
            name += ".pkt"

        js = (
            "var aw=ipc.appWindow();"
            f"var dir={json.dumps(directory.strip())};"
            "if(!dir){dir=String(aw.getDefaultFileSaveLocation());}"
            "dir=String(dir).replace(/\\\\/g,'/').replace(/\\/+$/,'');"
            f"var full=dir+'/'+{json.dumps(name)};"
            "aw.fileSaveAsNoPrompt(full,false);"
            "var fm=ipc.systemFileManager();"
            "reportResult(fm.fileExists(full)?('OK:'+full+'|'+fm.getFileSize(full)):('ERR:no se creo '+full));"
        )
        result = self.bridge.send_and_wait(js, timeout=20.0)
        if result is None:
            return "Sin respuesta de PT (timeout) al guardar."
        if result.startswith("OK:"):
            path_str, _, size = result[3:].rpartition("|")
            return f"Proyecto guardado en {path_str} ({size} bytes)."
        return f"Error de PT al guardar: {result}"

    def pt_open_project(self, path: str) -> str:
        """
        Abre un archivo .pkt en Packet Tracer.

        ATENCION: reemplaza la topologia actualmente abierta. Si tiene cambios sin
        guardar, guardalos antes con pt_save_project.

        Parametros:
        - path: ruta completa al archivo .pkt
        """
        err = self.bridge.check()
        if err:
            return err

        target = path.strip().replace("\\", "/")
        if not target.lower().endswith(".pkt"):
            return "El archivo debe terminar en .pkt"

        js = (
            "var fm=ipc.systemFileManager();"
            f"var p={json.dumps(target)};"
            "if(!fm.fileExists(p)){reportResult('ERR:no existe '+p);}"
            "else{ipc.appWindow().fileOpen(p);"
            "reportResult('OK:'+ipc.network().getDeviceCount());}"
        )
        result = self.bridge.send_and_wait(js, timeout=30.0)
        if result is None:
            return "Sin respuesta de PT (timeout) al abrir."
        if result.startswith("OK:"):
            return f"Proyecto abierto: {target} ({result[3:]} dispositivos)."
        return f"Error de PT al abrir: {result}"


def register_live_project_tools(mcp: FastMCP, bridge: ToolChannel) -> None:
    """Register project handlers in the public catalog order."""
    tools = _LiveProjects(bridge)
    mcp.add_tool(tools.pt_save_project)
    mcp.add_tool(tools.pt_open_project)
