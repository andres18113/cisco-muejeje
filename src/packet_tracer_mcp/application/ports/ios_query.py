"""Registered IOS query identities and the evidence one read returns.

The terminal adapter and the qualification use cases share these values. The
IOS text of each query, its dispatch and its paging stay with the adapter. The
projections only read captured output, and none of them proves a device state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum, StrEnum

#: The dispatch classification of a result nobody attributed yet: there was no
#: readable echo. The adapter classifies dispatches and owns the other values.
DISPATCH_ECHO_UNOBSERVABLE = "echo_unobservable"


class NamedStrEnum(StrEnum):
    """Preserve legacy stringification for typed string enums."""

    def __str__(self) -> str:
        """Render the same member name as the former ``str, Enum`` classes."""
        return Enum.__str__(self)


class OperationalQueryId(NamedStrEnum):
    """Registered read-only IOS query identities."""

    SHOW_IP_INTERFACE_BRIEF = "show_ip_interface_brief"
    SHOW_INTERFACES_TRUNK = "show_interfaces_trunk"
    SHOW_EPHONE = "show_ephone"
    SHOW_ACCESS_LISTS = "show_access_lists"
    SHOW_IP_INTERFACE = "show_ip_interface"
    #: The same per-interface command, read only as the SP-2 relay helper
    #: readback. It is a separate identity because only this reader walks the
    #: pager; first-page readers of `SHOW_IP_INTERFACE` keep their behavior.
    SHOW_IP_INTERFACE_HELPER = "show_ip_interface_helper"
    SHOW_CONTROLLERS_SERIAL = "show_controllers_serial"
    SHOW_INTERFACE = "show_interface"
    SHOW_IP_NAT_TRANSLATIONS = "show_ip_nat_translations"
    SHOW_IP_NAT_STATISTICS = "show_ip_nat_statistics"
    SHOW_PORT_SECURITY_INTERFACE = "show_port_security_interface"
    SHOW_IP_DHCP_SNOOPING = "show_ip_dhcp_snooping"
    SHOW_IP_DHCP_BINDING = "show_ip_dhcp_binding"
    SHOW_IP_DHCP_POOL = "show_ip_dhcp_pool"
    SHOW_IP_DHCP_SERVER_STATISTICS_INTERFACE = (
        "show_ip_dhcp_server_statistics_interface"
    )
    SHOW_IP_ARP_INSPECTION = "show_ip_arp_inspection"
    SHOW_SPANNING_TREE = "show_spanning_tree"
    SHOW_ETHERCHANNEL_SUMMARY = "show_etherchannel_summary"
    SHOW_IP_OSPF_NEIGHBOR = "show_ip_ospf_neighbor"
    SHOW_IP_ROUTE_OSPF = "show_ip_route_ospf"
    SHOW_IP_EIGRP_NEIGHBORS = "show_ip_eigrp_neighbors"
    SHOW_IP_ROUTE_EIGRP = "show_ip_route_eigrp"
    SHOW_IP_PROTOCOLS = "show_ip_protocols"
    SHOW_IP_ROUTE_RIP = "show_ip_route_rip"
    #: The unfiltered IPv4 routing table: connected, local, static and any
    #: dynamic rows, read once per device per routed readiness round.
    #: Its pager is NOT qualified: until a LIVE capture measures how this
    #: build pages the table, a paged reading is incomplete and fails closed.
    SHOW_IP_ROUTE = "show_ip_route"
    SHOW_INTERFACES_SWITCHPORT = "show_interfaces_switchport"
    SHOW_TELEPHONY_SERVICE = "show_telephony_service"


class IosQualificationQueryId(NamedStrEnum):
    """Closed developer candidates that are not product read-backs yet.

    A member may be exercised only by :meth:`ControlledIosExecutor.qualify`.
    Callers cannot provide IOS text, and normal ``execute`` deliberately
    rejects this enum. Promotion requires a fresh, complete, uniquely
    attributed live capture first.
    """

    SHOW_IP_DHCP_POOL = "qualification_show_ip_dhcp_pool"
    # POE-1. La unica evidencia de entrega PoE autorizada hoy es la observacion
    # visual del telefono, que necesita un humano mirando la pantalla y no
    # escala a un puerto mas. Del lado del switch queda este candidato, y entra
    # por aca -- no por `_COMMANDS` -- porque todavia no hay una sola captura
    # viva que diga que imprime este build. PT contesta un comando que no
    # entiende con texto que igual se parsea, asi que registrarlo como read-back
    # de producto antes de medirlo seria afirmar una forma adivinada.
    SHOW_POWER_INLINE = "qualification_show_power_inline"
    #: Raw evidence for a run whose clients hold leases but get no answer (E23).
    #: No capture has measured its output, so nothing parses it.
    SHOW_ARP = "qualification_show_arp"


class PagerContinuation(NamedStrEnum):
    """Que le paso al pager durante UNA lectura registrada, no a la consulta."""

    # No hubo pager: la salida entro en una sola pagina.
    NOT_ENCOUNTERED = "not_encountered"
    # Hubo pager y esta consulta registrada no tiene continuacion cualificada.
    # Es el comportamiento por defecto y significa truncado.
    NOT_QUALIFIED = "not_qualified"
    # Hubo pager, se recorrio completo y la lectura cerro en un prompt.
    COMPLETED = "completed"
    # Se intento la continuacion cualificada y una cota la corto. Truncado.
    FAILED = "failed"


class DeviceIdentityProvenance(NamedStrEnum):
    """Quien produjo la salida, separado de a quien se le pidio.

    `NOT_OBSERVED` es el default y no afirma nada. `AMBIGUOUS` es distinto de
    no observar: mas de un device del runtime pudo haber producido la misma
    evidencia, asi que atribuirla a uno seria elegir. `MISMATCHED` es el caso
    que esta clasificacion existe para no dejar pasar -- la sesion que ejecuto
    pertenece a OTRO device, y entonces ninguna consulta puede certificar al
    pedido.
    """

    NOT_OBSERVED = "not_observed"
    CONFIRMED_UNIQUE = "confirmed_unique"
    AMBIGUOUS = "ambiguous"
    MISMATCHED = "mismatched"


class DeviceIdentityEvidence(NamedStrEnum):
    """Por que via se atribuyo la sesion. Ninguna usa el nombre pedido.

    Cada ejecutor declara la UNICA autoridad que acepta, y ninguno cae en otra
    cuando la suya no esta disponible.

    `DISPATCH_TRANSCRIPT_DELTA` es la del ping tipado. El despacho toma una
    huella de cada terminal enumerada justo antes de `enterCommand`, y la
    sesion pertenece al unico device cuya salida posterior a su propia huella
    contiene el comando. Un gemelo con la misma historia no cambio durante el
    despacho, asi que no compite.

    `TERMINAL_OBJECT_IDENTITY` y `SESSION_TRANSCRIPT_CONTINUITY` siguen siendo la
    de las consultas IOS registradas. La continuidad no distingue dos
    transcripciones con el mismo contexto seguido del mismo comando: Router3 la
    falso en vivo para el ping (runs b1cdfee y 759807), y por eso el ping ya no
    la acepta.
    """

    NONE = "none"
    DISPATCH_TRANSCRIPT_DELTA = "dispatch_transcript_delta"
    TERMINAL_OBJECT_IDENTITY = "terminal_object_identity"
    SESSION_TRANSCRIPT_CONTINUITY = "session_transcript_continuity"


class IosSessionState(NamedStrEnum):
    """State of a selected IOS terminal session."""

    WAITING_FOR_BOOT = "waiting_for_boot"
    BOOT_COMPLETE = "boot_complete"
    SETUP_DIALOG = "setup_dialog"
    SETUP_RESPONSE_SENT = "setup_response_sent"
    PRESS_RETURN = "press_return"
    RETURN_SENT = "return_sent"
    EXEC_PROMPT_READY = "exec_prompt_ready"
    TIMEOUT = "timeout"
    FAILED = "failed"


@dataclass(frozen=True)
class IosCommandResult:
    """One registered IOS query result and its provenance."""

    device_name: str
    query_id: OperationalQueryId | IosQualificationQueryId
    executed: bool
    output: str = ""
    failure_reason: str = ""
    duration_ms: int = 0
    session_state: IosSessionState = IosSessionState.FAILED
    fresh_output_observed: bool = False
    window_strategy: str = "none"
    truncated_by_pager: bool = False
    # COMPLETA es una dimension propia, separada de EJECUTADA y de FRESCA. Para
    # una sola pagina significa lo mismo que ya significaba en todo consumidor
    # actual: la ventana del comando no traia marcador de pager. Para una
    # lectura paginada significa algo mas fuerte -- se recorrio el pager entero
    # y la salida cerro en un prompt. Por defecto False: incompleta.
    output_complete: bool = False
    pager_pages_captured: int = 1
    pager_continuation: str = PagerContinuation.NOT_ENCOUNTERED.value
    # Identidad de lo despachado, separada del resultado de la consulta. Un
    # comando corrompido NO es una consulta rechazada: IOS nunca recibió lo
    # que se pidió, así que rechazarlo no dice nada sobre la consulta.
    dispatch_classification: str = DISPATCH_ECHO_UNOBSERVABLE
    echo_observed: str = ""
    expected_prompt: str = ""
    dispatch_attempts: int = 1
    # Procedencia de la EJECUCION, no del pedido. `device_name` sigue siendo a
    # quien se le pidio; `observed_device_name` sale de enumerar la red y
    # quedarse con el unico device que puede haber producido esta sesion. Los
    # defaults no afirman nada: sin atribucion, la identidad de la fuente sigue
    # siendo inobservable.
    observed_device_name: str = ""
    device_identity_provenance: str = DeviceIdentityProvenance.NOT_OBSERVED.value
    device_identity_evidence: str = DeviceIdentityEvidence.NONE.value


def normalize_terminal_output(value: str) -> str:
    """Normalize line endings and terminal control bytes for parsing."""
    return (
        re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", value)
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )


# Syslog de IOS: `%FACILITY-severidad-MNEMONICO:`. Un `no shutdown` correcto
# devuelve `%LINK-5-CHANGED: ...`, y leer ese `%` como error daria por
# rechazado un comando que si se aplico.
_IOS_SYSLOG = re.compile(r"(?m)^\s*%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:")


def is_ios_syslog(line: str) -> bool:
    """`%FACILITY-severidad-MNEMONICO:` es ruido asincrono, no una respuesta.

    Expuesto porque un consumidor que decide si ALGO respondio necesita la misma
    definicion que usa el clasificador de rechazos. Reimplementarla mas debil
    fue un defecto real: un `%LINEPROTO-5-UPDOWN` contado como respuesta
    convierte dos silencios en una equivalencia.
    """
    return bool(_IOS_SYSLOG.match(line))


# Rechazos de IOS. No todos dicen "% Invalid input": medido en PT 9.0.1.0858,
# `duplex half` sobre un Gigabit en autonegociacion responde
# "%Duplex cannot be set to half when speed autonegotiation subset contains
# 1Gbps", que es un rechazo con otra forma. Clasificar por "% Invalid" habria
# dado ese comando por aceptado.
def ios_rejection_reason(value: str) -> str | None:
    """Devuelve el texto del rechazo, o None si IOS no rechazo nada.

    Solo distingue rechazo de no-rechazo. Que un comando no sea rechazado no
    prueba que haya surtido efecto: eso se decide releyendo, no leyendo el eco.
    """
    for line in normalize_terminal_output(value).splitlines():
        if not line.lstrip().startswith("%"):
            continue
        if _IOS_SYSLOG.match(line):
            continue
        stripped = line.strip()
        if stripped != "%":
            return stripped
    return None
