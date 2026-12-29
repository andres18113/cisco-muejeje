"""Inspect and edit the active topology through a shared session."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.fastmcp import FastMCP

from ...domain.models.plans import TopologyPlan
from ...domain.services.topology_diff import diff as topology_diff
from ...domain.services.topology_diff import health_check
from ...infrastructure.catalog.cables import CABLE_TYPES, infer_cable
from ...infrastructure.catalog.devices import resolve_model
from ...infrastructure.execution.topology_observation import (
    LayoutPoint,
    LinkEndpoint,
    LinkExpectation,
    assess_layout_application,
    build_layout_observation_js,
    parse_layout_observation,
    verify_exact_link_convergence,
)
from ...shared.utils import js_escape
from .tool_channel import TIMEOUT_MESSAGE, ToolChannel

_CABLE_ALIASES: dict[str, str] = {
    "crossover": "cross",
    "cross-over": "cross",
    "copper-crossover": "cross",
    "copper-straight": "straight",
    "straight-through": "straight",
    "rollover": "roll",
    "dce": "serial",
    "serial-dce": "serial",
}


def _format_topology(result: str) -> str:
    lines_raw = result.split("\n")
    header = lines_raw[0] if lines_raw else ""
    device_lines = lines_raw[1:] if len(lines_raw) > 1 else []

    output = [header, ""]
    for line in device_lines:
        if not line.strip():
            continue
        parts = line.split("|", 2)
        name = parts[0] if len(parts) > 0 else "?"
        model = parts[1] if len(parts) > 1 else "?"
        ports = parts[2] if len(parts) > 2 else ""
        port_info = f"  ({ports})" if ports else ""
        output.append(f"  {name:20} [{model}]{port_info}")
    return "\n".join(output)


def _format_export(result: str) -> str:
    lines = result.split("\n")
    header = lines[0] if lines else ""
    header_parts = header.split("|")
    dev_count = header_parts[1] if len(header_parts) > 1 else "?"
    link_count = header_parts[2] if len(header_parts) > 2 else "?"

    output = [
        f"=== Topology Export: {dev_count} devices, {link_count} links ===",
        "",
    ]
    in_links = False
    for line in lines[1:]:
        if not line.strip():
            continue
        if line == "LINKS":
            output.append("")
            output.append("--- Links ---")
            in_links = True
            continue
        if in_links:
            parts = line.split("|")
            if len(parts) == 2:
                if parts[1] == "[wireless-signal]":
                    output.append(f"  {parts[0]}  )))  [wireless signal]")
                else:
                    output.append(f"  {parts[0]}  <-->  {parts[1]}")
            else:
                output.append(f"  {line}")
        else:
            parts = line.split("|")
            name = parts[0] if len(parts) > 0 else "?"
            model = parts[1] if len(parts) > 1 else "?"
            x = parts[2] if len(parts) > 2 else "?"
            y = parts[3] if len(parts) > 3 else "?"
            ports_raw = parts[4] if len(parts) > 4 else ""

            output.append(f"  {name} [{model}] @ ({x}, {y})")
            if ports_raw:
                for pstr in ports_raw.split(","):
                    pparts = pstr.split(":")
                    pname = pparts[0]
                    ip_info = ""
                    linked = ""
                    if len(pparts) >= 3:
                        if pparts[1] and "/" in pparts[1]:
                            ip_info = f" IP={pparts[1]}"
                        linked = " [linked]" if pparts[-1] == "1" else ""
                    elif len(pparts) == 2:
                        linked = " [linked]" if pparts[1] == "1" else ""
                    if ip_info or linked:
                        output.append(f"    {pname}{ip_info}{linked}")

    return "\n".join(output)


def _link_preflight_js(
    device1_literal: str, port1_literal: str, device2_literal: str, port2_literal: str
) -> str:
    return (
        "try {"
        "  var ed1=" + device1_literal + ", ep1=" + port1_literal + ";"
        "  var ed2=" + device2_literal + ", ep2=" + port2_literal + ";"
        "  var d1 = ipc.network().getDevice(ed1);"
        "  var d2 = ipc.network().getDevice(ed2);"
        "  if (!d1) { reportResult('ERROR:Device not found: '+ed1); throw 'stop'; }"
        "  if (!d2) { reportResult('ERROR:Device not found: '+ed2); throw 'stop'; }"
        "  var p1 = d1.getPort(ep1);"
        "  var p2 = d2.getPort(ep2);"
        "  if (!p1) { reportResult('ERROR:Port not found: '+ed1+'/'+ep1); throw 'stop'; }"
        "  if (!p2) { reportResult('ERROR:Port not found: '+ed2+'/'+ep2); throw 'stop'; }"
        "  if (p1.getLink() != null) {"
        "    reportResult('ERROR:Port already linked: '+ed1+'/'+ep1); throw 'stop';"
        "  }"
        "  if (p2.getLink() != null) {"
        "    reportResult('ERROR:Port already linked: '+ed2+'/'+ep2); throw 'stop';"
        "  }"
        "  reportResult('PRE_OK:' + d1.getClassName() + '|' + d2.getClassName());"
        "} catch(e) { if (e !== 'stop') reportResult('ERROR:' + e); }"
    )


@dataclass(frozen=True)
class _TopologyInspection:
    """Query the topology and export its reported ports and links."""

    bridge: ToolChannel

    def pt_query_topology(self) -> str:
        """
        Query current devices in Packet Tracer.

        Returns name, model, and port/IP info for each device in the active topology.
        Requires bridge connected (use pt_bridge_status to verify).
        """
        err = self.bridge.check()
        if err:
            return err

        js = (
            "try {"
            "  var net = ipc.network();"
            "  var n = net.getDeviceCount();"
            "  var lc = net.getLinkCount();"
            "  var parts = [];"
            "  for (var i = 0; i < n; i++) {"
            "    var d = net.getDeviceAt(i);"
            "    var pc = d.getPortCount();"
            "    var portNames = [];"
            "    for (var j = 0; j < pc; j++) {"
            "      var p = d.getPortAt(j);"
            "      try {"
            "        var ip = p.getIpAddress();"
            "        if (ip && ip !== '0.0.0.0') {"
            "          portNames.push(p.getName() + '=' + ip + '/' + p.getSubnetMask());"
            "        } else {"
            "          portNames.push(p.getName());"
            "        }"
            "      } catch(pe) { portNames.push(p.getName()); }"
            "    }"
            "    parts.push(d.getName() + '|' + d.getModel() + '|' + portNames.join(','));"
            "  }"
            "  reportResult('DEVICES:' + n + '|LINKS:' + lc + '\\n' + parts.join('\\n'));"
            "} catch(e) { reportResult('ERROR:' + e); }"
        )
        result = self.bridge.send_and_wait(js, timeout=10.0)
        if result is None:
            return TIMEOUT_MESSAGE
        if result.startswith("ERROR:"):
            return f"PT error: {result}"

        return _format_topology(result)

    def pt_export_topology(self) -> str:
        """
        Export a detailed snapshot of the full topology currently in Packet Tracer.

        Returns JSON with devices (name, model, x/y position, interfaces with IPs)
        and links (endpoints, ports, cable type). This gives a complete picture of
        what is deployed so the LLM can reason about the topology.
        """
        err = self.bridge.check()
        if err:
            return err

        js = (
            "try {"
            "  var net = ipc.network();"
            "  var devCount = net.getDeviceCount();"
            "  var linkCount = net.getLinkCount();"
            "  var devices = [];"
            "  for (var i = 0; i < devCount; i++) {"
            "    var d = net.getDeviceAt(i);"
            "    var ports = [];"
            "    var pc = d.getPortCount();"
            "    for (var j = 0; j < pc; j++) {"
            "      var p = d.getPortAt(j);"
            "      var pInfo = p.getName();"
            "      try {"
            "        var ip = p.getIpAddress();"
            "        var mask = p.getSubnetMask();"
            "        if (ip && ip !== '0.0.0.0') pInfo += ':' + ip + '/' + mask;"
            "      } catch(e) {}"
            "      var hasLink = (p.getLink() != null) ? '1' : '0';"
            "      pInfo += ':' + hasLink;"
            "      ports.push(pInfo);"
            "    }"
            "    var x = 0; var y = 0;"
            "    try { x = d.getXCoordinate(); y = d.getYCoordinate(); } catch(e) {}"
            "    devices.push(d.getName() + '|' + d.getModel() + '|' + x + '|' + y + '|' + ports.join(','));"
            "  }"
            "  var links = [];"
            "  for (var k = 0; k < linkCount; k++) {"
            "    var l = net.getLinkAt(k);"
            "    var cls = l.getClassName();"
            "    try {"
            "      if (cls === 'Antenna') {"
            "        var ap = l.getPort().getOwnerDevice().getName();"
            "        var apPort = l.getPort().getName();"
            "        links.push(ap + ':' + apPort + '|[wireless-signal]');"
            "      } else {"
            "        var p1 = l.getPort1();"
            "        var p2 = l.getPort2();"
            "        var d1 = p1.getOwnerDevice().getName();"
            "        var d2 = p2.getOwnerDevice().getName();"
            "        links.push(d1 + ':' + p1.getName() + '|' + d2 + ':' + p2.getName());"
            "      }"
            "    } catch(le) { links.push('UNKNOWN:' + cls); }"
            "  }"
            "  reportResult('TOPO|' + devCount + '|' + linkCount + '\\n' + devices.join('\\n') + '\\nLINKS\\n' + links.join('\\n'));"
            "} catch(e) { reportResult('ERROR:' + e); }"
        )
        result = self.bridge.send_and_wait(js, timeout=15.0)
        if result is None:
            return TIMEOUT_MESSAGE
        if result.startswith("ERROR:"):
            return f"PT error: {result}"

        return _format_export(result)


@dataclass(frozen=True)
class _TopologyEdits:
    """Edit existing devices and links in the active workspace."""

    bridge: ToolChannel

    def pt_delete_device(self, device_name: str) -> str:
        """
        Delete a device from the active topology in Packet Tracer.

        Uses getLogicalWorkspace().removeDevice() and verifies the device is gone.

        Parameters:
        - device_name: exact device name (e.g. "R1", "PC3", "Laptop-WAN")
        """
        err = self.bridge.check()
        if err:
            return err

        safe_name = js_escape(device_name)
        js = (
            "try {"
            f'  var dev = ipc.network().getDevice("{safe_name}");'
            "  if (!dev) { reportResult('ERROR:Device not found'); }"
            "  else {"
            "    var lw = ipc.appWindow().getActiveWorkspace().getLogicalWorkspace();"
            "    if (typeof lw.removeDevice !== 'function') {"
            "      reportResult('ERROR:removeDevice API not available in this PT build');"
            "    } else {"
            "      lw.removeDevice(dev.getName());"
            f'      var still = ipc.network().getDevice("{safe_name}");'
            "      reportResult(still ? 'ERROR:device still present after removeDevice' : 'OK:deleted');"
            "    }"
            "  }"
            "} catch(e) { reportResult('ERROR:' + e); }"
        )
        result = self.bridge.send_and_wait(js, timeout=8.0)
        if result is None:
            return f"No response from PT. Device '{device_name}' may not exist."
        if result.startswith("ERROR:"):
            return f"Error: {result[6:]}"
        return f"Device '{device_name}' deleted from the topology."

    def pt_rename_device(self, old_name: str, new_name: str) -> str:
        """
        Rename a device in the active Packet Tracer topology.

        Parameters:
        - old_name: current device name
        - new_name: new name to assign
        """
        err = self.bridge.check()
        if err:
            return err

        safe_old = js_escape(old_name)
        safe_new = js_escape(new_name)
        js = (
            "try {"
            f'  var dev = ipc.network().getDevice("{safe_old}");'
            "  if (!dev) { reportResult('ERROR:Device not found'); }"
            "  else {"
            f'    dev.setName("{safe_new}");'
            f'    reportResult("OK:renamed to {safe_new}");'
            "  }"
            "} catch(e) { reportResult('ERROR:' + e); }"
        )
        result = self.bridge.send_and_wait(js, timeout=8.0)
        if result is None:
            return "No response from PT."
        if result.startswith("ERROR:"):
            return f"Error: {result[6:]}"
        return f"Device renamed: '{old_name}' → '{new_name}'"

    def pt_move_device(
        self,
        device_name: str,
        x: int,
        y: int,
        tolerance: int = 8,
    ) -> str:
        """
        Move a device to new coordinates on the Packet Tracer canvas.

        Parameters:
        - device_name: device name
        - x: X coordinate (logical view, e.g. 100-800)
        - y: Y coordinate (logical view, e.g. 100-600)
        - tolerance: drift máximo aceptado por eje para el read-back (default 8)
        """
        err = self.bridge.check()
        if err:
            return err
        selection = self.bridge.select(require_command_path=True)
        if selection.selected is None:
            return "[ERROR] No hay un transporte seleccionable para mover el equipo."
        operation_channel = selection.selected.value

        requested = LayoutPoint(x=int(x), y=int(y))
        device_literal = json.dumps(device_name)
        js = (
            "try {"
            "  var dev = ipc.network().getDevice(" + device_literal + ");"
            "  if (!dev) { reportResult('ERROR:Device not found'); }"
            "  else {"
            "    dev.moveToLocation(" + str(requested.x) + "," + str(requested.y) + ");"
            "    reportResult('ACK');"
            "  }"
            "} catch(e) { reportResult('ERROR:' + e); }"
        )
        result = self.bridge.send_and_wait(
            js,
            timeout=8.0,
            channel=operation_channel,
        )
        if result is None:
            evidence = assess_layout_application(
                requested,
                acknowledged=False,
                observed=None,
                tolerance=tolerance,
            )
            payload = evidence.as_dict()
            payload["transport"] = operation_channel
            payload["summary"] = "[ERROR] No hubo ACK; no se intentó otro transporte."
            return json.dumps(payload, indent=2, ensure_ascii=False)
        if result.startswith("ERROR:"):
            return f"Error: {result[6:]}"
        acknowledged = result == "ACK"
        observed = parse_layout_observation(
            self.bridge.send_and_wait(
                build_layout_observation_js(device_name),
                timeout=5.0,
                channel=operation_channel,
            )
        )
        evidence = assess_layout_application(
            requested,
            acknowledged=acknowledged,
            observed=observed,
            tolerance=tolerance,
        )
        payload = evidence.as_dict()
        payload["transport"] = operation_channel
        if not acknowledged:
            payload["summary"] = (
                "[ERROR] Packet Tracer no devolvió el ACK de movimiento esperado."
            )
        elif evidence.within_tolerance is True:
            payload["summary"] = "[OK] Layout observado dentro de tolerancia."
        elif evidence.within_tolerance is False:
            payload["summary"] = (
                "[ADVERTENCIA] Layout observado con drift fuera de tolerancia."
            )
        else:
            payload["summary"] = (
                "[ADVERTENCIA] Movimiento reconocido, coordenadas no observables."
            )
        return json.dumps(payload, indent=2, ensure_ascii=False)

    def pt_delete_link(self, device_name: str, interface_name: str) -> str:
        """
        Delete the link connected to a specific interface on a device in PT.

        Parameters:
        - device_name: device name (e.g. "R1")
        - interface_name: interface name (e.g. "GigabitEthernet0/0", "FastEthernet0/1")
        """
        err = self.bridge.check()
        if err:
            return err

        safe_dev = js_escape(device_name)
        safe_iface = js_escape(interface_name)
        js = (
            "try {"
            f'  var dev = ipc.network().getDevice("{safe_dev}");'
            "  if (!dev) { reportResult('ERROR:Device not found'); }"
            "  else {"
            f'    var port = dev.getPort("{safe_iface}");'
            "    if (!port) { reportResult('ERROR:Interface not found'); }"
            "    else if (port.getLink() == null) {"
            "      reportResult('ERROR:No link on this interface');"
            "    } else {"
            "      port.deleteLink();"
            f'      reportResult("OK:link removed from {safe_iface}");'
            "    }"
            "  }"
            "} catch(e) { reportResult('ERROR:' + e); }"
        )
        result = self.bridge.send_and_wait(js, timeout=8.0)
        if result is None:
            return "No response from PT."
        if result.startswith("ERROR:"):
            return f"Error: {result[6:]}"
        return f"Link on {device_name}/{interface_name} deleted."


@dataclass(frozen=True)
class _TopologyAdditions:
    """Build devices and links with model and endpoint validation."""

    bridge: ToolChannel

    def pt_add_device(
        self,
        name: str,
        model: str,
        x: int = 200,
        y: int = 200,
    ) -> str:
        """
        Add a single device to Packet Tracer with validation.

        Checks: name not empty, model exists in catalog, no duplicate name.

        Parameters:
        - name: device name (e.g. "R1", "SW-Core", "PC-Admin")
        - model: PT model type (e.g. "2911", "2960-24TT", "PC-PT", "Server-PT")
        - x: X coordinate on canvas (default 200)
        - y: Y coordinate on canvas (default 200)
        """
        if not name or not name.strip():
            return "ERROR: Device name cannot be empty."

        device_model = resolve_model(model)
        if device_model is None:
            return (
                f"ERROR: Model '{model}' not found in catalog.\n"
                f"Use pt_list_devices to see available models."
            )

        err = self.bridge.check()
        if err:
            return err

        safe_name = js_escape(name.strip())
        js = (
            "try {"
            "  var net = ipc.network();"
            "  var n = net.getDeviceCount();"
            "  for (var i = 0; i < n; i++) {"
            "    if (net.getDeviceAt(i).getName() === '" + safe_name + "') {"
            "      reportResult('ERROR:DUPLICATE:Device \\'"
            + safe_name
            + "\\' already exists');"
            "      throw 'dup';"
            "    }"
            "  }"
            f'  addDevice("{safe_name}", "{js_escape(device_model.pt_type)}", {int(x)}, {int(y)});'
            "  var check = ipc.network().getDevice('" + safe_name + "');"
            "  if (check) {"
            "    reportResult('OK:' + check.getName() + '|' + check.getModel());"
            "  } else {"
            "    reportResult('ERROR:Device was not created (unknown reason)');"
            "  }"
            "} catch(e) { if (e !== 'dup') reportResult('ERROR:' + e); }"
        )
        result = self.bridge.send_and_wait(js, timeout=10.0)
        if result is None:
            return TIMEOUT_MESSAGE
        if result.startswith("ERROR:DUPLICATE:"):
            return result[6:]
        if result.startswith("ERROR:"):
            return f"PT error: {result[6:]}"
        return f"Device '{name}' ({device_model.pt_type}) created at ({x}, {y})."

    def pt_add_link(
        self,
        device1: str,
        port1: str,
        device2: str,
        port2: str,
        cable_type: str = "",
    ) -> str:
        """
        Create a link between two devices in Packet Tracer with full validation.

        Checks: both devices exist, both ports exist, ports are free, cable type is valid.
        If cable_type is omitted, it is inferred from the device categories.

        Parameters:
        - device1: first device name
        - port1: port on device1 (e.g. "GigabitEthernet0/0", "FastEthernet0/1")
        - device2: second device name
        - port2: port on device2
        - cable_type: cable type (straight, cross, serial, fiber, console, roll, auto, etc.)
                      Common aliases accepted: "crossover"→"cross", "rollover"→"roll"
        """
        if cable_type:
            resolved_cable = _CABLE_ALIASES.get(cable_type.lower(), cable_type.lower())
            if resolved_cable not in CABLE_TYPES:
                valid = ", ".join(sorted(CABLE_TYPES.keys()))
                return (
                    f"ERROR: Cable type '{cable_type}' is not valid.\n"
                    f"Valid types: {valid}\n"
                    f"Common aliases: crossover→cross, rollover→roll"
                )
        else:
            resolved_cable = ""

        err = self.bridge.check()
        if err:
            return err
        selection = self.bridge.select(require_command_path=True)
        if selection.selected is None:
            return "[ERROR] No hay un transporte seleccionable para crear el enlace."
        operation_channel = selection.selected.value

        device1_literal = json.dumps(device1)
        port1_literal = json.dumps(port1)
        device2_literal = json.dumps(device2)
        port2_literal = json.dumps(port2)

        js = _link_preflight_js(
            device1_literal, port1_literal, device2_literal, port2_literal
        )
        pre_result = self.bridge.send_and_wait(
            js,
            timeout=10.0,
            channel=operation_channel,
        )
        if pre_result is None:
            return TIMEOUT_MESSAGE
        if pre_result.startswith("ERROR:"):
            return pre_result
        if not pre_result.startswith("PRE_OK:"):
            return f"Unexpected response: {pre_result}"

        if not resolved_cable:
            parts = pre_result[7:].split("|")
            cls1 = parts[0].lower() if len(parts) > 0 else ""
            cls2 = parts[1].lower() if len(parts) > 1 else ""
            resolved_cable = infer_cable(cls1, cls2)

        cable_literal = json.dumps(resolved_cable)
        js_link = (
            "try {addLink("
            + device1_literal
            + ","
            + port1_literal
            + ","
            + device2_literal
            + ","
            + port2_literal
            + ","
            + cable_literal
            + ");reportResult('ACK');}"
            "catch(e){reportResult('ERROR:'+e);}"
        )
        link_result = self.bridge.send_and_wait(
            js_link,
            timeout=10.0,
            channel=operation_channel,
        )
        if link_result is None:
            return (
                "[ERROR] No response after addLink. El transporte quedó fijado "
                f"en '{operation_channel}' y no se reejecutó por otro canal."
            )
        if link_result.startswith("ERROR:"):
            return f"Link creation failed: {link_result[6:]}"
        if link_result != "ACK":
            return f"[ERROR] Unexpected addLink acknowledgement: {link_result}"

        expectation = LinkExpectation(
            endpoint_a=LinkEndpoint(device1, port1),
            endpoint_b=LinkEndpoint(device2, port2),
        )
        verification = verify_exact_link_convergence(
            lambda script, timeout: self.bridge.send_and_wait(
                script,
                timeout=timeout,
                channel=operation_channel,
            ),
            expectation,
            timeout_seconds=4.0,
        )
        if not verification.verified:
            return (
                "[ERROR] addLink fue reconocido, pero el read-back exacto de "
                "ambos extremos no convergió: "
                + verification.observation.status.value
                + f" (attempts={verification.attempts})."
            )
        return (
            f"[OK] Link verified: {device1}/{port1} <--[{resolved_cable}]--> "
            f"{device2}/{port2}; transport={operation_channel}; "
            f"attempts={verification.attempts}."
        )


def register_topology_tools(mcp: FastMCP, bridge: ToolChannel) -> None:
    """Expose inventory, edits and validated additions in the original order."""
    inspection = _TopologyInspection(bridge)
    mcp.add_tool(inspection.pt_query_topology)
    mcp.add_tool(inspection.pt_export_topology)
    edits = _TopologyEdits(bridge)
    mcp.add_tool(edits.pt_delete_device)
    mcp.add_tool(edits.pt_rename_device)
    mcp.add_tool(edits.pt_move_device)
    mcp.add_tool(edits.pt_delete_link)
    additions = _TopologyAdditions(bridge)
    mcp.add_tool(additions.pt_add_device)
    mcp.add_tool(additions.pt_add_link)


def register_topology_health_tools(
    mcp: FastMCP, bridge: ToolChannel, *, live_devices: Callable[[], list[dict]]
) -> None:
    """Compare plans against live inventory and report link and IP health."""

    @mcp.tool()
    def pt_diff(plan_json: str) -> str:
        """
        Compara un plan (JSON de pt_plan_topology) contra la topología VIVA de PT.

        Reporta: dispositivos del plan que faltan en PT, dispositivos extra en PT,
        y discrepancias de IP por interfaz. Útil para reconciliar tras un deploy.
        Requiere bridge conectado.
        """
        try:
            plan = TopologyPlan.model_validate_json(plan_json)
        except Exception as exc:
            return json.dumps(
                {"error": f"plan_json inválido: {exc}"}, ensure_ascii=False
            )
        err = bridge.check()
        if err:
            return err
        live = live_devices()
        result = topology_diff(plan, live)
        result["summary"] = (
            "[OK] Plan y PT en sincronía."
            if result["in_sync"]
            else f"[ADVERTENCIA] {len(result['missing_devices'])} faltante(s), "
            f"{len(result['extra_devices'])} extra(s), "
            f"{len(result['ip_mismatches'])} IP mismatch(es)."
        )
        return json.dumps(result, indent=2, ensure_ascii=False)

    @mcp.tool()
    def pt_health_check() -> str:
        """
        Barrido de salud de la topología VIVA de PT.

        Reporta: enlaces caídos (cableados pero no up), puertos cableados sin IP
        (posible DHCP no completado), e IPs duplicadas. Requiere bridge conectado.
        """
        err = bridge.check()
        if err:
            return err
        live = live_devices()
        result = health_check(live)
        result["summary"] = (
            "[OK] Topología saludable."
            if result["healthy"]
            else f"[ADVERTENCIA] {len(result['down_links'])} link(s) caído(s), "
            f"{len(result['duplicate_ips'])} IP(s) duplicada(s)."
        )
        return json.dumps(result, indent=2, ensure_ascii=False)
