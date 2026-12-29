"""Compose classic script, CLI and complete topology generation."""

from __future__ import annotations

from collections.abc import Callable

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.full_build import build_artifacts
from ...application.use_cases.generate_configs import generate_configs_uc
from ...application.use_cases.generate_script import generate_script_uc
from ...domain.models.errors import ValidationResult
from ...domain.models.plans import TopologyPlan
from ...domain.models.requests import TopologyRequest
from ...domain.services.explainer import explain_plan
from ...domain.services.orchestrator import plan_from_request
from ...infrastructure.generator.cli_config_generator import (
    generate_all_configs,
    generate_pc_config,
)
from ...infrastructure.generator.ptbuilder_generator import (
    generate_full_script,
    generate_ptbuilder_script,
)
from ...shared.enums import RoutingProtocol, TopologyTemplate
from .project_tools import export_plan, prepare_deployment


def _build_report(plan: TopologyPlan, validation: ValidationResult) -> list[str]:
    explanation = explain_plan(plan)

    parts: list[str] = []

    # --- Resumen ---
    parts.append("=" * 60)
    parts.append("RESUMEN DE TOPOLOGÍA")
    parts.append("=" * 60)
    parts.append(f"Dispositivos: {len(plan.devices)}")
    parts.append(f"Enlaces: {len(plan.links)}")
    parts.append(f"DHCP Pools: {len(plan.dhcp_pools)}")
    parts.append(f"Rutas estáticas: {len(plan.static_routes)}")
    parts.append(f"OSPF configs: {len(plan.ospf_configs)}")
    parts.append(f"RIP configs: {len(plan.rip_configs)}")
    parts.append(f"EIGRP configs: {len(plan.eigrp_configs)}")
    parts.append("")

    # --- Validación ---
    if validation.is_valid:
        parts.append("[OK] Validación: PASS")
    else:
        parts.append("[ERROR] Validación: FAIL")
        for err in validation.errors:
            parts.append(f"  ERROR [{err.code.value}]: {err.message}")
    if validation.warnings:
        for warn in validation.warnings:
            parts.append(f"  [ADVERTENCIA] [{warn.code.value}]: {warn.message}")
    parts.append("")

    # --- Explicación ---
    parts.append("=" * 60)
    parts.append("EXPLICACIÓN")
    parts.append("=" * 60)
    for e in explanation:
        parts.append(f"• {e}")
    parts.append("")

    # --- Tabla de direccionamiento ---
    parts.append("=" * 60)
    parts.append("TABLA DE DIRECCIONAMIENTO")
    parts.append("=" * 60)
    for dev in plan.devices:
        if dev.interfaces:
            parts.append(f"{dev.name} ({dev.model}):")
            for iface, ip in dev.interfaces.items():
                parts.append(f"  {iface}: {ip}")
            if dev.gateway:
                parts.append(f"  Gateway: {dev.gateway}")
        elif dev.gateway:
            parts.append(f"{dev.name}: DHCP (Gateway: {dev.gateway})")
    parts.append("")

    # --- Script PTBuilder ---
    parts.append("=" * 60)
    parts.append("SCRIPT PTBUILDER")
    parts.append("=" * 60)
    script, configs = build_artifacts(
        plan, render_script=generate_full_script, render_configs=generate_all_configs
    )
    parts.append(script)
    parts.append("")

    # --- Configs CLI ---
    parts.append("=" * 60)
    parts.append("CONFIGURACIONES CLI")
    parts.append("=" * 60)
    for device_name, cli_block in configs.items():
        parts.append(f"\n--- {device_name} ---")
        parts.append(cli_block)

    pcs = [d for d in plan.devices if d.category in ("pc", "server", "laptop")]
    if pcs:
        parts.append("\n--- Hosts ---")
        use_dhcp = bool(plan.dhcp_pools)
        for pc in pcs:
            parts.append(generate_pc_config(pc, use_dhcp=use_dhcp))

    # --- Validaciones sugeridas ---
    if plan.validations:
        parts.append("")
        parts.append("=" * 60)
        parts.append("VERIFICACIONES SUGERIDAS")
        parts.append("=" * 60)
        for v in plan.validations:
            parts.append(
                f"  {v.check_type}: {v.from_device} → {v.to_target} (esperado: {v.expected})"
            )
    return parts


def _deploy_report(
    plan: TopologyPlan,
    project_name: str,
    pick_channel: Callable[[], str],
    live_deploy: Callable[[str], str],
) -> list[str]:
    parts: list[str] = []
    parts.append("")
    parts.append("=" * 60)
    parts.append("DESPLIEGUE EN PACKET TRACER")
    parts.append("=" * 60)
    if pick_channel() != "":
        parts.append(live_deploy(plan.model_dump_json()))
        parts.append("")
        export_result = export_plan(plan, project_name)
        parts.append(f"Archivos exportados en: {export_result.project_dir}")
        parts.append("  Configs CLI en archivos *_config.txt")
    else:
        deploy_result = prepare_deployment(plan, project_name)
        if deploy_result["clipboard"]:
            parts.append("SCRIPT COPIADO AL PORTAPAPELES")
            parts.append("")
            parts.append("Instrucciones:")
            parts.append("  1. Abre Packet Tracer")
            parts.append("  2. Ve a Extensions > Scripting")
            parts.append("  3. Pega (Ctrl+V) y ejecuta")
            parts.append("")
            parts.append(f"Archivos exportados en: {deploy_result['project_dir']}")
            parts.append("  Configs CLI en archivos *_config.txt")
        else:
            parts.append(f"Archivos exportados en: {deploy_result['project_dir']}")
            parts.append("  Copia topology.js y pegalo en PT > Extensions > Scripting")
        parts.append("")
        parts.append(deploy_result["instructions"])
    return parts


def register_generation_tools(
    mcp: FastMCP,
    *,
    pick_channel: Callable[[], str],
    live_deploy: Callable[[str], str],
) -> None:
    """Keep the live branch on the existing session and the manual branch offline."""

    @mcp.tool()
    def pt_generate_script(plan_json: str, include_configs: bool = True) -> str:
        """
        Genera el script JavaScript de PTBuilder.

        Parámetros:
        - plan_json: JSON del plan
        - include_configs: si True, incluye configs CLI como comentarios
        """
        plan = TopologyPlan.model_validate_json(plan_json)
        return generate_script_uc(
            plan,
            include_configs,
            render_full=generate_full_script,
            render_topology=generate_ptbuilder_script,
        )

    @mcp.tool()
    def pt_generate_configs(plan_json: str) -> str:
        """
        Genera las configuraciones CLI (IOS) para todos los routers y switches.

        Parámetros:
        - plan_json: JSON del plan
        """
        plan = TopologyPlan.model_validate_json(plan_json)
        configs = generate_configs_uc(plan, render=generate_all_configs)

        result_parts = []
        for device_name, cli_block in configs.items():
            result_parts.append(f"=== {device_name} ===")
            result_parts.append(cli_block)
            result_parts.append("")

        pcs = [d for d in plan.devices if d.category in ("pc", "server", "laptop")]
        if pcs:
            result_parts.append("=== Configuración de hosts ===")
            use_dhcp = bool(plan.dhcp_pools)
            for pc in pcs:
                result_parts.append(generate_pc_config(pc, use_dhcp=use_dhcp))
                result_parts.append("")

        return "\n".join(result_parts)

    # ------------------------------------------------------------------
    # FULL BUILD
    # ------------------------------------------------------------------
    @mcp.tool()
    def pt_full_build(
        routers: int = 2,
        pcs_per_lan: int = 3,
        laptops_per_lan: int = 0,
        switches_per_router: int = 1,
        servers: int = 0,
        access_points: int = 0,
        has_wan: bool = False,
        dhcp: bool = True,
        routing: str = "static",
        router_model: str = "2911",
        switch_model: str = "2960-24TT",
        template: str = "multi_lan",
        deploy: bool = True,
        floating_routes: bool = False,
        ospf_process_id: int = 1,
        eigrp_as: int = 100,
        vlans: int = 0,
        dual_stack: bool = False,
        ipv6_base: str = "2001:db8::/32",
        wireless_laptops: bool = False,
    ) -> str:
        """
        Pipeline completo: planifica, valida, genera, explica, estima y despliega.

        Con deploy=True (default) el despliegue depende de si hay canal a PT:
        - Si el bridge está conectado, la topología se crea DE VERDAD en Packet
          Tracer (misma ruta que pt_live_deploy, con verificación y reconcile),
          y además se exportan los archivos del proyecto a disco.
        - Si no hay canal, cae al modo manual: copia el script al portapapeles
          y genera instrucciones paso a paso.

        Parámetros:
        - routers: Número de routers (1-20)
        - pcs_per_lan: PCs por LAN
        - laptops_per_lan: Laptops por LAN (Laptop-PT)
        - switches_per_router: Switches por router
        - servers: Servidores
        - access_points: Access Points (AccessPoint-PT), uno por LAN
        - has_wan: Incluir WAN
        - dhcp: Configurar DHCP
        - routing: static, ospf, eigrp, rip, none
        - router_model: 1941, 2901, 2911, ISR4321
        - switch_model: 2960-24TT, 3560-24PS
        - template: single_lan, multi_lan, multi_lan_wan, star, hub_spoke,
          branch_office, router_on_a_stick, three_router_triangle, custom
        - deploy: Si True, copia script al portapapeles y exporta archivos
        - floating_routes: Si True con routing=static, agrega rutas de respaldo con AD=254
        - ospf_process_id: ID de proceso OSPF (1-65535, default 1)
        - eigrp_as: Número de AS para EIGRP (1-65535, default 100)
        - vlans: Solo router_on_a_stick. Nº de VLANs a repartir entre los PCs (0 = default 2).
        - dual_stack: Si True, agrega IPv6 (routers por CLI, hosts por SLAAC).
        - ipv6_base: Prefijo IPv6 base para dual-stack (default "2001:db8::/32").
        - wireless_laptops: Si True, las laptops se conectan por WiFi (NIC inalámbrica + AP).
        """
        request = TopologyRequest(
            template=TopologyTemplate(template),
            routers=routers,
            pcs_per_lan=pcs_per_lan,
            laptops_per_lan=laptops_per_lan,
            switches_per_router=switches_per_router,
            servers=servers,
            access_points=access_points,
            has_wan=has_wan,
            dhcp=dhcp,
            routing=RoutingProtocol(routing),
            router_model=router_model,
            switch_model=switch_model,
            floating_routes=floating_routes,
            ospf_process_id=ospf_process_id,
            eigrp_as=eigrp_as,
            vlans=vlans,
            dual_stack=dual_stack,
            ipv6_base=ipv6_base,
            wireless_laptops=wireless_laptops,
        )
        plan, validation = plan_from_request(request)
        parts = _build_report(plan, validation)
        if deploy:
            project_name = f"build_{routers}r_{pcs_per_lan}pc"
            parts.extend(_deploy_report(plan, project_name, pick_channel, live_deploy))

        # --- Plan JSON ---
        parts.append("")
        parts.append("=" * 60)
        parts.append("PLAN JSON (para uso programático)")
        parts.append("=" * 60)
        parts.append(plan.model_dump_json(indent=2))

        return "\n".join(parts)
