"""Capture and annotate the Packet Tracer canvas."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from ...domain.services.canvas import (
    CanvasImageError,
    decode_pt_image,
    normalize_format,
)
from ...shared.utils import resolve_within, safe_name_component
from .tool_channel import TIMEOUT_MESSAGE, ToolChannel


def _clear_annotations_js(what: str) -> str:
    # getCanvasItemIds NO incluye las notas: son conjuntos distintos. Barrer
    # solo uno dejaba notas en pantalla y encima reportaba remaining=0, que
    # es peor que no borrar — el usuario cree que quedó limpio.
    getters = (
        ["getCanvasNoteIds"]
        if what == "notes"
        else [
            "getCanvasNoteIds",
            "getCanvasItemIds",
        ]
    )
    js_getters = ", ".join(json.dumps(g) for g in getters)
    return (
        "try {"
        "  var __lw = ipc.appWindow().getActiveWorkspace().getLogicalWorkspace();"
        f"  var __gs = [{js_getters}];"
        "  var __n = 0;"
        "  for (var __k = 0; __k < __gs.length; __k++) {"
        "    var __ids = null;"
        "    try { __ids = __lw[__gs[__k]](); } catch (__ge) { continue; }"
        "    if (!__ids) continue;"
        "    for (var __i = 0; __i < __ids.length; __i++) {"
        "      try { if (__lw.removeCanvasItem(__ids[__i])) __n++; } catch (__re) {}"
        "    }"
        "  }"
        # PT deja IDs de nota huérfanos: sin texto y con removeCanvasItem
        # devolviendo false. Contarlos como "restantes" haría creer que la
        # limpieza falló cuando el canvas quedó vacío, así que se separan.
        "  var __left = 0, __stale = 0;"
        "  for (var __m = 0; __m < __gs.length; __m++) {"
        "    var __rest = null;"
        "    try { __rest = __lw[__gs[__m]]() || []; } catch (__le) { continue; }"
        "    for (var __q = 0; __q < __rest.length; __q++) {"
        "      var __has = true;"
        "      try {"
        "        if (typeof __lw.getCanvasNoteText === 'function') {"
        "          __has = String(__lw.getCanvasNoteText(__rest[__q]) || '') !== '';"
        "        }"
        "      } catch (__te) {}"
        "      if (__has) { __left++; } else { __stale++; }"
        "    }"
        "  }"
        "  reportResult(JSON.stringify({ removed: __n, remaining: __left,"
        "    stale_ids: __stale }));"
        "} catch (__e) { reportResult('ERROR:' + __e); }"
    )


@dataclass(frozen=True)
class _CanvasTools:
    """Expose screenshots, notes and annotation removal."""

    bridge: ToolChannel

    def pt_screenshot(
        self,
        filename: str = "topology",
        fmt: str = "PNG",
        output_dir: str = "projects",
    ) -> str:
        """
        Captura el canvas lógico de PT y lo guarda como imagen.

        Devuelve la RUTA del archivo, no la imagen: una captura pesa decenas de
        miles de bytes y volcarla en la respuesta llenaría el contexto sin que
        nadie pueda verla.

        PNG comprime mucho mejor un diagrama que JPG (medido: 33 KB contra
        105 KB del mismo canvas), así que es el default.

        Parámetros:
        - filename: nombre del archivo, sin extensión. Se sanitiza.
        - fmt: PNG (default) | JPG | JPEG | BMP.
        - output_dir: carpeta destino, relativa a la raíz del proyecto.

        Ejemplo: pt_screenshot(filename="lab-ospf")
        """
        err = self.bridge.check()
        if err:
            return err

        try:
            image_fmt = normalize_format(fmt)
        except CanvasImageError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

        js = (
            "try {"
            "  var __lw = ipc.appWindow().getActiveWorkspace().getLogicalWorkspace();"
            f"  reportResult(String(__lw.getWorkspaceImage({json.dumps(image_fmt)})));"
            "} catch (__e) { reportResult('ERROR:' + __e); }"
        )
        # Generoso a propósito: la imagen viaja como texto y son cientos de KB.
        raw = self.bridge.send_and_wait(js, timeout=45.0)
        if raw is None:
            return (
                "Sin respuesta de PT al capturar. En canvases muy grandes la "
                "imagen puede superar el límite del bridge; probá con fmt='PNG'."
            )
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"

        try:
            blob = decode_pt_image(raw, image_fmt)
        except CanvasImageError as exc:
            return f"No se pudo decodificar la imagen: {exc}"

        safe = safe_name_component(filename, fallback="topology")
        ext = "jpg" if image_fmt in ("JPG", "JPEG") else image_fmt.lower()
        try:
            base = Path(safe_name_component(output_dir, fallback="projects"))
            base.mkdir(parents=True, exist_ok=True)
            target = resolve_within(base, f"{safe}.{ext}")
            target.write_bytes(blob)
        except (OSError, ValueError) as exc:
            return f"No se pudo escribir la imagen: {exc}"

        return json.dumps(
            {
                "path": str(target),
                "format": image_fmt,
                "bytes": len(blob),
                "summary": f"[OK] Captura guardada en {target} ({len(blob):,} bytes).",
            },
            indent=2,
            ensure_ascii=False,
        )

    def pt_add_note(self, x: int, y: int, text: str) -> str:
        """
        Escribe una nota de texto sobre el canvas de PT.

        Sirve para documentar la topología en el propio diagrama: etiquetar una
        subred, marcar un área OSPF, nombrar un enlace troncal. Devuelve el id
        de la nota, con el que se la puede borrar después.

        Las coordenadas son las mismas del canvas lógico que usan pt_add_device
        y pt_move_device: routers ~y=100, switches ~y=250, hosts ~y=400.

        El tamaño de fuente NO es configurable: PT lo fija y usa ese parámetro
        para el orden de apilado, que la tool calcula sola.

        Parámetros:
        - x, y: posición en el canvas.
        - text: contenido de la nota.

        Ejemplo: pt_add_note(x=300, y=100, text="LAN 192.168.0.0/24")
        """
        err = self.bridge.check()
        if err:
            return err
        if not text.strip():
            return json.dumps({"error": "La nota está vacía."}, ensure_ascii=False)

        # El tercer argumento de addNote es el Z-ORDER, no el tamaño de fuente:
        # PT expone getIncNoteZOrder() justamente para obtener el siguiente. Se
        # verificó pasando 12 y 14 — las notas salen del mismo tamaño.
        js = (
            "try {"
            "  var __lw = ipc.appWindow().getActiveWorkspace().getLogicalWorkspace();"
            "  var __z = (typeof __lw.getIncNoteZOrder === 'function')"
            "    ? __lw.getIncNoteZOrder() : 0;"
            f"  reportResult(String(__lw.addNote({int(x)}, {int(y)}, __z, "
            f"{json.dumps(text)})));"
            "} catch (__e) { reportResult('ERROR:' + __e); }"
        )
        raw = self.bridge.send_and_wait(js, timeout=10.0)
        if raw is None:
            return TIMEOUT_MESSAGE
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"
        return json.dumps(
            {
                "id": raw.strip(),
                "summary": f"[OK] Nota agregada en ({x},{y}).",
            },
            indent=2,
            ensure_ascii=False,
        )

    def pt_clear_annotations(self, kind: str = "all") -> str:
        """
        Borra las anotaciones del canvas: notas de texto y dibujos.

        NO toca dispositivos ni enlaces, solo los elementos gráficos.

        PT deja ids de nota huérfanos que no libera nunca — sin texto y que se
        niega a borrar. No son un fallo: el canvas queda visualmente limpio
        igual, y se reportan aparte como `stale_ids`.

        Parámetros:
        - kind: "all" (default) borra notas y dibujos; "notes" solo las notas.

        Ejemplo: pt_clear_annotations()
        """
        err = self.bridge.check()
        if err:
            return err

        what = kind.strip().lower()
        if what not in ("all", "notes"):
            return json.dumps(
                {"error": f"kind inválido: '{kind}'. Usá 'all' o 'notes'."},
                ensure_ascii=False,
            )
        js = _clear_annotations_js(what)
        raw = self.bridge.send_and_wait(js, timeout=20.0)
        if raw is None:
            return TIMEOUT_MESSAGE
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"
        try:
            data = json.loads(raw)
        except Exception as exc:
            return f"Respuesta ilegible de PT: {exc}"
        data["kind"] = what
        stale = data.get("stale_ids", 0)
        # Los ids huérfanos no son un fallo: PT no los libera nunca y el canvas
        # queda visualmente limpio igual. Se mencionan sin alarmar.
        nota = f" ({stale} id(s) huérfano(s) que PT no libera)." if stale else "."
        data["summary"] = (
            f"[OK] {data['removed']} anotación(es) borrada(s){nota}"
            if data.get("removed")
            else f"No había anotaciones que borrar{nota}"
        )
        return json.dumps(data, indent=2, ensure_ascii=False)


def register_canvas_tools(mcp: FastMCP, bridge: ToolChannel) -> None:
    """Register canvas handlers in the public catalog order."""
    tools = _CanvasTools(bridge)
    mcp.add_tool(tools.pt_screenshot)
    mcp.add_tool(tools.pt_add_note)
    mcp.add_tool(tools.pt_clear_annotations)
