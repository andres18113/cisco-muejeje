"""Register the explicitly authorized developer compatibility tool."""

from __future__ import annotations

from collections.abc import Callable

from mcp.server.fastmcp import FastMCP

from .tool_channel import ToolChannel


def register_developer_tools(
    mcp: FastMCP, bridge: ToolChannel, *, send_guarded: Callable[[str], bool]
) -> None:
    """Submit through the same guarded paths as the rest of this session."""

    def pt_send_raw(js_code: str, wait_result: bool = False) -> str:
        """
        Send arbitrary JavaScript to Packet Tracer via bridge.

        Useful for exploring the IPC API or running custom commands.

        If wait_result=True, reportResult() is auto-injected into scope.
        Just call reportResult(data) in your code — no need to define it.
        Examples:
          pt_send_raw("reportResult(getDevices('router'))", wait_result=True)
          pt_send_raw("addDevice('TestR','2911',500,300)")

        Parameters:
        - js_code: JavaScript to execute in PT's Script Engine
        - wait_result: if True, waits for a response via reportResult()
        """
        err = bridge.check()
        if err:
            return err

        if wait_result:
            result = bridge.send_and_wait(js_code, timeout=10.0)
            if result is None:
                return "Sin respuesta (timeout). Asegúrate de que el código llame a reportResult(...)."
            return result
        else:
            if send_guarded(js_code):
                return "Comando enviado a PT."
            return "Error al enviar comando al bridge."

    mcp.add_tool(
        pt_send_raw,
        title="Developer capability investigation: raw Packet Tracer JS",
        description=(
            "Compatibility-only developer/capability-investigation tool. "
            "Executes arbitrary JavaScript and is not a normal enterprise "
            "operation or a typed mutation contract."
        ),
    )
