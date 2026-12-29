"""Compose classic interface tuning on the registry session."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.apply_interface_tuning import apply_interface_tuning_uc
from ...domain.models.interface_tuning import InterfaceTuning
from ...infrastructure.generator.classic_ios import render_tuning
from .classic_response import configuration_response
from .classic_transport import ClassicBridge


def register_tuning_tools(mcp: FastMCP, classic: ClassicBridge) -> None:
    """Use the validated channel for interface tuning."""

    @mcp.tool()
    def pt_apply_interface_tuning(
        router: str,
        interface: str,
        clock_rate: int | None = None,
        bandwidth: int | None = None,
        ospf_cost: int | None = None,
        ospf_priority: int | None = None,
        ospf_hello_interval: int | None = None,
        ospf_dead_interval: int | None = None,
        ospf_auth_key: str | None = None,
        ospf_md5_key_id: int | None = None,
        ospf_md5_key: str | None = None,
        delay: int | None = None,
        dry_run: bool = False,
    ) -> str:
        """
        Ajusta parámetros de una interfaz de router en la topología activa.

        Parámetros (todos opcionales salvo router/interface):
        - router: nombre del router en PT.
        - interface: interfaz a ajustar (ej "Serial0/0/0", "GigabitEthernet0/0").
        - clock_rate: SOLO en interfaces Serial (extremo DCE). Ej 64000, 2000000.
          Aplicar clock_rate a una interfaz no-serial es un error de validación.
        - bandwidth: ancho de banda en kbps (`bandwidth N`).
        - ospf_cost / ospf_priority: knobs OSPF por interfaz.
        - ospf_hello_interval / ospf_dead_interval: timers OSPF. Tienen que
          coincidir con los del vecino o la adyacencia no forma; la convención
          IOS es dead = 4 x hello, y dead <= hello se rechaza.
        - ospf_md5_key + ospf_md5_key_id: autenticación OSPF message-digest
          (recomendada). El id tiene que coincidir con el del vecino.
        - ospf_auth_key: autenticación OSPF en texto plano. Funciona, pero la
          clave viaja legible por la red — se emite un warning.
        - delay: delay de la interfaz (afecta métrica EIGRP), en decenas de microsegundos.
        - dry_run: si True, solo valida y devuelve el CLI/payload.

        Ejemplo: autenticar OSPF con MD5 entre R1 y su vecino:
          pt_apply_interface_tuning(router="R1", interface="GigabitEthernet0/0",
                                    ospf_md5_key_id=1, ospf_md5_key="s3cr3t")
        """
        cfg = InterfaceTuning(
            router=router,
            interface=interface,
            clock_rate=clock_rate,
            bandwidth=bandwidth,
            ospf_cost=ospf_cost,
            ospf_priority=ospf_priority,
            ospf_hello_interval=ospf_hello_interval,
            ospf_dead_interval=ospf_dead_interval,
            ospf_auth_key=ospf_auth_key,
            ospf_md5_key_id=ospf_md5_key_id,
            ospf_md5_key=ospf_md5_key,
            delay=delay,
        )
        operation = classic.bind(dry_run=dry_run)
        result = apply_interface_tuning_uc(
            cfg,
            render=render_tuning,
            query_pt_topology=operation.query,
            bridge_send=operation.send,
            dry_run=dry_run,
        )
        return configuration_response(
            result, "Interface tuning", operation.connected, dry_run
        )
