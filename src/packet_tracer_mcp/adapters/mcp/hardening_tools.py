"""Register classic device hardening tools on the existing MCP bridge."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.apply_hardening import (
    apply_hardening_uc,
    build_hardening_config,
)
from ...infrastructure.generator.classic_ios import render_hardening
from .classic_response import configuration_response
from .classic_transport import ClassicBridge


def register_hardening_tools(mcp: FastMCP, classic: ClassicBridge) -> None:
    """Bind device hardening operations to the registry's selected channel."""

    @mcp.tool()
    def pt_apply_hardening(
        device: str,
        hostname: str = "",
        banner_motd: str = "",
        enable_secret: str = "",
        users: list[dict] | None = None,
        ssh: dict | None = None,
        service_password_encryption: bool = True,
        dry_run: bool = False,
    ) -> str:
        """
        Endurece (hardening) un router/switch de la topología activa.

        Aplica vía CLI: hostname, banner MOTD, enable secret, usuarios locales, SSH
        (domain-name + claves RSA + `ip ssh version`), service password-encryption, y
        restringe las líneas vty a SSH con login local.

        Parámetros:
        - device: nombre del dispositivo en PT.
        - hostname: nuevo hostname (opcional).
        - banner_motd: texto del banner MOTD (sin el carácter '#').
        - enable_secret: contraseña de enable (se cifra).
        - users: lista de {username, secret, privilege?}. Necesarios para SSH/login local.
        - ssh: dict {domain?, modulus?, version?, enable?} para habilitar SSH. Requiere
          al menos un usuario. modulus<768 genera warning.
        - service_password_encryption: aplica `service password-encryption` (default True).
        - dry_run: si True, solo valida y devuelve el CLI/payload.

        Ejemplo: hardening completo de R1 con SSH:
          pt_apply_hardening(device="R1", hostname="R1", enable_secret="cisco123",
            users=[{"username":"admin","secret":"adminpass","privilege":15}],
            ssh={"domain":"lab.local","modulus":1024}, dry_run=True)
        """
        cfg = build_hardening_config(
            device=device,
            hostname=hostname,
            banner_motd=banner_motd,
            enable_secret=enable_secret,
            users=users,
            ssh=ssh,
            service_password_encryption=service_password_encryption,
        )
        operation = classic.bind(dry_run=dry_run)
        result = apply_hardening_uc(
            cfg,
            query_pt_topology=operation.query,
            render=render_hardening,
            bridge_send=operation.send,
            dry_run=dry_run,
        )
        return configuration_response(result, "Hardening", operation.connected, dry_run)
