"""Expose simulation controls and packet trace inspection."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.fastmcp import FastMCP

from ...domain.services.packet_trace import summarize_trace, traffic_type_label
from .tool_channel import TIMEOUT_MESSAGE, ToolChannel


@dataclass(frozen=True)
class _SimulationTools:
    """Use the diagnostic runtime scripts for each simulation action."""

    bridge: ToolChannel
    simulation_mode_js: Callable[[bool], str]
    simulation_step_js: Callable[[str, int], str]
    packet_trace_js: Callable[[int, str, bool], str]

    def pt_simulation_mode(self, on: bool = True) -> str:
        """
        Cambia PT entre modo Realtime y modo Simulación.

        En modo Simulación los paquetes NO avanzan solos: quedan encolados en el
        event list y hay que moverlos con pt_simulation_step. Eso es lo que
        permite leer el recorrido paquete por paquete con pt_read_packet_trace.

        Parámetros:
        - on: True entra a Simulación (default), False vuelve a Realtime.

        Ejemplo: pt_simulation_mode(on=True)
        """
        err = self.bridge.check()
        if err:
            return err

        # El JS vive debajo de la fachada, en simulation_trace_runtime: el
        # runtime gobernado de diagnostico lee las MISMAS primitivas y no puede
        # divergir de lo que esta tool publica.
        js = self.simulation_mode_js(on)
        raw = self.bridge.send_and_wait(js, timeout=10.0)
        if raw is None:
            return TIMEOUT_MESSAGE
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"
        try:
            data = json.loads(raw)
        except Exception as exc:
            return f"Respuesta ilegible de PT: {exc}"

        mode = "Simulación" if data["after"] else "Realtime"
        data["summary"] = (
            f"Modo {mode}. {data['frames']} frame(s) en el event list."
            if data["before"] != data["after"]
            else f"Ya estaba en modo {mode}; sin cambios."
        )
        return json.dumps(data, indent=2, ensure_ascii=False)

    def pt_simulation_step(self, action: str = "forward", times: int = 1) -> str:
        """
        Avanza, retrocede o reinicia la simulación paso a paso.

        Requiere estar en modo Simulación (pt_simulation_mode(on=True)). Cada
        paso mueve los paquetes un evento; después de avanzar, leé el resultado
        con pt_read_packet_trace.

        Parámetros:
        - action: "forward" (default) | "back" | "reset".
        - times: cuántos pasos dar (1-100, ignorado en "reset").

        Ejemplo: avanzar 5 eventos:
          pt_simulation_step(action="forward", times=5)
        """
        err = self.bridge.check()
        if err:
            return err

        act = action.strip().lower()
        if act not in ("forward", "back", "reset"):
            return json.dumps(
                {"error": f"action inválida: '{action}'. Usá forward, back o reset."},
                ensure_ascii=False,
            )
        steps = max(1, min(int(times), 100))

        js = self.simulation_step_js(act, steps)

        raw = self.bridge.send_and_wait(js, timeout=15.0)
        if raw is None:
            return TIMEOUT_MESSAGE
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"
        try:
            data = json.loads(raw)
        except Exception as exc:
            return f"Respuesta ilegible de PT: {exc}"

        if not data.get("simulation_mode"):
            return (
                "PT está en modo Realtime, así que no hay nada que avanzar. "
                "Llamá pt_simulation_mode(on=True) primero."
            )
        data["action"] = act
        data["steps"] = 1 if act == "reset" else steps
        data["summary"] = (
            f"{act} x{data['steps']} — {data['frames_after']} frame(s) en el event list "
            f"(antes {data['frames_before']})."
        )
        return json.dumps(data, indent=2, ensure_ascii=False)

    def pt_read_packet_trace(
        self,
        limit: int = 20,
        device: str = "",
        include_decisions: bool = True,
    ) -> str:
        """
        Lee el event list de la simulación: qué hizo cada paquete y POR QUÉ.

        Además del recorrido (dispositivo, puerto de entrada/salida, origen,
        destino, tipo de tráfico y desenlace) devuelve el log de decisiones que
        PT genera por capa OSI — el mismo texto del panel "PDU Details" de su
        GUI. Ahí es donde se ve la causa real de un ping que no anda, por
        ejemplo: "The next-hop IP address is not in the ARP table."

        Requiere modo Simulación con tráfico generado (pt_simulation_mode(on=True)
        y después un ping, o pt_simulation_step para que avancen los eventos).

        Parámetros:
        - limit: máximo de frames a devolver (1-200, default 20).
        - device: si se indica, solo los frames que pasaron por ese dispositivo.
        - include_decisions: si False, omite el log por capa (respuesta más corta).

        Ejemplo: ver por qué se cae un ping:
          pt_read_packet_trace(limit=10)
        """
        err = self.bridge.check()
        if err:
            return err

        js = self.packet_trace_js(limit, device, include_decisions)

        raw = self.bridge.send_and_wait(js, timeout=20.0)
        if raw is None:
            return TIMEOUT_MESSAGE
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"
        try:
            data = json.loads(raw)
        except Exception as exc:
            return f"Respuesta ilegible de PT: {exc}"

        frames = data.get("frames", [])
        for frame in frames:
            frame["traffic_type"] = traffic_type_label(
                frame.pop("traffic_type_raw", None)
            )

        result = summarize_trace(frames)
        result["total_in_event_list"] = data.get("total", 0)
        result["simulation_mode"] = data.get("simulation_mode", False)
        result["trace"] = frames

        if not data.get("simulation_mode"):
            result["summary"] = (
                "PT está en modo Realtime: el event list no retiene paquetes. "
                "Llamá pt_simulation_mode(on=True) y generá tráfico."
            )
        elif not frames:
            result["summary"] = (
                "Modo Simulación activo pero sin frames. Generá tráfico "
                "(por ejemplo pt_verify_connectivity) y volvé a leer."
            )
        elif result["clean"]:
            result["summary"] = (
                f"{result['frames']} frame(s) leídos, ninguno descartado."
            )
        else:
            reasons = "; ".join(
                f["reason"] for f in result["failures"][:3] if f["reason"]
            )
            result["summary"] = (
                f"[ADVERTENCIA] {len(result['failures'])} frame(s) no llegaron a destino. {reasons}"
            )
        return json.dumps(result, indent=2, ensure_ascii=False)


def register_simulation_tools(
    mcp: FastMCP,
    bridge: ToolChannel,
    *,
    simulation_mode_js: Callable[[bool], str],
    simulation_step_js: Callable[[str, int], str],
    packet_trace_js: Callable[[int, str, bool], str],
) -> None:
    """Register simulation handlers in the public catalog order."""
    tools = _SimulationTools(
        bridge, simulation_mode_js, simulation_step_js, packet_trace_js
    )
    mcp.add_tool(tools.pt_simulation_mode)
    mcp.add_tool(tools.pt_simulation_step)
    mcp.add_tool(tools.pt_read_packet_trace)
