"""Pin one command path for a classic build or a verified physical deployment."""

from __future__ import annotations

import json
import time
from collections.abc import Callable

from mcp.server.fastmcp import FastMCP

from ...application.use_cases.deploy_enterprise_topology import (
    EnterprisePhysicalTopologyDeployer,
)
from ...domain.enterprise.models.deployment import EnvironmentFingerprint
from ...domain.models.plans import LinkPlan, TopologyPlan
from ...infrastructure.execution.packet_tracer_physical_runtime import (
    PacketTracerPhysicalTopologyRuntime,
)
from ...infrastructure.execution.product_channel import fire_and_forget_guard
from ...infrastructure.execution.topology_observation import (
    LinkConvergenceResult,
    LinkEndpoint,
    LinkExpectation,
    verify_exact_link_convergence,
)
from ...infrastructure.generator.ptbuilder_generator import generate_executable_script
from ...infrastructure.persistence.deployment_manifest_store import (
    DeploymentManifestStore,
    ManifestPersistenceError,
)
from .tool_channel import ToolChannel

# Bound the POST body while maintaining progress for large topologies.
_DEPLOY_BATCH = 50


def _deploy_enterprise(
    plan: TopologyPlan,
    request: Callable[[str, float], str | None],
    operation_channel: str,
    packet_tracer_version: str,
    extension_version: str,
) -> str:
    """Require a verified deployment manifest before reporting physical success."""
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

    physical_runtime = PacketTracerPhysicalTopologyRuntime(request)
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


def _device_present(name: str, request: Callable[[str, float], str | None]) -> bool:
    device_literal = json.dumps(name)
    js = (
        "try {"
        "  var d = ipc.network().getDevice(" + device_literal + ");"
        "  reportResult(d ? 'OK' : 'MISSING');"
        "} catch(e) { reportResult('MISSING'); }"
    )
    return request(js, 5.0) == "OK"


def _deploy_classic(
    plan: TopologyPlan,
    request: Callable[[str, float], str | None],
    submit: Callable[[str], bool],
    operation_channel: str,
    command_delay: float,
) -> str:
    """Run the original combined E4/E5 path for plans predating E9.5."""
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
        payload = "\n".join(fire_and_forget_guard(c) for c in chunk)
        if not submit(payload):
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
        if _device_present(dev.name, request):
            dev_ok += 1
        else:
            dev_fail.append(dev.name)

    def _verify_link(lnk: LinkPlan) -> LinkConvergenceResult:
        expectation = LinkExpectation(
            endpoint_a=LinkEndpoint(lnk.device_a, lnk.port_a),
            endpoint_b=LinkEndpoint(lnk.device_b, lnk.port_b),
        )
        return verify_exact_link_convergence(request, expectation, timeout_seconds=4.0)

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
    reconciled: dict[str, list[str]] = {"devices": [], "links": []}
    if dev_fail or link_fail_objs:
        names = set(dev_fail)
        for lnk in link_fail_objs:
            names.add(lnk.device_a)
            names.add(lnk.device_b)
        retry_cmds = [c for c in commands if any(f'"{n}"' in c for n in names)]
        for cmd in retry_cmds:
            if not submit(fire_and_forget_guard(cmd)):
                return (
                    "[ERROR] Falló el reconcile por el transporte fijado "
                    f"'{operation_channel}'. No se intentó otro canal."
                )
            time.sleep(command_delay)

        # Re-verificar dispositivos fallidos
        still_missing_dev = []
        for name in dev_fail:
            if _device_present(name, request):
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


def register_deployment_tools(
    mcp: FastMCP, bridge: ToolChannel, *, _channel_send: Callable[..., bool]
) -> Callable[[str], str]:
    """Share the registered live deployment entry point with full builds."""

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

        err = bridge.check()
        if err:
            return err
        transport_selection = bridge.select(
            require_command_path=True,
        )
        if transport_selection.selected is None:
            return "[ERROR] No hay un transporte seleccionable para el despliegue."
        operation_channel = transport_selection.selected.value

        def request(script: str, timeout: float) -> str | None:
            return bridge.send_and_wait(
                script, timeout=timeout, channel=operation_channel
            )

        def submit(payload: str) -> bool:
            return _channel_send(payload, channel=operation_channel)

        plan = TopologyPlan.model_validate_json(plan_json)
        if plan.hash_schema_version == "2":
            return _deploy_enterprise(
                plan,
                request,
                operation_channel,
                packet_tracer_version,
                extension_version,
            )
        return _deploy_classic(plan, request, submit, operation_channel, command_delay)

    return pt_live_deploy
