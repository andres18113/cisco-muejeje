"""Register classic expansion module discovery and installation tools."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.classic_topology import check_topology
from ...domain.rules.module_rules import validate_module_targets
from ...infrastructure.catalog.modules import ALL_MODULES, ModuleSpec, resolve_module
from .classic_transport import ClassicBridge


def _check_targets(
    query: Callable[[], list[dict]],
    targets: Sequence[tuple[str, Sequence[str] | None]],
) -> str:
    result = check_topology(
        query, lambda devices: validate_module_targets(devices, targets), targets[0][0]
    )
    return "\n".join(result.error_messages())


def _catalog(router_model: str, category: str) -> str:
    rm = (router_model or "").strip()
    cat = (category or "").strip().lower()

    items = []
    for mod in ALL_MODULES.values():
        if cat and mod.category.lower() != cat:
            continue
        if rm and mod.compatible_with and rm not in mod.compatible_with:
            continue
        items.append(
            {
                "name": mod.name,
                "description": mod.description,
                "category": mod.category,
                "module_type": mod.module_type,
                "ports_added": list(mod.ports_added),
                "compatible_with": list(mod.compatible_with)
                if mod.compatible_with
                else "any",
            }
        )

    items.sort(key=lambda x: (x["category"], x["name"]))
    return json.dumps(
        {
            "count": len(items),
            "filter": {"router_model": rm or None, "category": cat or None},
            "modules": items,
        },
        indent=2,
        ensure_ascii=False,
    )


def _installation_preview(
    device_name: str, slot_s: str, spec: ModuleSpec, command: str
) -> str:
    return json.dumps(
        {
            "summary": f"[dry_run] Payload generado para instalar {spec.name} en {device_name} slot {slot_s}.",
            "device": device_name,
            "slot": slot_s,
            "module": spec.name,
            "description": spec.description,
            "ports_added": list(spec.ports_added),
            "compatible_with": list(spec.compatible_with)
            if spec.compatible_with
            else "any",
            "js_payload": command,
            "sent": False,
            "dry_run": True,
        },
        indent=2,
        ensure_ascii=False,
    )


def _installation_result(
    result: str | None,
    device_name: str,
    slot_s: str,
    spec: ModuleSpec,
    ports_added: str,
) -> str:
    if result is None:
        return (
            f"Sin respuesta de PT (timeout). Posibles causas:\n"
            f"  - El módulo se está instalando aún (power cycle puede tardar)\n"
            f"  - El nombre del módulo no existe en allModuleTypes de PT\n"
            f"  - El slot '{slot_s}' ya está ocupado o no existe\n"
            f"Verifica manualmente con pt_query_topology."
        )

    try:
        data = json.loads(result)
    except (ValueError, TypeError, RecursionError):
        data = None
    success = data.get("success") if isinstance(data, dict) else None
    if type(success) is not bool:
        return "Module installation outcome unknown. Inspect the device before any further action."

    if success:
        return (
            f"Módulo instalado en {device_name}.\n"
            f"  Slot: {slot_s}\n"
            f"  Módulo: {spec.name} — {spec.description}\n"
            f"  Puertos agregados: {ports_added}\n"
            f"  PT apagó/encendió el dispositivo automáticamente."
        )
    return (
        f"PT rechazó la instalación de '{spec.name}' en {device_name} slot '{slot_s}'.\n"
        f"Causas habituales:\n"
        f"  - Slot ocupado por otro módulo\n"
        f"  - Módulo incompatible con el modelo del dispositivo\n"
        f"  - Slot fuera de rango o formato incorrecto (HWIC: '0/0', NM: '1', NIM: '0/1')"
    )


def _validate_batch(modules: list[dict]) -> tuple[list[dict], list[str]]:
    validated = []
    errors = []
    for idx, entry in enumerate(modules):
        if not isinstance(entry, dict):
            errors.append(f"[{idx}] no es dict")
            continue
        dev = entry.get("device")
        slot = entry.get("slot")
        mod = entry.get("module")
        if not dev or not isinstance(dev, str):
            errors.append(f"[{idx}] device requerido (str)")
            continue
        if slot is None or isinstance(slot, bool):
            errors.append(f"[{idx}] slot requerido")
            continue
        slot_s = str(slot).strip()
        if not slot_s:
            errors.append(f"[{idx}] slot vacío")
            continue
        if not mod or not isinstance(mod, str):
            errors.append(f"[{idx}] module requerido (str)")
            continue
        spec = resolve_module(mod)
        if not spec:
            errors.append(f"[{idx}] módulo '{mod}' no existe (usa pt_list_modules)")
            continue
        validated.append(
            {
                "device": dev,
                "slot": slot_s,
                "module": spec.name,
                "ports_added": list(spec.ports_added),
                "compatible_with": list(spec.compatible_with)
                if spec.compatible_with
                else None,
            }
        )
    return validated, errors


def _batch_script(validated: list[dict]) -> tuple[list[str], str]:
    unique_devs = []
    seen = set()
    for v in validated:
        if v["device"] not in seen:
            seen.add(v["device"])
            unique_devs.append(v["device"])

    devs_js = json.dumps(unique_devs, separators=(",", ":"))
    mods_js = json.dumps(
        [[v["device"], v["slot"], v["module"]] for v in validated],
        separators=(",", ":"),
    )
    # Save each powered target before calling setPower. An exception can
    # follow the effect. Isolate restoration failures so later devices
    # still get their one restoration attempt under the bridge guard.
    js = (
        "var DEVS=" + devs_js + ";var MODS=" + mods_js + ";"
        "var saved=[];try{"
        "for(var i=0;i<DEVS.length;i++){"
        "var d=ipc.network().getDevice(DEVS[i]);"
        "if(!d)continue;"
        'var hp=typeof d.getPower==="function";'
        "var was=hp?d.getPower():false;"
        "if(hp&&was){saved.push(DEVS[i]);d.setPower(false);}"
        "}"
        "for(var j=0;j<MODS.length;j++){"
        "var m=MODS[j];var dd=ipc.network().getDevice(m[0]);"
        "if(!dd)continue;"
        "dd.addModule(m[1],allModuleTypes[m[2]],m[2]);"
        "}"
        "}finally{"
        "for(var k=0;k<saved.length;k++){try{"
        "var dx=ipc.network().getDevice(saved[k]);if(!dx)continue;"
        "dx.setPower(true);"
        'if(typeof dx.skipBoot==="function")dx.skipBoot();'
        "}catch(__restoreError){}}}"
    )

    return unique_devs, js


@dataclass(frozen=True)
class _ModuleTools:
    """Keep one injected bridge for discovery and both installation forms."""

    classic: ClassicBridge
    unavailable: Callable[[], str]

    @staticmethod
    def pt_list_modules(
        router_model: str = "",
        category: str = "",
    ) -> str:
        """
        Lista módulos de expansión disponibles del catálogo PT.

        Sin filtros devuelve TODOS los módulos. Útil para descubrir nombres
        exactos antes de llamar a pt_add_module.

        Parámetros:
        - router_model: si se especifica (ej: "2911", "ISR4321"), filtra a
          módulos compatibles con ese router. Incluye módulos genéricos
          (sin lista compatible_with) y los que listan ese modelo.
        - category: filtra por categoría (ej: "router_hwic", "router_nm",
          "router_nim", "router_wic"). Vacío = todas.

        Devuelve JSON con: name, description, category, ports_added,
        compatible_with.
        """
        return _catalog(router_model, category)

    def pt_add_module(
        self,
        device_name: str,
        slot: str,
        module_name: str,
        dry_run: bool = False,
    ) -> str:
        """
        Instala un módulo de expansión en un dispositivo de la topología activa.

        El runtime patch ya inyectado en PT apaga el dispositivo, instala el
        módulo y vuelve a encenderlo (con skipBoot). NO necesitas apagar a mano.

        Parámetros:
        - device_name: nombre exacto del dispositivo en PT (ej: "R1"). Usa
          pt_query_topology para listar nombres válidos.
        - slot: identificador del slot como STRING. El formato depende del
          tipo de slot del dispositivo:
            * HWIC en 1941/2901/2911 → "0/0", "0/1", "0/2", "0/3"
              (chassis-slot/hwic-subslot)
            * NM en 2811/2620XM/Router-PT → "1"
            * NIM en ISR4321/4331   → "0/1", "0/2"  (chassis/subslot — NO "0"/"1")
            * Cloud-PT/Server-PT/PCs → "0", "1", ... según el slot disponible
          Si pasas un entero también se acepta y se convierte a string.
        - module_name: nombre exacto del módulo, ej: "HWIC-2T", "NM-4A/S",
          "NIM-2T", "HWIC-1GE-SFP". Usa pt_list_modules para descubrirlos.
        - dry_run: si True, valida y devuelve el JS payload sin enviarlo.

        Ejemplo: agregar 2 puertos seriales a R1 en el HWIC slot 0:
          pt_add_module(device_name="R1", slot="0/0", module_name="HWIC-2T")
        """
        # Coercer slot a string (acepta int por compat) y validar no vacío
        if isinstance(slot, bool) or slot is None:
            return f"Error: slot inválido (recibido: {slot!r})."
        slot_s = str(slot).strip()
        if not slot_s:
            return "Error: slot no puede ser vacío."

        # Validar nombre de módulo
        spec = resolve_module(module_name)
        if not spec:
            return (
                f"Error: módulo '{module_name}' no encontrado en el catálogo.\n"
                f"Llama a pt_list_modules para ver los nombres válidos."
            )

        arguments = ", ".join(
            json.dumps(value) for value in (device_name, slot_s, spec.name)
        )
        command = "addModule(" + arguments + ")"
        ports_added = (
            ", ".join(spec.ports_added) if spec.ports_added else "(sin puertos)"
        )
        if dry_run:
            return _installation_preview(device_name, slot_s, spec, command)

        operation = self.classic.bind(dry_run=False)
        if operation.query is None or operation.wait is None:
            return self.unavailable()
        error = _check_targets(operation.query, [(device_name, spec.compatible_with)])
        if error:
            return error

        js = (
            "var __ok = "
            + command
            + "; return JSON.stringify({success: __ok === true, returned: __ok});"
        )
        result = operation.wait(js, 15.0)

        return _installation_result(result, device_name, slot_s, spec, ports_added)

    def pt_install_modules_batch(
        self,
        modules: list[dict],
        dry_run: bool = False,
    ) -> str:
        """
        Instala N módulos en un solo runCode JS — power-off -> addModule xN -> power-on.

        Útil cuando hay que poner varios módulos seriales (HWIC-2T, NIM-2T, etc.) en
        varios routers a la vez. PREFERIR esta tool sobre llamadas múltiples a
        pt_add_module: cada power-cycle individual puede pausar el script engine de PT
        > 5s y matar el polling del bootstrap del bridge.

        Parámetros:
        - modules: lista de dicts con {device, slot, module}. Ejemplo para RTR-4 con
          4 puertos seriales en un 2911 (que NO acepta NM-4A/S):
            [
              {"device": "RTR-4", "slot": "0/0", "module": "HWIC-2T"},
              {"device": "RTR-4", "slot": "0/1", "module": "HWIC-2T"}
            ]
          → genera Serial0/0/0..0/0/1, Serial0/1/0..0/1/1.
        - dry_run: si True, valida y devuelve el JS payload sin enviarlo.

        Reglas del slot (string):
          HWIC en 1941/2901/2911 → "0/0", "0/1", "0/2", "0/3"
          NIM en ISR4321/4331    → "0/1", "0/2"   (chassis/subslot — NO "0"/"1")
          NM en 2811/Router-PT    → "1"
          Cloud-PT / hosts        → "0".."7"

        Retorna JSON con summary, status por módulo y js_payload.
        """
        if not isinstance(modules, list) or not modules:
            return json.dumps(
                {"error": "modules debe ser lista no vacía de {device, slot, module}."}
            )

        validated, errors = _validate_batch(modules)
        if errors:
            return json.dumps(
                {
                    "error": "Validación falló",
                    "details": errors,
                },
                indent=2,
                ensure_ascii=False,
            )

        unique_devs, js = _batch_script(validated)
        summary = {
            "total_modules": len(validated),
            "devices_affected": unique_devs,
            "modules": validated,
            "js_payload": js,
            "dry_run": dry_run,
            "sent": False,
        }

        if dry_run:
            summary["summary"] = (
                f"[dry_run] {len(validated)} módulo(s) en {len(unique_devs)} dispositivo(s)."
            )
            return json.dumps(summary, indent=2, ensure_ascii=False)

        operation = self.classic.bind(dry_run=False)
        if operation.query is None or operation.send is None:
            return self.unavailable()
        targets = [(item["device"], item["compatible_with"]) for item in validated]
        error = _check_targets(operation.query, targets)
        if error:
            return error

        # Fire-and-forget — el batch hace todo en un runCode, no necesitamos esperar.
        # Esperar puede dar timeout porque el power-on al final tarda en estabilizar.
        if not operation.send(js):
            return "Error al enviar batch al bridge."

        summary["sent"] = True
        summary["summary"] = (
            f"Batch queued for {len(validated)} module(s) on {len(unique_devs)} device(s). "
            "Installation and power restoration are unverified. "
            "Inspect each device before any further action."
        )
        return json.dumps(summary, indent=2, ensure_ascii=False)


def register_module_tools(
    mcp: FastMCP,
    classic: ClassicBridge,
    *,
    unavailable: Callable[[], str],
) -> None:
    """Install on the same channel that supplied the validated device inventory."""
    tools = _ModuleTools(classic, unavailable)
    mcp.add_tool(tools.pt_list_modules)
    mcp.add_tool(tools.pt_add_module)
    mcp.add_tool(tools.pt_install_modules_batch)
