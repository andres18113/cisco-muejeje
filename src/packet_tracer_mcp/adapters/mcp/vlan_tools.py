"""Register classic VLAN tools on the existing MCP bridge."""

from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.apply_vlan import apply_vlan_uc, build_vlan_plan
from ...infrastructure.generator.classic_ios import (
    render_router_subinterfaces,
    render_switch_vlan,
)
from ...infrastructure.generator.vlan_cli_generator import switch_supports_encap
from .classic_transport import ClassicBridge


def register_vlan_tools(mcp: FastMCP, classic: ClassicBridge) -> None:
    """Bind VLAN operations to the registry's selected channel."""

    @mcp.tool()
    def pt_apply_vlan(
        switch: str = "",
        router: str = "",
        vlans: list[dict] | None = None,
        access_ports: list[dict] | None = None,
        trunks: list[dict] | None = None,
        subinterfaces: list[dict] | None = None,
        dry_run: bool = False,
    ) -> str:
        """
        Aplica VLANs / trunks / inter-VLAN routing a una topología activa de PT.

        Configura el switch (definición de VLANs, puertos access, trunks) y opcionalmente
        el router (subinterfaces .1q para inter-VLAN routing / router-on-a-stick).
        Todo vía CLI IOS (configureIosDevice). Usa pt_query_topology para nombres/puertos reales.

        Parámetros:
        - switch: nombre del switch en PT (ej "SW1").
        - router: nombre del router (solo si haces inter-VLAN routing con subinterfaces).
        - vlans: lista de {vlan_id:int, name:str?}. Ej [{"vlan_id":10,"name":"VENTAS"}].
        - access_ports: lista de {switch, port, vlan_id}. Ej
            [{"switch":"SW1","port":"FastEthernet0/1","vlan_id":10}].
        - trunks: lista de {switch, port, allowed_vlans:[..]?, native_vlan:int?, encapsulation:str?}.
            En 2960 (dot1q-only) NO se emite `switchport trunk encapsulation`; en 3560 sí.
        - subinterfaces: lista de {router, parent_port, vlan_id, ip_cidr}. Ej
            [{"router":"R1","parent_port":"GigabitEthernet0/0","vlan_id":10,"ip_cidr":"192.168.10.1/24"}].
        - dry_run: si True, solo valida y devuelve el CLI/payload sin enviar.

        Ejemplo router-on-a-stick (2 VLANs):
          pt_apply_vlan(
            switch="SW1", router="R1",
            vlans=[{"vlan_id":10,"name":"V10"},{"vlan_id":20,"name":"V20"}],
            access_ports=[{"switch":"SW1","port":"FastEthernet0/1","vlan_id":10},
                          {"switch":"SW1","port":"FastEthernet0/2","vlan_id":20}],
            trunks=[{"switch":"SW1","port":"GigabitEthernet0/1"}],
            subinterfaces=[{"router":"R1","parent_port":"GigabitEthernet0/0","vlan_id":10,"ip_cidr":"192.168.10.1/24"},
                           {"router":"R1","parent_port":"GigabitEthernet0/0","vlan_id":20,"ip_cidr":"192.168.20.1/24"}],
            dry_run=True)
        """
        plan = build_vlan_plan(
            switch=switch,
            router=router,
            vlans=vlans,
            access_ports=access_ports,
            trunks=trunks,
            subinterfaces=subinterfaces,
        )

        operation = classic.bind(dry_run=dry_run)

        result = apply_vlan_uc(
            plan=plan,
            query_pt_topology=operation.query,
            switch_supports_encap=switch_supports_encap,
            render_switch=render_switch_vlan,
            render_router=render_router_subinterfaces,
            bridge_send=operation.send,
            dry_run=dry_run,
        )

        summary = []
        if result["valid"]:
            summary.append(f"[OK] VLAN config válida ({len(plan.vlans)} VLAN(s)).")
        else:
            summary.append(f"[ERROR] VLAN: {len(result['errors'])} error(es).")
        if dry_run:
            summary.append("Modo dry_run — NO se envió al bridge.")
        elif result["sent"]:
            summary.append("VLAN commands queued. Application has not been verified.")
        elif result.get("outcome_unknown"):
            summary.append(
                f"[WARNING] {len(result['queued_targets'])} submission(s) queued. "
                f"Outcome unknown for {result['uncertain_target']}. "
                "Do not retry. Inspect the affected devices first."
            )
        elif result["valid"] and not operation.connected:
            summary.append(
                "[ADVERTENCIA] Bridge no conectado — payload generado pero NO enviado."
            )

        return json.dumps(
            {"summary": "\n".join(summary), **result},
            indent=2,
            ensure_ascii=False,
        )
