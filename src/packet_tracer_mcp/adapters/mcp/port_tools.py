"""Handle port settings, VLAN inspection and device power."""

from __future__ import annotations

import json
from dataclasses import dataclass

from mcp.server.fastmcp import FastMCP

from ...domain.services.port_inspect import nat_mode_label, summarize_ports
from ...shared.utils import js_escape
from .tool_channel import TIMEOUT_MESSAGE, ToolChannel


def _inspect_ports_js(device: str) -> str:
    """Lector por puerto. `device` vacío = todos.

    Cada getter va detrás de un typeof: la superficie de Port cambia por
    modelo (un PC-PT no tiene getNatMode ni getAclInID) y una llamada a un
    método inexistente lanza y abre un modal que congela el bridge.
    """
    want = json.dumps(device.strip())
    return (
        "try {"
        f"  var __want = {want};"
        "  var __net = ipc.network();"
        "  var __out = [];"
        "  var __n = __net.getDeviceCount();"
        "  for (var __i = 0; __i < __n; __i++) {"
        "    try {"
        "      var __d = __net.getDeviceAt(__i);"
        "      if (!__d) continue;"
        "      var __dn = __d.getName();"
        "      if (__want && __dn !== __want) continue;"
        "      var __ports = [];"
        "      var __pc = __d.getPortCount();"
        "      for (var __j = 0; __j < __pc; __j++) {"
        "        try {"
        "          var __p = __d.getPortAt(__j);"
        "          if (!__p) continue;"
        "          __ports.push({"
        "            name: __p.getName(),"
        "            up: !!__p.isPortUp(),"
        "            protocol_up: (typeof __p.isProtocolUp === 'function') ? !!__p.isProtocolUp() : null,"
        "            linked: !!__p.getLink(),"
        "            ip: __p.getIpAddress(),"
        "            mask: __p.getSubnetMask(),"
        "            mac: (typeof __p.getMacAddress === 'function') ? __p.getMacAddress() : null,"
        "            description: (typeof __p.getDescription === 'function') ? __p.getDescription() : '',"
        "            duplex_full: (typeof __p.isFullDuplex === 'function') ? !!__p.isFullDuplex() : null,"
        "            bandwidth_kbps: (typeof __p.getBandwidth === 'function') ? __p.getBandwidth() : null,"
        "            mtu: (typeof __p.getMtu === 'function') ? __p.getMtu() : null,"
        "            delay: (typeof __p.getDelay === 'function') ? __p.getDelay() : null,"
        "            cdp: (typeof __p.isCdpEnable === 'function') ? !!__p.isCdpEnable() : null,"
        "            dhcp_client: (typeof __p.isDhcpClientOn === 'function') ? !!__p.isDhcpClientOn() : null,"
        "            wireless: (typeof __p.isWirelessPort === 'function') ? !!__p.isWirelessPort() : null,"
        "            nat_mode_raw: (typeof __p.getNatMode === 'function') ? __p.getNatMode() : null,"
        "            acl_in: (typeof __p.getAclInID === 'function') ? __p.getAclInID() : '',"
        "            acl_out: (typeof __p.getAclOutID === 'function') ? __p.getAclOutID() : ''"
        "          });"
        "        } catch (__pe) {}"
        "      }"
        "      __out.push({"
        "        name: __dn,"
        "        model: (typeof __d.getModel === 'function') ? __d.getModel() : '',"
        "        ports: __ports"
        "      });"
        "    } catch (__de) {}"
        "  }"
        "  reportResult(JSON.stringify({ devices: __out }));"
        "} catch (__e) { reportResult('ERROR:' + __e); }"
    )


def register_port_settings_tools(mcp: FastMCP, bridge: ToolChannel) -> None:
    """Apply selected port properties with model-specific feature checks."""

    @mcp.tool()
    def pt_set_port(
        device: str,
        interface: str,
        bandwidth: int = 0,
        bandwidth_auto: int = -1,
        full_duplex: int = -1,
        duplex_auto: int = -1,
        description: str = "",
        mac_address: str = "",
        power: int = -1,
        zone_member: str = "",
        proxy_arp: int = -1,
        ike: int = -1,
    ) -> str:
        """
        Configura atributos low-level de un puerto en un dispositivo vivo en PT.

        Solo aplica los atributos que se pasen explícitamente (parámetros con
        defaults sentinela). Útil para ajustes que la CLI no expone fácil o que
        se quieren aplicar sin entrar a `configure terminal`.

        Parámetros:
        - device: nombre del dispositivo en PT (ej: "R1")
        - interface: nombre de la interfaz (ej: "GigabitEthernet0/0")
        - bandwidth: ancho de banda en kbps (>0 para aplicar; 0 = no cambiar)
        - bandwidth_auto: 1 activa auto-negotiate de BW, 0 lo desactiva, -1 no cambia
        - full_duplex: 1 full duplex, 0 half duplex, -1 no cambia
        - duplex_auto: 1 activa auto-negotiate de duplex, 0 desactiva, -1 no cambia
        - description: texto descriptivo (vacío = no cambia)
        - mac_address: MAC en formato "AABB.CCDD.EEFF" (vacío = no cambia)
        - power: 1 enciende puerto, 0 lo apaga, -1 no cambia
        - zone_member: nombre de la security zone del puerto, para Zone-Based
          Firewall (vacío = no cambia). Solo en interfaces de router.
        - proxy_arp: 1 activa Proxy ARP, 0 lo desactiva, -1 no cambia. Apagarlo
          es hardening habitual: con Proxy ARP el router responde ARPs que no
          son suyos y filtra información de la topología.
        - ike: 1 habilita IKE en la interfaz (VPN IPsec), 0 lo deshabilita,
          -1 no cambia.

        Devuelve qué atributos se aplicaron (los que tenían método disponible en
        la API del puerto). Si algún `setXxx` no existe en el modelo del device,
        se ignora silenciosamente y se reporta solo lo que sí pegó.
        """
        err = bridge.check()
        if err:
            return err

        parts = [
            "var d=ipc.network().getDevice(" + json.dumps(device) + ");",
            'if(!d){reportResult(JSON.stringify({success:false,error:"device not found: '
            + js_escape(device)
            + '"}));return;}',
            "var p=d.getPort(" + json.dumps(interface) + ");",
            'if(!p){reportResult(JSON.stringify({success:false,error:"port not found: '
            + js_escape(interface)
            + '"}));return;}',
            "var applied=[];",
        ]

        if bandwidth and bandwidth > 0:
            parts.append(
                f'if(typeof p.setBandwidth==="function"){{p.setBandwidth({int(bandwidth)});applied.push("bandwidth={int(bandwidth)}");}}'
            )
        if bandwidth_auto in (0, 1):
            v = "true" if bandwidth_auto == 1 else "false"
            parts.append(
                f'if(typeof p.setBandwidthAutoNegotiate==="function"){{p.setBandwidthAutoNegotiate({v});applied.push("bandwidth_auto={v}");}}'
            )
        if full_duplex in (0, 1):
            v = "true" if full_duplex == 1 else "false"
            parts.append(
                f'if(typeof p.setFullDuplex==="function"){{p.setFullDuplex({v});applied.push("full_duplex={v}");}}'
            )
        if duplex_auto in (0, 1):
            v = "true" if duplex_auto == 1 else "false"
            parts.append(
                f'if(typeof p.setDuplexAutoNegotiate==="function"){{p.setDuplexAutoNegotiate({v});applied.push("duplex_auto={v}");}}'
            )
        if description:
            parts.append(
                f'if(typeof p.setDescription==="function"){{p.setDescription({json.dumps(description)});applied.push("description");}}'
            )
        if mac_address:
            parts.append(
                f'if(typeof p.setMacAddress==="function"){{p.setMacAddress({json.dumps(mac_address)});applied.push("mac");}}'
            )
        if power in (0, 1):
            v = "true" if power == 1 else "false"
            parts.append(
                f'if(typeof p.setPower==="function"){{p.setPower({v});applied.push("power={v}");}}'
            )

        # Zone-Based Firewall / Proxy ARP / IKE: solo existen en puertos de
        # router, así que el typeof no es defensivo de más — en un switch o un
        # host estos setters no están y llamarlos abriría un modal.
        if zone_member:
            parts.append(
                f'if(typeof p.setZoneMemberName==="function"){{p.setZoneMemberName({json.dumps(zone_member)});applied.push("zone_member");}}'
            )
        if proxy_arp in (0, 1):
            v = "true" if proxy_arp == 1 else "false"
            parts.append(
                f'if(typeof p.setProxyArpEnabled==="function"){{p.setProxyArpEnabled({v});applied.push("proxy_arp={v}");}}'
            )
        if ike in (0, 1):
            v = "true" if ike == 1 else "false"
            parts.append(
                f'if(typeof p.setIkeEnabled==="function"){{p.setIkeEnabled({v});applied.push("ike={v}");}}'
            )

        parts.append("reportResult(JSON.stringify({success:true,applied:applied}));")

        # IIFE para que los `return` tempranos funcionen en el Script Engine de PT.
        js = "(function(){" + "".join(parts) + "})()"

        result = bridge.send_and_wait(js, timeout=8.0)
        if result is None:
            return "Sin respuesta de PT."
        try:
            data = json.loads(result)
            if data.get("success"):
                applied = data.get("applied", [])
                if not applied:
                    return (
                        f"No se aplicó nada en {device}/{interface}: "
                        "no se pasaron atributos o ningún setXxx está disponible en este modelo."
                    )
                return f"Aplicado en {device}/{interface}: " + ", ".join(applied)
            return f"Error: {data.get('error', 'desconocido')}"
        except Exception:
            return f"Respuesta inesperada: {result}"


@dataclass(frozen=True)
class _PortInspection:
    """Read physical and logical port status and VLAN membership."""

    bridge: ToolChannel

    def pt_inspect_ports(self, device: str = "", only_linked: bool = False) -> str:
        """
        Estado real de cada puerto de un dispositivo vivo en PT.

        Lee del dispositivo, no del plan: line/protocol status, MAC, IP/máscara,
        duplex, ancho de banda, MTU, delay, CDP, cliente DHCP, modo NAT y ACLs
        aplicadas. Marca anomalías (cable puesto con el puerto down, línea up con
        protocolo down).

        Es la vista de DETALLE de un dispositivo; para el barrido de toda la
        topología (links caídos, IPs duplicadas) usá pt_health_check.

        Parámetros:
        - device: nombre del dispositivo; vacío = todos (verboso en topologías grandes).
        - only_linked: si True, devuelve solo puertos con cable conectado.

        Ejemplo: ver por qué no levanta un enlace de R1:
          pt_inspect_ports(device="R1", only_linked=True)
        """
        err = self.bridge.check()
        if err:
            return err

        raw = self.bridge.send_and_wait(_inspect_ports_js(device), timeout=15.0)
        if raw is None:
            return TIMEOUT_MESSAGE
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"
        try:
            devices = json.loads(raw).get("devices", [])
        except Exception as exc:
            return f"Respuesta ilegible de PT: {exc}"

        wanted = device.strip()
        if wanted and not devices:
            return (
                f"'{wanted}' no existe en la topología activa. "
                "Usá pt_query_topology para ver los nombres reales."
            )

        for dev in devices:
            ports = dev.get("ports", [])
            if only_linked:
                ports = [p for p in ports if p.get("linked")]
            for port in ports:
                port["nat_mode"] = nat_mode_label(port.pop("nat_mode_raw", None))
            dev["ports"] = ports

        result = summarize_ports(devices)
        result["devices"] = devices
        anomalies = result["anomalies"]
        result["summary"] = (
            f"[OK] {result['ports_up']}/{result['ports_total']} puerto(s) up, "
            f"{result['ports_linked']} cableado(s), sin anomalías."
            if not anomalies
            else f"[ADVERTENCIA] {len(anomalies)} anomalía(s) en {result['ports_total']} puerto(s)."
        )
        return json.dumps(result, indent=2, ensure_ascii=False)

    def pt_read_vlans(self, switch: str) -> str:
        """
        Lee la base de datos de VLANs REAL de un switch en PT.

        Devuelve cada VLAN con su número, nombre y si es una de las que trae PT
        de fábrica (1, 1002-1005). Sirve para confirmar que un pt_apply_vlan
        quedó aplicado, o para descubrir qué hay en una topología que no armaste.

        Parámetros:
        - switch: nombre del switch en PT.

        Ejemplo: pt_read_vlans(switch="SW1")
        """
        err = self.bridge.check()
        if err:
            return err

        name = json.dumps(switch.strip())
        js = (
            "try {"
            f"  var __d = ipc.network().getDevice({name});"
            "  if (!__d) { reportResult(JSON.stringify({ found: false })); } else {"
            "    var __vm = (typeof __d.getProcess === 'function') ? __d.getProcess('VlanManager') : null;"
            "    if (!__vm) { reportResult(JSON.stringify({ found: true, supported: false })); } else {"
            "      var __vs = [];"
            "      var __n = __vm.getVlanCount();"
            "      for (var __i = 0; __i < __n; __i++) {"
            "        try {"
            "          var __v = __vm.getVlanAt(__i);"
            "          if (!__v) continue;"
            "          __vs.push({"
            "            number: __v.getVlanNumber(),"
            "            name: __v.getName(),"
            "            is_default: !!__v.isDefault()"
            "          });"
            "        } catch (__ve) {}"
            "      }"
            "      reportResult(JSON.stringify({"
            "        found: true, supported: true,"
            "        max_vlans: __vm.getMaxVlans(),"
            "        vlan_interfaces: __vm.getVlanIntCount(),"
            "        vlans: __vs"
            "      }));"
            "    }"
            "  }"
            "} catch (__e) { reportResult('ERROR:' + __e); }"
        )

        raw = self.bridge.send_and_wait(js, timeout=10.0)
        if raw is None:
            return TIMEOUT_MESSAGE
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"
        try:
            data = json.loads(raw)
        except Exception as exc:
            return f"Respuesta ilegible de PT: {exc}"

        if not data.get("found"):
            return (
                f"'{switch}' no existe en la topología activa. "
                "Usá pt_query_topology para ver los nombres reales."
            )
        if not data.get("supported"):
            return (
                f"'{switch}' no expone VlanManager: no es un switch o el modelo no "
                "maneja VLANs. Usá pt_get_device_details para ver qué es."
            )

        vlans = data.get("vlans", [])
        custom = [v for v in vlans if not v.get("is_default")]
        data["summary"] = (
            f"{len(vlans)} VLAN(s): {len(custom)} propia(s), "
            f"{len(vlans) - len(custom)} de fábrica. "
            f"Máximo del modelo: {data.get('max_vlans')}."
        )
        return json.dumps(data, indent=2, ensure_ascii=False)


def register_port_inspection_tools(mcp: FastMCP, bridge: ToolChannel) -> None:
    """Register port handlers in the public catalog order."""
    tools = _PortInspection(bridge)
    mcp.add_tool(tools.pt_inspect_ports)
    mcp.add_tool(tools.pt_read_vlans)


def register_power_tools(mcp: FastMCP, bridge: ToolChannel) -> None:
    """Change device power and observe boot availability."""

    @mcp.tool()
    def pt_device_power(device: str, on: bool = True) -> str:
        """
        Enciende o apaga un dispositivo en PT, con lectura de verificación.

        Útil para simular una caída de equipo y ver cómo reacciona el routing, o
        para reiniciar un router y que relea su startup-config.

        Funciona en todos los modelos, incluidos los PCs. Los hosts no tienen
        arranque IOS, así que al encenderlos `booting` vuelve null; en un router
        o switch se saltea el boot para no esperar el arranque completo.

        Parámetros:
        - device: nombre del dispositivo en PT.
        - on: True enciende (default), False apaga.

        Ejemplo: simular la caída de R2:
          pt_device_power(device="R2", on=False)
        """
        err = bridge.check()
        if err:
            return err

        name = json.dumps(device.strip())
        want = "true" if on else "false"
        js = (
            "try {"
            f"  var __d = ipc.network().getDevice({name});"
            "  if (!__d) { reportResult(JSON.stringify({ found: false })); }"
            "  else if (typeof __d.setPower !== 'function' || typeof __d.getPower !== 'function') {"
            "    reportResult(JSON.stringify({ found: true, supported: false }));"
            "  } else {"
            "    var __before = !!__d.getPower();"
            f"    __d.setPower({want});"
            f"    if ({want} && typeof __d.skipBoot === 'function') {{ __d.skipBoot(); }}"
            "    reportResult(JSON.stringify({"
            "      found: true, supported: true,"
            "      before: __before, after: !!__d.getPower(),"
            "      booting: (typeof __d.isBooting === 'function') ? !!__d.isBooting() : null"
            "    }));"
            "  }"
            "} catch (__e) { reportResult('ERROR:' + __e); }"
        )

        raw = bridge.send_and_wait(js, timeout=15.0)
        if raw is None:
            return TIMEOUT_MESSAGE
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"
        try:
            data = json.loads(raw)
        except Exception as exc:
            return f"Respuesta ilegible de PT: {exc}"

        if not data.get("found"):
            return (
                f"'{device}' no existe en la topología activa. "
                "Usá pt_query_topology para ver los nombres reales."
            )
        if not data.get("supported"):
            # No se observó ningún modelo sin setPower/getPower en PT 9.0.0.0810
            # (ni siquiera los PCs), pero la superficie varía por build y un
            # método ausente lanza y abre un modal que congela el bridge.
            return f"'{device}' no expone control de energía en esta build de PT."

        verb = "encendido" if on else "apagado"
        if data["after"] == on:
            data["summary"] = (
                f"[OK] '{device}' {verb}."
                if data["before"] != on
                else f"'{device}' ya estaba {verb}; sin cambios."
            )
        else:
            data["summary"] = (
                f"[ADVERTENCIA] Se pidió {verb} pero PT reporta power={data['after']}. "
                "El modelo puede no soportar el cambio."
            )
        return json.dumps(data, indent=2, ensure_ascii=False)
