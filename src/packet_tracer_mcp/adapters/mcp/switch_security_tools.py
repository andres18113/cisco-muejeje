"""Register classic switch security tools on the existing MCP bridge."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.apply_switch_security import (
    apply_port_security_uc,
    apply_stp_uc,
)
from ...domain.models.switch_security import PortSecurityConfig, STPConfig
from ...infrastructure.generator.classic_ios import render_port_security, render_stp
from .classic_response import configuration_response
from .classic_transport import ClassicBridge


def register_switch_security_tools(mcp: FastMCP, classic: ClassicBridge) -> None:
    """Bind switch security operations to the registry's selected channel."""

    @mcp.tool()
    def pt_apply_stp(
        switch: str,
        mode: str = "rapid-pvst",
        root_primary_vlans: list[int] | None = None,
        priority: dict | None = None,
        portfast_ports: list[str] | None = None,
        bpduguard_ports: list[str] | None = None,
        dry_run: bool = False,
    ) -> str:
        """
        Configura Spanning-Tree en un switch de la topología activa.

        Parámetros:
        - switch: nombre del switch en PT (ej "SW1").
        - mode: "rapid-pvst" (default) o "pvst".
        - root_primary_vlans: lista de VLANs donde este switch es root primary (genera
          `spanning-tree vlan N root primary`).
        - priority: dict {vlan_id: prioridad}. La prioridad debe ser 0-61440 y múltiplo de 4096.
        - portfast_ports: puertos access con `spanning-tree portfast`.
        - bpduguard_ports: puertos con `spanning-tree bpduguard enable`.
        - dry_run: si True, solo valida y devuelve el CLI/payload.

        Ejemplo: SW1 root de VLAN 10 + portfast en Fa0/1:
          pt_apply_stp(switch="SW1", root_primary_vlans=[10],
                       portfast_ports=["FastEthernet0/1"], dry_run=True)
        """
        cfg = STPConfig.model_validate(
            {
                "switch": switch,
                "mode": mode,
                "root_primary_vlans": root_primary_vlans or [],
                "priority": {int(k): int(v) for k, v in (priority or {}).items()},
                "portfast_ports": portfast_ports or [],
                "bpduguard_ports": bpduguard_ports or [],
            }
        )
        operation = classic.bind(dry_run=dry_run)
        result = apply_stp_uc(
            cfg,
            query_pt_topology=operation.query,
            render=render_stp,
            bridge_send=operation.send,
            dry_run=dry_run,
        )
        return configuration_response(result, "STP", operation.connected, dry_run)

    @mcp.tool()
    def pt_apply_port_security(
        switch: str,
        port: str,
        max_mac: int = 1,
        violation: str = "shutdown",
        sticky: bool = True,
        static_macs: list[str] | None = None,
        dry_run: bool = False,
    ) -> str:
        """
        Configura port-security en un puerto access de un switch.

        Parámetros:
        - switch: nombre del switch en PT.
        - port: puerto access (ej "FastEthernet0/1").
        - max_mac: máximo de MACs permitidas (default 1).
        - violation: "shutdown" (default) | "restrict" | "protect".
        - sticky: si True, aprende MACs sticky (`mac-address sticky`).
        - static_macs: MACs estáticas en formato IOS aaaa.bbbb.cccc.
        - dry_run: si True, solo valida y devuelve el CLI/payload.

        Ejemplo: max 2 MACs sticky en Fa0/1 de SW1:
          pt_apply_port_security(switch="SW1", port="FastEthernet0/1", max_mac=2, dry_run=True)
        """
        cfg = PortSecurityConfig.model_validate(
            {
                "switch": switch,
                "port": port,
                "max_mac": max_mac,
                "violation": violation,
                "sticky": sticky,
                "static_macs": static_macs or [],
            }
        )
        operation = classic.bind(dry_run=dry_run)
        result = apply_port_security_uc(
            cfg,
            query_pt_topology=operation.query,
            render=render_port_security,
            bridge_send=operation.send,
            dry_run=dry_run,
        )
        return configuration_response(
            result, "Port-security", operation.connected, dry_run
        )
