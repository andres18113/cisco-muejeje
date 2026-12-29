"""
Registro de MCP Tools.

Define todas las herramientas que el LLM puede invocar.
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from collections.abc import Sequence

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from ...application.use_cases.apply_interface_tuning import apply_interface_tuning_uc
from ...application.use_cases.capability_discovery import CapabilityDiscoveryService
from ...application.use_cases.deploy_enterprise_topology import (
    EnterprisePhysicalTopologyDeployer,
)
from ...domain.enterprise.models.deployment import EnvironmentFingerprint
from ...domain.enterprise.models.discovery import DetailLevel, ProbeLevel, ProbeRequest
from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from ...domain.enterprise.models.intent import EnterpriseIntent
from ...domain.models.errors import ErrorCode, PlanError
from ...domain.models.interface_tuning import InterfaceTuning
from ...domain.models.netflow import NetflowExporter
from ...domain.models.plans import TopologyPlan
from ...domain.rules.netflow_rules import (
    validate_netflow,
    validate_netflow_against_topology,
)
from ...domain.services.port_inspect import nat_mode_label, summarize_ports
from ...domain.services.security_audit import audit_security
from ...domain.services.topology_diff import diff as topology_diff
from ...domain.services.topology_diff import health_check
from ...infrastructure.catalog.cables import CABLE_TYPES, infer_cable
from ...infrastructure.catalog.devices import ALL_MODELS, resolve_model
from ...infrastructure.catalog.enterprise_capabilities import (
    EnterpriseCapabilityAdapter,
)
from ...infrastructure.execution.bridge_preflight import BridgeReadinessPreflight
from ...infrastructure.execution.bridge_token import (
    get_bridge_token,
    has_persisted_bridge_token,
    token_fingerprint,
    token_is_ephemeral,
    token_was_rotated,
)
from ...infrastructure.execution.file_bridge import FileBridge
from ...infrastructure.execution.live_bridge import (
    DEFAULT_PORT,
    PTCommandBridge,
    bridge_urlopen,
    correlated_http_dispatch,
    correlated_http_send_and_wait,
)
from ...infrastructure.execution.packet_tracer_physical_runtime import (
    PacketTracerPhysicalTopologyRuntime,
)
from ...infrastructure.execution.probe_runtime import PacketTracerBridgeProbeRuntime
from ...infrastructure.execution.product_channel import (
    fire_and_forget_guard,
    parse_inventory_devices,
    targeted_inventory_js,
    waited_guard,
)
from ...infrastructure.execution.service_environment import (
    SERVICE_ENVIRONMENT_JS,
    parse_service_environment,
)
from ...infrastructure.execution.simulation_trace_runtime import (
    packet_trace_js,
    simulation_mode_js,
    simulation_step_js,
)
from ...infrastructure.execution.topology_observation import (
    LayoutPoint,
    LinkEndpoint,
    LinkExpectation,
    assess_layout_application,
    build_layout_observation_js,
    parse_layout_observation,
    verify_exact_link_convergence,
)
from ...infrastructure.execution.transport_health import (
    TransportHealth,
    TransportName,
    format_transport_health,
    select_transport,
)
from ...infrastructure.execution.transport_outcome import (
    BridgeDispatchOutcome,
    HttpPostOutcome,
    PostPhase,
)
from ...infrastructure.execution.typed_ping import TypedPingExecutor
from ...infrastructure.generator.classic_ios import render_tuning
from ...infrastructure.generator.ptbuilder_generator import (
    generate_executable_script,
)
from ...infrastructure.persistence.capability_snapshot_store import (
    CapabilitySnapshotStore,
)
from ...infrastructure.persistence.deployment_manifest_store import (
    DeploymentManifestStore,
    ManifestPersistenceError,
)
from ...shared.utils import (
    js_escape,
    normalize_ip,
)
from ..enterprise import compose_enterprise_reference
from .acl_tools import register_acl_tools
from .canvas_tools import register_canvas_tools
from .classic_response import configuration_response
from .classic_transport import ClassicBridge
from .generation_tools import register_generation_tools
from .hardening_tools import register_hardening_tools
from .module_tools import register_module_tools
from .nat_tools import register_nat_tools
from .planning_tools import (
    register_catalog_tools,
    register_planning_tools,
    register_validation_tools,
)
from .project_tools import register_live_project_tools, register_project_tools
from .public_surface import PublicMcpSurface
from .service_tools import register_service_tools
from .simulation_tools import register_simulation_tools
from .switch_security_tools import register_switch_security_tools
from .tool_channel import TIMEOUT_MESSAGE, ToolChannel
from .vlan_tools import register_vlan_tools
from .workspace_tools import register_workspace_tools


def register_tools(
    mcp: FastMCP,
    *,
    public_surface: PublicMcpSurface = PublicMcpSurface.ENTERPRISE,
) -> None:
    """Registra todas las tools en el servidor MCP."""
    if not isinstance(public_surface, PublicMcpSurface):
        raise TypeError("public_surface must be a PublicMcpSurface")

    capability_discovery_service = None

    register_catalog_tools(mcp)
    register_planning_tools(mcp)

    # ------------------------------------------------------------------
    # ENTERPRISE — composición offline del producto
    # ------------------------------------------------------------------
    @mcp.tool()
    def pt_compose_enterprise_reference(
        intent_json: str,
        packet_tracer_version: str = "",
    ) -> str:
        """
        Compone el producto Enterprise offline desde un intent semántico.

        Recorre la mitad determinista del producto —diseño E4, selección de
        hardware con evidencia de capacidad, compilación E5 y atribución de
        tráfico— y devuelve un resumen. **No muta Packet Tracer** y no requiere
        bridge: es una superficie de inspección.

        La ejecución en vivo NO se expone aquí. Su punto de entrada es el caso
        de uso `execute_enterprise_reference`, que es donde vive la secuencia.

        Parámetros:
        - intent_json: JSON de un EnterpriseIntent (sitios, endpoints, uplinks)
        - packet_tracer_version: versión exacta para habilitar evidencia de
          capacidad. Vacío deja toda capacidad en UNKNOWN, que no es permiso.

        Devuelve el resumen JSON de la composición, con `issues` si algo falló.
        """
        try:
            intent = EnterpriseIntent.model_validate_json(intent_json)
        except (ValidationError, ValueError) as exc:
            return json.dumps(
                {"valid": False, "issues": [f"Invalid EnterpriseIntent: {exc}"]},
                indent=2,
            )
        composed = compose_enterprise_reference(
            intent,
            packet_tracer_version=packet_tracer_version or None,
        )
        return json.dumps(composed.compact_summary(), indent=2)

    register_validation_tools(mcp)
    # Resolve this registry's bridge callbacks only when a build requests deployment.
    register_generation_tools(
        mcp,
        pick_channel=lambda: _pick_channel(),
        live_deploy=lambda plan_json: pt_live_deploy(plan_json),
    )
    register_project_tools(mcp)

    # ------------------------------------------------------------------
    # LIVE DEPLOY (direct to Packet Tracer)
    # ------------------------------------------------------------------

    _BRIDGE_PORT = DEFAULT_PORT
    _BRIDGE_URL = f"http://127.0.0.1:{_BRIDGE_PORT}"

    # Comandos por POST. Acotado para no acercarse al límite de cuerpo del bridge
    # con topologías grandes, y para que el progreso sea visible en PT.
    _DEPLOY_BATCH = 50

    # correlated_http_send_and_wait() vive en live_bridge.py para que la rama
    # HTTP tenga una sola implementacion de rid, espera y socket budget. Por el
    # canal de archivo, el Script Engine correlaciona mediante el mailbox.

    # Singleton bridge interno — se inicia automáticamente dentro del proceso MCP
    _bridge_instance: PTCommandBridge | None = None

    def _signed(url: str) -> str:
        """Añade el token del bridge a la URL.

        Se firma acá y no en cada llamada para que no exista un camino sin token
        que alguien pueda agregar por descuido más adelante.
        """
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}t={urllib.parse.quote(get_bridge_token())}"

    def _http_get(url: str, timeout: float = 2.0):
        try:
            with bridge_urlopen(_signed(url), timeout=timeout) as r:
                return r.status, r.read().decode("utf-8")
        except Exception:
            return None, None

    def _http_post(url: str, body: str, timeout: float = 3.0):
        try:
            data = body.encode("utf-8")
            req = urllib.request.Request(_signed(url), data=data, method="POST")
            req.add_header("Content-Type", "text/plain")
            with bridge_urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8")
        except Exception:
            return None, None

    def _js_guard(js: str) -> str:
        """Envuelve un comando JS en un try/catch a nivel Script Engine (fire-and-forget).

        Sin esto, un error NO capturado dentro de runCode dispara un QMessageBox modal
        en PT que congela el webview y mata el polling del bridge — hay que cerrar el
        modal a mano para reconectar. El catch es silencioso porque este path no espera
        respuesta; el path que sí espera (_bridge_send_and_wait) usa su propio catch que
        reporta el error vía reportResult() para no colgarse hasta el timeout.
        """
        return fire_and_forget_guard(js)

    def _bridge_identity() -> str:
        """Quién está escuchando en el puerto: 'ours' | 'foreign' | 'none'.

        Antes bastaba con que algo contestara 200 a /ping para darlo por bueno —
        y a partir de ahí se le mandaban TODOS los payloads JS a ese proceso,
        fuera lo que fuera. Ahora /ping devuelve un documento de identidad con la
        huella del token, así que se puede distinguir el nuestro de un extraño.
        """
        status, body = _http_get(f"{_BRIDGE_URL}/ping", timeout=1.0)
        if status != 200 or not body:
            return "none"
        try:
            doc = json.loads(body)
        except Exception:
            return "foreign"
        if doc.get("service") != "pt-mcp-bridge":
            return "foreign"
        if doc.get("id") != token_fingerprint(get_bridge_token()):
            return "foreign"
        return "ours"

    def _bridge_is_up() -> bool:
        return _bridge_identity() == "ours"

    def _bridge_pt_connected() -> bool:
        status, body = _http_get(f"{_BRIDGE_URL}/status", timeout=1.0)
        if status == 200 and body:
            try:
                return json.loads(body).get("connected", False)
            except Exception:
                pass
        return False

    def _ensure_bridge() -> bool:
        """
        Garantiza que exista un bridge escuchando en :54321.

        Si ya hay uno (interno o externo), no hace nada.
        Si no hay ninguno, arranca uno in-process como thread daemon.
        Retorna True si el bridge está operativo.
        """
        nonlocal _bridge_instance
        if _bridge_is_up():
            return True  # ya hay uno activo en el puerto
        if _bridge_instance is None:
            try:
                b = PTCommandBridge()
                b.start()
                _bridge_instance = b
            except OSError:
                return False  # puerto bloqueado por proceso externo no-bridge
        return _bridge_is_up()

    # El bridge se arranca bajo demanda desde las tools que lo necesitan.
    # Antes se levantaba acá, al registrar tools: importar el servidor abría un
    # socket aunque nadie fuera a usar el despliegue en vivo, ampliando sin
    # motivo la ventana en la que el puerto está escuchando.

    # ------------------------------------------------------------------
    # ENRUTADO DE CANAL: HTTP (ventana abierta) o archivo (ventana cerrada)
    # ------------------------------------------------------------------
    # Coexisten. Se elige UN canal por comando, nunca los dos, para que nada se
    # ejecute por partida doble. HTTP es primario cuando la ventana está abierta
    # (el flujo probado); el archivo toma el relevo cuando el Script Engine está
    # vivo pero la ventana cerrada.
    _file_bridge = FileBridge()

    def _command_path_probe(channel: str, polling: bool) -> bool:
        """Round-trip read-only por un canal explícito, sin fallback."""
        if not polling:
            return False
        marker = "__PT_MCP_HEALTH_" + channel.upper() + "_" + str(time.time_ns())
        js = "reportResult(" + json.dumps(marker) + ");"
        return (
            _bridge_send_and_wait(
                js,
                timeout=2.0,
                channel=channel,
            )
            == marker
        )

    def _transport_health_snapshot(
        *,
        probe_command_path: bool,
    ) -> tuple[TransportHealth, TransportHealth]:
        http_up = _bridge_is_up()
        http_polling = http_up and _bridge_pt_connected()
        file_polling = _file_bridge.pt_alive()
        return (
            TransportHealth(
                transport=TransportName.HTTP,
                transport_up=http_up,
                polling=http_polling,
                command_path_responsive=(
                    _command_path_probe("http", http_polling)
                    if probe_command_path
                    else False
                ),
                command_probe_attempted=probe_command_path and http_polling,
            ),
            TransportHealth(
                transport=TransportName.FILE,
                transport_up=file_polling or _file_bridge.dir.exists(),
                polling=file_polling,
                command_path_responsive=(
                    _command_path_probe("file", file_polling)
                    if probe_command_path
                    else False
                ),
                command_probe_attempted=probe_command_path and file_polling,
            ),
        )

    def _operation_transport_selection(
        *,
        require_command_path: bool = False,
    ):
        """Selecciona una vez desde evidencia explícita del transporte.

        El fallback devuelto es sólo diagnóstico. Las tools mutantes fijan el
        transporte seleccionado durante toda la operación y nunca repiten una
        mutación ambigua por el fallback.
        """
        http_health, file_health = _transport_health_snapshot(
            probe_command_path=require_command_path,
        )
        return select_transport(http_health, file_health)

    def _pick_channel() -> str:
        """'http' | 'file' | '' según qué ejecutor esté disponible."""
        selected = _operation_transport_selection().selected
        return selected.value if selected is not None else ""

    def _channel_send(payload: str, channel: str | None = None) -> bool:
        """Envía por un canal; un canal explícito nunca se redirige."""
        ch = channel if channel is not None else _pick_channel()
        if ch == "http":
            status, _ = _http_post(f"{_BRIDGE_URL}/queue", payload)
            return status == 200
        if ch == "file":
            # `send` retira por sí solo los fire-and-forget ya contestados: sin
            # eso, un req cuyo borrado falló en el motor se reevalúa en cada
            # tick, y para un `configureIosDevice` eso es reaplicar la config.
            # Es mitigación, no exactly-once -- ver FileBridge.collect_completed.
            return _file_bridge.send(payload)
        return False

    def _bridge_send_and_wait(
        js_call: str,
        timeout: float = 10.0,
        channel: str | None = None,
    ) -> str | None:
        """Manda JS y espera el resultado, por el canal disponible.

        El js_call se envuelve en try/catch: un error no capturado se reporta como
        'PT_ERROR: ...' vía reportResult en vez de abrir un modal que mate el bridge.

        HTTP y archivo difieren en cómo llega reportResult, así que el envoltorio
        se arma distinto por canal:
        - HTTP: report_result_js define un reportResult que hace XHR a /result.
        - archivo: el Script Engine inyecta un reportResult local que captura el
          valor y lo escribe al res; acá se manda el js "crudo" con su try/catch.
        """
        ch = channel if channel is not None else _pick_channel()
        guarded = waited_guard(js_call)
        if ch == "http":
            return correlated_http_send_and_wait(
                guarded,
                timeout,
                base_url=_BRIDGE_URL,
                port=_BRIDGE_PORT,
                token=get_bridge_token(),
                owner=_bridge_instance,
                http_post=_http_post,
                http_get=_http_get,
            )
        if ch == "file":
            return _file_bridge.send_and_wait(guarded, timeout=timeout)
        return None

    def _bridge_dispatch_and_wait(
        js_call: str,
        timeout: float = 10.0,
        channel: str | None = None,
    ) -> BridgeDispatchOutcome:
        """Dispatch on one fixed channel without collapsing transport facts."""
        ch = channel if channel is not None else _pick_channel()
        guarded = waited_guard(js_call)
        if ch == "http":

            def status_only_post(
                url: str, body: str, post_timeout: float
            ) -> HttpPostOutcome:
                status, response = _http_post(url, body, post_timeout)
                return HttpPostOutcome(
                    status=status,
                    body=response,
                    phase=(
                        PostPhase.SENT if status is not None else PostPhase.UNDECIDABLE
                    ),
                )

            return correlated_http_dispatch(
                guarded,
                timeout,
                base_url=_BRIDGE_URL,
                port=_BRIDGE_PORT,
                token=get_bridge_token(),
                owner=_bridge_instance,
                http_connect_post=status_only_post,
                http_get=_http_get,
            )
        if ch == "file":
            return _file_bridge.dispatch_and_wait(guarded, timeout=timeout)
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.NOT_SUBMITTED,
            result=ResultFact.NOT_APPLICABLE,
            detail="transport_unavailable",
        )

    def _check_bridge() -> str | None:
        """Verifica que haya un canal a PT (HTTP o archivo). Mensaje de error o None.

        Los helpers del script engine (lwAddDevice, etc.) los define la extensión
        (installMcpHelpers en la V5), así que no hay nada que inyectar por canal.
        """
        ch = _pick_channel()
        if ch in ("http", "file"):
            return None
        return _unavailable_bridge()

    def _unavailable_bridge() -> str:
        """Bootstrap for a future call without changing this invocation's channel."""
        # Ningún canal vivo: arrancar el HTTP por si la ventana está por abrirse.
        _ensure_bridge()
        if _bridge_instance is not None and _bridge_instance.saw_recent_unauthorized:
            return _stale_client_message()
        return (
            "Packet Tracer no está conectado por ningún canal.\n"
            "Abrí la extensión MCP Control Center en PT (Extensions > MCP BUILDER). "
            "Con la ventana abierta usa HTTP; si la cerrás, el canal por archivo "
            "toma el relevo mientras PT siga abierto."
        )

    def _capability_preflight() -> BridgeReadinessPreflight:
        """Preflight E3.6: bootstrap, espera acotada y token antes de probes."""
        # Llegar a esta MCP tool prueba que el servidor está disponible. Se
        # reutiliza _ensure_bridge(), que también usa pt_bridge_status().
        return BridgeReadinessPreflight(
            mcp_server_ready=lambda: True,
            bridge_ready=lambda: _pick_channel() in ("http", "file"),
            bootstrap_bridge=_ensure_bridge,
            token_ready=has_persisted_bridge_token,
        )

    def _capability_discovery(
        operation_channel: str | None = None,
        packet_tracer_version: str | None = None,
    ) -> CapabilityDiscoveryService:
        """Composition root local: el adapter MCP no contiene probes ni parsers."""
        nonlocal capability_discovery_service
        if operation_channel is not None:
            catalog = EnterpriseCapabilityAdapter()
            runtime = PacketTracerBridgeProbeRuntime(
                lambda script, timeout: _bridge_send_and_wait(
                    script,
                    timeout=timeout,
                    channel=operation_channel,
                ),
                packet_tracer_version=packet_tracer_version,
                send=lambda payload: _channel_send(
                    payload,
                    channel=operation_channel,
                ),
                transport_channel=operation_channel,
            )
            return CapabilityDiscoveryService(
                runtime=runtime,
                snapshots=CapabilitySnapshotStore(),
                identity_for=catalog.identity_for,
                access_ports_for=catalog.access_ports_for,
            )
        if capability_discovery_service is None:
            catalog = EnterpriseCapabilityAdapter()
            runtime = PacketTracerBridgeProbeRuntime(
                _bridge_send_and_wait,
                send=_channel_send,
                transport_channel=_pick_channel,
            )
            capability_discovery_service = CapabilityDiscoveryService(
                runtime=runtime,
                snapshots=CapabilitySnapshotStore(),
                identity_for=catalog.identity_for,
                access_ports_for=catalog.access_ports_for,
            )
        return capability_discovery_service

    bridge = ToolChannel(
        check=_check_bridge,
        send_and_wait=_bridge_send_and_wait,
        select=_operation_transport_selection,
    )

    @mcp.tool()
    def pt_live_deploy(
        plan_json: str,
        command_delay: float = 0.0,
        packet_tracer_version: str = "",
        extension_version: str = "",
    ) -> str:
        """
        Envia comandos directamente a Packet Tracer en tiempo real.

        Requiere PT abierto con la extension MCP Control Center instalada. Con la
        ventana abierta se usa HTTP; si la cerras, el canal por archivo (Script
        Engine) toma el relevo. El bridge se inicia solo dentro del servidor MCP.

        Parámetros:
        - plan_json: JSON del plan (output de pt_plan_topology o pt_full_build)
        - command_delay: retardo entre LOTES en segundos (default 0.0).
          Los comandos ya no se envían de a uno: van en lotes que PT ejecuta en
          un solo runCode, donde cada uno lleva su propio try/catch. Medido
          contra PT 9.0, crear 10 dispositivos + enlaces + configurar IOS de
          corrido tarda ~100 ms y la config queda aplicada. Subilo solo si tu
          instalación se atraganta.
        - packet_tracer_version: versión exacta observada, necesaria para emitir
          un DeploymentManifest E9.5 verificable en planes enterprise v2.
        - extension_version: versión del Control Center si está disponible.
        """
        if command_delay < 0.0:
            command_delay = 0.0

        # Requiere un canal a PT (HTTP con ventana abierta, o archivo con el
        # Script Engine vivo). _check_bridge arranca el HTTP y aplica los patches
        # por el canal correcto.
        err = _check_bridge()
        if err:
            return err
        transport_selection = _operation_transport_selection(
            require_command_path=True,
        )
        if transport_selection.selected is None:
            return "[ERROR] No hay un transporte seleccionable para el despliegue."
        operation_channel = transport_selection.selected.value

        plan = TopologyPlan.model_validate_json(plan_json)
        if plan.hash_schema_version == "2":
            if not plan.physical_topology_hash:
                return (
                    "[ERROR] El plan declara physical-topology-v2 pero no contiene "
                    "physical_topology_hash; no se mutó Packet Tracer."
                )
            if not packet_tracer_version.strip():
                return (
                    "[ERROR] packet_tracer_version exacta es obligatoria para un "
                    "despliegue enterprise v2; no se mutó Packet Tracer."
                )

            physical_runtime = PacketTracerPhysicalTopologyRuntime(
                lambda script, timeout: _bridge_send_and_wait(
                    script,
                    timeout=timeout,
                    channel=operation_channel,
                ),
            )
            physical_result = EnterprisePhysicalTopologyDeployer(
                physical_runtime,
            ).deploy(
                plan,
                environment_fingerprint=EnvironmentFingerprint(
                    backend="packet_tracer",
                    backend_version=packet_tracer_version.strip(),
                    bridge_transport=operation_channel,
                    extension_version=extension_version.strip(),
                    runtime_mode="logical-workspace",
                ),
            )
            summary = physical_result.compact_summary()
            if physical_result.manifest is None:
                details = "; ".join(physical_result.errors)
                return (
                    "[ERROR] Despliegue físico enterprise v2 sin manifest verificable.\n"
                    f"  Status: {summary['status']}\n"
                    f"  Failure: {summary['failure_code']}\n"
                    f"  Dirty state: {summary['dirty_state']}"
                    + (f"\n  Details: {details}" if details else "")
                )

            try:
                manifest_path = DeploymentManifestStore().save_verified(
                    physical_result.manifest,
                )
            except ManifestPersistenceError as exc:
                return (
                    "[ERROR] El estado físico fue verificado, pero el "
                    "DeploymentManifest no pudo persistirse de forma segura; "
                    "E5-E9 permanecen bloqueados.\n"
                    f"  Details: {exc}"
                )
            manifest = physical_result.manifest.compact_summary()
            return (
                "[OK] Topología física enterprise v2 desplegada y observada.\n"
                f"  Transporte fijado: {operation_channel} (sin replay silencioso)\n"
                f"  DeploymentManifest: bindings={manifest['binding_count']}, "
                f"physical_hash={manifest['physical_topology_hash']}, "
                f"semantic_hash={manifest['semantic_hash']}\n"
                f"  Manifest path: {manifest_path}\n"
                f"  Dirty state: {summary['dirty_state']}\n"
                "  E5-E9 no fueron aplicados por esta operación física."
            )

        # Compatibility path for pre-E9.5 plans. It intentionally retains the
        # historical combined physical/configuration behavior, emits no manifest,
        # and must not be treated as the authoritative enterprise v2 path.
        script = generate_executable_script(plan)
        commands = [
            line.strip()
            for line in script.splitlines()
            if line.strip() and not line.strip().startswith("//")
        ]

        # Enviar por lotes: antes era un POST y un sleep(>=1s) POR COMANDO, así
        # que una topología de 40 comandos tardaba 40 segundos sin ninguna razón
        # técnica. Cada comando conserva su propio guard dentro del lote.
        sent = 0
        for i in range(0, len(commands), _DEPLOY_BATCH):
            chunk = commands[i : i + _DEPLOY_BATCH]
            payload = "\n".join(_js_guard(c) for c in chunk)
            if not _channel_send(payload, channel=operation_channel):
                return (
                    "[ERROR] Falló el envío por el transporte fijado "
                    f"'{operation_channel}'. No se reejecutó el lote por "
                    "otro canal porque su aplicación quedó ambigua."
                )
            sent += len(chunk)
            if command_delay:
                time.sleep(command_delay)

        dev_ok = 0
        dev_fail = []
        for dev in plan.devices:
            device_literal = json.dumps(dev.name)
            js = (
                "try {"
                "  var d = ipc.network().getDevice(" + device_literal + ");"
                "  reportResult(d ? 'OK' : 'MISSING');"
                "} catch(e) { reportResult('MISSING'); }"
            )
            r = _bridge_send_and_wait(
                js,
                timeout=5.0,
                channel=operation_channel,
            )
            if r == "OK":
                dev_ok += 1
            else:
                dev_fail.append(dev.name)

        def _verify_link(lnk):
            expectation = LinkExpectation(
                endpoint_a=LinkEndpoint(lnk.device_a, lnk.port_a),
                endpoint_b=LinkEndpoint(lnk.device_b, lnk.port_b),
            )
            return verify_exact_link_convergence(
                lambda script, timeout: _bridge_send_and_wait(
                    script,
                    timeout=timeout,
                    channel=operation_channel,
                ),
                expectation,
                timeout_seconds=4.0,
            )

        link_ok = 0
        link_fail = []
        link_fail_objs = []
        for lnk in plan.links:
            r = _verify_link(lnk)
            if r.verified:
                link_ok += 1
            else:
                link_fail.append(
                    f"{lnk.device_a}:{lnk.port_a} <-> "
                    f"{lnk.device_b}:{lnk.port_b} "
                    f"({r.observation.status.value}, attempts={r.attempts})"
                )
                link_fail_objs.append(lnk)

        # --- Reconcile (fix F16): re-encola los comandos de los items faltantes y re-verifica.
        # pt_live_deploy a veces dropea silenciosamente algunos dispositivos (típicamente
        # Laptop-PT). Reusamos los `commands` ya generados, filtrando los que referencian a
        # los dispositivos/enlaces fallidos (su nombre aparece entre comillas en lwAddDevice,
        # lwAddLink y configurePcIp/configureIosDevice).
        reconciled = {"devices": [], "links": []}
        if dev_fail or link_fail_objs:
            names = set(dev_fail)
            for lnk in link_fail_objs:
                names.add(lnk.device_a)
                names.add(lnk.device_b)
            retry_cmds = [c for c in commands if any(f'"{n}"' in c for n in names)]
            for cmd in retry_cmds:
                if not _channel_send(
                    _js_guard(cmd),
                    channel=operation_channel,
                ):
                    return (
                        "[ERROR] Falló el reconcile por el transporte fijado "
                        f"'{operation_channel}'. No se intentó otro canal."
                    )
                time.sleep(command_delay)

            # Re-verificar dispositivos fallidos
            still_missing_dev = []
            for name in dev_fail:
                device_literal = json.dumps(name)
                js = (
                    "try {"
                    "  var d = ipc.network().getDevice(" + device_literal + ");"
                    "  reportResult(d ? 'OK' : 'MISSING');"
                    "} catch(e) { reportResult('MISSING'); }"
                )
                if (
                    _bridge_send_and_wait(
                        js,
                        timeout=5.0,
                        channel=operation_channel,
                    )
                    == "OK"
                ):
                    dev_ok += 1
                    reconciled["devices"].append(name)
                else:
                    still_missing_dev.append(name)
            dev_fail = still_missing_dev

            # Re-verificar links fallidos
            still_failed_links = []
            for lnk in link_fail_objs:
                verification = _verify_link(lnk)
                if verification.verified:
                    link_ok += 1
                    reconciled["links"].append(f"{lnk.device_a}:{lnk.port_a}")
                else:
                    still_failed_links.append(
                        f"{lnk.device_a}:{lnk.port_a} <-> "
                        f"{lnk.device_b}:{lnk.port_b} "
                        f"({verification.observation.status.value}, "
                        f"attempts={verification.attempts})"
                    )
            link_fail = still_failed_links

        report = [
            (
                "[OK] Topología física desplegada y observada en Packet Tracer."
                if not dev_fail and not link_fail
                else "[ERROR] Despliegue físico incompleto; no se emitió manifest."
            ),
            f"  Transporte fijado: {operation_channel} (sin replay silencioso)",
            f"  Comandos enviados: {sent}",
            f"  Dispositivos: {dev_ok}/{len(plan.devices)} verificados",
        ]
        if reconciled["devices"] or reconciled["links"]:
            report.append(
                f"  [OK] Reconciliados: {len(reconciled['devices'])} dispositivo(s), "
                f"{len(reconciled['links'])} enlace(s) re-agregados tras drop."
            )
        if dev_fail:
            report.append(f"  FAILED devices: {', '.join(dev_fail)}")
        report.append(f"  Enlaces: {link_ok}/{len(plan.links)} verificados")
        if link_fail:
            report.append("  FAILED links:")
            for f in link_fail:
                report.append(f"    - {f}")

        if dev_fail or link_fail:
            return "\n".join(report)

        report.append(
            "  [ADVERTENCIA] Ruta legacy combinada E4/E5; no se fabricó "
            "DeploymentManifest y no es autoritativa para E9.5."
        )

        return "\n".join(report)

    def _stale_client_message() -> str:
        """Mensaje para cuando PT llega al bridge pero lo rechazamos por token.

        Sin esto, 'PT no está abierto' y 'PT está pero su extensión es vieja' se
        veían exactamente igual, y el síntoma era 'dejó de andar' sin causa.
        """
        return (
            "Packet Tracer IS reaching the bridge, but every request is being "
            "REJECTED (missing or invalid token).\n\n"
            "Why: this version requires an automatically-generated local token on "
            "every bridge request. The code running inside Packet Tracer was built "
            "by an older version and doesn't carry it. Nothing is wrong with your "
            "setup.\n\n"
            "Fix: install an MCP Control Center extension build V5.0 or later "
            "(source: EXTENSION/ in https://github.com/andres18113/cisco-muejeje)\n"
            "and reopen it. V5 reads the token from disk automatically — nothing "
            "to pair or paste. The token is stored on this machine and reused "
            "across restarts."
        )

    @mcp.tool()
    def pt_bridge_status() -> str:
        """
        Verifica por qué canal está conectado Packet Tracer.

        Hay dos: HTTP (cuando la ventana MCP Control Center está abierta) y
        archivo (cuando está cerrada pero PT sigue abierto con la extensión). Con
        cualquiera de los dos, el despliegue funciona.
        """
        identity = _bridge_identity()
        if identity == "foreign":
            return (
                f"Port {_BRIDGE_PORT} is occupied by a process that is NOT this "
                "MCP server's bridge (likely a leftover MCP server from an earlier "
                "session).\n"
                "Refusing to send commands to it — they would run in whatever is "
                "listening there.\n"
                "Kill that process (or restart the MCP server) and retry."
            )

        _ensure_bridge()
        http_health, file_health = _transport_health_snapshot(
            probe_command_path=True,
        )
        selection = select_transport(http_health, file_health)

        lines = ["PACKET TRACER TRANSPORT HEALTH"]
        for label, health in (("HTTP", http_health), ("FILE", file_health)):
            prefix = (
                "[OK]"
                if health.command_path_responsive
                else "[ADVERTENCIA]"
                if health.transport_up or health.polling
                else "[ERROR]"
            )
            lines.append(prefix + " " + label)
            lines.extend("  " + item for item in format_transport_health(health))

        selected = selection.selected.value if selection.selected else "none"
        fallback = selection.fallback.value if selection.fallback else "none"
        lines.extend(
            [
                "SELECTION",
                "  selected=" + selected,
                "  fallback=" + fallback,
                "  reason=" + selection.reason,
                "  operation_transport_pinned=true",
                "  silent_replay_allowed=false",
                "TOKEN",
                "  persisted=" + str(has_persisted_bridge_token()).lower(),
                "  ephemeral=" + str(token_is_ephemeral()).lower(),
            ]
        )

        # Cabeceras reales del webview de PT (incluye Origin: pt-sm:), sin
        # exponer token ni objetos internos completos.
        if _bridge_instance is not None and _bridge_instance._client_headers:
            lines.append("PT client headers: " + str(_bridge_instance._client_headers))
        if _bridge_instance is not None and _bridge_instance.saw_recent_unauthorized:
            lines.append("[ERROR] " + _stale_client_message())
        if token_was_rotated():
            lines.append(
                "[ADVERTENCIA] El token persistido faltaba o estaba corrupto y "
                "se regeneró; reabrí la extensión para que lo relea."
            )
        if token_is_ephemeral():
            lines.append(
                "[ADVERTENCIA] El token no se pudo persistir y cambia al reiniciar."
            )
        if selection.selected is None:
            lines.append(
                "[ERROR] Packet Tracer no tiene un command path responsive. "
                "Abrí MCP Control Center o esperá el heartbeat del file-bridge."
            )
        return "\n".join(lines)

    @mcp.tool()
    def pt_verify_connectivity(
        from_device: str,
        to_ip: str,
        count: int = 4,
        timeout_s: float = 30.0,
    ) -> str:
        """
        Ejecuta un ping REAL desde un dispositivo en PT y devuelve el resultado.

        A diferencia de las validaciones que solo se imprimen como "verificá a
        mano", esto corre `ping` en la consola del dispositivo y parsea la salida
        real: cuántos paquetes llegaron. Sirve para confirmar que una topología
        recién desplegada de verdad tiene conectividad.

        Funciona con hosts (PC/Server/Laptop, formato "Packets: Sent=..") y con
        dispositivos IOS (router/switch, formato "Success rate is N percent").

        Parametros:
        - from_device: nombre del dispositivo que origina el ping
        - to_ip: IP destino
        - count: reservado; PT usa su default por tipo (PC 4, IOS 5). Un flag
          "-n" rompería en IOS, así que por ahora no se fuerza.
        - timeout_s: tiempo máximo de espera (default 20s). Un ping FALLIDO tarda
          más que uno exitoso: cada paquete espera su propio timeout antes de
          declararse perdido (~13s medidos para 4 paquetes perdidos).
        """
        try:
            target_ip = normalize_ip(to_ip)
        except ValueError:
            return f"Destino IP inválido: {to_ip!r}. Indicá una dirección IPv4 o IPv6."

        err = _check_bridge()
        if err:
            return err

        # Este tool despachaba `enterCommand` por su cuenta y decidía por conteo
        # de marcadores de estadística en la consola. Eso no podía distinguir
        # `ping` de `ing`: contaba bloques nuevos sin verificar jamás qué comando
        # había recibido el terminal. Ahora usa la misma frontera que el resto,
        # que verifica el eco exacto y se niega a tipear sobre un pager activo.
        #
        # Un `ping IP` pelado funciona en ambos mundos: el PC manda 4 paquetes y
        # el IOS 5. Meter "-n N" rompería en IOS, así que se deja el default de
        # cada uno; `count` queda para uso futuro si se agrega selección por tipo.
        result = TypedPingExecutor(
            lambda script, timeout: _bridge_send_and_wait(script, timeout),
            timeout_seconds=timeout_s,
            measurement_attempts=3,
        ).ping(from_device, target_ip)

        if not result.fresh_output_observed:
            return (
                f"{from_device} → {target_ip}: sin resultado atribuible tras "
                f"{result.attempts} intento(s) ({result.failure_reason or 'sin evidencia fresca'}). "
                "El ping puede seguir corriendo; reintentá o subí timeout_s."
            )
        verdict = "CONECTIVIDAD OK" if result.reachable else "SIN CONECTIVIDAD"
        return f"{from_device} → {target_ip}: {verdict}\n{result.statistics}"

    register_live_project_tools(mcp, bridge)

    _TIMEOUT_MSG = TIMEOUT_MESSAGE
    _js_escape = js_escape


    # ------------------------------------------------------------------
    # QUERY / INTERACT with existing topology in PT
    # ------------------------------------------------------------------

    @mcp.tool()
    def pt_query_topology() -> str:
        """
        Query current devices in Packet Tracer.

        Returns name, model, and port/IP info for each device in the active topology.
        Requires bridge connected (use pt_bridge_status to verify).
        """
        err = _check_bridge()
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
        result = _bridge_send_and_wait(js, timeout=10.0)
        if result is None:
            return _TIMEOUT_MSG
        if result.startswith("ERROR:"):
            return f"PT error: {result}"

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

    @mcp.tool()
    def pt_export_topology() -> str:
        """
        Export a detailed snapshot of the full topology currently in Packet Tracer.

        Returns JSON with devices (name, model, x/y position, interfaces with IPs)
        and links (endpoints, ports, cable type). This gives a complete picture of
        what is deployed so the LLM can reason about the topology.
        """
        err = _check_bridge()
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
        result = _bridge_send_and_wait(js, timeout=15.0)
        if result is None:
            return _TIMEOUT_MSG
        if result.startswith("ERROR:"):
            return f"PT error: {result}"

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

    @mcp.tool()
    def pt_delete_device(device_name: str) -> str:
        """
        Delete a device from the active topology in Packet Tracer.

        Uses getLogicalWorkspace().removeDevice() and verifies the device is gone.

        Parameters:
        - device_name: exact device name (e.g. "R1", "PC3", "Laptop-WAN")
        """
        err = _check_bridge()
        if err:
            return err

        safe_name = _js_escape(device_name)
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
        result = _bridge_send_and_wait(js, timeout=8.0)
        if result is None:
            return f"No response from PT. Device '{device_name}' may not exist."
        if result.startswith("ERROR:"):
            return f"Error: {result[6:]}"
        return f"Device '{device_name}' deleted from the topology."

    @mcp.tool()
    def pt_rename_device(old_name: str, new_name: str) -> str:
        """
        Rename a device in the active Packet Tracer topology.

        Parameters:
        - old_name: current device name
        - new_name: new name to assign
        """
        err = _check_bridge()
        if err:
            return err

        safe_old = _js_escape(old_name)
        safe_new = _js_escape(new_name)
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
        result = _bridge_send_and_wait(js, timeout=8.0)
        if result is None:
            return "No response from PT."
        if result.startswith("ERROR:"):
            return f"Error: {result[6:]}"
        return f"Device renamed: '{old_name}' → '{new_name}'"

    @mcp.tool()
    def pt_move_device(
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
        err = _check_bridge()
        if err:
            return err
        selection = _operation_transport_selection(require_command_path=True)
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
        result = _bridge_send_and_wait(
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
            _bridge_send_and_wait(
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

    @mcp.tool()
    def pt_delete_link(device_name: str, interface_name: str) -> str:
        """
        Delete the link connected to a specific interface on a device in PT.

        Parameters:
        - device_name: device name (e.g. "R1")
        - interface_name: interface name (e.g. "GigabitEthernet0/0", "FastEthernet0/1")
        """
        err = _check_bridge()
        if err:
            return err

        safe_dev = _js_escape(device_name)
        safe_iface = _js_escape(interface_name)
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
        result = _bridge_send_and_wait(js, timeout=8.0)
        if result is None:
            return "No response from PT."
        if result.startswith("ERROR:"):
            return f"Error: {result[6:]}"
        return f"Link on {device_name}/{interface_name} deleted."

    # ------------------------------------------------------------------
    # VALIDATED BUILDERS — pt_add_device, pt_add_link (MEJORA-01)
    # ------------------------------------------------------------------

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

    @mcp.tool()
    def pt_add_device(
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

        err = _check_bridge()
        if err:
            return err

        safe_name = _js_escape(name.strip())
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
            f'  addDevice("{safe_name}", "{_js_escape(device_model.pt_type)}", {int(x)}, {int(y)});'
            "  var check = ipc.network().getDevice('" + safe_name + "');"
            "  if (check) {"
            "    reportResult('OK:' + check.getName() + '|' + check.getModel());"
            "  } else {"
            "    reportResult('ERROR:Device was not created (unknown reason)');"
            "  }"
            "} catch(e) { if (e !== 'dup') reportResult('ERROR:' + e); }"
        )
        result = _bridge_send_and_wait(js, timeout=10.0)
        if result is None:
            return _TIMEOUT_MSG
        if result.startswith("ERROR:DUPLICATE:"):
            return result[6:]
        if result.startswith("ERROR:"):
            return f"PT error: {result[6:]}"
        return f"Device '{name}' ({device_model.pt_type}) created at ({x}, {y})."

    @mcp.tool()
    def pt_add_link(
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

        err = _check_bridge()
        if err:
            return err
        selection = _operation_transport_selection(require_command_path=True)
        if selection.selected is None:
            return "[ERROR] No hay un transporte seleccionable para crear el enlace."
        operation_channel = selection.selected.value

        device1_literal = json.dumps(device1)
        port1_literal = json.dumps(port1)
        device2_literal = json.dumps(device2)
        port2_literal = json.dumps(port2)

        js = (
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
        pre_result = _bridge_send_and_wait(
            js,
            timeout=10.0,
            channel=operation_channel,
        )
        if pre_result is None:
            return _TIMEOUT_MSG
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
        link_result = _bridge_send_and_wait(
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
            lambda script, timeout: _bridge_send_and_wait(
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

    # ------------------------------------------------------------------
    # RAW JS EXECUTION
    # ------------------------------------------------------------------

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
        err = _check_bridge()
        if err:
            return err

        parts = [
            "var d=ipc.network().getDevice(" + json.dumps(device) + ");",
            'if(!d){reportResult(JSON.stringify({success:false,error:"device not found: '
            + _js_escape(device)
            + '"}));return;}',
            "var p=d.getPort(" + json.dumps(interface) + ");",
            'if(!p){reportResult(JSON.stringify({success:false,error:"port not found: '
            + _js_escape(interface)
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

        result = _bridge_send_and_wait(js, timeout=8.0)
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
        err = _check_bridge()
        if err:
            return err

        if wait_result:
            result = _bridge_send_and_wait(js_code, timeout=10.0)
            if result is None:
                return "Sin respuesta (timeout). Asegúrate de que el código llame a reportResult(...)."
            return result
        else:
            if _channel_send(_js_guard(js_code)):
                return "Comando enviado a PT."
            return "Error al enviar comando al bridge."

    # ------------------------------------------------------------------
    # MODULES — instalar módulos de expansión en dispositivos vivos
    # ------------------------------------------------------------------

    if public_surface is PublicMcpSurface.DEVELOPER_CAPABILITY_INVESTIGATION:
        mcp.add_tool(
            pt_send_raw,
            title="Developer capability investigation: raw Packet Tracer JS",
            description=(
                "Compatibility-only developer/capability-investigation tool. "
                "Executes arbitrary JavaScript and is not a normal enterprise "
                "operation or a typed mutation contract."
            ),
        )

    # ------------------------------------------------------------------
    # ACL — aplicar y eliminar Access Control Lists vía bridge
    # ------------------------------------------------------------------

    # JS que lee la topología activa y la devuelve como JSON estructurado.
    # Reemplaza al antiguo `queryTopology()` que NUNCA se definía/inyectaba (la llamada
    # siempre devolvía PT_ERROR → lista vacía → las pre-validaciones de compatibilidad de
    # módulos y de ACL/NAT contra PT quedaban silenciosamente deshabilitadas). JSON.stringify
    # está disponible en el Script Engine de PT (verificado en vivo). isPortUp()/getLink()
    # alimentan el health-check y el diff. Cada puerto se guarda con su nombre tal cual
    # (incluye subinterfaces "Gig0/0.10" si existen).
    _LIVE_DEVICES_JS = (
        "var net=ipc.network();var n=net.getDeviceCount();var arr=[];"
        "for(var i=0;i<n;i++){"
        "var d=net.getDeviceAt(i);var pc=d.getPortCount();var ports=[];"
        "for(var j=0;j<pc;j++){"
        "var p=d.getPortAt(j);var ip='';var mask='';var up=false;var linked=false;"
        "try{ip=p.getIpAddress()||'';}catch(pe){}"
        "try{mask=p.getSubnetMask()||'';}catch(pe){}"
        "try{up=(typeof p.isPortUp==='function')?p.isPortUp():false;}catch(pe){}"
        "try{linked=(p.getLink()!=null);}catch(pe){}"
        "ports.push({name:p.getName(),ip:ip,mask:mask,up:up,linked:linked});"
        "}"
        "arr.push({name:d.getName(),model:d.getModel(),ports:ports});"
        "}"
        "reportResult(JSON.stringify({devices:arr,links:net.getLinkCount()}));"
    )

    def _targeted_live_devices_js(device_names: Sequence[str]) -> str:
        """Build one target-filtered inventory read that detects ambiguity."""
        return targeted_inventory_js(device_names)

    def _live_devices(
        device_names: Sequence[str] = (),
        channel: str | None = None,
    ) -> list[dict]:
        """Lee la topología activa de PT como lista estructurada de dispositivos.

        Cada elemento: {name, model, ports:[{name, ip, mask, up, linked}]}.
        Fuente única de verdad para las pre-checks (compat módulos, ACL/NAT),
        pt_diff y pt_health_check. Devuelve [] si el bridge no responde o PT falla.
        """
        script = (
            _targeted_live_devices_js(device_names)
            if device_names
            else _LIVE_DEVICES_JS
        )
        result = _bridge_send_and_wait(script, timeout=10.0, channel=channel)
        return parse_inventory_devices(result)

    def _bridge_send_payload(js_call: str, channel: str | None = None) -> bool:
        """Envía un JS payload fire-and-forget por el canal disponible (HTTP o archivo)."""
        return _channel_send(_js_guard(js_call), channel)

    def _observe_service_environment(channel: str) -> EnvironmentFingerprint:
        """Read current backend provenance; never copy it from the manifest."""
        raw = _bridge_send_and_wait(
            SERVICE_ENVIRONMENT_JS,
            timeout=10.0,
            channel=channel,
        )
        return parse_service_environment(raw, channel=channel)

    classic = ClassicBridge(
        pick_channel=_pick_channel,
        query_inventory=_live_devices,
        send_payload=_bridge_send_payload,
        send_and_wait=_bridge_send_and_wait,
    )
    register_module_tools(mcp, classic, unavailable=_unavailable_bridge)

    # D-8 stays deferred: extracting the bridge session out of this closure
    # is a registry refactor of its own. S1 pays one import and one call,
    # and passes the SAME transport helpers the rest of the surface uses so
    # the product tool shares this session instead of opening a second one.
    register_service_tools(
        mcp,
        send_and_wait=_bridge_send_and_wait,
        dispatch_and_wait=_bridge_dispatch_and_wait,
        send_payload=_bridge_send_payload,
        query_inventory=_live_devices,
        pick_channel=_pick_channel,
        observe_environment=_observe_service_environment,
    )

    register_acl_tools(mcp, classic)
    register_nat_tools(mcp, classic)
    register_vlan_tools(mcp, classic)
    register_switch_security_tools(mcp, classic)
    register_hardening_tools(mcp, classic)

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
        err = _check_bridge()
        if err:
            return err
        live = _live_devices()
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
        err = _check_bridge()
        if err:
            return err
        live = _live_devices()
        result = health_check(live)
        result["summary"] = (
            "[OK] Topología saludable."
            if result["healthy"]
            else f"[ADVERTENCIA] {len(result['down_links'])} link(s) caído(s), "
            f"{len(result['duplicate_ips'])} IP(s) duplicada(s)."
        )
        return json.dumps(result, indent=2, ensure_ascii=False)

    # ------------------------------------------------------------------
    # AUDITORÍA DE SEGURIDAD — postura real leída de los dispositivos vivos
    # ------------------------------------------------------------------

    # Clasifica cada credencial por su prefijo y devuelve SOLO la etiqueta del
    # algoritmo. El hash nunca cruza el bridge: terminaría en el contexto del LLM
    # y en los logs del cliente MCP, y la etiqueta alcanza para auditar.
    # Verificado contra PT 9.0.0.0810: `enable secret`/`username X secret` dan
    # "$1$...", y `username X password` con service-password-encryption da hex
    # type-7 (reversible con decodificadores públicos).
    _AUDIT_ALGO_JS = (
        "function __algo(s){"
        "  if(!s) return null;"
        "  s = String(s);"
        "  if(s.indexOf('$1$')===0) return 'md5';"
        "  if(s.indexOf('$8$')===0) return 'pbkdf2';"
        "  if(s.indexOf('$9$')===0) return 'scrypt';"
        "  if(/^[0-9A-Fa-f]{4,}$/.test(s)) return 'type7';"
        "  return 'plaintext';"
        "}"
    )

    _SECURITY_AUDIT_JS = (
        "try {" + _AUDIT_ALGO_JS + "  var __net = ipc.network();"
        "  var __out = [];"
        "  var __n = __net.getDeviceCount();"
        "  for (var __i = 0; __i < __n; __i++) {"
        "    try {"
        "      var __d = __net.getDeviceAt(__i);"
        # Los hosts (PC/Server/Laptop) no exponen configuración IOS: llamar a
        # estos getters ahí lanza y abre un modal que congela el bridge.
        "      if (!__d || typeof __d.getEnableSecret !== 'function') continue;"
        "      var __users = [];"
        "      try {"
        "        var __uc = __d.getUserPassCount();"
        "        for (var __j = 0; __j < __uc; __j++) {"
        # getUserEntryAt lanza 'out of bound' en vez de devolver null, así que
        # cada lectura va con su propio guard.
        "          try {"
        "            var __u = String(__d.getUserEntryAt(__j));"
        "            __users.push({ name: __u, algo: __algo(__d.getUserPass(__u)) });"
        "          } catch (__ue) {}"
        "        }"
        "      } catch (__uce) {}"
        "      var __sec = __d.getEnableSecret();"
        "      var __pwd = __d.getEnablePassword();"
        "      __out.push({"
        "        name: __d.getName(),"
        "        model: (typeof __d.getModel === 'function') ? __d.getModel() : '',"
        "        hostname: (typeof __d.getHostName === 'function') ? __d.getHostName() : '',"
        "        enable_secret_set: !!__sec,"
        "        enable_secret_algo: __algo(__sec),"
        "        enable_password_set: !!__pwd,"
        "        service_password_encryption: (typeof __d.getServicePasswordEncryption === 'function')"
        "          ? !!__d.getServicePasswordEncryption() : false,"
        "        banner_set: (typeof __d.getBannerMotd === 'function')"
        "          ? !!__d.getBannerMotd() : false,"
        "        users: __users,"
        "        config_register: (typeof __d.getConfigRegister === 'function')"
        "          ? __d.getConfigRegister() : null"
        "      });"
        "    } catch (__pe) {}"
        "  }"
        "  reportResult(JSON.stringify({ devices: __out }));"
        "} catch (__e) { reportResult('ERROR:' + __e); }"
    )

    @mcp.tool()
    def pt_audit_security(device: str = "") -> str:
        """
        Audita la postura de seguridad REAL de los dispositivos vivos en PT.

        No lee el plan: lee la configuración efectiva de cada router/switch del
        canvas y reporta hallazgos con severidad (high/medium/low). Detecta
        `enable secret` ausente, credenciales guardadas de forma reversible
        (type 7), `service password-encryption` apagado, falta de usuarios
        locales, banner MOTD ausente y config-register en 0x2142 (que descarta
        la startup-config en el próximo reboot).

        Las contraseñas y hashes NUNCA salen del dispositivo: solo se transmite
        la etiqueta del algoritmo con que están guardadas.

        Los hosts (PC/Server/Laptop) se omiten: no tienen configuración IOS.

        Parámetros:
        - device: si se indica, audita solo ese dispositivo; vacío = todos.

        Ejemplo: auditar toda la topología:
          pt_audit_security()
        """
        err = _check_bridge()
        if err:
            return err

        raw = _bridge_send_and_wait(_SECURITY_AUDIT_JS, timeout=12.0)
        if raw is None:
            return _TIMEOUT_MSG
        if raw.startswith("ERROR:"):
            return f"PT error: {raw}"

        try:
            devices = json.loads(raw).get("devices", [])
        except Exception as exc:
            return f"Respuesta ilegible de PT: {exc}"

        wanted = device.strip()
        if wanted:
            devices = [d for d in devices if d.get("name") == wanted]
            if not devices:
                return (
                    f"'{wanted}' no existe en la topología activa o no tiene "
                    "configuración IOS (los PCs y servidores no la tienen). "
                    "Usá pt_query_topology para ver los nombres reales."
                )

        result = audit_security(devices)
        counts = result["counts"]
        if not devices:
            result["summary"] = (
                "No hay dispositivos con configuración IOS en el canvas."
            )
        elif result["secure"]:
            result["summary"] = (
                f"[OK] {result['devices_audited']} dispositivo(s) auditado(s), "
                f"sin hallazgos altos ni medios ({counts['low']} bajo(s))."
            )
        else:
            result["summary"] = (
                f"[ADVERTENCIA] {counts['high']} hallazgo(s) alto(s), {counts['medium']} medio(s), "
                f"{counts['low']} bajo(s) en {result['devices_audited']} dispositivo(s)."
            )
        return json.dumps(result, indent=2, ensure_ascii=False)

    # ------------------------------------------------------------------
    # INSPECCIÓN DE PUERTOS — estado físico y lógico leído del dispositivo
    # ------------------------------------------------------------------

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

    @mcp.tool()
    def pt_inspect_ports(device: str = "", only_linked: bool = False) -> str:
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
        err = _check_bridge()
        if err:
            return err

        raw = _bridge_send_and_wait(_inspect_ports_js(device), timeout=15.0)
        if raw is None:
            return _TIMEOUT_MSG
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

    # ------------------------------------------------------------------
    # VLANs — leídas del VlanManager del switch, no del plan
    # ------------------------------------------------------------------

    @mcp.tool()
    def pt_read_vlans(switch: str) -> str:
        """
        Lee la base de datos de VLANs REAL de un switch en PT.

        Devuelve cada VLAN con su número, nombre y si es una de las que trae PT
        de fábrica (1, 1002-1005). Sirve para confirmar que un pt_apply_vlan
        quedó aplicado, o para descubrir qué hay en una topología que no armaste.

        Parámetros:
        - switch: nombre del switch en PT.

        Ejemplo: pt_read_vlans(switch="SW1")
        """
        err = _check_bridge()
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

        raw = _bridge_send_and_wait(js, timeout=10.0)
        if raw is None:
            return _TIMEOUT_MSG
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

    # ------------------------------------------------------------------
    # E3.5 — capability discovery. Las tools son adaptadores compactos.
    # ------------------------------------------------------------------

    @mcp.tool()
    def pt_probe_capabilities(
        models: list[str] | None = None,
        categories: list[str] | None = None,
        capabilities: list[str] | None = None,
        probe_level: str = "physical",
        detail_level: str = "compact",
        force: bool = False,
        packet_tracer_version: str = "",
    ) -> str:
        """Descubre capacidades usando devices temporales aislados y auto-limpiados.

        Crea sólo dispositivos con prefijo `__MCP_PROBE_`, nunca modifica devices
        existentes ni guarda el `.pkt`. El nivel `logical` puede ser más lento y
        sólo ejecuta probes internos registrados; no acepta JavaScript o IOS del
        usuario. La evidencia queda acotada a la versión de PT indicada/detectada.
        """
        try:
            level = ProbeLevel(probe_level.casefold())
            detail = DetailLevel(detail_level.casefold())
        except ValueError:
            return "ERROR: probe_level debe ser discovery, physical o logical; detail_level compact, normal o debug."
        service = _capability_discovery()
        selected_models = list(models or [])
        if categories and not selected_models:
            categories_normalized = {category.casefold() for category in categories}
            selected_models = [
                model
                for model in ("PC-PT", "2911", "2960-24TT", "3560-24PS")
                if (
                    resolve_model(model)
                    and resolve_model(model).category.casefold()
                    in categories_normalized
                )
            ]
        unknown = set(capabilities or []) - set(service.known_capabilities)
        if unknown:
            return f"ERROR: capabilities no registradas: {', '.join(sorted(unknown))}."
        request = ProbeRequest(
            models=selected_models,
            categories=categories or [],
            capabilities=capabilities or [],
            probe_level=level,
            detail_level=detail,
            force=force,
            packet_tracer_version=packet_tracer_version.strip() or None,
        )

        def _run_on_pinned_transport():
            selection = _operation_transport_selection(require_command_path=True)
            if selection.selected is None:
                raise RuntimeError(
                    "No command path remained responsive when the probe operation started."
                )
            operation_channel = selection.selected.value
            operation_service = _capability_discovery(
                operation_channel=operation_channel,
                packet_tracer_version=request.packet_tracer_version,
            )
            return operation_service.run(request)

        try:
            readiness, executed = _capability_preflight().execute_if_ready(
                _run_on_pinned_transport
            )
        except RuntimeError as exc:
            return f"[ERROR] Probe no iniciado: {exc}"
        if not readiness.ready:
            if (
                _bridge_instance is not None
                and _bridge_instance.saw_recent_unauthorized
            ):
                return _stale_client_message()
            return readiness.render()
        snapshot, cached = executed
        payload = {"cached": cached, "summary": snapshot.compact_summary()}
        if detail is DetailLevel.NORMAL:
            payload["models"] = [
                item.model_dump(mode="json") for item in snapshot.session.devices
            ]
            payload["blocking_unknowns"] = snapshot.blocking_unknowns()
        elif detail is DetailLevel.DEBUG:
            payload["snapshot"] = snapshot.model_dump(mode="json")
        return json.dumps(payload, indent=2, ensure_ascii=False)

    @mcp.tool()
    def pt_capability_report(
        report: str = "summary",
        model: str = "",
        packet_tracer_version: str = "",
        detail_level: str = "compact",
    ) -> str:
        """Consulta evidencia E3.5 almacenada sin tocar Packet Tracer.

        `report` admite summary, model, unknown, readiness y catalog_gaps. Es una
        lectura del snapshot server-side; usarla antes de pedir probes adicionales.
        """
        try:
            detail = DetailLevel(detail_level.casefold())
        except ValueError:
            return "ERROR: detail_level debe ser compact, normal o debug."
        store = CapabilitySnapshotStore()
        snapshot = store.latest_runtime(packet_tracer_version.strip() or None)
        if snapshot is None:
            return json.dumps(
                {"summary": "No hay snapshots runtime para ese scope de versión."},
                ensure_ascii=False,
            )
        report_name = report.casefold()
        if report_name == "summary":
            payload = {
                "summary": snapshot.compact_summary(),
                "blocking_unknowns": snapshot.blocking_unknowns(),
            }
        elif report_name == "unknown":
            payload = {"blocking_unknowns": snapshot.blocking_unknowns()}
        elif report_name == "model":
            wanted = model.strip()
            payload = {
                "models": [
                    item.model_dump(mode="json")
                    for item in snapshot.session.devices
                    if not wanted
                    or wanted
                    in {
                        item.identity.canonical_id,
                        item.identity.runtime_id,
                        item.identity.display_name,
                    }
                ],
                "results": [
                    item.model_dump(mode="json")
                    for item in snapshot.session.results
                    if not wanted or item.model == wanted
                ],
            }
        elif report_name == "readiness":
            payload = (
                _capability_discovery()
                .readiness_report(snapshot)
                .model_dump(mode="json")
            )
        elif report_name == "catalog_gaps":
            payload = (
                _capability_discovery()
                .catalog_gap_report(
                    snapshot,
                    ALL_MODELS.keys(),
                )
                .model_dump(mode="json")
            )
        else:
            return "ERROR: report debe ser summary, model, unknown, readiness o catalog_gaps."
        if detail is DetailLevel.DEBUG:
            payload["snapshot_hash"] = snapshot.stable_hash()
        return json.dumps(payload, indent=2, ensure_ascii=False)

    # ------------------------------------------------------------------
    # ENCENDIDO / APAGADO de dispositivos
    # ------------------------------------------------------------------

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
        err = _check_bridge()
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

        raw = _bridge_send_and_wait(js, timeout=15.0)
        if raw is None:
            return _TIMEOUT_MSG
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

    register_simulation_tools(
        mcp,
        bridge,
        simulation_mode_js=simulation_mode_js,
        simulation_step_js=simulation_step_js,
        packet_trace_js=packet_trace_js,
    )
    register_canvas_tools(mcp, bridge)
    register_workspace_tools(mcp, bridge)

    # ------------------------------------------------------------------
    # NETFLOW — se configura por API nativa, no por CLI
    # ------------------------------------------------------------------

    @mcp.tool()
    def pt_apply_netflow(
        device: str,
        name: str,
        destination_ip: str = "",
        udp_port: int = 2055,
        version: int = 9,
        source_port: str = "",
        monitors: list[str] | None = None,
        remove: bool = False,
        dry_run: bool = False,
    ) -> str:
        """
        Configura un exportador NetFlow en un dispositivo de PT.

        A diferencia del resto de features avanzadas, NetFlow NO va por CLI: se
        configura directamente y se relee para verificar que quedó aplicado. Si
        el nombre ya existe, se reconfigura en vez de duplicarse.

        Parámetros:
        - device: router donde vive el exportador.
        - name: nombre del exportador (ej "COLLECTOR-1").
        - destination_ip: IP del colector. Sin esto el exportador queda inerte.
        - udp_port: puerto UDP del colector (default 2055).
        - version: 9 (templates, recomendada) o 5 (formato fijo).
        - source_port: interfaz de origen; vacío = la elige PT.
        - monitors: nombres de monitores a asociar.
        - remove: si True, borra el exportador `name` en vez de crearlo.
        - dry_run: si True, solo valida y devuelve el payload sin tocar PT.

        Ejemplo: exportar a un colector en 192.168.0.50:
          pt_apply_netflow(device="R1", name="COLLECTOR-1", destination_ip="192.168.0.50")
        """
        cfg = NetflowExporter(
            device=device,
            name=name,
            destination_ip=destination_ip.strip(),
            udp_port=udp_port,
            version=version,
            source_port=source_port.strip(),
            monitors=monitors or [],
        )

        res = validate_netflow(cfg)
        errors = list(res.errors)
        warnings = list(res.warnings)

        channel = _pick_channel()
        if channel in ("file", "http"):
            try:
                topo = validate_netflow_against_topology(
                    cfg, _live_devices(channel=channel)
                )
                errors.extend(topo.errors)
                warnings.extend(topo.warnings)
            except Exception:
                errors.append(
                    PlanError(
                        code=ErrorCode.VALIDATION_ERROR,
                        device=cfg.device,
                        message="Topology validation unavailable.",
                    )
                )

        dev = json.dumps(cfg.device)
        exporter = json.dumps(cfg.name)
        if remove:
            body = (
                f"    __m.removeNFExporter({exporter});"
                "    reportResult(JSON.stringify({ found: true, supported: true,"
                "      removed: true, exporters: __m.getNFExporterCount() }));"
            )
        else:
            sets = [f"      __e.setExporterVersion({int(cfg.version)});"]
            if cfg.destination_ip:
                sets.append(
                    f"      __e.setDestinationAddr({json.dumps(cfg.destination_ip)});"
                )
            sets.append(f"      __e.setDestinationUdpPort({int(cfg.udp_port)});")
            if cfg.source_port:
                sets.append(f"      __e.setSrcPort({json.dumps(cfg.source_port)});")
            for monitor in cfg.monitors:
                sets.append(f"      __e.addMonitor({json.dumps(monitor)});")
            body = (
                f"    var __e = __m.getNFExporterByName({exporter});"
                "    var __created = false;"
                f"    if (!__e) {{ __e = __m.createNFExporter({exporter}); __created = true; }}"
                f"    if (!__e) {{ reportResult(JSON.stringify({{ found: true, supported: true,"
                "      error: 'no se pudo crear el exportador' })); } else {"
                + "".join(sets)
                + "      reportResult(JSON.stringify({ found: true, supported: true,"
                "        created: __created, name: __e.getExporterName(),"
                "        version: __e.getExporterVersion(),"
                "        destination: String(__e.getDestinationAddr()),"
                "        udp_port: __e.getDestinationUdpPort(),"
                "        fully_configured: !!__e.isFullyConfigured(),"
                "        exporters: __m.getNFExporterCount() }));"
                "    }"
            )

        js = (
            "try {"
            f"  var __d = ipc.network().getDevice({dev});"
            "  if (!__d) { reportResult(JSON.stringify({ found: false })); }"
            "  else if (typeof __d.getNetflowExporterManager !== 'function') {"
            "    reportResult(JSON.stringify({ found: true, supported: false }));"
            "  } else {"
            "    var __m = __d.getNetflowExporterManager();" + body + "  }"
            "} catch (__e2) { reportResult('ERROR:' + __e2); }"
        )

        payload = {
            "valid": not errors,
            "errors": [e.to_dict() for e in errors],
            "warnings": [w.to_dict() for w in warnings],
            "js_payload": js,
            "dry_run": dry_run,
            "sent": False,
        }

        if errors:
            payload["summary"] = (
                f"[ERROR] NetFlow: {len(errors)} error(es); no se envió nada."
            )
            return json.dumps(payload, indent=2, ensure_ascii=False)
        if dry_run:
            payload["summary"] = (
                "[OK] NetFlow válido. Modo dry_run — NO se envió al bridge."
            )
            return json.dumps(payload, indent=2, ensure_ascii=False)

        if channel not in ("http", "file"):
            return (
                _check_bridge()
                or "Topology unavailable at validation time. No command sent."
            )
        raw = _bridge_send_and_wait(js, timeout=15.0, channel=channel)
        if raw is None:
            return _TIMEOUT_MSG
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
            return f"'{device}' no expone NetFlow (los switches y hosts de PT no lo tienen)."

        payload.update(data)
        payload["sent"] = True
        if remove:
            payload["summary"] = f"[OK] Exportador '{name}' eliminado de {device}."
        elif data.get("fully_configured"):
            payload["summary"] = (
                f"[OK] '{name}' {'creado' if data.get('created') else 'actualizado'} en {device} "
                f"→ {data.get('destination')}:{data.get('udp_port')} (v{data.get('version')})."
            )
        else:
            payload["summary"] = (
                f"[ADVERTENCIA] '{name}' existe en {device} pero PT lo reporta incompleto: "
                "sin destino no exporta flujos."
            )
        return json.dumps(payload, indent=2, ensure_ascii=False)

    # ------------------------------------------------------------------
    # QoS — SOLO LECTURA: la API de PT no permite crear class/policy-maps
    # ------------------------------------------------------------------

    @mcp.tool()
    def pt_read_qos(device: str) -> str:
        """
        Lee la configuración de QoS REAL de un dispositivo: class-maps y policy-maps.

        Solo lectura: QoS no se puede crear programáticamente en PT, así que para
        CONFIGURARLO no forma parte de la superficie enterprise. Esta tool solo
        verifica una politica que ya fue aplicada por un medio gobernado.

        Devuelve, por class-map, su tipo de match y su representación CLI; por
        policy-map, cuántas clases tiene y qué features usa (bandwidth, priority,
        shaping, fair-queue).

        Parámetros:
        - device: nombre del router en PT.

        Ejemplo: pt_read_qos(device="R1")
        """
        err = _check_bridge()
        if err:
            return err

        dev = json.dumps(device.strip())
        js = (
            "try {"
            f"  var __d = ipc.network().getDevice({dev});"
            "  if (!__d) { reportResult(JSON.stringify({ found: false })); }"
            "  else if (typeof __d.getClassMapManager !== 'function') {"
            "    reportResult(JSON.stringify({ found: true, supported: false }));"
            "  } else {"
            "    var __cm = __d.getClassMapManager();"
            "    var __pm = (typeof __d.getPolicyMapManager === 'function')"
            "      ? __d.getPolicyMapManager() : null;"
            "    var __cs = [], __ps = [];"
            "    var __cn = __cm.getClassMapCount();"
            "    for (var __i = 0; __i < __cn; __i++) {"
            "      try {"
            "        var __c = __cm.getClassMapAt(__i);"
            "        if (!__c) continue;"
            "        __cs.push({ name: __c.getMapName(), description: __c.getDescription(),"
            "          match: __c.getMatchTypeString(), statements: __c.getStatementCnt(),"
            "          is_default: !!__c.isClassDefault(), cli: __c.toString() });"
            "      } catch (__ce) {}"
            "    }"
            "    if (__pm) {"
            "      var __pn = __pm.getPolicyMapCount();"
            "      for (var __j = 0; __j < __pn; __j++) {"
            "        try {"
            "          var __p = __pm.getPolicyMapAt(__j);"
            "          if (!__p) continue;"
            "          __ps.push({ name: __p.getMapName(), classes: __p.getClassCnt(),"
            "            total_bandwidth: __p.getTotalBandwidth(),"
            "            bandwidth: !!__p.isBandwidthConfigured(),"
            "            priority: !!__p.isPriorityConfigured(),"
            "            shaping: !!__p.isShapeConfigured(),"
            "            fair_queue: !!__p.isFairQueueConfigured(),"
            "            cli: __p.toString(true) });"
            "        } catch (__pe) {}"
            "      }"
            "    }"
            "    reportResult(JSON.stringify({ found: true, supported: true,"
            "      class_maps: __cs, policy_maps: __ps }));"
            "  }"
            "} catch (__e) { reportResult('ERROR:' + __e); }"
        )

        raw = _bridge_send_and_wait(js, timeout=15.0)
        if raw is None:
            return _TIMEOUT_MSG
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
            return f"'{device}' no expone QoS (los hosts de PT no lo tienen)."

        cmaps = data.get("class_maps", [])
        pmaps = data.get("policy_maps", [])
        custom = [c for c in cmaps if not c.get("is_default")]
        data["summary"] = (
            f"{len(cmaps)} class-map(s) ({len(custom)} propia(s)), "
            f"{len(pmaps)} policy-map(s). QoS es de solo lectura por API: "
            "para configurarlo usá CLI IOS."
        )
        return json.dumps(data, indent=2, ensure_ascii=False)
