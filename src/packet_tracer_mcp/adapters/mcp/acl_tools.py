"""Register both ACL backends on the caller's existing MCP bridge."""

from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.apply_acl import (
    apply_acl_uc,
    build_acl_plan,
    remove_acl_uc,
)
from ...domain.models.acls import ACLBinding
from ...infrastructure.generator.acl_cli_generator import generate_acl_cli
from ...infrastructure.generator.classic_ios import render_acl, render_removal
from .classic_transport import ClassicBridge


def _object_receipt(response: str | None, payload: dict) -> dict | None:
    """Keep a lost reply distinct from a refusal before any ACL effect."""
    try:
        receipt = json.loads(response) if response is not None else None
    except (ValueError, TypeError, RecursionError):
        receipt = None
    if isinstance(receipt, dict):
        if receipt.get("success") is True:
            counts = (receipt.get("added"), receipt.get("cmdCount"))
            removed = receipt.get("removed")
            if all(n is None or (type(n) is int and n >= 0) for n in counts) and (
                removed is None or type(removed) in (bool, int)
            ):
                return receipt
        error = receipt.get("error")
        if receipt.get("success") is False and error in (
            "router not found",
            "AclProcess not available",
        ):
            payload["summary"] = f"Error PT: {error}"
            return None

    # Replacement may already have removed the old ACL when addAcl fails.
    reason = "No reply" if response is None else "Inconclusive reply"
    payload["outcome_unknown"] = True
    payload["summary"] = (
        f"[WARNING] {reason} from PT. The ACL change may have taken effect. "
        "Do not retry. Inspect the ACL and interface binding first."
    )
    return None


def register_acl_tools(mcp: FastMCP, classic: ClassicBridge) -> None:
    """Share the host's inventory and dispatch callbacks without opening a bridge."""

    @mcp.tool()
    def pt_apply_acl(
        router: str,
        name_or_number: str,
        acl_type: str,
        entries: list[dict],
        binding_interface: str = "",
        binding_direction: str = "in",
        dry_run: bool = False,
    ) -> str:
        """
        Aplica una Access Control List (ACL) a un router en la topología activa de PT.

        Pipeline: construye plan → valida estática (rangos, tipos, IPs/wildcards,
        reglas inalcanzables) → verifica router/interfaz contra PT vía bridge →
        genera CLI IOS → envía vía configureIosDevice.

        Parámetros:
        - router: nombre del dispositivo en PT (ej: "CORE-R1"). Llama a
          pt_query_topology si no estás seguro de los nombres exactos.
        - name_or_number: identificador IOS de la ACL.
            * 1-99 o 1300-1999 → standard
            * 100-199 o 2000-2699 → extended
            * cualquier string alfanumérico → named ACL
        - acl_type: "standard" o "extended". Standard solo filtra por source.
          Extended permite source + destination + protocolo + puertos.
        - entries: lista de reglas. Cada regla es un dict con:
            * action: "permit" | "deny" (requerido)
            * protocol: "ip" | "icmp" | "tcp" | "udp" | ... (default "ip")
            * source: "any" | "host A.B.C.D" | "A.B.C.D wildcard" (requerido)
            * destination: igual que source (solo extended)
            * source_port_op / source_port: ej "eq" / 80 (TCP/UDP, opcional)
            * dest_port_op / dest_port / dest_port_end: igual (opcional)
            * icmp_type: "echo" | "echo-reply" | ... (solo ICMP)
            * tcp_flags: ["established"] | ["syn"] (solo TCP, opcional)
            * log: bool (opcional)
            * remark: comentario opcional
        - binding_interface: si se especifica, aplica la ACL a esa interfaz
          (ej: "GigabitEthernet0/0"). Si vacío, solo se define la ACL sin aplicar.
        - binding_direction: "in" o "out" (default "in"). Solo aplica si
          binding_interface está definido.
        - dry_run: si True, NO envía nada al bridge — solo valida y devuelve
          el CLI/JS payload para inspección.

        Ejemplo: bloquear ping de 192.168.1.0/24 a 192.168.0.0/24 en CORE-R1:
          pt_apply_acl(
              router="CORE-R1",
              name_or_number="101",
              acl_type="extended",
              entries=[
                  {"action": "deny", "protocol": "icmp",
                   "source": "192.168.1.0 0.0.0.255",
                   "destination": "192.168.0.0 0.0.0.255",
                   "icmp_type": "echo"},
                  {"action": "permit", "protocol": "ip",
                   "source": "any", "destination": "any"},
              ],
              binding_interface="GigabitEthernet0/0",
              binding_direction="in",
          )
        """
        plan = build_acl_plan(router, name_or_number, acl_type, entries)
        binding = None
        if binding_interface:
            binding = ACLBinding.model_validate(
                {
                    "router": router,
                    "interface": binding_interface,
                    "acl_id": str(name_or_number),
                    "direction": binding_direction,
                }
            )

        # Solo consulta PT si el bridge está conectado (validación dinámica)
        operation = classic.bind(dry_run=dry_run)

        result = apply_acl_uc(
            render=render_acl,
            plan=plan,
            binding=binding,
            query_pt_topology=operation.query,
            bridge_send=operation.send,
            dry_run=dry_run,
        )

        # Resumen amigable
        summary_lines = []
        if result["valid"]:
            summary_lines.append(
                f"[OK] ACL '{plan.name_or_number}' válida ({len(plan.entries)} reglas)."
            )
        else:
            summary_lines.append(
                f"[ERROR] ACL '{plan.name_or_number}' tiene {len(result['errors'])} error(es)."
            )

        if dry_run:
            summary_lines.append("Modo dry_run — NO se envió al bridge.")
        elif result["sent"]:
            summary_lines.append(
                f"[OK] Aplicada en '{router}' vía bridge (configureIosDevice)."
            )
            if binding:
                summary_lines.append(
                    f"   Binding: {binding.interface} {binding.direction}"
                )
        elif result["valid"] and not operation.connected:
            summary_lines.append(
                "[ADVERTENCIA] Bridge no conectado — payload generado pero NO enviado."
            )
        elif result["valid"] and not result["sent"]:
            summary_lines.append("[ADVERTENCIA] Bridge OK pero envío falló.")

        return json.dumps(
            {
                "summary": "\n".join(summary_lines),
                "valid": result["valid"],
                "errors": result["errors"],
                "warnings": result["warnings"],
                "cli_lines": result["cli_lines"],
                "js_payload": result["js_payload"],
                "sent": result["sent"],
                "dry_run": result["dry_run"],
            },
            indent=2,
            ensure_ascii=False,
        )

    @mcp.tool()
    def pt_apply_acl_object(
        router: str,
        name_or_number: str,
        acl_type: str,
        entries: list[dict],
        binding_interface: str = "",
        binding_direction: str = "in",
        replace_existing: bool = True,
        dry_run: bool = False,
    ) -> str:
        """
        Aplica una ACL con la API de objetos de PT en lugar de CLI.

        Usa AclProcess.addAcl/addStatement en vez de configureIosDevice.

        Mismo input que pt_apply_acl. Es más rápida (sin parsing de CLI) y menos
        propensa a tirar popups modales que rompan el bridge si una línea sale mal.

        Limitación: el binding solo funciona en puertos físicos del catálogo (ej.
        GigabitEthernet0/0). Para sub-interfaces (G0/0/1.20) usar pt_apply_acl (CLI),
        ya que port.setAclInID solo se aplica al puerto base y no a la sub-interface.

        Pipeline: validar plan → generar statements (sin prefijo "access-list NAME ")
        → ejecutar addAcl + addStatement uno por uno + binding opcional.
        """
        plan = build_acl_plan(router, name_or_number, acl_type, entries)
        binding = None
        if binding_interface:
            binding = ACLBinding.model_validate(
                {
                    "router": router,
                    "interface": binding_interface,
                    "acl_id": str(name_or_number),
                    "direction": binding_direction,
                }
            )

        operation = classic.bind(dry_run=dry_run)

        # Validación estática + topológica
        result = apply_acl_uc(
            render=render_acl,
            plan=plan,
            binding=binding,
            query_pt_topology=operation.query,
            bridge_send=None,  # no enviamos por CLI — armamos JS propio
            dry_run=True,  # validar sin enviar
        )

        if not result["valid"]:
            return json.dumps(
                {
                    "summary": f"[ERROR] ACL '{plan.name_or_number}' tiene {len(result['errors'])} error(es).",
                    "valid": False,
                    "errors": result["errors"],
                    "warnings": result["warnings"],
                    "sent": False,
                    "dry_run": dry_run,
                    "backend": "objects",
                },
                indent=2,
                ensure_ascii=False,
            )

        # Convertir líneas CLI a statements (sin el prefijo "access-list NAME ")
        cli_lines = generate_acl_cli(plan)
        prefix = f"access-list {plan.name_or_number} "
        statements = [ln[len(prefix) :] for ln in cli_lines if ln.startswith(prefix)]

        # Construir JS para AclProcess.addAcl + addStatement
        name_js = json.dumps(str(plan.name_or_number))
        router_js = json.dumps(router)
        stmts_js = "[" + ",".join(json.dumps(s) for s in statements) + "]"

        js_lines = [
            "var d=ipc.network().getDevice(" + router_js + ");",
            'if(!d){reportResult(JSON.stringify({success:false,error:"router not found"}));return;}',
            'var ap=d.getProcess("AclProcess");',
            'if(!ap){reportResult(JSON.stringify({success:false,error:"AclProcess not available"}));return;}',
        ]
        if replace_existing:
            js_lines.append("try{ap.removeAcl(" + name_js + ");}catch(e){}")
        js_lines.extend(
            [
                "ap.addAcl(" + name_js + ");",
                "var acl=ap.getAcl(" + name_js + ");",
                'if(!acl){reportResult(JSON.stringify({success:false,error:"addAcl failed"}));return;}',
                "var stmts=" + stmts_js + ";",
                "var added=0;for(var i=0;i<stmts.length;i++){if(acl.addStatement(stmts[i]))added++;}",
            ]
        )

        bound = "none"
        if binding:
            iface_js = json.dumps(binding.interface)
            setter = "setAclInID" if binding.direction == "in" else "setAclOutID"
            js_lines.extend(
                [
                    "var p=d.getPort(" + iface_js + ");",
                    "if(p){p." + setter + "(" + name_js + ");}",
                ]
            )
            bound = f"{binding.interface} {binding.direction}"

        js_lines.append(
            "reportResult(JSON.stringify({success:true,added:added,cmdCount:acl.getCommandCount()}));"
        )

        js = "(function(){" + "".join(js_lines) + "})()"

        payload = {
            "summary": "",
            "valid": True,
            "errors": [],
            "warnings": result["warnings"],
            "cli_lines": cli_lines,
            "statements": statements,
            "js_payload": js,
            "binding": bound,
            "sent": False,
            "dry_run": dry_run,
            "backend": "objects",
        }

        if dry_run:
            payload["summary"] = (
                f"[dry_run] ACL '{plan.name_or_number}' lista: "
                f"{len(statements)} statement(s) + binding={bound}. JS NO enviado."
            )
            return json.dumps(payload, indent=2, ensure_ascii=False)

        if operation.wait is None:
            payload["summary"] = (
                "[ADVERTENCIA] Bridge no conectado — payload generado pero NO enviado."
            )
            return json.dumps(payload, indent=2, ensure_ascii=False)

        receipt = _object_receipt(operation.wait(js, 10.0), payload)
        if receipt is not None:
            payload["sent"] = True
            payload["added"] = receipt.get("added")
            payload["cmd_count"] = receipt.get("cmdCount")
            count = payload["added"] if payload["added"] is not None else "unknown"
            payload["summary"] = (
                f"PT acknowledged ACL '{plan.name_or_number}' on '{router}'. "
                f"Statements added={count}/{len(statements)}. Requested binding={bound}."
            )

        return json.dumps(payload, indent=2, ensure_ascii=False)

    @mcp.tool()
    def pt_remove_acl_object(
        router: str,
        name_or_number: str,
        binding_interface: str = "",
        binding_direction: str = "in",
        dry_run: bool = False,
    ) -> str:
        """
        Elimina una ACL usando la API de objetos (AclProcess.removeAcl + Port.setAclInID="").

        Alternativa a pt_remove_acl (CLI). Si binding_interface se especifica,
        primero limpia el AclInID/AclOutID del puerto y luego remueve la ACL.

        Parámetros:
        - router: nombre del dispositivo en PT
        - name_or_number: identificador de la ACL a eliminar
        - binding_interface: opcional, interfaz donde estaba el binding
        - binding_direction: "in" o "out" (solo si binding_interface)
        - dry_run: si True, devuelve payload sin enviarlo
        """
        operation = classic.bind(dry_run=dry_run)

        name_js = json.dumps(str(name_or_number))
        router_js = json.dumps(router)

        js_lines = [
            "var d=ipc.network().getDevice(" + router_js + ");",
            'if(!d){reportResult(JSON.stringify({success:false,error:"router not found"}));return;}',
            'var ap=d.getProcess("AclProcess");',
            'if(!ap){reportResult(JSON.stringify({success:false,error:"AclProcess not available"}));return;}',
        ]

        bound_label = "none"
        if binding_interface:
            iface_js = json.dumps(binding_interface)
            setter = "setAclInID" if binding_direction == "in" else "setAclOutID"
            js_lines.extend(
                [
                    "var p=d.getPort(" + iface_js + ");",
                    "if(p){p." + setter + '("");}',
                ]
            )
            bound_label = f"{binding_interface} {binding_direction}"

        js_lines.extend(
            [
                "var removed=ap.removeAcl(" + name_js + ");",
                "reportResult(JSON.stringify({success:true,removed:removed}));",
            ]
        )

        js = "(function(){" + "".join(js_lines) + "})()"

        payload = {
            "summary": "",
            "router": router,
            "acl_id": str(name_or_number),
            "binding": bound_label,
            "js_payload": js,
            "sent": False,
            "dry_run": dry_run,
            "backend": "objects",
        }

        if dry_run:
            payload["summary"] = (
                f"[dry_run] payload generado para remover ACL '{name_or_number}' "
                f"en '{router}' (binding={bound_label}). NO enviado."
            )
            return json.dumps(payload, indent=2, ensure_ascii=False)

        if operation.wait is None:
            payload["summary"] = (
                "[ADVERTENCIA] Bridge no conectado — payload generado pero NO enviado."
            )
            return json.dumps(payload, indent=2, ensure_ascii=False)

        receipt = _object_receipt(operation.wait(js, 10.0), payload)
        if receipt is not None:
            payload["sent"] = True
            payload["removed"] = receipt.get("removed")
            removed = (
                payload["removed"] if payload["removed"] is not None else "unknown"
            )
            payload["summary"] = (
                f"PT acknowledged the removal request for ACL '{name_or_number}' on "
                f"'{router}'. Reported removal={removed}. Requested binding={bound_label}."
            )

        return json.dumps(payload, indent=2, ensure_ascii=False)

    @mcp.tool()
    def pt_remove_acl(
        router: str,
        name_or_number: str,
        binding_interface: str = "",
        binding_direction: str = "in",
        dry_run: bool = False,
    ) -> str:
        """
        Elimina una ACL aplicada en un router.

        Si binding_interface se especifica, primero quita el binding de la
        interfaz (no ip access-group ...) y luego elimina la ACL completa
        (no access-list ...).

        Parámetros:
        - router: nombre del dispositivo en PT
        - name_or_number: identificador de la ACL a eliminar
        - binding_interface: opcional, interfaz donde estaba aplicada
        - binding_direction: "in" o "out" (solo si binding_interface)
        - dry_run: si True, devuelve payload sin enviarlo
        """
        operation = classic.bind(dry_run=dry_run)

        result = remove_acl_uc(
            render=render_removal,
            router=router,
            name_or_number=name_or_number,
            binding_interface=binding_interface,
            direction=binding_direction,
            bridge_send=operation.send,
            dry_run=dry_run,
        )

        summary = []
        if dry_run:
            summary.append(
                f"Modo dry_run — payload generado para eliminar ACL '{name_or_number}' en '{router}'."
            )
        elif result["sent"]:
            summary.append(
                f"[OK] ACL '{name_or_number}' eliminada en '{router}' vía bridge."
            )
        elif not operation.connected:
            summary.append(
                "[ADVERTENCIA] Bridge no conectado — payload generado pero NO enviado."
            )
        else:
            summary.append("[ADVERTENCIA] Envío falló.")

        return json.dumps(
            {
                "summary": "\n".join(summary),
                "router": result["router"],
                "acl_id": result["acl_id"],
                "js_payload": result["js_payload"],
                "sent": result["sent"],
                "dry_run": result["dry_run"],
            },
            indent=2,
            ensure_ascii=False,
        )
