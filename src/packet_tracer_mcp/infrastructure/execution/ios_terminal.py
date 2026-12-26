"""Consultas IOS registradas y lectura operacional sobre TerminalLine."""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum, StrEnum
from math import isfinite
from time import monotonic, sleep
from typing import Any

from ...domain.enterprise.models.discovery import DeviceInitializationResult
from ...domain.enterprise.models.routed_forwarding import (
    ObservedRoute,
    RouteTableReading,
)
from .command_dispatch import (
    PAGER_GUARD_JS as _PAGER_GUARD_JS,
)
from .command_dispatch import (
    DispatchClassification,
    classify_echo,
    drop_pager_prompt,
    fresh_command_window,
    has_active_pager,
    is_command_corrupted,
    rendered_terminal_text,
    terminal_has_command_content,
    terminal_is_idle,
)
from .device_lifecycle import IosBootWaiter, StateConvergenceWaiter


class _NamedStrEnum(StrEnum):
    """Preserve legacy stringification for typed string enums."""

    def __str__(self) -> str:
        """Render the same member name as the former ``str, Enum`` classes."""
        return Enum.__str__(self)


class OperationalQueryId(_NamedStrEnum):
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


class IosQualificationQueryId(_NamedStrEnum):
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


class TrunkQueryClassification(_NamedStrEnum):
    """Classification of a registered trunk query."""

    SUPPORTED_WITH_ROWS = "supported_with_rows"
    SUPPORTED_EMPTY = "supported_empty"
    INVALID_COMMAND = "invalid_command"
    UNIMPLEMENTED = "unimplemented"
    QUERY_TIMEOUT = "query_timeout"
    PARSER_UNAVAILABLE = "parser_unavailable"


class StpQueryClassification(_NamedStrEnum):
    """Classification of a registered spanning-tree query."""

    SUPPORTED_WITH_INSTANCES = "supported_with_instances"
    SUPPORTED_EMPTY = "supported_empty"
    INVALID_COMMAND = "invalid_command"
    UNIMPLEMENTED = "unimplemented"
    QUERY_TIMEOUT = "query_timeout"
    PARSER_UNAVAILABLE = "parser_unavailable"


class EtherChannelQueryClassification(_NamedStrEnum):
    """Classification of a registered EtherChannel query."""

    SUPPORTED_WITH_GROUPS = "supported_with_groups"
    QUERY_TIMEOUT = "query_timeout"
    PARSER_UNAVAILABLE = "parser_unavailable"


class OspfQueryClassification(_NamedStrEnum):
    """Classification of a registered OSPF query."""

    SUPPORTED_WITH_ROWS = "supported_with_rows"
    QUERY_TIMEOUT = "query_timeout"
    PARSER_UNAVAILABLE = "parser_unavailable"


class EigrpQueryClassification(_NamedStrEnum):
    """Classification of a registered EIGRP query."""

    SUPPORTED_WITH_ROWS = "supported_with_rows"
    SUPPORTED_EMPTY = "supported_empty"
    PROCESS_MISMATCH = "process_mismatch"
    QUERY_TIMEOUT = "query_timeout"
    PARSER_UNAVAILABLE = "parser_unavailable"


class PagerContinuation(_NamedStrEnum):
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


class DeviceIdentityProvenance(_NamedStrEnum):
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


class DeviceIdentityEvidence(_NamedStrEnum):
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


REGISTERED_QUERY_ATTRIBUTION_EVIDENCE = frozenset(
    {
        DeviceIdentityEvidence.TERMINAL_OBJECT_IDENTITY,
        DeviceIdentityEvidence.SESSION_TRANSCRIPT_CONTINUITY,
    }
)
DISPATCH_DELTA_ATTRIBUTION_EVIDENCE = frozenset(
    {
        DeviceIdentityEvidence.DISPATCH_TRANSCRIPT_DELTA,
    }
)


class DeviceIdentityRefusal(_NamedStrEnum):
    """Por que la atribucion no pudo ni intentarse.

    Es distinto de no encontrar dueno: sin la huella del despacho no hay con que
    separar la salida nueva de la historia, y un `not_observed` sin causa
    ocultaria que el defecto esta en el despacho y no en la red.
    """

    NONE = "none"
    DISPATCH_SNAPSHOT_UNAVAILABLE = "dispatch_snapshot_unavailable"


class IosSessionState(_NamedStrEnum):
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


_COMMANDS = {
    OperationalQueryId.SHOW_IP_INTERFACE_BRIEF: "show ip interface brief",
    OperationalQueryId.SHOW_INTERFACES_TRUNK: "show interfaces trunk",
    OperationalQueryId.SHOW_EPHONE: "show ephone",
    OperationalQueryId.SHOW_ACCESS_LISTS: "show access-lists",
    OperationalQueryId.SHOW_IP_NAT_TRANSLATIONS: "show ip nat translations",
    OperationalQueryId.SHOW_IP_NAT_STATISTICS: "show ip nat statistics",
    OperationalQueryId.SHOW_IP_DHCP_SNOOPING: "show ip dhcp snooping",
    OperationalQueryId.SHOW_IP_DHCP_BINDING: "show ip dhcp binding",
    OperationalQueryId.SHOW_IP_DHCP_POOL: "show ip dhcp pool",
    OperationalQueryId.SHOW_IP_ARP_INSPECTION: "show ip arp inspection",
    OperationalQueryId.SHOW_SPANNING_TREE: "show spanning-tree",
    OperationalQueryId.SHOW_ETHERCHANNEL_SUMMARY: "show etherchannel summary",
    OperationalQueryId.SHOW_IP_OSPF_NEIGHBOR: "show ip ospf neighbor",
    OperationalQueryId.SHOW_IP_ROUTE_OSPF: "show ip route ospf",
    OperationalQueryId.SHOW_IP_EIGRP_NEIGHBORS: "show ip eigrp neighbors",
    OperationalQueryId.SHOW_IP_ROUTE_EIGRP: "show ip route eigrp",
    # Observado en EXEC de usuario durante R2-0; no requiere `enable`.
    OperationalQueryId.SHOW_IP_PROTOCOLS: "show ip protocols",
    OperationalQueryId.SHOW_IP_ROUTE_RIP: "show ip route rip",
    OperationalQueryId.SHOW_IP_ROUTE: "show ip route",
    OperationalQueryId.SHOW_TELEPHONY_SERVICE: "show telephony-service",
}
_INTERFACE_COMMANDS = {
    OperationalQueryId.SHOW_IP_INTERFACE: "show ip interface {interface}",
    OperationalQueryId.SHOW_IP_INTERFACE_HELPER: "show ip interface {interface}",
    # DCE/DTE y reloj sólo son observables por el controlador de la serial.
    OperationalQueryId.SHOW_CONTROLLERS_SERIAL: "show controllers {interface}",
    OperationalQueryId.SHOW_INTERFACE: "show interfaces {interface}",
    OperationalQueryId.SHOW_PORT_SECURITY_INTERFACE: "show port-security interface {interface}",
    # Acotada a UNA interfaz a proposito: el modo switchport y la VLAN de
    # acceso son propiedades del puerto, y la forma global de esta consulta
    # pagina en cuanto el switch tiene mas de un punado de puertos.
    OperationalQueryId.SHOW_INTERFACES_SWITCHPORT: "show interfaces {interface} switchport",
    # Interface scope is mandatory. Global cumulative counters cannot
    # distinguish the voice exchange from the known data-client traffic.
    OperationalQueryId.SHOW_IP_DHCP_SERVER_STATISTICS_INTERFACE: "show ip dhcp server statistics {interface}",
}
_QUALIFICATION_COMMANDS = {
    IosQualificationQueryId.SHOW_IP_DHCP_POOL: "show ip dhcp pool",
    # Forma global a proposito. `show power inline <interfaz>` no tiene soporte
    # establecido en este build, y la tabla global ya trae una fila por puerto:
    # la atribucion exacta sale de la fila parseada, no de un comando adivinado.
    IosQualificationQueryId.SHOW_POWER_INLINE: "show power inline",
    IosQualificationQueryId.SHOW_ARP: "show arp",
}
_PRIVILEGED_QUERIES = {
    OperationalQueryId.SHOW_EPHONE,
    OperationalQueryId.SHOW_ACCESS_LISTS,
    OperationalQueryId.SHOW_IP_INTERFACE,
    OperationalQueryId.SHOW_IP_INTERFACE_HELPER,
    OperationalQueryId.SHOW_CONTROLLERS_SERIAL,
    OperationalQueryId.SHOW_IP_NAT_TRANSLATIONS,
    OperationalQueryId.SHOW_IP_NAT_STATISTICS,
    OperationalQueryId.SHOW_PORT_SECURITY_INTERFACE,
    OperationalQueryId.SHOW_IP_DHCP_SNOOPING,
    OperationalQueryId.SHOW_IP_DHCP_BINDING,
    OperationalQueryId.SHOW_IP_DHCP_POOL,
    OperationalQueryId.SHOW_IP_DHCP_SERVER_STATISTICS_INTERFACE,
    OperationalQueryId.SHOW_IP_ARP_INSPECTION,
    OperationalQueryId.SHOW_INTERFACES_SWITCHPORT,
    OperationalQueryId.SHOW_TELEPHONY_SERVICE,
}
_PRIVILEGED_QUALIFICATION_QUERIES = {
    IosQualificationQueryId.SHOW_IP_DHCP_POOL,
    # Se pide en EXEC privilegiado y se vuelve a `disable` al terminar. Es la
    # postura conservadora: si en este build la tabla sale recortada en modo
    # usuario, el recorte se leeria como ausencia de fila, que es justo la
    # confusion que esta calibracion tiene que poder distinguir.
    IosQualificationQueryId.SHOW_POWER_INLINE,
}
_INTERFACE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9./:-]{0,79}$")
_SETUP_DIALOG = "would you like to enter the initial configuration dialog"
_PAGER_MARKER = "--More--"

# Consultas registradas cuya continuacion de pager esta CUALIFICADA.
#
# El default de toda consulta registrada sigue siendo el de siempre: pager
# encontrado -> truncada -> se aplica el techo de la afirmacion. Cualificar es
# un acto explicito por consulta, con su propia evidencia, y entra aca; no es
# una propiedad de "haber encontrado un pager".
#
# `SHOW_CONTROLLERS_SERIAL` entra por TD-ORIENTATION-PAGER-001: en PT 9.0.1.0858
# `show controllers Serial0/0/0` sobre un 2911 con HWIC-2T excede una pagina
# SIEMPRE, la consulta ya esta acotada a una interfaz y no hay forma de
# angostarla mas, y ese build rechaza `terminal length 0`. Sin recorrer el
# pager la orientacion DCE/DTE es inobservable.
#
# `SHOW_IP_PROTOCOLS` entra por CP-SCALE CORE en el mismo build exacto. Los
# 2811 del triangulo RIPv2 paginaron aun con un unico proceso, haciendo que los
# seis campos tipados quedaran UNOBSERVABLE aunque la consulta fuese fresca.
# Se recorre hasta prompt con las mismas cotas duras; una captura incompleta
# conserva el techo fail-closed y nunca se interpreta como ausencia.
#
# `SHOW_INTERFACES_TRUNK` puede partir justo antes de las secciones que dicen si
# una VLAN esta permitida, activa y en forwarding. La primera tabla sola prueba
# el modo operacional del puerto, no que una VLAN concreta atraviese el enlace.
# Se captura como una sola consulta logica para que esas dimensiones no se
# pierdan por el pager ni se reconstruyan desde otra ejecucion.
#
# `SHOW_EPHONE` entra por CP-SCALE FLOOR 1 en el mismo build exacto. Un 2811 con
# 21 ephones imprime una tabla de ~84 lineas y pagina siempre; cada lectura
# capturaba una ventana distinta, de modo que la fila de casi todos los telefonos
# quedaba fuera de la captura que iba a juzgarlos. La consulta ya esta acotada a
# la unica forma que PT 9.0.1 expone -- `show telephony-service` no existe en
# este build -- y no hay manera de angostarla por telefono. Sin recorrer el
# pager, el canal del call control es inobservable a escala de una planta:
# no dice UNREGISTERED, no dice nada.
#
# `SHOW_IP_DHCP_BINDING` is an additive server-effect observation. At CP-SCALE
# one server can hold every endpoint lease for several /24 pools, while the
# diagnostic fact we need may be the ABSENCE of voice-subnet rows. Only a
# complete bounded table can support that negative; a first page cannot.
#
# `SHOW_IP_DHCP_SERVER_STATISTICS_INTERFACE` is deliberately not the global
# form. DHCP counters are cumulative, and CP-SCALE already has 23 data clients;
# only a complete voice-subinterface capture can make a before/after delta
# attributable to the voice acquisition window.
#
# `SHOW_SPANNING_TREE` entra por CP-SCALE FLOOR 1 con evidencia fresca del build
# exacto, medida en el run gobernado de `2f2055c`. Un 3560-24PS con VLAN 1/10/20
# imprime un bloque por instancia, y la PRIMERA pagina corta a mitad de la
# cabecera de `VLAN0010`: el parser solo alcanzo `VLAN0001`, cuya unica fila es
# el uplink `Gi0/1`. `VLAN0020` -- la del telefono, con las 21 filas de acceso --
# queda entera detras del pager. La consulta no se puede angostar: PT 9.0.1
# rechaza `terminal length 0`, y `show spanning-tree vlan 20 interface ...` no
# tiene soporte establecido en este build, asi que adivinarlo seria inventar la
# forma del comando para esquivar el pager. Sin recorrerlo, el estado de borde
# de un puerto con telefono es inobservable: no dice FORWARDING, no dice
# BLOCKING, no dice nada. Las cotas duras siguen siendo las mismas y una captura
# incompleta conserva su techo fail-closed.
#
# `SHOW_POWER_INLINE` entra por POE-1 con evidencia fresca del build exacto,
# medida en el run gobernado `poe1-4d342a1a` sobre un 3560-24PS. Las cuatro
# capturas de la secuencia causal volvieron ejecutadas, frescas y atribuidas a
# un unico dispositivo, y las cuatro truncadas. Las dos que se compararon median
# 1390 bytes EXACTOS, asi que el corte de este build es por tamano y no por
# cantidad de filas: con `power inline auto` la pagina llega hasta `Fa0/17`
# porque la fila de `Fa0/1` ocupa lugar, y con `power inline never` esa fila no
# esta y entra una mas, hasta `Fa0/18`. Esa AUSENCIA es la mitad negativa de la
# firma causal que la calibracion tiene que sostener, y una primera pagina no
# puede sostenerla: "no aparece en esta pagina" no es "no esta en la tabla". Es
# el mismo argumento por el que ya esta `SHOW_IP_DHCP_BINDING`, donde el hecho
# diagnostico tambien era una ausencia. La consulta no se puede angostar:
# `show power inline <interfaz>` no tiene soporte establecido en este build y
# adivinarlo seria inventar la forma del comando para esquivar el pager, y
# PT 9.0.1 rechaza `terminal length 0`. Las cotas duras son las mismas y una
# captura incompleta conserva su techo fail-closed.
#
# `SHOW_IP_INTERFACE_HELPER` enters for SP-2 episode 3 (`9f93721f`, attempt
# `37f79929`) on PT 9.0.1.0858: the BR1 1941 helper readback of
# `show ip interface GigabitEthernet0/1` returned executed and fresh but not
# complete, which is the non-qualified pager outcome, so the relay action
# stayed unverified and no client effect followed. The command is already
# scoped to one interface and this build rejects `terminal length 0`. The
# helper set is only exact when the whole capture closes at a prompt. Only
# this reader walks the pager; the shared first-page `SHOW_IP_INTERFACE`
# readers (ACL, control plane, SVI readiness polling) stay unqualified. The
# e3 record does not retain raw pages, so the next governed capture of this
# query is its first page-count evidence; the hard bounds are unchanged.
#
#: Queries the executor itself repeats after an unfinished pager capture. The
#: voice and control-plane runtimes own that repeat for theirs.
_REPEATED_AFTER_PAGER_FAILURE = frozenset({OperationalQueryId.SHOW_IP_INTERFACE_HELPER})
_PAGINATION_QUALIFIED_QUERIES = frozenset(
    {
        OperationalQueryId.SHOW_CONTROLLERS_SERIAL,
        OperationalQueryId.SHOW_IP_INTERFACE_HELPER,
        OperationalQueryId.SHOW_IP_DHCP_BINDING,
        OperationalQueryId.SHOW_IP_DHCP_SERVER_STATISTICS_INTERFACE,
        OperationalQueryId.SHOW_INTERFACES_TRUNK,
        OperationalQueryId.SHOW_IP_PROTOCOLS,
        OperationalQueryId.SHOW_EPHONE,
        OperationalQueryId.SHOW_SPANNING_TREE,
        IosQualificationQueryId.SHOW_POWER_INLINE,
    }
)

# Cotas duras de UNA captura logica. Existen para que no haya forma de que la
# continuacion se vuelva infinita, ni de que una sesion larga se cuele como si
# fuera la salida del comando actual.
_PAGER_MAX_PAGES = 12
_PAGER_MAX_BYTES = 65536
_PAGER_CAPTURE_DEADLINE_SECONDS = 25.0
_PAGER_PAGE_TIMEOUT_SECONDS = 8.0
#: Refuse an entry in the same script when the user EXEC prompt is gone.
_USER_PROMPT_GUARD_JS = (
    "else if(typeof t.getPrompt!=='function'||"
    "!/>\\s*$/.test(String(t.getPrompt()))){"
    'reportResult(\'{"ok":false,"reason":"prompt_changed"}\');}'
)
_MARKER_PIECE = r"--M(?:o(?:r(?:e-{0,2})?)?)?"
#: What a console can leave at the start of a row besides command output.
_PROMPT_OR_MARKER_PIECES = re.compile(rf"^(?:\s*(?:{_MARKER_PIECE}|[^\s>#]*[>#]))*\s*")
_COMMAND_NOT_SEEN = "IOS console never showed the dispatched command."
_DISPATCHES_OVERLAP = "IOS console shows more than one dispatch of this query."
# La unica tecla que el `--More--` consume para avanzar. No es un comando: el
# pager se la come antes de que llegue al CLI, que es exactamente la mecanica
# que este repositorio ya midio cuando un despacho perdia su primer caracter
# (`DispatchClassification.PREFIX_LOSS`).
_PAGER_CONTINUATION_KEY = "String.fromCharCode(32)"


def registered_read_call_ceiling(pages: int) -> int:
    """Return the bridge calls one registered read of `pages` pages may need.

    Each term is one call `ControlledIosExecutor.execute` makes, with one
    extra read for every wait that polls until a state converges:

    - session: one state read, and isolation of a pager an earlier read left
      behind (cancel key, confirming read plus one slack read, re-read);
    - dispatch: one guarded `enterCommand`;
    - output: one convergence read plus one slack read;
    - attribution: one read;
    - a paginated table: one capture session read, then per continuation
      page one key, one progress read and one slack read.

    The second C31 attempt showed why a stub count is not enough: a clean
    two-page `show spanning-tree` on build 9.0.1.0858 costs seven calls, and a
    six-call sample always spent its last call on the continuation key.
    """
    if isinstance(pages, bool) or not isinstance(pages, int) or pages < 1:
        raise ValueError("a registered read has at least one page")
    single_page = 5 + 1 + 2 + 1
    if pages == 1:
        return single_page
    return single_page + 1 + 3 * (pages - 1)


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
    dispatch_classification: str = DispatchClassification.ECHO_UNOBSERVABLE.value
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


def qualified_pager_retry_eligible(
    result: IosCommandResult,
    *,
    expected_device_name: str,
) -> bool:
    """Permit one read-only retry only after a proven pager-capture failure."""
    return bool(
        result.executed
        and result.fresh_output_observed
        and not result.output_complete
        and result.truncated_by_pager
        and result.pager_continuation == PagerContinuation.FAILED.value
        and result.observed_device_name == expected_device_name
        and result.device_identity_provenance
        == DeviceIdentityProvenance.CONFIRMED_UNIQUE.value
    )


@dataclass(frozen=True)
class InterfaceStatusRow:
    """One interface status row from IOS output."""

    interface: str
    ip_address: str
    status: str
    protocol: str


@dataclass(frozen=True)
class DhcpRelayHelperRow:
    """All helper addresses IOS shows on one exact interface.

    A port without IP processing shows none, whatever its configuration holds.
    Only a read taken once the port is addressed proves the configured set.
    """

    interface: str
    addresses: tuple[str, ...]


@dataclass(frozen=True)
class EphoneStatusRow:
    """One ephone registration row from IOS output."""

    index: int
    mac_address: str
    registered: bool
    ip_address: str
    extension: str
    line_state: str


@dataclass(frozen=True)
class DhcpBindingRow:
    """One address the DHCP server's current binding table actually exposed."""

    ip_address: str


@dataclass(frozen=True)
class DhcpServerStatistics:
    """DORA counters exposed by one interface-scoped server statistics read."""

    discover_received: int
    offer_sent: int
    request_received: int
    ack_sent: int
    nak_sent: int


@dataclass(frozen=True)
class DhcpPoolSubnetStatistics:
    """One subnet/range row from the measured DHCP-pool table."""

    current_index: str
    range_start: str
    range_end: str
    leased_addresses: int
    excluded_addresses: int
    total_addresses: int


@dataclass(frozen=True)
class DhcpPoolStatistics:
    """Fields actually exposed by PT 9.0.1.0858 ``show ip dhcp pool``."""

    name: str
    utilization_high: int
    utilization_low: int
    subnet_size_first: int
    subnet_size_next: int
    total_addresses: int
    leased_addresses: int
    excluded_addresses: int
    pending_event: str
    declared_subnet_count: int
    subnets: tuple[DhcpPoolSubnetStatistics, ...]

    @property
    def available_addresses(self) -> int:
        """Return addresses not leased or excluded."""
        return self.total_addresses - self.leased_addresses - self.excluded_addresses


@dataclass(frozen=True)
class TrunkStatusRow:
    """One trunk interface and its VLAN sections."""

    interface: str
    mode: str
    encapsulation: str
    status: str
    # The first table exposes the native VLAN independently from the allowed,
    # active and forwarding sections.  An unreadable value must stay absent;
    # retaining arbitrary text here would let a malformed column qualify as a
    # VLAN identity later.
    native_vlan: int | None
    # `None` means the corresponding SHOW section was absent or unreadable.
    # An empty tuple means the section was present and IOS explicitly reported
    # no VLANs. Keeping those states distinct prevents absence from becoming a
    # negative forwarding claim.
    allowed_vlans: tuple[int, ...] | None = None
    active_vlans: tuple[int, ...] | None = None
    forwarding_vlans: tuple[int, ...] | None = None


@dataclass(frozen=True)
class StpPortStatusRow:
    """One port row from a spanning-tree VLAN instance."""

    interface: str
    role: str
    state: str
    cost: int
    priority_number: str
    link_type: str


@dataclass(frozen=True)
class StpInstanceStatus:
    """One VLAN instance from a spanning-tree reading."""

    vlan_id: int
    protocol: str
    root_priority: int
    root_address: str
    root_is_local: bool
    root_cost: int | None
    root_port: str
    bridge_priority: int
    bridge_base_priority: int | None
    bridge_address: str
    interfaces: tuple[StpPortStatusRow, ...]
    # Timer reported by the same complete ``show spanning-tree`` instance.
    # ``None`` preserves absence/ambiguity instead of guessing the default.
    forward_delay_seconds: int | None = None


@dataclass(frozen=True)
class EtherChannelMemberStatus:
    """One EtherChannel member row."""

    interface: str
    flag: str


@dataclass(frozen=True)
class EtherChannelGroupStatus:
    """One EtherChannel group and its members."""

    group_number: int
    port_channel: str
    port_channel_flags: str
    protocol: str
    members: tuple[EtherChannelMemberStatus, ...]


@dataclass(frozen=True)
class OspfNeighborStatusRow:
    """One observed OSPF neighbor."""

    neighbor_id: str
    priority: int
    state: str
    role: str
    dead_time: str
    address: str
    interface: str


@dataclass(frozen=True)
class OspfRouteStatusRow:
    """One observed OSPF route."""

    code: str
    prefix: str
    prefix_length: int | None
    administrative_distance: int
    metric: int
    next_hop: str
    age: str
    interface: str


@dataclass(frozen=True)
class EigrpNeighborStatusRow:
    """One observed EIGRP neighbor."""

    handle: int
    address: str
    interface: str
    hold_seconds: int
    uptime: str
    srtt_ms: int
    rto_ms: int
    queue_count: int
    sequence_number: int


@dataclass(frozen=True)
class EigrpRouteStatusRow:
    """One observed EIGRP route."""

    code: str
    prefix: str
    prefix_length: int
    administrative_distance: int
    metric: int
    next_hop: str
    age: str
    interface: str


@dataclass(frozen=True)
class EigrpProtocolStatus:
    """The AS and router identity reported by EIGRP."""

    as_number: int
    router_id: str


@dataclass(frozen=True)
class RipRouteStatusRow:
    """Una ruta APRENDIDA por RIP, tal como PT 9.0.1.0858 la imprime.

    Sólo campos que la salida real expone. `prefix_length` es opcional porque
    IOS puede imprimir la ruta sin longitud cuando no hay subnetting.
    """

    code: str
    prefix: str
    prefix_length: int | None
    administrative_distance: int
    metric: int
    next_hop: str
    age: str
    interface: str


@dataclass(frozen=True)
class RipProtocolStatus:
    """Estado SEMÁNTICO de RIP leído de `show ip protocols`.

    Los temporizadores (`next due in N seconds`) cambian entre lecturas y no
    son configuración: quedan deliberadamente fuera.
    """

    version_send: int | None
    version_recv: int | None
    auto_summary: bool | None
    networks: tuple[str, ...]
    passive_interfaces: tuple[str, ...]


@dataclass(frozen=True)
class TerminalOutputWindow:
    """A command output window with freshness evidence."""

    output: str
    fresh: bool
    strategy: str
    query_echo_found: bool = False


def normalize_terminal_output(value: str) -> str:
    """Normalize line endings and terminal control bytes for parsing."""
    return (
        re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", value)
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )


def _has_active_pager(value: str) -> bool:
    # Delegado a la frontera de despacho: alli la deteccion aplica los
    # backspaces con los que IOS redibuja su propio `--More--`, que es
    # justamente el estado que consume la primera tecla del comando siguiente.
    return has_active_pager(value)


# One console row whose state holds no digit. A state that could span rows, or
# hold another interface name, would let a cut header take the state and every
# field below it from the next interface.
_SVI_STATE = re.compile(
    r"(?im)^(?P<interface>[A-Za-z][A-Za-z0-9/.-]*)[ \t]+is[ \t]+"
    r"(?P<admin>[^,\n\d]+),[ \t]*line protocol is[ \t]+(?P<protocol>\S+)",
)
_SVI_ADDRESS = re.compile(
    r"(?im)^\s*Internet address is\s+(?P<address>\d+\.\d+\.\d+\.\d+)/(?P<prefix>\d+)"
)


# Syslog de IOS: `%FACILITY-severidad-MNEMONICO:`. Un `no shutdown` correcto
# devuelve `%LINK-5-CHANGED: ...`, y leer ese `%` como error daria por
# rechazado un comando que si se aplico.
_IOS_SYSLOG = re.compile(r"(?m)^\s*%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:")

# Rechazos de IOS. No todos dicen "% Invalid input": medido en PT 9.0.1.0858,
# `duplex half` sobre un Gigabit en autonegociacion responde
# "%Duplex cannot be set to half when speed autonegotiation subset contains
# 1Gbps", que es un rechazo con otra forma. Clasificar por "% Invalid" habria
# dado ese comando por aceptado.
_IOS_ERROR = re.compile(r"(?m)^\s*%.*$")


def is_ios_syslog(line: str) -> bool:
    """`%FACILITY-severidad-MNEMONICO:` es ruido asincrono, no una respuesta.

    Expuesto porque un consumidor que decide si ALGO respondio necesita la misma
    definicion que usa el clasificador de rechazos. Reimplementarla mas debil
    fue un defecto real: un `%LINEPROTO-5-UPDOWN` contado como respuesta
    convierte dos silencios en una equivalencia.
    """
    return bool(_IOS_SYSLOG.match(line))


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


@dataclass(frozen=True)
class EthernetLinkModeStatus:
    """Estado fisico y metadata de routing de una interfaz Ethernet.

    Van juntos en la lectura y separados en el tipo porque son independientes:
    con `bandwidth 5000` sobre un enlace negociado a 100 Mbps, PT 9.0.1.0858
    informa "BW 5000 Kbit" y "Full Duplex, 100Mbps" en la misma salida.
    """

    interface: str
    duplex: str  # full | half | auto | ""
    speed_bps: int | None  # lo que la linea informa; ver negotiated_speed_bps
    speed_auto: bool
    routing_bandwidth_kbps: int | None
    line_protocol_up: bool | None

    @property
    def reported_speed_bps(self) -> int | None:
        """Lo que la linea informa, solo con el protocolo arriba.

        NO es la tasa negociada y no debe usarse como tal. Medido en PT
        9.0.1.0858:

        * un uplink Gigabit sin cable informa "Half-duplex, 100Mb/s" mientras
          su BW de routing sigue en 1000000 Kbit;
        * un enlace Gigabit<->Gigabit informa "100Mbps" en los dos extremos
          aunque su BW de routing diga 1000000 Kbit.

        La cifra solo empezo a moverse tras un `speed 1000` explicito. Para la
        tasa efectiva, `routing_bandwidth_kbps` con la autonegociacion activa
        es la mejor evidencia disponible, y aun asi es indirecta.
        """
        return self.speed_bps if self.line_protocol_up else None

    @property
    def reported_duplex(self) -> str:
        """Return duplex only while the line is operational."""
        return self.duplex if self.line_protocol_up else ""


# Dos formatos en el mismo backend: un 2911 imprime "Full Duplex, 100Mbps" y un
# 3560 "Full-duplex, 100Mb/s". Una regex escrita contra una sola muestra habria
# dejado la otra plataforma sin leer.
_LINK_MODE = re.compile(
    r"(?i)\b(?P<duplex>auto|full|half)[-\s]?duplex\s*,\s*"
    r"(?P<speed>auto[-\s]?speed|\d+\s*[MG]b(?:ps|/s))",
)
_ROUTING_BANDWIDTH = re.compile(r"(?i)\bBW\s+(?P<kbps>\d+)\s*Kbit")
_SPEED_VALUE = re.compile(r"(?i)(?P<value>\d+)\s*(?P<unit>[MG])b")


def parse_ethernet_link_mode(value: str) -> EthernetLinkModeStatus | None:
    """Lee `show interfaces <ethernet>`.

    Ausencia de la linea de duplex no es un fallo de lectura: un puerto que
    nunca negocio no tiene tasa fisica que informar.
    """
    normalized = normalize_terminal_output(value)
    state = _SVI_STATE.search(normalized)
    if state is None:
        return None
    mode = _LINK_MODE.search(normalized)
    duplex, speed_bps, speed_auto = "", None, False
    if mode is not None:
        duplex = mode.group("duplex").casefold()
        raw_speed = mode.group("speed")
        if raw_speed.casefold().replace(" ", "").replace("-", "").startswith("auto"):
            speed_auto = True
        else:
            value_match = _SPEED_VALUE.search(raw_speed)
            if value_match:
                scale = (
                    1_000_000
                    if value_match.group("unit").upper() == "M"
                    else 1_000_000_000
                )
                speed_bps = int(value_match.group("value")) * scale
    bandwidth = _ROUTING_BANDWIDTH.search(normalized)
    return EthernetLinkModeStatus(
        interface=state.group("interface"),
        duplex=duplex,
        speed_bps=speed_bps,
        speed_auto=speed_auto or duplex == "auto",
        routing_bandwidth_kbps=int(bandwidth.group("kbps")) if bandwidth else None,
        line_protocol_up=state.group("protocol").strip().casefold().startswith("up"),
    )


@dataclass(frozen=True)
class SerialControllerStatus:
    """Rol del extremo y reloj, leidos del controlador de la serial."""

    interface: str
    endpoint_role: str
    clock_rate_bps: int | None


_CONTROLLER_ROLE = re.compile(r"(?im)^\s*(?P<role>DCE|DTE)\b(?P<rest>.*)$")
_CONTROLLER_CLOCK = re.compile(r"(?i)clock rate\s+(?P<rate>\d+)")


def parse_serial_controller(value: str) -> SerialControllerStatus | None:
    """Lee `show controllers <serial>`.

    Medido en PT 9.0.1.0858: el DCE responde "DCE V.35, clock rate 2000000" y
    el DTE "DTE V.35 TX and RX clocks detected". El reloj pertenece al DCE; la
    ausencia en el DTE no es un fallo de lectura, es que no tiene reloj propio.
    """
    normalized = normalize_terminal_output(value)
    role = _CONTROLLER_ROLE.search(normalized)
    if role is None:
        return None
    interface = ""
    header = re.search(r"(?im)^Interface\s+(?P<name>\S+)", normalized)
    if header:
        interface = header.group("name")
    clock = _CONTROLLER_CLOCK.search(role.group("rest"))
    return SerialControllerStatus(
        interface=interface,
        endpoint_role=role.group("role").casefold(),
        clock_rate_bps=int(clock.group("rate")) if clock else None,
    )


def parse_show_ip_interface(value: str) -> InterfaceStatusRow | None:
    """Lee una sola interfaz de ``show ip interface <iface>``.

    `show ip interface brief` pagina en un switch de 24+ puertos y PT 9.0.1
    rechaza ``terminal length 0``, de modo que las interfaces Vlan quedan fuera
    de la primera página. La consulta por interfaz entrega estado y dirección
    dentro de esa primera página, sin depender de cuántos puertos existan.
    """
    normalized = normalize_terminal_output(value)
    state = _SVI_STATE.search(normalized)
    if state is None:
        return None
    address = _SVI_ADDRESS.search(normalized)
    return InterfaceStatusRow(
        state.group("interface"),
        address.group("address") if address else "unassigned",
        state.group("admin").strip(),
        state.group("protocol").strip(),
    )


_IP_PROCESSING_DISABLED = "internet protocol processing disabled"
_STATE_ROW_END = re.compile(r"[ \t]*(?:\([^()\n]*\))?[ \t]*")
# A log message, with any timestamp before it, or a prompt may stand anywhere on
# the console. Neither is part of the answer, and both hold digits of their own.
_CONSOLE_NOISE = re.compile(
    r"(?:(?<!\S)|(?<=[>#]))(?:\d+:\s+)?[*.]?(?:[A-Z][a-z]{2}\s+\d+,?\s+(?:\d{4}\s+)?)?"
    r"(?:\d+:\d\d:\d\d(?:\.\d+)?|\d+[wdy]\d+[dhw])(?:\s+[A-Z]{2,5})?:\s+"
    r"%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:.*$"
    r"|%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:.*$"
    r"|(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9_-]*[>#]"
)


def _without_console_noise(row: str) -> str:
    return _CONSOLE_NOISE.sub("", row).strip()


def _states_only_ip_disabled(section: str) -> bool:
    """Whether the text after an interface state is that statement alone.

    IOS prints it in place of every other field. Any further row means the
    answer is cut, mixed or not the one this reader knows. Only log lines and
    the prompt that closes the answer may stand beside it.
    """
    end_of_state, *rest = section.split("\n")
    # A row that is more than noise counts whole, so nothing glued to the
    # statement is overlooked.
    rows = [row.strip() for row in rest if _without_console_noise(row)]
    return bool(_STATE_ROW_END.fullmatch(end_of_state)) and [
        row.casefold() for row in rows
    ] == [_IP_PROCESSING_DISABLED]


# An interface name that starts a row, or that states something anywhere in it,
# opens a section. IOS 15 also starts plain rows with the word "IPv4".
_SECTION_NAME = r"(?<![A-Za-z])(?!IPv[46]\b)[A-Za-z][A-Za-z-]*\d[\d/.:]*"
_SECTION_START = re.compile(rf"^\s*{_SECTION_NAME}(?=\s|$)|{_SECTION_NAME}(?=\s+is\b)")
_LINE_STATE = re.compile(r"(?i)line\s+protocol\s+is\b")
_IP_PROCESSING = re.compile(r"(?i)internet\s*protocol\b|protocol\s+processing")
_LETTERS = re.compile(r"[A-Za-z]+")


def _is_marker_text(row: str) -> bool:
    """Whether every word of a row can be left over from a `--More--` marker."""
    return all(
        len(word) == 1 or word.casefold() in "more" for word in _LETTERS.findall(row)
    )


def _may_hide_a_helper(rows: list[str]) -> bool:
    """Whether a row is a bare number that can be a further helper.

    IOS prints a further helper alone on its row. A pager redraw may leave part
    of its marker before it or remove part of the address. A number inside a
    statement is not one, even when this reader does not know the statement.
    """
    return any(
        any(char.isdigit() for char in row) and _is_marker_text(row) for row in rows
    )


def _holds_one_section(answer: str) -> bool:
    """Whether the answer states one interface, counting damaged headers."""
    rows = [_without_console_noise(row) for row in answer.split("\n")]
    return all(
        sum(len(pattern.findall(row)) for row in rows) == 1
        for pattern in (_SECTION_START, _LINE_STATE)
    )


def parse_show_ip_interface_helpers(value: str) -> DhcpRelayHelperRow | None:
    """Read every helper of one unambiguous interface section, or None."""
    interface = parse_show_ip_interface(value)
    if interface is None:
        return None
    normalized = normalize_terminal_output(value)
    if ios_rejection_reason(normalized) is not None:
        return None
    normalized = "\n".join(line.lstrip() for line in normalized.splitlines())
    matches = list(
        re.finditer(
            r"(?im)^\s*Helper address(?P<plural>es)? (?:is|are) "
            r"(?P<value>[^\n]+?)\s*$",
            normalized,
        )
    )
    # A helper glued to leftover terminal text is a fact this parser cannot
    # read. Leaving it out would report an incomplete set as the whole one.
    if len(re.findall(r"(?i)Helper address", normalized)) != len(matches):
        return None
    headers = list(_SVI_STATE.finditer(normalized))
    helper_lines = re.findall(r"(?im)^[ \t]*Helper\b", normalized)
    rows = [
        row
        for row in map(
            _without_console_noise,
            normalized[headers[0].end() if headers else 0 :].split("\n")[1:],
        )
        if row
    ]
    if (
        len(headers) != 1
        or any(match.start() < headers[0].end() for match in matches)
        or len(helper_lines) != len(matches)
        or not _holds_one_section(normalized)
        or _may_hide_a_helper(rows)
        # A list of helpers that ends the answer, or ends at the pager, was cut.
        or (
            len(matches) == 1
            and matches[0].group("plural")
            and (_is_marker_text(rows[-1]) or rows[-1].startswith("Helper"))
        )
        # IOS prints this statement in place of a helper row, never beside one.
        or (matches and _IP_PROCESSING.search(normalized))
    ):
        return None
    lines = [match.group("value") for match in matches]
    if not lines:
        if _states_only_ip_disabled(normalized[headers[0].end() :]):
            return DhcpRelayHelperRow(interface.interface, ())
        return None
    if len(lines) == 1 and lines[0].strip().casefold() == "not set":
        return DhcpRelayHelperRow(interface.interface, ())
    addresses: list[str] = []
    for line in lines:
        try:
            addresses.append(str(ipaddress.IPv4Address(line.strip())))
        except ipaddress.AddressValueError:
            return None
    return DhcpRelayHelperRow(interface.interface, tuple(addresses))


# The only console text a record may keep: statements of `show ip interface`,
# up to their first unknown word. A list of credential keywords cannot be
# complete, and a value wrapped onto the next row carries no keyword at all. A
# single known word is not enough, because a credential can be a common word.
_EXCERPT_STATEMENTS = re.compile(
    r"(?i)(?:internet (?:address|protocol)|broadcast address|secondary address"
    r"|address determined|mtu is|helper address(?:es)?|directed broadcast"
    r"|multicast reserved|outgoing access|inbound access|proxy arp|local proxy"
    r"|security level|split horizon|icmp (?:redirects|unreachables|mask)"
    r"|ip fast) "
)
_EXCERPT_WORDS = frozenset(
    "is are not set protocol processing disabled enabled up down line".split()
    + "administratively connected notconnect determined by setup command".split()
    + "non-volatile memory bytes address addresses forwarding access".split()
    + "level default horizon redirects unreachables mask replies always".split()
    + "never sent fast switching reserved groups joined interface - --".split()
    + "internet helper broadcast secondary mtu directed multicast list".split()
    + "outgoing inbound proxy arp local security split icmp ip".split()
    + ["--more--"]
)
_EXCERPT_INTERFACE = (
    r"(?:FastEthernet|GigabitEthernet|TenGigabitEthernet|Ethernet|Serial|Vlan"
    r"|Loopback|Tunnel|Port-channel)\d[\d/.:]*"
)
_IPV4_TEXT = r"(?:\d{1,3}\.){3}\d{1,3}"
_EXCERPT_VALUE = re.compile(
    rf"(?i){_EXCERPT_INTERFACE}|{_IPV4_TEXT}(?:/\d{{1,2}})?",
)
_EXCERPT_ROW_START = re.compile(rf"(?i){_EXCERPT_INTERFACE} is ")
_EXCERPT_ECHO = re.compile(
    rf"(?i)(?:[^\s>#]+[>#])?\s*(show ip interface {_EXCERPT_INTERFACE})"
)
_EXCERPT_LOG = re.compile(r"%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:")
_EXCERPT_REJECTION = re.compile(
    r"(?i)% ?(?:Invalid input|Incomplete command|Ambiguous command)"
)
_CONSOLE_EXCERPT_HEAD = 500
_CONSOLE_EXCERPT_TAIL = 200


def _excerpt_words(row: str) -> str:
    """Keep the words of a statement up to its first unknown one."""
    known = True

    def keep(match: re.Match[str]) -> str:
        nonlocal known
        word = match.group()
        known = known and bool(
            word.casefold() in _EXCERPT_WORDS or _EXCERPT_VALUE.fullmatch(word)
        )
        return word if known else f"<{len(word)}>"

    return re.sub(r"[^\s,():]+", keep, row)


def _excerpt_row(row: str) -> str:
    """Return one console row, or its size when its text is not recognized."""
    row = row.strip()
    if not row:
        return ""
    if echo := _EXCERPT_ECHO.fullmatch(row):
        return f"<prompt>{echo.group(1)}"
    for known in (_EXCERPT_LOG, _EXCERPT_REJECTION):
        if found := known.match(row):
            return f"{found.group()}<{len(row) - found.end()} characters>"
    row = " ".join(row.split())
    if _EXCERPT_STATEMENTS.match(row) or _EXCERPT_ROW_START.match(row):
        return _excerpt_words(row)
    return f"<{len(row)} characters>"


def console_excerpt(value: str) -> str:
    """Return bounded, printable console text for a record of an unread answer.

    Only statements this command is known to print are kept. Any other text is
    replaced by its length, so no configuration text enters a record.
    """
    rows = normalize_terminal_output(value).split("\n")
    text = json.dumps("\n".join(map(_excerpt_row, rows)))[1:-1]
    omitted = len(text) - _CONSOLE_EXCERPT_HEAD - _CONSOLE_EXCERPT_TAIL
    if omitted > 0:
        text = (
            f"{text[:_CONSOLE_EXCERPT_HEAD]}<{omitted} omitted>"
            f"{text[-_CONSOLE_EXCERPT_TAIL:]}"
        )
    return text


def parse_show_ip_interface_brief(value: str) -> list[InterfaceStatusRow]:
    """Parse addresses and operational status from IOS output."""
    rows: list[InterfaceStatusRow] = []
    for line in normalize_terminal_output(value).splitlines():
        parts = line.split()
        if len(parts) < 6 or parts[0].casefold() == "interface":
            continue
        if not re.match(r"^[A-Za-z]+[A-Za-z0-9/.-]*$", parts[0]):
            continue
        rows.append(
            InterfaceStatusRow(parts[0], parts[1], " ".join(parts[4:-1]), parts[-1])
        )
    return rows


def parse_show_ephone(value: str) -> list[EphoneStatusRow]:
    """Extrae el estado vigente de cada bloque de ``show ephone`` de PT."""
    normalized = normalize_terminal_output(value)
    starts = list(
        re.finditer(
            r"(?m)^[ \t]*ephone-(?P<index>\d+)\s+Mac:(?P<mac>[0-9A-Fa-f.:-]+).*?"
            r"(?P<registration>UNREGISTERED|REGISTERED)(?:\s|$)",
            normalized,
        )
    )
    rows: list[EphoneStatusRow] = []
    for position, match in enumerate(starts):
        end = (
            starts[position + 1].start()
            if position + 1 < len(starts)
            else len(normalized)
        )
        block = normalized[match.start() : end]
        ip_match = re.search(r"(?m)^\s*IP:(?P<ip>\S+)", block)
        line_match = re.search(
            r"(?m)^\s*button\s+\d+:\s+dn\s+\d+\s+number\s+"
            r"(?P<extension>\d+)\s+CH\d+\s+(?P<state>\S+)",
            block,
            re.IGNORECASE,
        )
        if ip_match is None or line_match is None:
            continue
        rows.append(
            EphoneStatusRow(
                index=int(match.group("index")),
                mac_address=match.group("mac"),
                registered=match.group("registration").upper() == "REGISTERED",
                ip_address=ip_match.group("ip"),
                extension=line_match.group("extension"),
                line_state=line_match.group("state").upper(),
            )
        )
    return rows


def parse_show_ip_dhcp_binding(value: str) -> list[DhcpBindingRow]:
    """Read only the stable first column of ``show ip dhcp binding`` rows.

    Client identifiers and lease expirations wrap differently across IOS
    variants. The server address is the only field needed by this diagnostic,
    and it is accepted only as a complete IPv4 token at the start of a row.
    """
    rows: list[DhcpBindingRow] = []
    seen: set[str] = set()
    for line in normalize_terminal_output(value).splitlines():
        match = re.match(
            r"^\s*(?P<address>\d{1,3}(?:\.\d{1,3}){3})(?:\s+|$)",
            line,
        )
        if match is None:
            continue
        try:
            address = str(ipaddress.IPv4Address(match.group("address")))
        except ipaddress.AddressValueError:
            continue
        if address in seen:
            continue
        seen.add(address)
        rows.append(DhcpBindingRow(ip_address=address))
    return rows


def parse_show_ip_dhcp_pool(value: str) -> list[DhcpPoolStatistics] | None:
    """Parse only the exact pool table measured on PT 9.0.1.0858.

    The parser is deliberately closed over the captured fields. Unknown lines,
    duplicate pools, inconsistent counters, an empty response, or an IOS
    rejection make the table unreadable. In particular, an empty prompt is not
    an authoritative empty pool list.
    """
    normalized = normalize_terminal_output(value)
    if ios_rejection_reason(normalized) is not None:
        return None
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    if lines and re.fullmatch(
        r"(?:[A-Za-z0-9_.()-]+[>#]\s*)?show\s+ip\s+dhcp\s+pool",
        lines[0],
        re.IGNORECASE,
    ):
        lines.pop(0)
    if lines and re.fullmatch(r"[A-Za-z0-9_.()-]+[>#]", lines[-1]):
        lines.pop()
    if not lines:
        return None

    pool_header = re.compile(
        r"Pool\s+(?P<name>[A-Za-z0-9_.-]+)\s*:\s*",
        re.IGNORECASE,
    )
    headers = [
        (index, match)
        for index, line in enumerate(lines)
        if (match := pool_header.fullmatch(line)) is not None
    ]
    if not headers or headers[0][0] != 0:
        return None

    parsed: list[DhcpPoolStatistics] = []
    seen: set[str] = set()
    for position, (start, header) in enumerate(headers):
        end = headers[position + 1][0] if position + 1 < len(headers) else len(lines)
        body = lines[start + 1 : end]
        name = header.group("name")
        identity = name.casefold()
        if identity in seen:
            return None
        seen.add(identity)
        pool = _parse_dhcp_pool_block(name, body)
        if pool is None:
            return None
        parsed.append(pool)
    return parsed


def _parse_dhcp_pool_block(
    name: str,
    lines: list[str],
) -> DhcpPoolStatistics | None:
    patterns = (
        re.compile(r"Utilization mark \(high/low\)\s*:\s*(\d+)\s*/\s*(\d+)", re.I),
        re.compile(r"Subnet size \(first/next\)\s*:\s*(\d+)\s*/\s*(\d+)", re.I),
        re.compile(r"Total addresses\s*:\s*(\d+)", re.I),
        re.compile(r"Leased addresses\s*:\s*(\d+)", re.I),
        re.compile(r"Excluded addresses\s*:\s*(\d+)", re.I),
        re.compile(r"Pending event\s*:\s*(\S(?:.*\S)?)", re.I),
        re.compile(
            r"(\d+)\s+subnets?\s+(?:is|are)\s+currently\s+in\s+the\s+pool",
            re.I,
        ),
        re.compile(
            r"Current index\s+IP address range\s+Leased/Excluded/Total",
            re.I,
        ),
    )
    if len(lines) < len(patterns) + 1:
        return None
    matches = [
        pattern.fullmatch(line) for pattern, line in zip(patterns, lines, strict=False)
    ]
    if any(match is None for match in matches):
        return None
    typed = [match for match in matches if match is not None]
    declared = int(typed[6].group(1))
    row_lines = lines[len(patterns) :]
    if declared <= 0 or len(row_lines) != declared:
        return None

    row_pattern = re.compile(
        r"(?P<index>\d{1,3}(?:\.\d{1,3}){3})\s+"
        r"(?P<start>\d{1,3}(?:\.\d{1,3}){3})\s+-\s+"
        r"(?P<end>\d{1,3}(?:\.\d{1,3}){3})\s+"
        r"(?P<leased>\d+)\s*/\s*(?P<excluded>\d+)\s*/\s*(?P<total>\d+)"
    )
    subnets: list[DhcpPoolSubnetStatistics] = []
    for line in row_lines:
        row = row_pattern.fullmatch(line)
        if row is None:
            return None
        try:
            current = ipaddress.IPv4Address(row.group("index"))
            range_start = ipaddress.IPv4Address(row.group("start"))
            range_end = ipaddress.IPv4Address(row.group("end"))
        except ipaddress.AddressValueError:
            return None
        leased = int(row.group("leased"))
        excluded = int(row.group("excluded"))
        total = int(row.group("total"))
        if (
            range_start > range_end
            or int(range_end) - int(range_start) + 1 != total
            or leased + excluded > total
            or not range_start <= current <= range_end
        ):
            return None
        subnets.append(
            DhcpPoolSubnetStatistics(
                current_index=str(current),
                range_start=str(range_start),
                range_end=str(range_end),
                leased_addresses=leased,
                excluded_addresses=excluded,
                total_addresses=total,
            )
        )

    total = int(typed[2].group(1))
    leased = int(typed[3].group(1))
    excluded = int(typed[4].group(1))
    if (
        sum(item.total_addresses for item in subnets) != total
        or sum(item.leased_addresses for item in subnets) != leased
        or sum(item.excluded_addresses for item in subnets) != excluded
        or leased + excluded > total
    ):
        return None
    return DhcpPoolStatistics(
        name=name,
        utilization_high=int(typed[0].group(1)),
        utilization_low=int(typed[0].group(2)),
        subnet_size_first=int(typed[1].group(1)),
        subnet_size_next=int(typed[1].group(2)),
        total_addresses=total,
        leased_addresses=leased,
        excluded_addresses=excluded,
        pending_event=typed[5].group(1),
        declared_subnet_count=declared,
        subnets=tuple(subnets),
    )


def parse_show_ip_dhcp_server_statistics(
    value: str,
) -> DhcpServerStatistics | None:
    """Parse only the complete DORA subset of server statistics.

    IOS prints the same ``Message`` heading twice, once for received messages
    and once for sent messages. A counter is accepted only in its documented
    section and exactly once. Missing or duplicate rows leave the observation
    unreadable instead of turning an unfamiliar Packet Tracer rendering into
    zero traffic.
    """
    required = {
        ("received", "dhcpdiscover"): "discover_received",
        ("received", "dhcprequest"): "request_received",
        ("sent", "dhcpoffer"): "offer_sent",
        ("sent", "dhcpack"): "ack_sent",
        ("sent", "dhcpnak"): "nak_sent",
    }
    counters: dict[str, int] = {}
    section = ""
    for line in normalize_terminal_output(value).splitlines():
        heading = re.fullmatch(
            r"\s*Message\s+(Received|Sent)\s*",
            line,
            re.IGNORECASE,
        )
        if heading is not None:
            section = heading.group(1).casefold()
            continue
        row = re.fullmatch(
            r"\s*(?P<message>DHCP[A-Za-z]+)\s+(?P<count>\d+)\s*",
            line,
            re.IGNORECASE,
        )
        if row is None:
            continue
        field = required.get((section, row.group("message").casefold()))
        if field is None:
            continue
        if field in counters:
            return None
        counters[field] = int(row.group("count"))
    if set(counters) != set(required.values()):
        return None
    return DhcpServerStatistics(**counters)


def _parse_trunk_vlan_values(value: str) -> tuple[int, ...] | None:
    normalized = value.strip().casefold()
    if normalized == "none":
        return ()
    if not normalized:
        return None

    vlan_ids: set[int] = set()
    for token in re.split(r"[\s,]+", normalized):
        if not token:
            continue
        if re.fullmatch(r"\d+", token):
            start = end = int(token)
        else:
            match = re.fullmatch(r"(?P<start>\d+)-(?P<end>\d+)", token)
            if match is None:
                return None
            start, end = int(match.group("start")), int(match.group("end"))
        if start < 1 or end > 4094 or start > end:
            return None
        vlan_ids.update(range(start, end + 1))
    return tuple(sorted(vlan_ids)) if vlan_ids else None


def parse_show_interfaces_trunk(value: str) -> list[TrunkStatusRow]:
    """Parse the operational row and each VLAN traversal section independently."""
    normalized = normalize_terminal_output(value)
    rows: list[TrunkStatusRow] = []
    for line in normalized.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].casefold() in {"port", "switch>"}:
            continue
        if not re.match(r"^[A-Za-z]+[A-Za-z0-9/.-]*$", parts[0]):
            continue
        if parts[1].casefold() not in {"on", "desirable", "auto", "trunk"}:
            continue
        native_vlan = (
            int(parts[4])
            if re.fullmatch(r"\d+", parts[4]) and 1 <= int(parts[4]) <= 4094
            else None
        )
        rows.append(
            TrunkStatusRow(
                parts[0],
                parts[1],
                parts[2],
                parts[3],
                native_vlan,
            )
        )

    sections: dict[str, dict[str, tuple[int, ...] | None]] = {
        "allowed_vlans": {},
        "active_vlans": {},
        "forwarding_vlans": {},
    }
    headings = {
        "port vlans allowed on trunk": "allowed_vlans",
        "port vlans allowed and active in management domain": "active_vlans",
        "port vlans in spanning tree forwarding state and not pruned": (
            "forwarding_vlans"
        ),
    }
    current_section = ""
    row_interfaces = {row.interface.casefold() for row in rows}
    for line in normalized.splitlines():
        collapsed = " ".join(line.casefold().split())
        if collapsed in headings:
            current_section = headings[collapsed]
            continue
        if collapsed.startswith("port "):
            current_section = ""
            continue
        if not current_section:
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2 or parts[0].casefold() not in row_interfaces:
            continue
        sections[current_section][parts[0].casefold()] = _parse_trunk_vlan_values(
            parts[1]
        )

    return [
        replace(
            row,
            allowed_vlans=sections["allowed_vlans"].get(row.interface.casefold()),
            active_vlans=sections["active_vlans"].get(row.interface.casefold()),
            forwarding_vlans=(
                sections["forwarding_vlans"].get(row.interface.casefold())
            ),
        )
        for row in rows
    ]


def classify_show_interfaces_trunk(
    value: str, *, executed: bool = True
) -> TrunkQueryClassification:
    """Classify the observed trunk query response."""
    if not executed:
        return TrunkQueryClassification.QUERY_TIMEOUT
    output = normalize_terminal_output(value).casefold()
    if "invalid input" in output or "% unknown command" in output:
        return TrunkQueryClassification.INVALID_COMMAND
    if "unimplemented" in output or "not supported" in output:
        return TrunkQueryClassification.UNIMPLEMENTED
    if parse_show_interfaces_trunk(value):
        return TrunkQueryClassification.SUPPORTED_WITH_ROWS
    if "show interfaces trunk" in output:
        return TrunkQueryClassification.SUPPORTED_EMPTY
    return TrunkQueryClassification.PARSER_UNAVAILABLE


#: Cabecera exacta medida en `poe1-c4fae886`. Las anchuras salen de la linea de
#: guiones, no de contar a ojo, y su presencia es el unico permiso para leer
#: filas: sin ella no hay tabla, y PT contesta un comando que no entiende con
#: texto que igual se parsearia.
_POE_INLINE_RULE = "--------- ------ ---------- ------- ------------------- ----- ----"
_POE_INLINE_SUMMARY = re.compile(
    r"Available:\s*(?P<available>[\d.]+)\(w\)\s+"
    r"Used:\s*(?P<used>[\d.]+)\(w\)\s+"
    r"Remaining:\s*(?P<remaining>[\d.]+)\(w\)"
)
#: PT abrevia la interfaz en esta tabla (`Fa0/1`), y el resto del repositorio --
#: el catalogo, el fixture, y el propio `interface FastEthernet0/1` con el que
#: se muta -- usa el nombre largo. Comparar textualmente devuelve "fila ausente"
#: sobre un puerto que si entrega, y en esta calibracion la ausencia significa
#: justo lo contrario de lo que pasa. La tabla es cerrada a proposito: un
#: prefijo generico haria que `Fa0/1` y `Fa0/10` se confundan.
_INTERFACE_SPEED_ALIASES = {
    "fa": "fastethernet",
    "fas": "fastethernet",
    "fast": "fastethernet",
    "fastethernet": "fastethernet",
    "gi": "gigabitethernet",
    "gig": "gigabitethernet",
    "gigabitethernet": "gigabitethernet",
    "te": "tengigabitethernet",
    "tengigabitethernet": "tengigabitethernet",
    "et": "ethernet",
    "eth": "ethernet",
    "ethernet": "ethernet",
}
_INTERFACE_SPLIT = re.compile(r"^([A-Za-z]+)(.*)$")
_POE_INLINE_INTERFACE = re.compile(
    r"^(?:"
    + "|".join(
        re.escape(prefix)
        for prefix in sorted(
            _INTERFACE_SPEED_ALIASES,
            key=lambda item: (-len(item), item),
        )
    )
    + r")\d+(?:/\d+)*$",
    re.IGNORECASE,
)


def canonical_interface_name(value: str) -> str:
    """Canonicalize an IOS interface so an abbreviation matches its long form.

    Only the alphabetic prefix is translated, and only through the closed table
    above; the numeric remainder is compared verbatim, so `Fa0/1` can never
    collapse into `Fa0/10`. An unknown prefix is left alone rather than guessed,
    which keeps a name this repository does not model from silently matching one
    it does.
    """
    match = _INTERFACE_SPLIT.match(value.strip())
    if match is None:
        return value.strip().casefold()
    prefix, remainder = match.group(1).casefold(), match.group(2)
    return _INTERFACE_SPEED_ALIASES.get(prefix, prefix) + remainder


class PoEInlineDelivery(_NamedStrEnum):
    """Que dice `show power inline` sobre UN puerto exacto, y nada mas.

    Ningun valor habla de otro puerto ni del modelo: la calibracion es de un
    binding exacto y la extrapolacion a `poe_ports` sigue prohibida.
    """

    DELIVERING = "delivering"
    NOT_DELIVERING = "not_delivering"
    UNOBSERVABLE = "unobservable"


@dataclass(frozen=True)
class PoEInlineRow:
    """One observed inline-power port row."""

    interface: str
    admin: str
    oper: str
    power_watts: float
    device: str
    power_class: str
    max_watts: float


@dataclass(frozen=True)
class PoEInlineTable:
    """Filas mas el resumen. El resumen se guarda; no decide nada.

    Medido en los cuatro estados de `poe1-c4fae886`: `Used:10.0(w)` es identico
    con el telefono alimentado y con `power inline never` puesto, cuando ningun
    puerto entrega. Describe, no afirma.
    """

    rows: tuple[PoEInlineRow, ...] = ()
    summary_available_watts: float | None = None
    summary_used_watts: float | None = None
    summary_remaining_watts: float | None = None
    # A row that could not be consumed is not evidence of an absent port.
    unparsed_lines: tuple[str, ...] = ()

    def rows_for(self, interface: str) -> tuple[PoEInlineRow, ...]:
        """Return every canonical match so duplicate evidence stays visible."""
        wanted = canonical_interface_name(interface)
        return tuple(
            row
            for row in self.rows
            if canonical_interface_name(row.interface) == wanted
        )

    def row_for(self, interface: str) -> PoEInlineRow | None:
        """Return the unique matching port, or none if ambiguous."""
        matches = self.rows_for(interface)
        return matches[0] if len(matches) == 1 else None


def parse_show_power_inline(value: str) -> PoEInlineTable:
    """Parse the exact inline-power table emitted by PT 9.0.1.0858.

    Two shapes here are measured, not assumed. The `Device` column holds text
    with spaces (`IP Phone 7960`), so columns are cut at the widths the rule
    line declares rather than split on whitespace. And the row that lands on a
    pager seam arrives with one leading space (` Fa0/18`): anchoring at the line
    start would drop exactly one row per page, and a dropped row is
    indistinguishable from an absent one -- which is the signal that means the
    port is not being powered.
    """
    normalized = normalize_terminal_output(value)
    lines = normalized.splitlines()
    try:
        rule_index = next(
            index
            for index, line in enumerate(lines)
            if line.strip() == _POE_INLINE_RULE
        )
    except StopIteration:
        return PoEInlineTable()

    spans: list[tuple[int, int]] = []
    start: int | None = None
    for column, character in enumerate(_POE_INLINE_RULE):
        if character == "-" and start is None:
            start = column
        elif character != "-" and start is not None:
            spans.append((start, column))
            start = None
    if start is not None:
        spans.append((start, len(_POE_INLINE_RULE)))
    if len(spans) != 7:
        return PoEInlineTable()

    rows: list[PoEInlineRow] = []
    unparsed_lines: list[str] = []
    for line in lines[rule_index + 1 :]:
        # El unico ajuste permitido es el espacio que agrega la costura del
        # pager: se quita para volver a la forma canonica de columnas.
        candidate = line.lstrip(" ")
        if not candidate.strip():
            continue
        if re.fullmatch(r"[A-Za-z0-9_.-]+[>#]\s*", candidate):
            continue
        fields = [candidate[begin:end].strip() for begin, end in spans]
        if (
            not _POE_INLINE_INTERFACE.fullmatch(fields[0])
            or not all(fields)
            or candidate[len(_POE_INLINE_RULE) :].strip()
            or any(
                index < len(candidate) and not candidate[index].isspace()
                for index, character in enumerate(_POE_INLINE_RULE)
                if character != "-"
            )
            or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", fields[3])
            or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", fields[6])
        ):
            unparsed_lines.append(line)
            continue
        power = float(fields[3])
        maximum = float(fields[6])
        rows.append(
            PoEInlineRow(
                interface=fields[0],
                admin=fields[1],
                oper=fields[2],
                power_watts=power,
                device=fields[4],
                power_class=fields[5],
                max_watts=maximum,
            )
        )

    summary = _POE_INLINE_SUMMARY.search(normalized)
    return PoEInlineTable(
        rows=tuple(rows),
        unparsed_lines=tuple(unparsed_lines),
        summary_available_watts=(
            float(summary.group("available")) if summary else None
        ),
        summary_used_watts=float(summary.group("used")) if summary else None,
        summary_remaining_watts=(
            float(summary.group("remaining")) if summary else None
        ),
    )


def classify_poe_inline_delivery(
    output: str,
    interface: str,
    *,
    capture_complete: bool,
) -> PoEInlineDelivery:
    """Decide inline-power delivery for ONE exact port, fail-closed.

    Measured causally in `poe1-c4fae886` on 3560-24PS Fa0/1 -> 7960/Switch,
    with no external phone power adapter, across `auto -> never -> auto`:
    the row appears with `Oper=on` and `Power=10.0`, disappears entirely, and
    comes back identical. PT does NOT print the port as `off` under
    `power inline never`; it removes the row from the table.

    That is why ``capture_complete`` gates only the NEGATIVE. In a truncated
    capture "absent from the table" and "absent from this page" are the same
    text, so an absence there proves nothing and stays UNOBSERVABLE. A row that
    IS present and powered needs no such completeness: seeing it is positive
    evidence on its own.
    """
    table = parse_show_power_inline(output)
    if not table.rows or table.unparsed_lines:
        return PoEInlineDelivery.UNOBSERVABLE
    matches = table.rows_for(interface)
    if len(matches) > 1:
        return PoEInlineDelivery.UNOBSERVABLE
    if not matches:
        return (
            PoEInlineDelivery.NOT_DELIVERING
            if capture_complete
            else PoEInlineDelivery.UNOBSERVABLE
        )
    row = matches[0]
    if row.oper.casefold() == "on" and row.power_watts > 0.0:
        return PoEInlineDelivery.DELIVERING
    return PoEInlineDelivery.NOT_DELIVERING


def parse_show_spanning_tree(value: str) -> list[StpInstanceStatus]:
    """Parse the exact multi-instance layout emitted by PT 9.0.1.0858."""
    normalized = normalize_terminal_output(value)
    starts = list(re.finditer(r"(?m)^VLAN(?P<vlan>\d+)\s*$", normalized))
    instances: list[StpInstanceStatus] = []
    for index, start in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(normalized)
        block = normalized[start.start() : end]
        protocol = re.search(
            r"(?m)^\s*Spanning tree enabled protocol\s+(?P<value>\S+)\s*$",
            block,
        )
        root = re.search(
            r"(?ms)^\s*Root ID\s+Priority\s+(?P<priority>\d+)\s*\n"
            r"\s*Address\s+(?P<address>[0-9A-Fa-f.:-]+)(?P<body>.*?)"
            r"^\s*Bridge ID\s+Priority",
            block,
        )
        bridge = re.search(
            r"(?m)^\s*Bridge ID\s+Priority\s+(?P<priority>\d+)"
            r"(?:\s+\(priority\s+(?P<base>\d+)\s+sys-id-ext\s+\d+\))?\s*\n"
            r"\s*Address\s+(?P<address>[0-9A-Fa-f.:-]+)",
            block,
        )
        forward_delays = {
            int(item)
            for item in re.findall(
                r"Forward Delay\s+(\d+)\s+sec",
                block,
                flags=re.IGNORECASE,
            )
        }
        if protocol is None or root is None or bridge is None:
            continue
        root_body = root.group("body")
        cost = re.search(r"(?m)^\s*Cost\s+(?P<value>\d+)\s*$", root_body)
        port = re.search(
            r"(?m)^\s*Port\s+\d+\((?P<value>[^)]+)\)\s*$",
            root_body,
        )
        rows: list[StpPortStatusRow] = []
        for line in block.splitlines():
            parts = line.split()
            if len(parts) < 6 or not re.fullmatch(
                r"[A-Za-z]+[A-Za-z0-9/.-]*", parts[0]
            ):
                continue
            if parts[1] not in {"Root", "Desg", "Altn", "Back", "Mstr"}:
                continue
            try:
                row_cost = int(parts[3])
            except ValueError:
                continue
            rows.append(
                StpPortStatusRow(
                    interface=parts[0],
                    role=parts[1],
                    state=parts[2],
                    cost=row_cost,
                    priority_number=parts[4],
                    link_type=" ".join(parts[5:]),
                )
            )
        instances.append(
            StpInstanceStatus(
                vlan_id=int(start.group("vlan")),
                protocol=protocol.group("value").casefold(),
                root_priority=int(root.group("priority")),
                root_address=root.group("address"),
                root_is_local="this bridge is the root" in root_body.casefold(),
                root_cost=int(cost.group("value")) if cost else None,
                root_port=port.group("value") if port else "",
                bridge_priority=int(bridge.group("priority")),
                bridge_base_priority=(
                    int(bridge.group("base")) if bridge.group("base") else None
                ),
                bridge_address=bridge.group("address"),
                interfaces=tuple(rows),
                forward_delay_seconds=(
                    next(iter(forward_delays)) if len(forward_delays) == 1 else None
                ),
            )
        )
    return instances


def classify_show_spanning_tree(
    value: str,
    *,
    executed: bool = True,
) -> StpQueryClassification:
    """Classify the observed spanning-tree query response."""
    if not executed:
        return StpQueryClassification.QUERY_TIMEOUT
    output = normalize_terminal_output(value).casefold()
    if "invalid input" in output or "% unknown command" in output:
        return StpQueryClassification.INVALID_COMMAND
    if "unimplemented" in output or "not supported" in output:
        return StpQueryClassification.UNIMPLEMENTED
    if parse_show_spanning_tree(value):
        return StpQueryClassification.SUPPORTED_WITH_INSTANCES
    if "no spanning tree instance exists" in output:
        return StpQueryClassification.SUPPORTED_EMPTY
    if "show spanning-tree" in output:
        return StpQueryClassification.PARSER_UNAVAILABLE
    return StpQueryClassification.PARSER_UNAVAILABLE


def parse_show_etherchannel_summary(
    value: str,
) -> list[EtherChannelGroupStatus]:
    """Parse the group row observed in PT 9.0.1.0858."""
    groups: list[EtherChannelGroupStatus] = []
    group_row = re.compile(
        r"\s*(?P<group>\d+)\s+"
        r"(?P<port_channel>Po\d+)\((?P<flags>[A-Za-z]+)\)\s+"
        r"(?P<protocol>[A-Za-z0-9-]+)\s+"
        r"(?P<members>.+?)\s*"
    )
    member_value = re.compile(
        r"(?P<interface>[A-Za-z]+[A-Za-z0-9/.-]*)"
        r"\((?P<flag>[A-Za-z]+)\)"
    )
    for line in normalize_terminal_output(value).splitlines():
        match = group_row.fullmatch(line)
        if match is None:
            continue
        # LACP is the only protocol row backed by a captured PT 9.0.1.0858
        # fixture. PAgP and static/on stay unobservable until their real output
        # is captured instead of being accepted by a permissive regex.
        if match.group("protocol").casefold() != "lacp":
            continue
        members = tuple(
            EtherChannelMemberStatus(
                interface=item.group("interface"),
                flag=item.group("flag"),
            )
            for item in member_value.finditer(match.group("members"))
        )
        observed_members = " ".join(match.group("members").split())
        parsed_members = " ".join(f"{item.interface}({item.flag})" for item in members)
        if not members or parsed_members != observed_members:
            continue
        groups.append(
            EtherChannelGroupStatus(
                group_number=int(match.group("group")),
                port_channel=match.group("port_channel"),
                port_channel_flags=match.group("flags"),
                protocol=match.group("protocol"),
                members=members,
            )
        )
    return groups


def classify_show_etherchannel_summary(
    value: str,
    *,
    executed: bool = True,
) -> EtherChannelQueryClassification:
    """Classify the observed EtherChannel query response."""
    if not executed:
        return EtherChannelQueryClassification.QUERY_TIMEOUT
    if parse_show_etherchannel_summary(value):
        return EtherChannelQueryClassification.SUPPORTED_WITH_GROUPS
    return EtherChannelQueryClassification.PARSER_UNAVAILABLE


def parse_show_ip_ospf_neighbor(value: str) -> list[OspfNeighborStatusRow]:
    """Parse only the FULL DR/BDR rows observed in PT 9.0.1.0858."""
    rows: list[OspfNeighborStatusRow] = []
    row_pattern = re.compile(
        r"\s*(?P<neighbor>\d{1,3}(?:\.\d{1,3}){3})\s+"
        r"(?P<priority>\d+)\s+"
        r"(?P<state>FULL)/(?P<role>DR|BDR)\s+"
        r"(?P<dead_time>\d{2}:\d{2}:\d{2})\s+"
        r"(?P<address>\d{1,3}(?:\.\d{1,3}){3})\s+"
        r"(?P<interface>GigabitEthernet\d+/\d+)\s*"
    )
    for line in normalize_terminal_output(value).splitlines():
        match = row_pattern.fullmatch(line)
        if match is None:
            continue
        rows.append(
            OspfNeighborStatusRow(
                neighbor_id=match.group("neighbor"),
                priority=int(match.group("priority")),
                state=match.group("state"),
                role=match.group("role"),
                dead_time=match.group("dead_time"),
                address=match.group("address"),
                interface=match.group("interface"),
            )
        )
    return rows


def classify_show_ip_ospf_neighbor(
    value: str,
    *,
    executed: bool = True,
) -> OspfQueryClassification:
    """Classify the observed OSPF neighbor response."""
    if not executed:
        return OspfQueryClassification.QUERY_TIMEOUT
    if parse_show_ip_ospf_neighbor(value):
        return OspfQueryClassification.SUPPORTED_WITH_ROWS
    return OspfQueryClassification.PARSER_UNAVAILABLE


def parse_show_ip_route_ospf(value: str) -> list[OspfRouteStatusRow]:
    """Parse only the OSPF route row observed in PT 9.0.1.0858."""
    rows: list[OspfRouteStatusRow] = []
    row_pattern = re.compile(
        r"\s*(?P<code>O)\s+"
        r"(?P<prefix>\d{1,3}(?:\.\d{1,3}){3})"
        r"(?:/(?P<prefix_length>\d{1,2}))?\s+"
        r"\[(?P<distance>\d+)/(?P<metric>\d+)\]\s+"
        r"via\s+(?P<next_hop>\d{1,3}(?:\.\d{1,3}){3}),\s+"
        r"(?P<age>\d{2}:\d{2}:\d{2}),\s+"
        r"(?P<interface>GigabitEthernet\d+/\d+)\s*"
    )
    for line in normalize_terminal_output(value).splitlines():
        match = row_pattern.fullmatch(line)
        if match is None:
            continue
        prefix_length = (
            int(match.group("prefix_length"))
            if match.group("prefix_length") is not None
            else None
        )
        if prefix_length is not None and prefix_length > 32:
            continue
        rows.append(
            OspfRouteStatusRow(
                code=match.group("code"),
                prefix=match.group("prefix"),
                prefix_length=prefix_length,
                administrative_distance=int(match.group("distance")),
                metric=int(match.group("metric")),
                next_hop=match.group("next_hop"),
                age=match.group("age"),
                interface=match.group("interface"),
            )
        )
    return rows


def classify_show_ip_route_ospf(
    value: str,
    *,
    executed: bool = True,
) -> OspfQueryClassification:
    """Classify the observed OSPF route response."""
    if not executed:
        return OspfQueryClassification.QUERY_TIMEOUT
    if parse_show_ip_route_ospf(value):
        return OspfQueryClassification.SUPPORTED_WITH_ROWS
    return OspfQueryClassification.PARSER_UNAVAILABLE


_EIGRP_PROCESS_HEADER = re.compile(r"IP-EIGRP neighbors for process (?P<as_number>\d+)")


def _show_ip_eigrp_process_as(value: str) -> int | None:
    for line in normalize_terminal_output(value).splitlines():
        match = _EIGRP_PROCESS_HEADER.fullmatch(line.strip())
        if match is not None:
            return int(match.group("as_number"))
    return None


def parse_show_ip_eigrp_neighbors(value: str) -> list[EigrpNeighborStatusRow]:
    """Parse the EIGRP neighbor row observed in PT 9.0.1.0858."""
    row_pattern = re.compile(
        r"\s*(?P<handle>\d+)\s+"
        r"(?P<address>\d{1,3}(?:\.\d{1,3}){3})\s+"
        r"(?P<interface>\S+)\s+"
        r"(?P<hold>\d+)\s+"
        r"(?P<uptime>\d{2}:\d{2}:\d{2})\s+"
        r"(?P<srtt>\d+)\s+(?P<rto>\d+)\s+"
        r"(?P<queue>\d+)\s+(?P<sequence>\d+)\s*"
    )
    rows: list[EigrpNeighborStatusRow] = []
    for line in normalize_terminal_output(value).splitlines():
        match = row_pattern.fullmatch(line)
        if match is None:
            continue
        rows.append(
            EigrpNeighborStatusRow(
                handle=int(match.group("handle")),
                address=match.group("address"),
                interface=match.group("interface"),
                hold_seconds=int(match.group("hold")),
                uptime=match.group("uptime"),
                srtt_ms=int(match.group("srtt")),
                rto_ms=int(match.group("rto")),
                queue_count=int(match.group("queue")),
                sequence_number=int(match.group("sequence")),
            )
        )
    return rows


def classify_show_ip_eigrp_neighbors(
    value: str,
    *,
    executed: bool = True,
    expected_as_number: int | None = None,
) -> EigrpQueryClassification:
    """Classify the observed EIGRP neighbor response."""
    if not executed:
        return EigrpQueryClassification.QUERY_TIMEOUT
    observed_as = _show_ip_eigrp_process_as(value)
    if expected_as_number is not None and observed_as != expected_as_number:
        if observed_as is not None:
            return EigrpQueryClassification.PROCESS_MISMATCH
    if observed_as is not None and parse_show_ip_eigrp_neighbors(value):
        return EigrpQueryClassification.SUPPORTED_WITH_ROWS
    lines = tuple(
        line.strip()
        for line in normalize_terminal_output(value).splitlines()
        if line.strip()
    )
    if len(lines) == 3 and lines[0] == "show ip eigrp neighbors":
        process = re.fullmatch(
            r"IP-EIGRP neighbors for process (?P<as_number>\d+)",
            lines[1],
        )
        if process is not None and re.fullmatch(r"\S+[>#]", lines[2]):
            observed_empty_as = int(process.group("as_number"))
            if (
                expected_as_number is not None
                and observed_empty_as != expected_as_number
            ):
                return EigrpQueryClassification.PROCESS_MISMATCH
            return EigrpQueryClassification.SUPPORTED_EMPTY
    return EigrpQueryClassification.PARSER_UNAVAILABLE


def parse_show_ip_route_eigrp(value: str) -> list[EigrpRouteStatusRow]:
    """Parse the internal EIGRP route row observed in PT 9.0.1.0858."""
    row_pattern = re.compile(
        r"\s*(?P<code>D)\s+"
        r"(?P<prefix>\d{1,3}(?:\.\d{1,3}){3})/"
        r"(?P<prefix_length>\d{1,2})\s+"
        r"\[(?P<distance>\d+)/(?P<metric>\d+)\]\s+"
        r"via\s+(?P<next_hop>\d{1,3}(?:\.\d{1,3}){3}),\s+"
        r"(?P<age>\d{2}:\d{2}:\d{2}),\s+"
        r"(?P<interface>\S+)\s*"
    )
    rows: list[EigrpRouteStatusRow] = []
    for line in normalize_terminal_output(value).splitlines():
        match = row_pattern.fullmatch(line)
        if match is None:
            continue
        prefix_length = int(match.group("prefix_length"))
        if prefix_length > 32:
            continue
        rows.append(
            EigrpRouteStatusRow(
                code=match.group("code"),
                prefix=match.group("prefix"),
                prefix_length=prefix_length,
                administrative_distance=int(match.group("distance")),
                metric=int(match.group("metric")),
                next_hop=match.group("next_hop"),
                age=match.group("age"),
                interface=match.group("interface"),
            )
        )
    return rows


def classify_show_ip_route_eigrp(
    value: str,
    *,
    executed: bool = True,
) -> EigrpQueryClassification:
    """Classify the observed EIGRP route response."""
    if not executed:
        return EigrpQueryClassification.QUERY_TIMEOUT
    if parse_show_ip_route_eigrp(value):
        return EigrpQueryClassification.SUPPORTED_WITH_ROWS
    lines = tuple(
        line.strip()
        for line in normalize_terminal_output(value).splitlines()
        if line.strip()
    )
    if (
        len(lines) == 2
        and lines[0] == "show ip route eigrp"
        and re.fullmatch(r"\S+[>#]", lines[1])
    ):
        return EigrpQueryClassification.SUPPORTED_EMPTY
    return EigrpQueryClassification.PARSER_UNAVAILABLE


def parse_show_ip_protocols_eigrp(value: str) -> EigrpProtocolStatus | None:
    """Parse EIGRP AS and local router ID before PT's unqualified pager."""
    normalized = normalize_terminal_output(value)
    protocol = re.search(
        r'^\s*Routing Protocol is\s+"eigrp\s+(?P<as_number>\d+)\s*"',
        normalized,
        re.MULTILINE | re.IGNORECASE,
    )
    detail = re.search(
        r"^\s*EIGRP-IPv4 Protocol for AS\((?P<as_number>\d+)\)\s*$",
        normalized,
        re.MULTILINE,
    )
    router_id = re.search(
        r"^\s*Router-ID:\s*(?P<router_id>\d{1,3}(?:\.\d{1,3}){3})\s*$",
        normalized,
        re.MULTILINE,
    )
    if protocol is None or detail is None or router_id is None:
        return None
    as_number = int(protocol.group("as_number"))
    if as_number != int(detail.group("as_number")):
        return None
    return EigrpProtocolStatus(
        as_number=as_number,
        router_id=router_id.group("router_id"),
    )


# Packet Tracer indenta las entradas de red e interfaz pasiva con TAB, no con
# dos espacios: exigir espacios las hace invisibles.
_RIP_BLOCK_HEADER = re.compile(r'^\s*Routing Protocol is\s+"(?P<protocol>[^"]*)"')
_RIP_VERSION = re.compile(
    r"send\s+version\s+(?P<send>\d+),\s*receive\s+(?:version\s+)?(?P<recv>\d+)",
    re.IGNORECASE,
)
_RIP_NETWORKS_HEADER = re.compile(r"^\s*Routing for Networks:", re.IGNORECASE)
_RIP_PASSIVE_HEADER = re.compile(r"^\s*Passive Interface\(s\):", re.IGNORECASE)
_RIP_NETWORK_ENTRY = re.compile(r"[ \t]+(?P<network>\d{1,3}(?:\.\d{1,3}){3})[ \t]*")
_RIP_PASSIVE_ENTRY = re.compile(r"[ \t]+(?P<interface>[A-Za-z][A-Za-z0-9/.]*)[ \t]*")


def _rip_entries(
    block: list[str],
    header: re.Pattern[str],
    entry: re.Pattern[str],
) -> tuple[str, ...]:
    found: list[str] = []
    inside = False
    for line in block:
        if header.match(line):
            inside = True
            continue
        if not inside:
            continue
        match = entry.fullmatch(line)
        if match is not None:
            found.append(match.group(1))
            continue
        if line.strip():
            break
    return tuple(found)


def parse_show_ip_protocols_rip(value: str) -> RipProtocolStatus | None:
    """Lee el bloque RIP de `show ip protocols` tal como PT 9.0.1.0858 lo emite.

    Devuelve None cuando no hay proceso RIP, que es evidencia de ausencia y no
    un fallo de lectura. `show ip protocols` puede listar varios protocolos,
    así que el bloque se acota hasta el siguiente `Routing Protocol is`.
    """
    lines = normalize_terminal_output(value).splitlines()
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if (match := _RIP_BLOCK_HEADER.match(line)) is not None
            and match.group("protocol").strip().casefold() == "rip"
        ),
        None,
    )
    if start is None:
        return None
    block = [lines[start]]
    for line in lines[start + 1 :]:
        if _RIP_BLOCK_HEADER.match(line):
            break
        block.append(line)
    version_send: int | None = None
    version_recv: int | None = None
    auto_summary: bool | None = None
    for line in block:
        version = _RIP_VERSION.search(line)
        if version is not None and version_send is None:
            version_send = int(version.group("send"))
            version_recv = int(version.group("recv"))
        if "automatic network summarization is" in line.casefold():
            auto_summary = "not in effect" not in line.casefold()
    return RipProtocolStatus(
        version_send=version_send,
        version_recv=version_recv,
        auto_summary=auto_summary,
        networks=_rip_entries(block, _RIP_NETWORKS_HEADER, _RIP_NETWORK_ENTRY),
        passive_interfaces=_rip_entries(
            block,
            _RIP_PASSIVE_HEADER,
            _RIP_PASSIVE_ENTRY,
        ),
    )


# Capturado en vivo en R2-B fase 4 sobre PT 9.0.1.0858:
#
#     R       150.1.1.0/27 [120/1] via 150.1.1.86, 00:00:26, Serial0/0/0
#
# La interfaz NO se restringe a GigabitEthernet, como si hace el parser de
# OSPF: la ruta RIP calificada llega por una Serial, y anclar el nombre de
# familia la haria invisible.
_RIP_ROUTE_ROW = re.compile(
    r"\s*(?P<code>R)\s+"
    r"(?P<prefix>\d{1,3}(?:\.\d{1,3}){3})"
    r"(?:/(?P<prefix_length>\d{1,2}))?\s+"
    r"\[(?P<distance>\d+)/(?P<metric>\d+)\]\s+"
    r"via\s+(?P<next_hop>\d{1,3}(?:\.\d{1,3}){3}),\s+"
    r"(?P<age>\d{2}:\d{2}:\d{2}),\s+"
    r"(?P<interface>[A-Za-z][A-Za-z0-9/.]*)\s*"
)
_RIP_SINGLE_MASK_HEADER = re.compile(
    r"\s*\d{1,3}(?:\.\d{1,3}){3}/(?P<prefix_length>\d{1,2})\s+"
    r"is\s+subnetted,\s+\d+\s+subnets\s*",
    re.IGNORECASE,
)


def parse_show_ip_route_rip(value: str) -> list[RipRouteStatusRow]:
    """Lee sólo filas `R` completas de `show ip route rip`.

    Una fila sin distancia, metrica, siguiente salto o interfaz no se
    completa con supuestos: simplemente no es una fila.
    """
    rows: list[RipRouteStatusRow] = []
    inherited_prefix_length: int | None = None
    for line in normalize_terminal_output(value).splitlines():
        header = _RIP_SINGLE_MASK_HEADER.fullmatch(line)
        if header is not None:
            candidate = int(header.group("prefix_length"))
            inherited_prefix_length = candidate if candidate <= 32 else None
            continue
        if "variably subnetted" in line.casefold():
            inherited_prefix_length = None
        match = _RIP_ROUTE_ROW.fullmatch(line)
        if match is None:
            continue
        length = (
            int(match.group("prefix_length"))
            if match.group("prefix_length") is not None
            else inherited_prefix_length
        )
        if length is not None and length > 32:
            continue
        rows.append(
            RipRouteStatusRow(
                code=match.group("code"),
                prefix=match.group("prefix"),
                prefix_length=length,
                administrative_distance=int(match.group("distance")),
                metric=int(match.group("metric")),
                next_hop=match.group("next_hop"),
                age=match.group("age"),
                interface=match.group("interface"),
            )
        )
    return rows


_ROUTE_ADDRESS = r"\d{1,3}(?:\.\d{1,3}){3}"
_ROUTE_CODE = r"(?P<code>[A-Za-z]{1,2}\*?(?: (?:IA|E1|E2|N1|N2|EX|L1|L2|ia|su))?)"
_ROUTE_CONNECTED = re.compile(
    r"^" + _ROUTE_CODE + r"\s+(?P<network>" + _ROUTE_ADDRESS + r")"
    r"(?:/(?P<length>\d{1,2}))?\s+is directly connected,\s+(?P<interface>\S+)\s*$"
)
_ROUTE_VIA = re.compile(
    r"^" + _ROUTE_CODE + r"\s+(?P<network>" + _ROUTE_ADDRESS + r")"
    r"(?:/(?P<length>\d{1,2}))?\s+\[(?P<distance>\d+)/(?P<metric>\d+)\]\s+"
    r"via\s+(?P<next_hop>" + _ROUTE_ADDRESS + r")"
    r"(?:,\s+\d{1,2}:\d{2}:\d{2})?(?:,\s+(?P<interface>\S+))?\s*$"
)
_ROUTE_CONTINUATION = re.compile(
    r"^\s+\[(?P<distance>\d+)/(?P<metric>\d+)\]\s+via\s+"
    r"(?P<next_hop>" + _ROUTE_ADDRESS + r")"
    r"(?:,\s+\d{1,2}:\d{2}:\d{2})?(?:,\s+(?P<interface>\S+))?\s*$"
)
_ROUTE_SINGLE_MASK_HEADER = re.compile(
    r"^\s*"
    + _ROUTE_ADDRESS
    + r"/(?P<length>\d{1,2})\s+is subnetted,\s+\d+\s+subnets?\s*$",
    re.IGNORECASE,
)
_ROUTE_VARIABLE_HEADER = re.compile(
    r"^\s*" + _ROUTE_ADDRESS + r"/\d{1,2}\s+is variably subnetted,.*$",
    re.IGNORECASE,
)
_ROUTE_LIKE = re.compile(r"^(?:[A-Za-z]{1,2}\*?(?: [A-Za-z0-9]{1,2})?)\s+\d")
_ROUTE_GATEWAY = re.compile(r"^\s*Gateway of last resort is (?P<value>.+?)\s*$")
_ROUTE_HOST_FORM = re.compile(r"^\s*Default gateway is\b", re.IGNORECASE)


def parse_show_ip_route(value: str) -> RouteTableReading:
    """Parse one unfiltered `show ip route` into a typed routing table.

    The row shapes are IOS's: connected (`C`/`L`/`S` "is directly
    connected"), via (`[distance/metric] via next-hop`, optional age and
    interface), equal-cost continuation lines, and classful headers whose
    single mask a row without `/length` inherits. The routing-disabled host
    form of an L3 switch (`Default gateway is ...`) is reported as
    `routing_enabled=False`. Legend, echo and prompt lines are ignored; any
    other line that looks like a route and does not parse is kept in
    `unparsed`, which makes the table incomplete rather than silently
    shorter.
    """
    rows: list[ObservedRoute] = []
    unparsed: list[str] = []
    gateway = ""
    routing_enabled: bool | None = None
    header_seen = False
    inherited: int | None = None
    previous: ObservedRoute | None = None
    for raw in normalize_terminal_output(value).splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        gateway_match = _ROUTE_GATEWAY.fullmatch(line)
        if gateway_match is not None:
            gateway = gateway_match.group("value")
            header_seen = True
            routing_enabled = True
            continue
        if _ROUTE_HOST_FORM.match(line):
            routing_enabled = False
            header_seen = True
            continue
        header = _ROUTE_SINGLE_MASK_HEADER.fullmatch(line)
        if header is not None:
            candidate = int(header.group("length"))
            inherited = candidate if candidate <= 32 else None
            previous = None
            continue
        if _ROUTE_VARIABLE_HEADER.fullmatch(line):
            inherited = None
            previous = None
            continue
        continuation = _ROUTE_CONTINUATION.fullmatch(line)
        if continuation is not None:
            if previous is None:
                unparsed.append(line.strip())
                continue
            previous = ObservedRoute(
                code=previous.code,
                network=previous.network,
                prefix_length=previous.prefix_length,
                next_hop=continuation.group("next_hop"),
                interface=continuation.group("interface") or "",
                distance=int(continuation.group("distance")),
                metric=int(continuation.group("metric")),
            )
            rows.append(previous)
            continue
        match = _ROUTE_CONNECTED.fullmatch(line) or _ROUTE_VIA.fullmatch(line)
        if match is None:
            if _ROUTE_LIKE.match(line):
                unparsed.append(line.strip())
            previous = None
            continue
        length_text = match.group("length")
        length = int(length_text) if length_text is not None else inherited
        if length is None or length > 32:
            unparsed.append(line.strip())
            previous = None
            continue
        groups = match.groupdict()
        previous = ObservedRoute(
            code=match.group("code"),
            network=match.group("network"),
            prefix_length=length,
            next_hop=groups.get("next_hop") or "",
            interface=groups.get("interface") or "",
            distance=int(groups["distance"]) if groups.get("distance") else None,
            metric=int(groups["metric"]) if groups.get("metric") else None,
        )
        rows.append(previous)
    return RouteTableReading(
        rows=tuple(rows),
        unparsed=tuple(unparsed),
        gateway_of_last_resort=gateway,
        routing_enabled=routing_enabled,
        header_seen=header_seen,
    )


def command_is_unseen(before: str, after: str) -> bool:
    """Return whether the console added nothing but log lines and bare prompts.

    SP-2 E17 sent a `show`, read back an idle prompt without the command, and
    took it for a complete answer. A transcript that no longer continues
    `before` is not decided here, and neither is any other added text.
    """
    if (
        rendered_terminal_text(before).rstrip()
        == rendered_terminal_text(after).rstrip()
    ):
        return True
    window = fresh_command_window(before, after)
    return window.fresh and _adds_only_logs_and_prompts(window.output)


def _adds_only_logs_and_prompts(text: str) -> bool:
    """Return whether text holds no line that a command could have printed.

    A log line can share its row with the prompt or the pager it interrupted,
    and a partly redrawn pager leaves the beginning of its marker behind.
    """
    rows = (
        _PROMPT_OR_MARKER_PIECES.sub("", line.strip())
        for line in rendered_terminal_text(text).splitlines()
    )
    return not any(
        terminal_has_command_content(row) and not "--More--".startswith(row)
        for row in rows
    )


def _shows_overlapping_dispatches(window: str, command: str) -> bool:
    """Return whether one window holds more than one echo of its command.

    A query the console printed late can share the window of its repeat. The
    echo may have lost its first character to a pager.
    """
    echo = re.compile(
        rf"(?:\S*[>#]\s*)?{re.escape(command[0])}?{re.escape(command[1:])}"
    )
    lines = rendered_terminal_text(window).splitlines()
    return sum(echo.fullmatch(line.strip()) is not None for line in lines) > 1


def _page_text(value: str) -> str:
    """Return one page without its pager, keeping the next one on its own row.

    A redrawn prompt or a piece of the marker can precede the pager. The next
    page would continue that row, and its first line would be lost to parsers.
    """
    page = drop_pager_prompt(value)
    last = page.rpartition("\n")[2].strip()
    if has_active_pager(value) and last and _PROMPT_OR_MARKER_PIECES.fullmatch(last):
        return page + "\n"
    return page


def _shares_a_row_with_leftovers(page: str, prompt: str) -> bool:
    """Return whether a prompt or marker piece precedes command text on a row.

    Parsers anchor on whole rows, so such a row would silently lose its fact.
    """
    piece = f"{_MARKER_PIECE}|{re.escape(prompt)}" if prompt else _MARKER_PIECE
    for line in rendered_terminal_text(page).splitlines():
        found = re.match(rf"(?:\s*(?:{piece}))+", line)
        if found and terminal_has_command_content(line[found.end() :]):
            return True
    return False


def _pager_is_still_held(text: str) -> bool:
    """Return whether nothing but logs and prompts follows the last pager.

    Packet Tracer erases `--More--` when the pager moves. A marker that is still
    there means that its key was lost, even if a log line and a redrawn prompt
    make the console look idle, and whatever a partial redraw left before it.
    """
    _, marker, tail = rendered_terminal_text(text).rpartition("--More--")
    return bool(marker) and _adds_only_logs_and_prompts(tail)


def extract_terminal_command_window(
    before: str, after: str, command: str
) -> TerminalOutputWindow:
    """Aísla evidencia de la consulta actual sin confiar en historial IOS.

    Ya no se ancla buscando el texto del comando. Esa estrategia tenía dos
    fallas que sólo aparecen en sesiones largas y bajo corrupción de comandos:
    un comando corrompido no se encontraba nunca, y un comando repetido se
    anclaba a una ejecución ANTERIOR, atribuyendo salida stale como fresca.
    El anclaje ahora es por el mayor sufijo retenido del buffer.

    `query_echo_found` pasó a exigir eco EXACTO: que la ventana contenga el
    texto pedido en alguna línea no prueba que el terminal lo haya recibido.
    """
    window = fresh_command_window(before, after)
    if not window.fresh:
        return TerminalOutputWindow("", False, window.strategy.value)
    classification, _ = classify_echo(command, window.output)
    return TerminalOutputWindow(
        window.output,
        True,
        window.strategy.value,
        classification is DispatchClassification.DISPATCHED,
    )


@dataclass(frozen=True)
class _PagerCapture:
    """Resultado de UNA lectura logica, paginada o no.

    `complete` y `truncated` no son el mismo hecho negado: una captura que
    recorrio tres paginas y cerro en el prompt es COMPLETA aunque hubo
    paginacion, y una que encontro el pager y no pudo cerrar es TRUNCADA aunque
    su primera pagina se conserve como evidencia.
    """

    output: str
    pages: int
    complete: bool
    truncated: bool
    continuation: PagerContinuation
    transcript: str = ""
    failure_reason: str = ""

    @classmethod
    def not_encountered(cls, output: str, transcript: str) -> _PagerCapture:
        return cls(
            output, 1, True, False, PagerContinuation.NOT_ENCOUNTERED, transcript
        )

    @classmethod
    def not_qualified(cls, output: str, transcript: str) -> _PagerCapture:
        return cls(output, 1, False, True, PagerContinuation.NOT_QUALIFIED, transcript)

    @classmethod
    def completed(cls, output: str, pages: int, transcript: str) -> _PagerCapture:
        return cls(output, pages, True, False, PagerContinuation.COMPLETED, transcript)

    @classmethod
    def failed(
        cls,
        output: str,
        pages: int,
        transcript: str,
        reason: str,
    ) -> _PagerCapture:
        return cls(
            output,
            pages,
            False,
            True,
            PagerContinuation.FAILED,
            transcript,
            reason,
        )


_DISPATCH_SNAPSHOT_TAIL = 256
# Tope de forma, no de red: el run canonico enumera 290 devices.
_DISPATCH_SNAPSHOT_MAX_DEVICES = 4096


def _terminal_resolver_js(variable: str, prefer_command_prompt: bool) -> str:
    """Resolutor de terminal comun a la huella de despacho y a la atribucion.

    `prefer_command_prompt` existe porque un endpoint responde por
    `getCommandPrompt` y un IOS por `getCommandLine`. Huella, objetivo y
    candidatos se resuelven SIEMPRE con el mismo orden de accesores: comparar
    terminales obtenidas por caminos distintos no compararia lo mismo.
    """
    return (
        "var "
        + variable
        + "=function(dev){var r=null;"
        + (
            "try{if(dev&&typeof dev.getCommandPrompt==='function'){"
            "r=dev.getCommandPrompt();if(r)return r;}}catch(pe){}"
            if prefer_command_prompt
            else ""
        )
        + "try{if(dev&&typeof dev.getCommandLine==='function'){"
        "r=dev.getCommandLine();if(r)return r;}}catch(le){}return null;};"
    )


def execution_attribution_js(
    device_literal: str,
    baseline: str,
    command: str,
    *,
    prefer_command_prompt: bool = False,
) -> str:
    """Script que LEE la salida y ATRIBUYE una consulta IOS registrada.

    No pregunta "como se llama el device que pedi". Recorre la red y se queda
    con el unico device que puede haber producido esta sesion, ya sea porque su
    objeto terminal es el mismo al que se despacho, ya sea porque su
    transcripcion retiene el contexto de despacho con el comando detras. La
    salida devuelta sale de ESE device, no de una segunda busqueda por nombre:
    asi la evidencia y su procedencia no pueden venir de dos devices distintos.

    Es la autoridad `REGISTERED_QUERY_ATTRIBUTION_EVIDENCE`. El ping tipado no la
    usa: dos PCs con el mismo contexto seguido del mismo ping son
    indistinguibles por esta via, que es lo que Router3 midio en vivo. Ver
    `dispatch_delta_attribution_js`.
    """
    return "".join(
        (
            "try{var net=ipc.network();",
            _terminal_resolver_js("__term", prefer_command_prompt),
            "var d=net.getDevice(",
            device_literal,
            ");var t=__term(d);",
            "if(!t||typeof t.getOutput!=='function'){",
            "reportResult(JSON.stringify({found:false,",
            "failure_reason:'IOS terminal unavailable'}));}else{",
            "var base=",
            json.dumps(baseline),
            ";",
            "var cmd=",
            json.dumps(command),
            ";",
            # Anclar por el SUFIJO retenido, no por prefijo. Es la misma algebra de
            # frescura que `fresh_command_window` ya midio en este build: `after`
            # puede dejar de empezar por `before` sin haber perdido nada -- el pager
            # borra su `--More--` al salir, y un buffer largo rueda por la cabeza.
            # Exigir prefijo rechazaba justamente esas sesiones, que son frescas y
            # atribuibles.
            "var anchor=base;",
            "while(anchor.length&&anchor.charCodeAt(anchor.length-1)<=32)"
            "{anchor=anchor.substring(0,anchor.length-1);}",
            "if(anchor.length>512){anchor=anchor.substring(anchor.length-512);}",
            "var n=(typeof net.getDeviceCount==='function')?net.getDeviceCount():0;",
            "var byObject=[],byTranscript=[],outObject='',outTranscript='';",
            "for(var i=0;i<n;i++){var dev=null;",
            "try{dev=net.getDeviceAt(i);}catch(de){dev=null;}",
            "if(!dev)continue;var cl=__term(dev);",
            "if(!cl||typeof cl.getOutput!=='function')continue;",
            "var nm='';try{nm=String(dev.getName());}catch(ne){continue;}",
            "var co='';try{co=String(cl.getOutput());}catch(oe){continue;}",
            "if(cl===t){byObject.push(nm);outObject=co;}",
            # Contexto retenido MAS el comando despachado detras de el. El gemelo
            # ocioso no basta con compartir banner: tendria que haber recibido este
            # mismo comando justo despues de este mismo contexto, y los despachos
            # registrados van de a uno.
            "if(anchor!==''){var at=co.indexOf(anchor);",
            "if(at>=0&&co.substring(at+anchor.length).indexOf(cmd)>=0){",
            "byTranscript.push(nm);outTranscript=co;}}}",
            "var owner='',evidence='none',candidates=0,out='',",
            "candidateEvidence='none',candidateNames=[];",
            "if(byObject.length===1){owner=byObject[0];",
            "evidence='terminal_object_identity';candidates=1;out=outObject;",
            "candidateEvidence=evidence;candidateNames=byObject;}",
            "else if(byObject.length>1){candidates=byObject.length;",
            "candidateEvidence='terminal_object_identity';candidateNames=byObject;}",
            "else if(byTranscript.length===1){owner=byTranscript[0];",
            "evidence='session_transcript_continuity';candidates=1;",
            "out=outTranscript;candidateEvidence=evidence;",
            "candidateNames=byTranscript;}",
            "else if(byTranscript.length>1){candidates=byTranscript.length;",
            "candidateEvidence='session_transcript_continuity';",
            "candidateNames=byTranscript;}",
            "if(owner===''){out=String(t.getOutput());}",
            "reportResult(JSON.stringify({found:true,",
            "configuration_channel:out!==base,output:out,owner_name:owner,",
            "owner_evidence:evidence,owner_candidates:candidates,",
            "owner_candidate_evidence:candidateEvidence,",
            "owner_candidate_names:candidateNames,",
            "device_count:n}));}}catch(e){reportResult('ERROR:'+e);}",
        )
    )


def dispatch_snapshot_js(command: str, *, prefer_command_prompt: bool) -> str:
    """Huella de cada terminal enumerada, para el script que llama `enterCommand`.

    Tiene que ir en ese MISMO script y justo antes de `enterCommand`: asi ninguna
    salida del comando puede preceder a la huella. Deja el resultado en `__snap`,
    o `null` si la enumeracion fallo.

    Solo las terminales que YA contienen el comando llevan su cola. En las
    demas, cualquier aparicion posterior del comando es nueva por construccion
    -- un buffer que rueda solo pierde texto por la cabeza --, asi que basta su
    nombre, y el tamano no crece con transcripciones ajenas.
    """
    return "".join(
        (
            "var __snap=null;try{var __snapNet=ipc.network();",
            _terminal_resolver_js("__snapTerm", prefer_command_prompt),
            "var __snapCmd=",
            json.dumps(command),
            ";",
            "var __snapCount=(typeof __snapNet.getDeviceCount==='function')",
            "?__snapNet.getDeviceCount():0;var __snapDevices=[];",
            "for(var __snapI=0;__snapI<__snapCount;__snapI++){var __snapDev=null;",
            "try{__snapDev=__snapNet.getDeviceAt(__snapI);}catch(__snapDe){__snapDev=null;}",
            "var __snapName=null;try{if(__snapDev){__snapName=String(__snapDev.getName());}}",
            "catch(__snapNe){__snapName=null;}",
            "var __snapLine=__snapDev?__snapTerm(__snapDev):null;var __snapOut=null;",
            "if(__snapLine&&typeof __snapLine.getOutput==='function'){",
            "try{__snapOut=String(__snapLine.getOutput());}catch(__snapOe){__snapOut=null;}}",
            "if(__snapOut===null){__snapDevices.push([__snapName,-1]);}",
            "else if(__snapOut.indexOf(__snapCmd)<0){__snapDevices.push([__snapName,0]);}",
            "else{var __snapEnd=__snapOut.length;",
            "while(__snapEnd>0&&__snapOut.charCodeAt(__snapEnd-1)<=32){__snapEnd--;}",
            "__snapDevices.push([__snapName,1,__snapEnd,__snapOut.substring(",
            "Math.max(0,__snapEnd-",
            str(_DISPATCH_SNAPSHOT_TAIL),
            "),__snapEnd)]);}}",
            "__snap={device_count:__snapCount,devices:__snapDevices};",
            "}catch(__snapE){__snap=null;}",
        )
    )


def _dispatch_snapshot(value: object) -> dict[str, object] | None:
    """Acepta la huella solo con la forma exacta que emite `dispatch_snapshot_js`.

    Una huella parcial no es una huella: un device omitido que ejecuto dejaria
    de competir, asi que una sola entrada fuera de forma invalida el todo.
    """
    if not isinstance(value, dict):
        return None
    count = value.get("device_count")
    devices = value.get("devices")
    if (
        type(count) is not int
        or not 0 <= count <= _DISPATCH_SNAPSHOT_MAX_DEVICES
        or not isinstance(devices, list)
        or len(devices) != count
    ):
        return None
    accepted: list[list[object]] = []
    for item in devices:
        if (
            not isinstance(item, list)
            or not item
            or (item[0] is not None and not isinstance(item[0], str))
        ):
            return None
        if len(item) == 2 and type(item[1]) is int and item[1] in (-1, 0):
            accepted.append([item[0], item[1]])
        elif (
            len(item) == 4
            and type(item[1]) is int
            and item[1] == 1
            and type(item[2]) is int
            and isinstance(item[3], str)
            and 0 < len(item[3]) <= min(item[2], _DISPATCH_SNAPSHOT_TAIL)
        ):
            accepted.append([item[0], 1, item[2], item[3]])
        else:
            return None
    return {"device_count": count, "devices": accepted}


def dispatch_delta_attribution_js(
    device_literal: str,
    baseline: str,
    command: str,
    *,
    dispatch_snapshot: object,
    prefer_command_prompt: bool = False,
) -> str:
    """Script que LEE la salida y ATRIBUYE un ping por lo que cambio al despacharlo.

    La sesion pertenece al unico device enumerado cuya salida POSTERIOR a su
    propia huella (`dispatch_snapshot_js`) contiene el comando. Ni el nombre
    pedido ni el objeto que devolvio `getDevice` deciden nada: su nombre y su
    identidad salen de la misma busqueda que se esta auditando.

    Falla cerrado y nunca hacia otra autoridad:
    - sin huella valida no se atribuye, y el rechazo queda informado;
    - un device que contiene el comando y cuyo cambio no se puede ubicar
      respecto de su huella (nombre repetido, device nuevo, cola perdida,
      terminal que dejo de leerse) es un candidato no anclado y bloquea;
    - dos o mas candidatos quedan ambiguos.

    Si la cola ya no esta en su posicion porque el buffer rodo, basta que ALGUNA
    aparicion suya vaya seguida del comando. Para quien ejecuto siempre es
    cierto; para un device que no ejecuto, a lo sumo agrega un candidato falso,
    que vuelve ambigua la lectura y nunca elige dueno.
    """
    snapshot = _dispatch_snapshot(dispatch_snapshot)
    return "".join(
        (
            "try{var net=ipc.network();",
            _terminal_resolver_js("__term", prefer_command_prompt),
            "var d=net.getDevice(",
            device_literal,
            ");var t=__term(d);",
            "if(!t||typeof t.getOutput!=='function'){",
            "reportResult(JSON.stringify({found:false,",
            "failure_reason:'IOS terminal unavailable'}));}else{",
            "var base=",
            json.dumps(baseline),
            ";",
            "var cmd=",
            json.dumps(command),
            ";",
            "var snap=",
            json.dumps(snapshot),
            ";",
            "var n=(typeof net.getDeviceCount==='function')?net.getDeviceCount():0;",
            "var executed=[],executedOut=[],unanchored=[],refusal='none';",
            "if(snap===null){refusal='dispatch_snapshot_unavailable';}else{",
            # Alineado por nombre, no por indice: un device agregado durante la
            # consulta corre los indices sin cambiar quien ejecuto.
            "var prior={},priorCount={},seen={},current=[];",
            "for(var p=0;p<snap.devices.length;p++){var sp=snap.devices[p];",
            "if(sp[0]===null)continue;",
            "priorCount['#'+sp[0]]=(priorCount['#'+sp[0]]||0)+1;prior['#'+sp[0]]=sp;}",
            "for(var i=0;i<n;i++){var dev=null;",
            "try{dev=net.getDeviceAt(i);}catch(de){dev=null;}",
            "if(!dev)continue;var cl=__term(dev);",
            "if(!cl||typeof cl.getOutput!=='function')continue;",
            "var nm=null;try{nm=String(dev.getName());}catch(ne){nm=null;}",
            "var co=null;try{co=String(cl.getOutput());}catch(oe){co=null;}",
            "if(nm!==null){seen['#'+nm]=(seen['#'+nm]||0)+1;}",
            "current.push([nm,co]);}",
            "for(var c=0;c<current.length;c++){",
            "var cn=current[c][0],cc=current[c][1],label=cn===null?'':cn;",
            "var key=cn===null?null:'#'+cn;",
            "var entry=(key!==null&&seen[key]===1&&priorCount[key]===1)?prior[key]:null;",
            "if(cc===null){if(!entry||entry[1]!==-1){unanchored.push(label);}continue;}",
            "if(!entry||entry[1]===-1){",
            "if(cc.indexOf(cmd)>=0){unanchored.push(label);}continue;}",
            "if(entry[1]===0){",
            "if(cc.indexOf(cmd)>=0){executed.push(cn);executedOut.push(cc);}continue;}",
            "var end=entry[2],tail=entry[3],hit=false;",
            "if(cc.length>=end&&cc.substring(end-tail.length,end)===tail){",
            "hit=cc.substring(end).indexOf(cmd)>=0;}",
            "else{var at=cc.indexOf(tail);",
            "if(at<0){if(cc.indexOf(cmd)>=0){unanchored.push(label);}continue;}",
            "while(at>=0&&!hit){hit=cc.substring(at+tail.length).indexOf(cmd)>=0;",
            "at=cc.indexOf(tail,at+1);}}",
            "if(hit){executed.push(cn);executedOut.push(cc);}}}",
            "var owner='',evidence='none',candidates=0,out='',",
            "candidateEvidence='none',candidateNames=[];",
            "if(refusal==='none'){candidateNames=executed.concat(unanchored);",
            "candidates=candidateNames.length;",
            "if(candidates>0){candidateEvidence='dispatch_transcript_delta';}",
            "if(executed.length===1&&unanchored.length===0){owner=executed[0];",
            "evidence='dispatch_transcript_delta';out=executedOut[0];}}",
            "if(owner===''){out=String(t.getOutput());}",
            "reportResult(JSON.stringify({found:true,",
            "configuration_channel:out!==base,output:out,owner_name:owner,",
            "owner_evidence:evidence,owner_candidates:candidates,",
            "owner_candidate_evidence:candidateEvidence,",
            "owner_candidate_names:candidateNames,owner_refusal:refusal,",
            "device_count:n}));}}catch(e){reportResult('ERROR:'+e);}",
        )
    )


def classify_execution_identity(
    device_name: str,
    attribution: dict,
    *,
    accepted_evidence: frozenset[DeviceIdentityEvidence],
) -> dict[str, str]:
    """Clasifica la atribucion. Nunca deriva identidad del nombre pedido.

    `accepted_evidence` es la autoridad del ejecutor que la pide: una via que
    certifica a otro ejecutor no certifica a este.
    """
    owner = str(attribution.get("owner_name") or "")
    candidates = attribution.get("owner_candidates")
    evidence = _identity_evidence(attribution.get("owner_evidence"), accepted_evidence)
    # Un nombre sin via de atribucion reconocida no es atribucion. Aceptarlo
    # seria confiar en un dato cuya procedencia no se sabe, que es justamente
    # lo que este campo no puede hacer.
    if owner and evidence is not DeviceIdentityEvidence.NONE:
        return {
            "observed_device_name": owner,
            "device_identity_provenance": (
                DeviceIdentityProvenance.CONFIRMED_UNIQUE.value
                if owner == device_name
                else DeviceIdentityProvenance.MISMATCHED.value
            ),
            "device_identity_evidence": evidence.value,
        }
    return {
        "observed_device_name": "",
        "device_identity_provenance": (
            DeviceIdentityProvenance.AMBIGUOUS.value
            if type(candidates) is int and candidates > 1
            else DeviceIdentityProvenance.NOT_OBSERVED.value
        ),
        "device_identity_evidence": DeviceIdentityEvidence.NONE.value,
    }


def execution_identity_diagnostics(
    attribution: dict,
    *,
    accepted_evidence: frozenset[DeviceIdentityEvidence],
) -> dict[str, object]:
    """Candidatos y rechazo de una atribucion. Es diagnostico: no certifica."""
    raw_names = attribution.get("owner_candidate_names")
    names = (
        tuple(item for item in raw_names if isinstance(item, str) and item)
        if isinstance(raw_names, list)
        else ()
    )
    try:
        refusal = DeviceIdentityRefusal(
            str(attribution.get("owner_refusal") or DeviceIdentityRefusal.NONE.value)
        )
    except ValueError:
        refusal = DeviceIdentityRefusal.NONE
    return {
        "device_identity_candidate_evidence": _identity_evidence(
            attribution.get("owner_candidate_evidence"),
            accepted_evidence,
        ).value,
        "device_identity_candidate_names": names,
        "device_identity_refusal": refusal.value,
    }


def _identity_evidence(
    value: object,
    accepted: frozenset[DeviceIdentityEvidence],
) -> DeviceIdentityEvidence:
    """Una via desconocida, o ajena a este ejecutor, no se acepta como prueba."""
    try:
        evidence = DeviceIdentityEvidence(str(value))
    except ValueError:
        return DeviceIdentityEvidence.NONE
    return evidence if evidence in accepted else DeviceIdentityEvidence.NONE


class ControlledIosExecutor:
    """Ejecuta exclusivamente consultas IOS registradas; nunca CLI del usuario."""

    def __init__(
        self,
        send_and_wait: Callable[[str, float], str | None],
        *,
        clock: Callable[[], float] = monotonic,
        sleeper: Callable[[float], None] = sleep,
        remaining_budget: Callable[[], float] | None = None,
        max_query_calls: int | None = None,
        max_query_seconds: float | None = None,
    ) -> None:
        """Bind the registered IOS channel and bounded-wait controls."""
        if max_query_calls is not None and (
            isinstance(max_query_calls, bool)
            or not isinstance(max_query_calls, int)
            or max_query_calls < 1
        ):
            raise ValueError("IOS query bridge-call ceiling must be positive")
        if max_query_seconds is not None and (
            isinstance(max_query_seconds, bool)
            or not isinstance(max_query_seconds, (int, float))
            or not isfinite(max_query_seconds)
            or max_query_seconds <= 0
        ):
            raise ValueError("IOS query wall deadline must be positive and finite")
        self._raw_send_and_wait = send_and_wait
        self._max_query_calls = max_query_calls
        self._max_query_seconds = max_query_seconds
        self._query_calls_remaining: int | None = None
        self._query_call_exhausted = False
        self._query_deadline: float | None = None
        self._query_time_exhausted = False
        self._send_and_wait = self._bounded_send_and_wait
        self._pager_quarantine: set[str] = set()
        # Reloj y espera inyectables: las cotas de la captura paginada se miden
        # en lugar de dormirse, y una regresion puede recorrerlas sin gastar el
        # tiempo real que representan.
        self._clock = clock
        self._sleeper = sleeper
        self._remaining_budget = remaining_budget

    def _bounded_send_and_wait(self, script: str, timeout: float) -> str | None:
        if self._query_deadline is not None:
            remaining = self._query_deadline - self._clock()
            if remaining <= 0:
                self._query_time_exhausted = True
                return None
            timeout = min(timeout, remaining)
        if self._query_calls_remaining is not None:
            if self._query_calls_remaining <= 0:
                self._query_call_exhausted = True
                return None
            self._query_calls_remaining -= 1
        answer = self._raw_send_and_wait(script, timeout)
        if self._query_deadline is not None and self._clock() > self._query_deadline:
            self._query_time_exhausted = True
            return None
        return answer

    def wait_until_ready(
        self,
        device_name: str,
        *,
        timeout_seconds: float = 90.0,
        interval_seconds: float = 0.25,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
        remaining_seconds: Callable[[], float] | None = None,
    ) -> DeviceInitializationResult:
        """Wait for IOS boot with the shared waiter, separate from any SHOW.

        The clock, sleeper and remaining-allowance control are optional and
        forwarded only when a caller that owns a shorter budget supplies them.
        Without them the waiter keeps its own defaults, which every ordinary
        composition relies on.
        """
        name = json.dumps(device_name)
        controls: dict[str, Any] = {}
        if clock is not None:
            controls["clock"] = clock
        if sleeper is not None:
            controls["sleeper"] = sleeper
        if remaining_seconds is not None:
            controls["remaining_seconds"] = remaining_seconds
        return IosBootWaiter(
            lambda: self._terminal_state(name),
            timeout_seconds=timeout_seconds,
            interval_seconds=interval_seconds,
            **controls,
        ).wait()

    # Toda consulta registrada es un `show`: no muta nada, así que reintentar
    # es seguro por construcción. El techo es bajo a propósito -- si el
    # terminal corrompe dos despachos seguidos, insistir no lo arregla.
    _READ_ONLY_DISPATCH_ATTEMPTS = 3

    def execute(
        self,
        device_name: str,
        query_id: OperationalQueryId,
        *,
        interface: str = "",
    ) -> IosCommandResult:
        """Despacha una consulta registrada, reintentando sólo corrupción probada."""
        if not isinstance(query_id, OperationalQueryId):
            raise TypeError("Normal IOS execution accepts OperationalQueryId only.")
        self._query_calls_remaining = self._max_query_calls
        self._query_call_exhausted = False
        self._query_deadline = (
            self._clock() + self._max_query_seconds
            if self._max_query_seconds is not None
            else None
        )
        self._query_time_exhausted = False
        try:
            attempts = 1
            result = self._execute_once(device_name, query_id, interface=interface)
            while (
                attempts < self._READ_ONLY_DISPATCH_ATTEMPTS
                and not self._query_call_exhausted
                and not self._query_time_exhausted
                and (
                    self._is_retryable_corruption(result)
                    or result.failure_reason in {_COMMAND_NOT_SEEN, _DISPATCHES_OVERLAP}
                    or (
                        query_id in _REPEATED_AFTER_PAGER_FAILURE
                        and qualified_pager_retry_eligible(
                            result, expected_device_name=device_name
                        )
                    )
                )
            ):
                attempts += 1
                result = self._execute_once(device_name, query_id, interface=interface)
            if self._query_call_exhausted:
                result = replace(
                    result,
                    executed=False,
                    failure_reason="IOS query bridge-call ceiling exhausted.",
                )
            if self._query_time_exhausted:
                result = replace(
                    result,
                    executed=False,
                    failure_reason="IOS query wall deadline exhausted.",
                )
            return replace(result, dispatch_attempts=attempts)
        finally:
            self._query_calls_remaining = None
            self._query_deadline = None

    def qualify(
        self,
        device_name: str,
        query_id: IosQualificationQueryId,
    ) -> IosCommandResult:
        """Measure one closed read-only candidate outside the product registry."""
        if not isinstance(query_id, IosQualificationQueryId):
            raise TypeError("IOS qualification accepts IosQualificationQueryId only.")
        attempts = 1
        result = self._execute_once(device_name, query_id)
        while (
            attempts < self._READ_ONLY_DISPATCH_ATTEMPTS
            and self._is_retryable_corruption(result)
        ):
            attempts += 1
            result = self._execute_once(device_name, query_id)
        return replace(result, dispatch_attempts=attempts)

    @staticmethod
    def qualification_command(query_id: IosQualificationQueryId) -> str:
        """Return a hard-coded candidate; never accepts caller-supplied IOS."""
        if not isinstance(query_id, IosQualificationQueryId):
            raise TypeError("IOS qualification accepts IosQualificationQueryId only.")
        return _QUALIFICATION_COMMANDS[query_id]

    @staticmethod
    def _is_retryable_corruption(result: IosCommandResult) -> bool:
        """Exige dos pruebas, no una, antes de reintentar.

        El eco demuestra que el comando llegó corrompido, y el rechazo de IOS
        demuestra que ese comando corrompido no surtió efecto. Sin la segunda,
        reintentar sería reejecutar algo cuyo efecto no se conoce.
        """
        if not is_command_corrupted(
            DispatchClassification(result.dispatch_classification)
        ):
            return False
        return ios_rejection_reason(result.output) is not None

    def _execute_once(
        self,
        device_name: str,
        query_id: OperationalQueryId | IosQualificationQueryId,
        *,
        interface: str = "",
    ) -> IosCommandResult:
        started = monotonic()
        try:
            command = self._registered_command(query_id, interface=interface)
        except ValueError as exc:
            return IosCommandResult(
                device_name,
                query_id,
                False,
                failure_reason=str(exc),
                duration_ms=int((monotonic() - started) * 1000),
            )
        name, command_json = json.dumps(device_name), json.dumps(command)
        session = self._open_session(name)
        if session is not IosSessionState.EXEC_PROMPT_READY:
            return IosCommandResult(
                device_name,
                query_id,
                False,
                failure_reason="IOS session state: " + session.value,
                duration_ms=int((monotonic() - started) * 1000),
                session_state=session,
            )
        restore_user_mode = False
        if (
            query_id in _PRIVILEGED_QUERIES
            or query_id in _PRIVILEGED_QUALIFICATION_QUERIES
        ):
            current = self._terminal_state(name)
            if str(current.get("prompt") or "").strip().endswith(">"):
                if not self._enter_privileged_exec(name):
                    return IosCommandResult(
                        device_name,
                        query_id,
                        False,
                        failure_reason="IOS privileged EXEC mode was unavailable.",
                        duration_ms=int((monotonic() - started) * 1000),
                        session_state=session,
                    )
                restore_user_mode = True

        expected_prompt = ""

        def complete(result: IosCommandResult) -> IosCommandResult:
            if restore_user_mode:
                self._enter(name, "disable")
            return replace(result, expected_prompt=expected_prompt)

        js = "".join(
            (
                "try{var d=ipc.network().getDevice(",
                name,
                ");var t=d&&typeof d.getCommandLine==='function'?d.getCommandLine():null;",
                "if(!t||typeof t.enterCommand!=='function'||typeof t.getOutput!=='function'){reportResult(JSON.stringify({ok:false,reason:'IOS terminal unavailable'}));}",
                "else{var before=String(t.getOutput());var expectedPrompt=String(t.getPrompt());",
                _PAGER_GUARD_JS,
                "if(__pager){reportResult(JSON.stringify({ok:false,reason:'prompt_not_ready:pager_active'}));}",
                "else{t.enterCommand(",
                command_json,
                ");",
                "reportResult(JSON.stringify({ok:true,before:before,expected_prompt:expectedPrompt}));}}}catch(e){reportResult('ERROR:'+e);}",
            )
        )
        raw = self._send_and_wait(js, 10.0)
        elapsed = int((monotonic() - started) * 1000)
        if raw is None:
            return complete(
                IosCommandResult(
                    device_name,
                    query_id,
                    False,
                    failure_reason="IOS command submission timed out.",
                    duration_ms=elapsed,
                    session_state=session,
                )
            )
        if raw.startswith("ERROR:"):
            return complete(
                IosCommandResult(
                    device_name,
                    query_id,
                    False,
                    failure_reason=raw,
                    duration_ms=elapsed,
                    session_state=session,
                )
            )
        try:
            state = json.loads(raw)
        except json.JSONDecodeError:
            return complete(
                IosCommandResult(
                    device_name,
                    query_id,
                    False,
                    failure_reason="IOS terminal returned malformed JSON.",
                    duration_ms=elapsed,
                    session_state=session,
                )
            )
        if not state.get("ok"):
            reason = str(state.get("reason") or "IOS terminal unavailable.")
            refused = reason.startswith("prompt_not_ready")
            if refused:
                # El comando NO se envió: la guarda atómica lo impidió. Es un
                # fallo de barrera, no de la consulta, y no deja el terminal en
                # un estado ambiguo.
                self._pager_quarantine.add(name)
            return complete(
                IosCommandResult(
                    device_name,
                    query_id,
                    False,
                    failure_reason=reason,
                    duration_ms=elapsed,
                    session_state=session,
                    dispatch_classification=(
                        DispatchClassification.PROMPT_NOT_READY.value
                        if refused
                        else DispatchClassification.TRANSPORT_FAILED.value
                    ),
                )
            )
        expected_prompt = str(state.get("expected_prompt") or "").strip()
        baseline = str(state.get("before") or "")

        def observe() -> dict:
            read_js = "".join(
                (
                    "try{var d=ipc.network().getDevice(",
                    name,
                    ");var t=d&&typeof d.getCommandLine==='function'?d.getCommandLine():null;",
                    "var o=t&&typeof t.getOutput==='function'?String(t.getOutput()):'';",
                    "reportResult(JSON.stringify({found:!!d,configuration_channel:o!==",
                    json.dumps(baseline),
                    ",output:o}));}",
                    "catch(e){reportResult('ERROR:'+e);}",
                )
            )
            observed = self._send_and_wait(read_js, 3.0)
            if observed is None or observed.startswith("ERROR:"):
                return {
                    "found": False,
                    "failure_reason": observed or "IOS output timed out.",
                }
            try:
                current = json.loads(observed)
            except json.JSONDecodeError:
                return {"found": False, "failure_reason": "IOS output was malformed."}
            output = str(current.get("output") or "")
            # A fresh echo is only the start of a logical read.  PT renders a
            # command incrementally, so ``output != baseline`` can be true
            # before either a pager boundary or the closing EXEC prompt exists.
            # Calling that prefix complete turns an unfinished table into an
            # authoritative empty one.  Wait on terminal state, not byte change.
            current["configuration_channel"] = bool(
                current.get("found")
                and output != baseline
                and (has_active_pager(output) or terminal_is_idle(output))
                and not command_is_unseen(baseline, output)
            )
            return current

        def attribute() -> dict:
            """Lee la salida Y atribuye la sesion en la MISMA enumeracion."""
            attribution_js = execution_attribution_js(name, baseline, command)
            attributed = self._send_and_wait(attribution_js, 5.0)
            if attributed is None or attributed.startswith("ERROR:"):
                return {"found": False}
            try:
                return json.loads(attributed)
            except json.JSONDecodeError:
                return {"found": False}

        convergence = StateConvergenceWaiter(
            observe,
            timeout_seconds=self._bounded_wait(8.0),
            clock=self._clock,
            sleeper=self._sleeper,
            remaining_seconds=self._remaining_budget,
        ).wait()
        elapsed = int((monotonic() - started) * 1000)
        attribution = attribute()
        output = str(attribution.get("output") or "")
        identity = classify_execution_identity(
            device_name,
            attribution,
            accepted_evidence=REGISTERED_QUERY_ATTRIBUTION_EVIDENCE,
        )
        if (
            identity["device_identity_provenance"]
            == DeviceIdentityProvenance.MISMATCHED.value
        ):
            # La consulta corrio, pero sobre OTRO device. Devolver su salida
            # como evidencia del pedido seria exactamente la sustitucion que
            # esta barrera existe para impedir, asi que no se devuelve: ningun
            # consumidor puede certificar al device pedido con esto.
            return complete(
                IosCommandResult(
                    device_name,
                    query_id,
                    False,
                    failure_reason=(
                        f"DEVICE_PROVENANCE_MISMATCH: requested {device_name!r} but "
                        "the executing session is owned by "
                        f"{identity['observed_device_name']!r}."
                    ),
                    duration_ms=elapsed,
                    session_state=session,
                    **identity,
                )
            )
        window = extract_terminal_command_window(baseline, output, command)
        classification, echoed = classify_echo(command, window.output)
        capture = _PagerCapture.not_encountered(window.output, output)
        # A page held under a redrawn prompt looks idle; its capture then fails
        # closed below, where the pager is cancelled before any repeat.
        if has_active_pager(window.output) or _pager_is_still_held(window.output):
            # PT 9.0.1 rejects ``terminal length 0``, so the pager is a real and
            # frequent state. Una consulta CUALIFICADA lo recorre hasta cerrar
            # una lectura logica; cualquier otra conserva el comportamiento de
            # siempre -- primera pagina como evidencia y truncada.
            # `is_command_corrupted` también decide acá: si el eco demuestra
            # que IOS recibió otra cosa, la identidad de la consulta ya no es la
            # cualificada y recorrer su pager sería recorrer el de otro comando.
            if (
                query_id in _PAGINATION_QUALIFIED_QUERIES
                and window.fresh
                and not is_command_corrupted(classification)
            ):
                capture = self._capture_registered_pages(
                    name,
                    window=window.output,
                    transcript=output,
                    serial_prompt=(
                        expected_prompt
                        if query_id is OperationalQueryId.SHOW_CONTROLLERS_SERIAL
                        and window.query_echo_found
                        else None
                    ),
                )
            else:
                capture = _PagerCapture.not_qualified(window.output, output)
        if not capture.complete:
            # Cancel the documented TerminalLine interaction so a paginated SHOW
            # cannot poison the next registered query. Vale igual para la
            # captura cualificada que fallo: lo que quedo a medias es
            # exactamente lo que hay que aislar.
            pager_isolated = self._cancel_pager(name, capture.transcript or output)
            if not pager_isolated:
                self._pager_quarantine.add(name)
                # `complete` también acá: sin esto, una cancelación de pager no
                # confirmada dejaba el device en EXEC privilegiado para siempre,
                # porque era el único retorno que no restauraba el modo.
                return complete(
                    IosCommandResult(
                        device_name,
                        query_id,
                        False,
                        output=normalize_terminal_output(window.output),
                        failure_reason=(
                            "IOS pager cancellation could not be confirmed; "
                            "the terminal session remains isolated from new queries."
                        ),
                        duration_ms=elapsed,
                        session_state=IosSessionState.FAILED,
                        fresh_output_observed=window.fresh,
                        window_strategy=window.strategy,
                        truncated_by_pager=True,
                        pager_pages_captured=capture.pages,
                        pager_continuation=capture.continuation.value,
                        dispatch_classification=classification.value,
                        echo_observed=echoed,
                        **identity,
                    )
                )
        overlapping = _shows_overlapping_dispatches(
            window.output, command
        ) or _shows_overlapping_dispatches(capture.output, command)
        # The attributed transcript is a later reading than the one that went
        # idle, so its own end decides whether the answer is complete.
        # A capture that already failed keeps its own pager reason.
        unfinished = capture.complete and not (
            convergence.configuration_channel
            and (has_active_pager(output) or terminal_is_idle(output))
        )
        if overlapping or unfinished:
            return complete(
                IosCommandResult(
                    device_name,
                    query_id,
                    False,
                    output=normalize_terminal_output(window.output),
                    # Only a console that answered and still shows no trace of
                    # the command names it as not seen. Every registered query
                    # is read-only, so `execute` may then send it again.
                    failure_reason=(
                        _DISPATCHES_OVERLAP
                        if overlapping
                        else _COMMAND_NOT_SEEN
                        if attribution.get("found")
                        and command_is_unseen(baseline, output)
                        else "IOS command output did not converge."
                    ),
                    duration_ms=elapsed,
                    session_state=session,
                    fresh_output_observed=window.fresh,
                    window_strategy=window.strategy,
                    truncated_by_pager=capture.truncated,
                    pager_pages_captured=capture.pages,
                    pager_continuation=capture.continuation.value,
                    dispatch_classification=classification.value,
                    echo_observed=echoed,
                    **identity,
                )
            )
        if not window.fresh:
            return complete(
                IosCommandResult(
                    device_name,
                    query_id,
                    False,
                    failure_reason="No fresh current-command output window was observed.",
                    duration_ms=elapsed,
                    session_state=session,
                    window_strategy=window.strategy,
                    dispatch_classification=classification.value,
                    echo_observed=echoed,
                    **identity,
                )
            )
        if is_command_corrupted(classification):
            # NO se clasifica como consulta rechazada: IOS jamás recibió la
            # consulta pedida, así que su `% Invalid input` no habla de ella.
            return complete(
                IosCommandResult(
                    device_name,
                    query_id,
                    False,
                    output=normalize_terminal_output(window.output),
                    failure_reason=(
                        f"COMMAND_DISPATCH_MISMATCH: requested {command!r} but the "
                        f"terminal echoed {echoed!r}."
                    ),
                    duration_ms=elapsed,
                    session_state=session,
                    fresh_output_observed=True,
                    window_strategy=window.strategy,
                    truncated_by_pager=capture.truncated,
                    pager_pages_captured=capture.pages,
                    pager_continuation=capture.continuation.value,
                    dispatch_classification=classification.value,
                    echo_observed=echoed,
                    **identity,
                )
            )
        return complete(
            IosCommandResult(
                device_name,
                query_id,
                True,
                output=normalize_terminal_output(capture.output),
                failure_reason=capture.failure_reason,
                duration_ms=elapsed,
                session_state=session,
                fresh_output_observed=True,
                window_strategy=window.strategy,
                truncated_by_pager=capture.truncated,
                output_complete=capture.complete,
                pager_pages_captured=capture.pages,
                pager_continuation=capture.continuation.value,
                dispatch_classification=classification.value,
                echo_observed=echoed,
                **identity,
            )
        )

    @staticmethod
    def _registered_command(
        query_id: OperationalQueryId | IosQualificationQueryId,
        *,
        interface: str,
    ) -> str:
        if isinstance(query_id, IosQualificationQueryId):
            if interface:
                raise ValueError(
                    "This closed IOS qualification does not accept an interface."
                )
            return ControlledIosExecutor.qualification_command(query_id)
        if query_id in _INTERFACE_COMMANDS:
            if not _INTERFACE_NAME.fullmatch(interface):
                raise ValueError(
                    "A registered interface query requires a valid interface name."
                )
            return _INTERFACE_COMMANDS[query_id].format(interface=interface)
        if interface:
            raise ValueError("This registered IOS query does not accept an interface.")
        return _COMMANDS[query_id]

    def _capture_registered_pages(
        self,
        name: str,
        *,
        window: str,
        transcript: str,
        serial_prompt: str | None = None,
    ) -> _PagerCapture:
        """Recorre el pager hasta cerrar UNA lectura logica, o falla cerrado.

        Sólo la llaman las consultas de `_PAGINATION_QUALIFIED_QUERIES`. No
        recibe ni acepta ningún comando: la única interacción que emite es la
        tecla que el propio `--More--` consume, y toda la mecánica de páginas
        queda por debajo de quien pide la consulta.

        La captura es de sólo lectura de punta a punta y está atada a la misma
        página inicial: cada página nueva tiene que ser una continuación
        atribuible del transcript anterior, así que ninguna mutación ajena
        puede intercalarse dentro de la misma lectura lógica sin romper esa
        atribución -- y romperla es fallar, no continuar.
        """
        started = self._clock()
        # Identidad de sesión tomada al abrir la captura. `getPrompt()` puede
        # venir vacío mientras el pager está activo, y vacío NO es evidencia de
        # nada: sólo se rechaza cuando ambos prompts existen y difieren.
        session_prompt = str(self._terminal_state(name).get("prompt") or "").strip()
        if serial_prompt is not None:
            if serial_prompt and session_prompt and serial_prompt != session_prompt:
                serial_prompt = ""
            else:
                serial_prompt = serial_prompt or session_prompt
        assembled = _page_text(window)
        current = transcript
        previous_page = ""
        pages = 1
        if not has_active_pager(current):
            return _PagerCapture.failed(
                assembled,
                pages,
                current,
                "IOS output carried a pager marker without an active pager to "
                "continue; the capture cannot be completed.",
            )
        while True:
            if pages >= _PAGER_MAX_PAGES:
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    "IOS pager continuation exceeded its bounded page limit "
                    f"of {_PAGER_MAX_PAGES}.",
                )
            own_remaining = _PAGER_CAPTURE_DEADLINE_SECONDS - (self._clock() - started)
            remaining = self._bounded_wait(own_remaining)
            if remaining <= 0:
                # Two different boundaries end this capture, and naming the
                # wrong one sends a reader looking for a pager that was never
                # slow. `_bounded_wait` also applies the caller's allowance,
                # so the capture's own deadline is only the cause when the
                # capture's own deadline is what actually ran out.
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    (
                        "IOS pager continuation exceeded its bounded deadline "
                        f"of {_PAGER_CAPTURE_DEADLINE_SECONDS:.0f}s."
                        if own_remaining <= 0
                        else "IOS pager continuation stopped on the caller's "
                        "remaining allowance, before its own bounded deadline "
                        f"of {_PAGER_CAPTURE_DEADLINE_SECONDS:.0f}s."
                    ),
                )
            # CP03: all six controllers paged immediately after their final
            # counter. One space erased the marker and returned two prompts.
            footer = serial_prompt is not None and current.endswith(
                "\n0 aborted short frames\n --More-- "
            )
            state = None
            for attempt in range(self._READ_ONLY_DISPATCH_ATTEMPTS):
                # A repeated key is delivered only if the console still shows
                # the same transcript in that same call, so no page is skipped.
                if not self._advance_pager(name, unchanged=current if attempt else ""):
                    return _PagerCapture.failed(
                        assembled,
                        pages,
                        current,
                        "IOS pager continuation key was not delivered.",
                    )
                state = self._await_pager_progress(
                    name,
                    current,
                    footer_prompt=serial_prompt if footer else None,
                    timeout_seconds=self._bounded_wait(
                        min(_PAGER_PAGE_TIMEOUT_SECONDS, remaining)
                    ),
                )
                own_remaining = _PAGER_CAPTURE_DEADLINE_SECONDS - (
                    self._clock() - started
                )
                remaining = self._bounded_wait(own_remaining)
                if footer or state is not None or remaining <= 0:
                    break
            if state is not None and own_remaining <= 0:
                # A page that arrived after the deadline is not evidence.
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    "IOS pager continuation exceeded its bounded deadline "
                    f"of {_PAGER_CAPTURE_DEADLINE_SECONDS:.0f}s.",
                )
            if state is None:
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    "IOS pager produced no continuation page within the bounded wait.",
                )
            if not state.get("found") or not state.get("terminal"):
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    "IOS pager continuation lost the device terminal.",
                )
            prompt = str(state.get("prompt") or "").strip()
            if session_prompt and prompt and prompt != session_prompt:
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    "IOS pager continuation observed a different terminal "
                    f"session: {session_prompt!r} became {prompt!r}.",
                )
            after = str(state.get("output") or "")
            page = fresh_command_window(current, after)
            if not page.fresh:
                # El transcript no continúa al anterior: rodó más allá de todo
                # anclaje o pertenece a otra sesión. Pegarlo igual sería
                # reconstruir una lectura con un agujero adentro.
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    "IOS pager continuation window could not be attributed to "
                    f"this capture ({page.strategy.value}).",
                )
            captured = _page_text(page.output)
            if not state.get("pager_progress_ready"):
                if not terminal_has_command_content(captured):
                    reason = (
                        "IOS pager produced no command continuation page "
                        "within the bounded wait."
                    )
                elif not (has_active_pager(after) or terminal_is_idle(after)):
                    reason = "IOS pager continuation ended without a command prompt."
                else:
                    reason = (
                        "IOS pager continuation did not establish semantic "
                        "page progress within the bounded wait."
                    )
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    after,
                    reason,
                )
            if not captured.strip():
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    after,
                    "IOS pager continuation produced no new output.",
                )
            if _shares_a_row_with_leftovers(captured, prompt or session_prompt):
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    after,
                    "IOS pager continuation mixed leftover terminal text with "
                    "command output.",
                )
            if captured == previous_page:
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    after,
                    "IOS pager continuation repeated the same page without progress.",
                )
            assembled += captured
            previous_page = captured
            current = after
            pages += 1
            if len(assembled) > _PAGER_MAX_BYTES:
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    "IOS pager continuation exceeded its bounded byte limit "
                    f"of {_PAGER_MAX_BYTES}.",
                )
            if has_active_pager(after):
                continue
            if not terminal_is_idle(after):
                # Ni pager ni prompt: no hay forma de saber si la salida
                # terminó. Un final ambiguo no es un final.
                return _PagerCapture.failed(
                    assembled,
                    pages,
                    current,
                    "IOS pager continuation ended without a command prompt.",
                )
            return _PagerCapture.completed(assembled, pages, current)

    def _await_pager_progress(
        self,
        name: str,
        previous: str,
        *,
        timeout_seconds: float,
        footer_prompt: str | None = None,
    ) -> dict | None:
        """Espera observable a la página siguiente; nunca un sleep a ciegas."""
        last: dict = {}

        def inspect() -> dict:
            nonlocal last
            state = self._terminal_state(name)
            after = str(state.get("output") or "")
            state["pager_progress_observed"] = after != previous
            page = fresh_command_window(previous, after)
            if footer_prompt is not None:
                # This is a close, never a license to advance a held pager.
                # Compare the whole raw transcript before any rendering.
                state["configuration_channel"] = bool(
                    page.fresh
                    and re.fullmatch(r"[^\s>#]+#", footer_prompt)
                    and state.get("prompt") == footer_prompt
                    and after
                    == previous.removesuffix(" --More-- ")
                    + "\n"
                    + footer_prompt
                    + "\n"
                    + footer_prompt
                )
                last = state
                return state
            captured = drop_pager_prompt(page.output) if page.fresh else ""
            state["configuration_channel"] = bool(
                not _adds_only_logs_and_prompts(captured)
                and (
                    has_active_pager(after)
                    or (
                        terminal_is_idle(after)
                        and not _pager_is_still_held(page.output)
                    )
                )
            )
            last = state
            return state

        converged = StateConvergenceWaiter(
            inspect,
            timeout_seconds=timeout_seconds,
            clock=self._clock,
            sleeper=self._sleeper,
            remaining_seconds=self._remaining_budget,
        ).wait()
        last["pager_progress_ready"] = bool(
            converged.configuration_channel,
        )
        return (
            last
            if (converged.configuration_channel or last.get("pager_progress_observed"))
            else None
        )

    def _advance_pager(self, name: str, *, unchanged: str = "") -> bool:
        """Entrega al `--More--` la única tecla que consume, y nada más.

        Es la misma interacción documentada de `TerminalLine` que ya usa
        `_cancel_pager`, con otra tecla. No es un comando: el pager se come el
        carácter antes de que llegue al CLI -- la mecánica que este repositorio
        midió al ver un despacho perder su primer carácter -- así que esto no
        abre ninguna vía de IOS crudo.
        """
        return self._deliver_pager_key(
            name, _PAGER_CONTINUATION_KEY, unchanged=unchanged
        )

    def _deliver_pager_key(self, name: str, key: str, *, unchanged: str) -> bool:
        """Deliver one key, or nothing if `unchanged` is no longer the transcript."""
        js = (
            "try{var d=ipc.network().getDevice(" + name + ");"
            "var t=d&&typeof d.getCommandLine==='function'?d.getCommandLine():null;"
            "var __expected=" + json.dumps(unchanged) + ";"
            "if(!t||typeof t.enterCommand!=='function'){reportResult('{\"ok\":false}');}"
            "else if(__expected!==''&&String(t.getOutput())!==__expected){"
            'reportResult(\'{"ok":false,"reason":"transcript_changed"}\');}'
            "else{t.enterCommand(" + key + ");"
            "reportResult('{\"ok\":true}');}}catch(e){reportResult('ERROR:'+e);}"
        )
        # A changed transcript means the earlier key worked after all.
        return self._send_and_wait(js, 5.0) in {
            '{"ok":true}',
            '{"ok":false,"reason":"transcript_changed"}',
        }

    def _cancel_pager(self, name: str, paged_output: str) -> bool:
        """Leave the pager, repeating a lost key only while the pager is held.

        A log line or a blank redraw changes the transcript but not the pager,
        so each repeat is guarded by a new reading instead of the first one.
        """

        def cancelled(state: dict) -> bool:
            output = str(state.get("output") or "")
            return (
                self._is_exec_prompt(state)
                and output != paged_output
                and not _has_active_pager(output)
            )

        held = ""
        for _attempt in range(self._READ_ONLY_DISPATCH_ATTEMPTS):
            if not self._deliver_pager_key(
                name, "String.fromCharCode(3)", unchanged=held
            ):
                return False
            if self._wait_for(name, cancelled):
                return True
            if (
                self._query_call_exhausted
                or self._query_time_exhausted
                or self._bounded_wait(1.0) <= 0
            ):
                return False
            state = self._terminal_state(name)
            if cancelled(state):
                return True
            held = str(state.get("output") or "")
            if not _pager_is_still_held(held):
                return False
        return False

    def _open_session(self, name: str) -> IosSessionState:
        """Reach an EXEC prompt with a bounded number of console openings.

        SP-2 E16 answered a 1941's setup dialog, entered Return, and saw no
        prompt for the whole wait. Each opening reads the console again and
        answers only what it shows; no query has been dispatched yet. Only an
        expired wait is repeated: a lost terminal, a booting device and an
        exhausted query budget end the opening at once.
        """
        session = self._prepare_session(name)
        for _attempt in range(self._READ_ONLY_DISPATCH_ATTEMPTS - 1):
            if (
                session is not IosSessionState.TIMEOUT
                or self._query_call_exhausted
                or self._query_time_exhausted
                or self._bounded_wait(1.0) <= 0
            ):
                break
            session = self._prepare_session(name)
        return session

    def _prepare_session(self, name: str) -> IosSessionState:
        state = self._terminal_state(name)
        if not state.get("found") or not state.get("terminal"):
            return IosSessionState.FAILED
        if state.get("booting") is True:
            return IosSessionState.WAITING_FOR_BOOT
        if name in self._pager_quarantine or _has_active_pager(
            str(state.get("output") or ""),
        ):
            if not self._cancel_pager(name, str(state.get("output") or "")):
                self._pager_quarantine.add(name)
                return IosSessionState.FAILED
            self._pager_quarantine.discard(name)
            state = self._terminal_state(name)
            if _has_active_pager(str(state.get("output") or "")):
                self._pager_quarantine.add(name)
                return IosSessionState.FAILED
        content = (
            str(state.get("prompt") or "") + "\n" + str(state.get("output") or "")
        ).casefold()
        if self._is_exec_prompt(state):
            return IosSessionState.EXEC_PROMPT_READY
        # The transcript keeps an answered dialog, so the later text decides:
        # answering `no` again at a waiting console would enter a command.
        if content.rfind(_SETUP_DIALOG) > content.rfind("press return to get started"):
            if not self._enter(name, "no"):
                return IosSessionState.FAILED
            if not self._wait_for(
                name,
                lambda current: (
                    "press return to get started"
                    in str(current.get("output") or "").casefold()
                ),
            ):
                return IosSessionState.TIMEOUT
            if not self._enter(name, ""):
                return IosSessionState.FAILED
            return (
                IosSessionState.EXEC_PROMPT_READY
                if self._wait_for(name, self._is_exec_prompt)
                else IosSessionState.TIMEOUT
            )
        if "press return to get started" in content:
            if not self._enter(name, ""):
                return IosSessionState.FAILED
            return (
                IosSessionState.EXEC_PROMPT_READY
                if self._wait_for(name, self._is_exec_prompt)
                else IosSessionState.TIMEOUT
            )
        return IosSessionState.FAILED

    @staticmethod
    def _is_exec_prompt(state: dict) -> bool:
        prompt = str(state.get("prompt") or "").strip()
        # getOutput() conserva el transcript completo, incluso el setup dialog
        # ya terminado. El prompt actual es la señal operacional; reinterpretar
        # el histórico como estado presente impedía llegar a Router>/Router#.
        return bool(
            prompt
            and prompt.endswith((">", "#"))
            and _SETUP_DIALOG not in prompt.casefold()
        )

    def _enter_privileged_exec(self, name: str) -> bool:
        """Reach `#` with a bounded number of `enable` entries.

        SP-2 E15 accepted one `enable` on a 1941 and polled `Router>` for the
        whole wait, so the registered read never left. `enable` is idempotent
        and no query has been dispatched yet, so entering it again repeats no
        unknown effect. A refused entry (lost terminal, active pager) and an
        exhausted query budget still end the transition at once.
        """
        for attempt in range(self._READ_ONLY_DISPATCH_ATTEMPTS):
            # A repeat is entered only if the same bridge call still sees the
            # user prompt: an enable secret would take it as a password.
            if not self._enter(name, "enable", at_user_prompt=attempt > 0):
                return False
            if self._wait_for(
                name,
                lambda state: str(state.get("prompt") or "").strip().endswith("#"),
            ):
                return True
            if (
                self._query_call_exhausted
                or self._query_time_exhausted
                or self._bounded_wait(1.0) <= 0
            ):
                return False
        return False

    def _enter(self, name: str, command: str, *, at_user_prompt: bool = False) -> bool:
        """Transición de modo (`enable`/`disable`) o respuesta al setup dialog.

        Lleva la misma guarda atómica que el despacho de consultas: un `enable`
        que llega como `nable` deja la sesión en un estado que después se lee
        como "modo privilegiado no disponible", ocultando la causa real.
        `_cancel_pager` queda deliberadamente fuera: ahí la tecla que el pager
        consume es justamente lo que se quiere entregar.
        """
        js = (
            "try{var d=ipc.network().getDevice(" + name + ");"
            "var t=d&&typeof d.getCommandLine==='function'?d.getCommandLine():null;"
            "if(!t||typeof t.enterCommand!=='function'){reportResult('{\"ok\":false}');}"
            "else{var before=String(t.getOutput());"
            + _PAGER_GUARD_JS
            + 'if(__pager){reportResult(\'{"ok":false,"reason":"pager_active"}\');}'
            + _USER_PROMPT_GUARD_JS * at_user_prompt
            + "else{t.enterCommand("
            + json.dumps(command)
            + ");"
            "reportResult('{\"ok\":true}');}}}catch(e){reportResult('ERROR:'+e);}"
        )
        response = self._send_and_wait(js, 5.0)
        # A changed prompt may be the earlier entry taking effect late; the
        # caller's own wait decides.
        return response in {'{"ok":true}', '{"ok":false,"reason":"prompt_changed"}'}

    def _terminal_state(self, name: str) -> dict:
        js = (
            "try{var d=ipc.network().getDevice("
            + name
            + ");var t=d&&typeof d.getCommandLine==='function'?d.getCommandLine():null;reportResult(JSON.stringify({found:!!d,booting:d&&typeof d.isBooting==='function'?!!d.isBooting():null,terminal:!!t,terminal_available:!!t,terminal_kind:'ios_command_line',prompt:t&&typeof t.getPrompt==='function'?String(t.getPrompt()):'',output:t&&typeof t.getOutput==='function'?String(t.getOutput()):''}));}catch(e){reportResult('ERROR:'+e);}"
        )
        raw = self._send_and_wait(js, 3.0)
        try:
            return json.loads(raw or "{}")
        except json.JSONDecodeError:
            return {}

    def _wait_for(self, name: str, predicate: Callable[[dict], bool]) -> bool:
        def inspect() -> dict:
            current = self._terminal_state(name)
            current["configuration_channel"] = predicate(current)
            return current

        return (
            StateConvergenceWaiter(
                inspect,
                timeout_seconds=self._bounded_wait(8.0),
                clock=self._clock,
                sleeper=self._sleeper,
                remaining_seconds=self._remaining_budget,
            )
            .wait()
            .configuration_channel
        )

    def _bounded_wait(self, seconds: float) -> float:
        """Cap a nested waiter when this executor has a caller-owned budget."""
        return min(
            max(0.0, seconds),
            max(0.0, self._remaining_budget())
            if self._remaining_budget is not None
            else float("inf"),
            max(0.0, self._query_deadline - self._clock())
            if self._query_deadline is not None
            else float("inf"),
        )
