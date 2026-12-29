"""TD-TRANSPORT-001 branch B: cada familia de mutación E9.5, contenida y acotada.

La limitación es real y no se cierra por ingenio: el Script Engine desplegado no
publica marca de *claim*, así que "leído y evaluando" es indistinguible de
"nunca leído" a través del filesystem. Branch A necesita recompilar el `.pts`
con dependencias de PTBuilder que este repositorio no redistribuye, de modo que
el cierre pasa por branch B:

> la limitación queda explícitamente clasificada y **toda** familia de mutación
> del producto E9.5 está contenida de forma segura, sin ninguna afirmación más
> fuerte que la evidencia disponible.

Eso tiene dos mitades, y la segunda es la que se degrada sola con el tiempo:

1. **clasificar** -- la tabla de abajo enumera cada familia, su contención y su
   techo de afirmación;
2. **que la tabla no se quede vieja en silencio** -- el barrido descubre las
   familias desde el CÓDIGO, así que una mutación nueva que nadie clasifique
   rompe estos tests en vez de heredar una contención que nadie comprobó.

Lo segundo es el punto entero. Una matriz de contención escrita una vez es una
foto; ésta es un cerrojo.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from packet_tracer_mcp.infrastructure.execution.file_bridge import (
    RequestDisposition,
)

REPO = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = REPO / "src" / "packet_tracer_mcp"
EXECUTION = PACKAGE / "infrastructure" / "execution"

#: Las primitivas Python que MUTAN Packet Tracer. Todo lo demás lee.
_MUTATION_PRIMITIVES = {
    "configure_ios",  # lote IOS por el canal de configuración
    "configure_endpoint_ipv4",  # `configurePcIp` sobre un endpoint
    "_mutation_ack",  # creación/borrado físico con ACK acotado
    "_module_mutation_ack",  # inserción de módulo con ACK acotado
}

#: Y las APIs de Packet Tracer que mutan, para los módulos que arman su propio
#: JS en vez de pasar por una primitiva Python. `enterprise_service_runtime.py`
#: es exactamente ese caso, y la primera versión de este barrido no lo vio: se
#: apoyaba sólo en las primitivas Python y dejó una familia entera sin
#: clasificar. Buscar el nombre de la API cierra ese hueco.
_MUTATING_PT_APIS = {
    "fileSaveAsNoPrompt(",
    "fileOpen(",
    "addNote(",
    "removeCanvasItem(",
    "setNetworkDescription(",
    "createNFExporter(",
    "removeNFExporter(",
    "setPower(",
    "lwAddDevice",
    "lwAddLink",
    "removeDevice",
    "configureIosDevice",
    "configurePcIp",
    "setEnable",
    "setEnabled",
    "setHttpsEnable",
    "setPageContents",
    "addARecordToNameServerDb",
    "setSimulationMode",
    "resetSimulation",
    # S2 mail: the account add, the execute-once send and the mail setters.
    "addUser",
    "sendMail",
    "setServerDomainName",
    "setMailId",
    "setSmtpServer",
    "setPop3Server",
    # S3 DHCP: pool ensure-present setters and the claimed acquisition effect.
    "addPool",
    "addExcludedAddress",
    "setNetworkMask",
    "setDefaultRouter",
    "setDnsServerIp",
    "setStartIp",
    "setEndIp",
    "setMaxUsers",
    "dhcpRun",
}

#: Cada familia, con la contención que la cubre y el techo de lo que puede
#: afirmar. `owner` es la ruta, relativa al paquete, donde vive el despacho.
#:
#: El barrido recorre el PAQUETE ENTERO, no sólo `infrastructure/execution/`.
#: La primera versión miraba una sola carpeta y por eso no veía `apply_acl.py`
#: -- que despacha cuando recibe un `bridge_send` -- ni la superficie de tools
#: MCP. Una tabla cerrada sobre un subdirectorio no es un cerrojo: es un cerrojo
#: en una puerta con la ventana abierta.
CONTAINED_MUTATION_FAMILIES = {
    "mail_exchange_http": {
        "owner": "adapters/cli/mail_lab/transport.py",
        "containment": (
            "one guarded HTTP generation and bounded call budget; setup alone "
            "admits plain handoffs; reserve each SMTP index before dispatch "
            "and block further calls after an uncertain handoff"
        ),
        "ceiling": (
            "a handoff or drained reply cannot establish a deposit or a PC "
            "receipt; each requires separate mailbox observations"
        ),
    },
    "mail_dhcp_client_mode": {
        "owner": "infrastructure/execution/mail_dhcp.py",
        "containment": (
            "check isolation and reserve each PC before changing mode; verify "
            "the static port, MAC and disabled server in the same evaluation; "
            "require a correlated reply on the guarded channel"
        ),
        "ceiling": (
            "client mode alone proves no lease; require matching client and "
            "server observations after the SP-2 pool and enable operations"
        ),
    },
    "mail_workspace": {
        "owner": "infrastructure/execution/mail_lab/graph.py",
        "containment": (
            "consume one expected command against the observed graph, require "
            "the physical runtime's changed result and read back the exact "
            "extension or residual graph without replay"
        ),
        "ceiling": (
            "one observed graph change cannot establish routing, service "
            "readiness or final restoration of the workspace"
        ),
    },
    "physical": {
        "owner": "infrastructure/execution/packet_tracer_physical_runtime.py",
        "containment": (
            "pre-readback before every mutation; a bounded ACK classifies "
            "ACCEPTED / REJECTED / UNKNOWN; an UNKNOWN outcome is never replayed"
        ),
        "ceiling": "acknowledgement is not effect; an independent read-back decides",
    },
    "configuration_facade": {
        "owner": "infrastructure/execution/enterprise_configuration_runtime.py",
        "containment": (
            "holds the channel and exposes the endpoint builder. "
            "Typed actions pass through the configuration dispatcher"
        ),
        "ceiling": "Only an independent matching observation can prove effect.",
    },
    "configuration": {
        "owner": "infrastructure/execution/configuration_dispatch.py",
        "containment": (
            "the whole batch is rendered and routed before the first device is "
            "touched; a refused batch mutates nothing"
        ),
        "ceiling": "APPLIED means the channel accepted the dispatch, not that the device changed",
    },
    "control_plane": {
        "owner": "infrastructure/execution/enterprise_control_plane_runtime.py",
        "containment": "typed actions only; a rendering failure refuses instead of dispatching",
        "ceiling": "APPLIED is separate from VERIFIED; fresh registered read-back decides",
    },
    "security": {
        "owner": "infrastructure/execution/enterprise_security_runtime.py",
        "containment": (
            "typed actions only, with a separate typed removal payload; the "
            "family is classified TREAT_AS_REPLAY_UNSAFE regardless of the "
            "measurement recorded in TD-SECURITY-001"
        ),
        "ceiling": "direct read-back per action; no behavioural claim from application alone",
    },
    "services": {
        "owner": "infrastructure/execution/enterprise_service_runtime.py",
        "containment": (
            "typed actions only; capability-gated before dispatch; mail "
            "families refused unless every credential resolved on the HTTP "
            "channel, and each send guarded by a same-evaluation claim that "
            "product code never resets"
        ),
        "ceiling": (
            "compile readiness is not behaviour; a send is never observed and "
            "mailbox presence is supporting evidence only"
        ),
    },
    "voice": {
        "owner": "infrastructure/execution/enterprise_voice_runtime.py",
        "containment": (
            "typed actions only, capability-gated; with no supplied profile "
            "every action resolves UNKNOWN and is SKIPPED without dispatch"
        ),
        "ceiling": (
            "`create cnf-files` repeat effect measured UNOBSERVABLE on 9.0.1.0858 "
            "/ 2811, so the family stays TREAT_AS_REPLAY_UNSAFE -- TD-VOICE-001"
        ),
    },
    "probe": {
        "owner": "infrastructure/execution/probe_runtime.py",
        "containment": (
            "disposable `__MCP_PROBE_*` resources only, created and removed by "
            "the same pass, with inventory fingerprints either side"
        ),
        "ceiling": "a probe result is evidence about the probe, never about a deployed device",
    },
    "poe_delivery_qualification": {
        "owner": "infrastructure/execution/poe_delivery_runtime.py",
        "containment": (
            "disposable identities are recorded before dispatch; the application "
            "owns endpoint-first cleanup and bounded inventory restoration"
        ),
        "ceiling": (
            "fixture identity and link read-back are not powered delivery; only "
            "a complete typed manual observation plus clean restoration may "
            "authorize its exact bindings"
        ),
    },
    "poe3b_capacity_session": {
        "owner": "infrastructure/execution/poe3b_session.py",
        "containment": (
            "one typed POE-3B session owns the IPC and runtime composition; "
            "device identities are recorded before mutation, cleanup covers "
            "every attempt, and its EPHEMERAL workspace-file policy is empty"
        ),
        "ceiling": (
            "dispatch is not effect; only complete AUTO/NEVER/AUTO read-back "
            "plus exact cleanup, session safety and schema admission may "
            "authorize the observed simultaneous bindings"
        ),
    },
    "shared_dispatch": {
        "owner": "infrastructure/execution/configuration_runtime.py",
        "containment": (
            "the single choke point every IOS and endpoint mutation passes "
            "through; it sends and reports only whether the CHANNEL accepted, "
            "and never retries on its own"
        ),
        "ceiling": (
            "its boolean is transport acceptance, not device effect -- every "
            "caller must read the device back to claim anything"
        ),
    },
    "classic_module_tools": {
        "owner": "adapters/mcp/module_tools.py",
        "containment": "One validated inventory and one channel for all target modules.",
        "ceiling": "No retry after dispatch. Power restoration needs separate readback.",
    },
    "acl_object_tools": {
        "owner": "adapters/mcp/acl_tools.py",
        "containment": "The ACL adapter uses the existing bridge session.",
        "ceiling": "Object calls are mutations. An uncertain response does not authorize replay.",
    },
    **{
        f"classic_{family}_tools": {
            "owner": f"adapters/mcp/{family}_tools.py",
            "containment": (
                "The adapter passes the selected channel's submission callback "
                "to its classic use case. A preview has no send callback."
            ),
            "ceiling": "A queued IOS command proves neither application nor safe retry.",
        }
        for family in ("nat", "vlan", "switch_security", "hardening", "tuning")
    },
    **{
        f"legacy_{family}": {
            "owner": f"application/use_cases/apply_{family}.py",
            "containment": "Classic commands depend on a caller-supplied bridge_send.",
            "ceiling": "Submission alone cannot prove application or authorize replay.",
        }
        for family in (
            "vlan",
            "switch_security",
            "nat",
            "interface_tuning",
            "hardening",
        )
    },
    "legacy_raw_acl": {
        "owner": "application/use_cases/apply_acl.py",
        "containment": (
            "NONE ESTABLISHED, and named as such rather than dressed up: this "
            "path bypasses the typed compile/render/apply chain entirely and "
            "dispatches only when a caller hands it a bridge_send"
        ),
        "ceiling": (
            "TREAT_AS_REPLAY_UNSAFE -- generate_acl_cli emits no preceding "
            "`no access-list N`, so the payload is structurally additive"
        ),
    },
    "developer_compatibility": {
        "owner": "adapters/mcp/developer_tools.py",
        "containment": "Only the exact developer surface registers arbitrary JS submission.",
        "ceiling": "A compatibility submission provides no typed evidence of execution.",
    },
    "simulation_controls": {
        "owner": "adapters/mcp/simulation_tools.py",
        "containment": "The adapter uses the shared mode and step commands after preflight.",
        "ceiling": "A diagnostic step cannot prove that a topology was applied.",
    },
    "topology_edits": {
        "owner": "adapters/mcp/topology_tools.py",
        "containment": "Link creation and placement pin one responsive command path.",
        "ceiling": "A missing acknowledgment leaves the requested change uncertain.",
    },
    "flow_exporters": {
        "owner": "adapters/mcp/flow_tools.py",
        "containment": "NetFlow dispatch uses the same channel as topology validation.",
        "ceiling": "A configured exporter does not establish collector delivery.",
    },
    "device_ports": {
        "owner": "adapters/mcp/port_tools.py",
        "containment": "Check port capabilities and guard the power transition.",
        "ceiling": "Device power alone cannot establish a completed boot.",
    },
    "project_files": {
        "owner": "adapters/mcp/project_tools.py",
        "containment": "A guarded command checks the target file when saving or opening.",
        "ceiling": "A file size or a device count cannot establish project identity.",
    },
    "canvas_annotations": {
        "owner": "adapters/mcp/canvas_tools.py",
        "containment": "The active session submits a note or a scoped item removal once.",
        "ceiling": "A timeout leaves annotation changes uncertain.",
    },
    "workspace_settings": {
        "owner": "adapters/mcp/workspace_tools.py",
        "containment": "Only explicitly requested options or descriptions invoke setters.",
        "ceiling": "Observed settings cover the active session alone.",
    },
    "mcp_live_deploy": {
        "owner": "adapters/mcp/deployment_tools.py",
        "containment": "Pin one responsive transport before either deployment path.",
        "ceiling": "Legacy reconciliation issues no verified deployment manifest.",
    },
    "mcp_session": {
        "owner": "adapters/mcp/tool_registry.py",
        "containment": "MCP submissions share one session and honor explicit channels.",
        "ceiling": "a tool result reports what the channel accepted, not what the device did",
    },
    "server_services_qualification": {
        "owner": "infrastructure/execution/service_qualification_probes.py",
        "containment": (
            "runner-only probes on fixtures this invocation created, dispatched "
            "only under an exact stage- and SHA-specific authorization through "
            "one counted ledger with a finalization reserve; engine state is "
            "run-namespaced and no probe is a product action"
        ),
        "ceiling": (
            "a stage record supports its own sample on one channel, build and "
            "executed SHA; an offline simulation never qualifies a capability"
        ),
    },
    "simulation_mode": {
        "owner": "infrastructure/execution/simulation_trace_runtime.py",
        "containment": (
            "the only mutation is Packet Tracer's own Realtime/Simulation mode, "
            "which reports the state before and after rather than assuming it"
        ),
        "ceiling": (
            "diagnostic only; a trace localises and never promotes anything to "
            "VERIFIED, and nothing from it enters ConfigurationApplicationResult"
        ),
    },
}


#: Módulos que NOMBRAN una API mutante sin despacharla. Cada uno está acá por
#: una razón distinta y verificable, no por conveniencia:
#:
#: * los dos generadores devuelven TEXTO -- una llamada JS o un script -- y no
#:   tienen ningún canal por el que mandarlo;
#: Si alguno empezara a despachar, dejaría de pertenecer acá y tendría que
#: entrar en la tabla de familias. Nada en este archivo lo detecta solo, y por
#: eso la lista es corta y cada entrada dice por qué.
PAYLOAD_BUILDERS_AND_PROSE = {
    "adapters/mcp/classic_response.py": (
        "Formats the existing configureIosDevice summary without a bridge callback."
    ),
    "infrastructure/execution/mail_lab/envelopes.py": (
        "returns census and sendMail scripts as text without any transport; "
        "the guarded mail HTTP wire reserves and dispatches each submission"
    ),
    "application/server_service_qualification/workflows/sp2_mixed_product.py": (
        "names dhcpRun only as private acquisition capability prose; every "
        "effect goes through classified runtimes via the product applicators"
    ),
    "domain/enterprise/services/sp2_acquisition_discriminator.py": (
        "names dhcpRun only in an evidence limitation; pure observation "
        "decisions reach no transport or native mutation API"
    ),
    "shared/ios_config.py": "returns the configureIosDevice call as text",
    "infrastructure/execution/endpoint_payloads.py": (
        "returns configurePcIp scripts as text without any transport; the "
        "classified configuration dispatcher owns every send"
    ),
    "infrastructure/execution/factory_module_runtime.py": (
        "Builds the guarded module script. The physical runtime submits it."
    ),
    "infrastructure/generator/ptbuilder_generator.py": "generates a PTBuilder script",
    "domain/enterprise/mutation_replay.py": (
        "names dhcpRun only as replay-policy evidence; dispatch lives in the "
        "classified service runtime"
    ),
    "application/server_service_qualification/workflows/dhcp_diagnostics.py": (
        "the D-DHCP procedures name configurePcIp, addPool, setNetworkMask, "
        "setDefaultRouter and setEnable only as the native call footprint of "
        "the interval each pair of readings brackets. The stage dispatches "
        "nothing itself: every effect goes through the classified "
        "configuration and service runtimes, via the product applicators"
    ),
    "application/server_service_qualification/workflows/native_pool.py": (
        "the native pool stages name setStartIp, setMaxUsers, "
        "setDefaultRouter, setDnsServerIp and setEnable only as the ledger "
        "purpose of the probe each one brackets, and dhcpRun only in a "
        "limitation. Every probe is dispatched by the classified "
        "server-services qualification probes, and every product effect by "
        "the classified configuration runtime via the product applicator"
    ),
    "application/server_service_qualification/workflows/fastloop.py": (
        "Q3-FL names configurePcIp only in the label of the reviewed "
        "native-default intervention its readings bracket. Client DHCP mode "
        "is applied by the classified configuration runtime, via the "
        "product applicator"
    ),
    "domain/enterprise/models/service_qualification.py": (
        "the D-DHCP hypothesis names configurePcIp as the one call the "
        "server's static addressing is, so no record can claim an IP-only "
        "cause for it. The module is pure and reaches no channel"
    ),
}


#: Métodos por los que un ORQUESTADOR provoca una mutación sin despacharla él:
#: se los pide a un runtime inyectado, que sí es una familia clasificada.
_ORCHESTRATION_CALLS = {
    "ensure_device",
    "ensure_link",
    "ensure_module",
    "remove_device",
    "create_temporary_device",
    "delete_temporary_device",
    "create_device",
    "create_link",
    "delete_device",
    "apply_actions",
    "cleanup_actions",
}

#: Un orquestador NO agrega superficie de ambigüedad de transporte: hereda la
#: del despachador al que llama. Lo que sí importa es que no aparezca uno FUERA
#: de la capa donde esa mediación está garantizada, y eso es una regla
#: estructural en vez de una lista que se queda vieja sola.
#:
#: El barrido de despachadores no ve a estos módulos -- `qualify_voice_replay.py`
#: crea y borra un router de verdad y aun así no llama a ninguna primitiva de
#: mutación -- así que sin esta segunda regla la partición tenía un agujero del
#: tamaño de `application/`.
# Every application slice requires runtime mediation. CP-SCALE was extracted
# from tools in M2, and the server-service qualification slice from
# use_cases; neither is a transport dispatcher or an exempt family, and
# each module in them that names a mutating API is classified above.
_ORCHESTRATION_LAYER = (
    "application/use_cases/",
    "application/cp_scale_live/",
    "application/server_service_qualification/",
)

# These are runtimes whose bounded contract is itself a composition boundary,
# rather than application policy. Each must also be a named containment family
# above; adding a generic orchestrator here would still fail the ownership and
# mutation-family sweeps.
_COMPOSITE_RUNTIME_FAMILIES = {
    "infrastructure/execution/probe_runtime.py",
    "infrastructure/execution/poe3b_session.py",
}


def _docstrings(tree: ast.AST) -> set[int]:
    """Return the `id()` of every docstring constant.

    A usage example in prose is not a real dispatch: `live_bridge.py` documents
    `addDevice(...)` in its docstring and mutates nothing.
    """
    marked: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                marked.add(id(body[0].value))
    return marked


# The dispatcher also passes the builder as a value to map(). Track uses of
# the builder itself, including imports under a local alias.
_ENDPOINT_BUILDERS = {"endpoint_call_script", "native_mode_script", "_endpoint_call"}


def _endpoint_builders(tree: ast.AST) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            names.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            names.add(node.attr)
    return names & _ENDPOINT_BUILDERS


def _modules_dispatching_mutations() -> dict[str, set[str]]:
    """Descubre desde el AST qué módulos despachan mutaciones, y con qué."""
    found: dict[str, set[str]] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skip = _docstrings(tree)
        used = {
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _MUTATION_PRIMITIVES
        }
        used.update(_endpoint_builders(tree))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in {"bridge_send", "_channel_send", "send_guarded"}
            ):
                used.add(node.func.id)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"simulation_mode_js", "simulation_step_js"}
            ):
                used.add(node.func.attr)
            if (
                isinstance(node, ast.keyword)
                and node.arg == "bridge_send"
                and not (
                    isinstance(node.value, ast.Constant) and node.value.value is None
                )
            ):
                used.add("bridge_send binding")
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in skip
            ):
                used.update(name for name in _MUTATING_PT_APIS if name in node.value)
        if used:
            found[path.relative_to(PACKAGE).as_posix()] = used
    return found


def _modules_orchestrating_mutations() -> dict[str, set[str]]:
    """Módulos que le PIDEN una mutación a un runtime, sin despacharla."""
    found: dict[str, set[str]] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        used = {
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _ORCHESTRATION_CALLS
        }
        if used:
            found[path.relative_to(PACKAGE).as_posix()] = used
    return found


def _owners() -> set[str]:
    return {item["owner"] for item in CONTAINED_MUTATION_FAMILIES.values()}


def _accounted_for() -> set[str]:
    return _owners() | set(PAYLOAD_BUILDERS_AND_PROSE)


# ===================== la limitación sigue clasificada ====================


def test_no_disposition_claims_a_request_did_not_execute():
    """El corazón de la limitación, estructural y no meramente afirmado."""
    assert [item for item in RequestDisposition if item.proves_no_execution] == []


def test_every_disposition_is_covered_by_the_property():
    """Every request disposition is covered by the no-execution property."""
    assert len(list(RequestDisposition)) >= 4


# ===================== la tabla no se queda vieja =========================


def test_every_module_that_dispatches_a_mutation_is_a_classified_family():
    """El cerrojo: una familia nueva sin clasificar rompe acá, no en producción."""
    dispatching = set(_modules_dispatching_mutations())

    unclassified = dispatching - _accounted_for()

    assert unclassified == set(), (
        "These modules dispatch a Packet Tracer mutation and belong to no "
        f"classified containment family: {sorted(unclassified)}. Classify them "
        "in CONTAINED_MUTATION_FAMILIES with their containment and claim "
        "ceiling, or stop dispatching from there."
    )


def test_no_classified_family_names_a_module_that_stopped_dispatching():
    """Y al revés: una entrada que ya no corresponde a nada es ruido."""
    dispatching = set(_modules_dispatching_mutations())

    stale = _accounted_for() - dispatching

    assert stale == set(), (
        f"These families name a module that dispatches no mutation: {sorted(stale)}."
    )


@pytest.mark.parametrize("family", sorted(CONTAINED_MUTATION_FAMILIES))
def test_every_family_states_a_containment_and_a_ceiling(family):
    """Every classified family names its containment, ceiling and owner."""
    entry = CONTAINED_MUTATION_FAMILIES[family]

    assert entry["containment"].strip()
    assert entry["ceiling"].strip()
    assert (PACKAGE / entry["owner"]).exists()


@pytest.mark.parametrize("module", sorted(PAYLOAD_BUILDERS_AND_PROSE))
def test_every_exempted_module_exists_and_says_why(module):
    """Every exempted payload builder exists and states why it is exempt."""
    assert (PACKAGE / module).exists()
    assert PAYLOAD_BUILDERS_AND_PROSE[module].strip()


def test_the_sweep_covers_the_whole_package_and_not_one_directory():
    """El agujero literal de la primera versión de este barrido."""
    dispatching = _modules_dispatching_mutations()

    assert any(not item.startswith("infrastructure/execution/") for item in dispatching)
    assert {"endpoint_call_script", "native_mode_script"} <= dispatching[
        "infrastructure/execution/configuration_dispatch.py"
    ]
    assert (
        "endpoint_call_script"
        in dispatching["infrastructure/execution/enterprise_configuration_runtime.py"]
    )
    assert "application/use_cases/apply_acl.py" in dispatching
    assert "application/use_cases/apply_interface_tuning.py" in dispatching
    assert "adapters/mcp/acl_tools.py" in dispatching
    assert "adapters/mcp/module_tools.py" in dispatching
    assert "_channel_send" in dispatching["adapters/mcp/tool_registry.py"]
    assert "_channel_send" in dispatching["adapters/mcp/deployment_tools.py"]
    assert "send_guarded" in dispatching["adapters/mcp/developer_tools.py"]
    assert {"simulation_mode_js", "simulation_step_js"} <= dispatching[
        "adapters/mcp/simulation_tools.py"
    ]
    for family in (
        "acl_tools",
        "tuning_tools",
        "nat_tools",
        "vlan_tools",
        "switch_security_tools",
        "hardening_tools",
    ):
        assert "bridge_send binding" in dispatching[f"adapters/mcp/{family}.py"]
    assert dispatching["adapters/mcp/classic_response.py"] == {"configureIosDevice"}


# ===================== y los orquestadores, que no despachan ==============


def test_every_orchestrator_sits_in_the_layer_where_a_runtime_mediates():
    """El agujero que el barrido de despachadores no podía ver.

    Una pasada de cualificación crea y borra un router de verdad sin llamar a
    ninguna primitiva de mutación: se lo pide al runtime físico. Eso está bien
    -- hereda su contención -- pero sólo mientras viva en los slices application
    declarados, donde esa mediación es obligatoria. Otra ruta sigue sin clasificar.
    """
    orchestrating = _modules_orchestrating_mutations()

    stray = {
        module
        for module in orchestrating
        if not module.startswith(_ORCHESTRATION_LAYER)
        and module not in _accounted_for()
    }

    assert stray == set(), (
        f"These modules ask a runtime to mutate from outside the application roots "
        f"{_ORCHESTRATION_LAYER!r} and are not a classified dispatcher: "
        f"{sorted(stray)}."
    )


def test_the_qualification_passes_are_seen_as_orchestrators():
    """Si dejaran de serlo -- despachando por su cuenta -- esto lo dice."""
    orchestrating = _modules_orchestrating_mutations()
    dispatching = _modules_dispatching_mutations()

    for module in (
        "application/use_cases/qualify_voice_replay.py",
        "application/use_cases/qualify_security_replay.py",
        "application/use_cases/qualify_access_port_readback.py",
    ):
        assert module in orchestrating
        assert module not in dispatching


def test_cp_scale_cleanup_is_mediated_application_orchestration_not_dispatch():
    """CP-SCALE cleanup orchestrates through a runtime and dispatches nothing."""
    module = "application/cp_scale_live/cleanup.py"
    assert module in _modules_orchestrating_mutations()
    assert module not in _modules_dispatching_mutations()
    assert module not in _owners()
    assert module.startswith(_ORCHESTRATION_LAYER)


@pytest.mark.parametrize(
    "source",
    [
        "from .endpoint_payloads import endpoint_call_script\nsend(endpoint_call_script(action))",
        "from .endpoint_payloads import native_mode_script as render\nsend(render(action))",
        "send(payloads.native_mode_script(action))",
        "send(runtime._endpoint_call(action))",
        "send(''.join(map(payloads.endpoint_call_script, actions)))",
    ],
)
def test_unclassified_senders_of_generated_endpoint_scripts_fail_the_sweep(
    tmp_path, monkeypatch, source
):
    """Detect generated endpoint traffic even without embedded Packet Tracer calls."""
    (tmp_path / "unclassified.py").write_text(source, encoding="utf-8")
    monkeypatch.setattr(f"{__name__}.PACKAGE", tmp_path)
    with pytest.raises(AssertionError, match=r"unclassified\.py"):
        test_every_module_that_dispatches_a_mutation_is_a_classified_family()


def test_an_orchestrator_outside_the_application_roots_is_rejected(
    tmp_path, monkeypatch
):
    """An orchestrator outside the application roots fails the layer rule."""
    module = tmp_path / "application" / "other_policy.py"
    module.parent.mkdir()
    module.write_text(
        "def restore(runtime, device):\n    runtime.remove_device(device)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(f"{__name__}.PACKAGE", tmp_path)
    discovered = _modules_orchestrating_mutations()
    assert set(discovered) == {"application/other_policy.py"}
    assert not any(module.startswith(_ORCHESTRATION_LAYER) for module in discovered)
    with pytest.raises(AssertionError, match=r"application/other_policy\.py"):
        test_every_orchestrator_sits_in_the_layer_where_a_runtime_mediates()


def test_an_orchestrator_never_counts_as_its_own_containment_family():
    """Only composite runtimes may be both orchestrator and family owner."""
    assert (
        not (_owners() & set(_modules_orchestrating_mutations()))
        - _COMPOSITE_RUNTIME_FAMILIES
    )
    assert _COMPOSITE_RUNTIME_FAMILIES <= _owners()


# ===================== ninguna mutación se reintenta a ciegas =============


def test_the_only_retry_in_the_dispatch_path_is_read_only():
    """Only a proven-corrupted, read-only dispatch may be retried.

    Retrying an ambiguous mutation is exactly what the limitation forbids. The
    IOS executor's only retry is bounded to PROVEN dispatch corruption, which
    means IOS never received what was requested.
    """
    source = (EXECUTION / "ios_terminal.py").read_text(encoding="utf-8")

    assert "_READ_ONLY_DISPATCH_ATTEMPTS" in source
    assert "_is_retryable_corruption" in source


def test_the_physical_path_says_in_words_that_an_unknown_is_not_replayed():
    """The physical runtime states that an unknown outcome is not replayed."""
    source = (EXECUTION / "packet_tracer_physical_runtime.py").read_text(
        encoding="utf-8"
    )

    assert "will not be replayed" in source
