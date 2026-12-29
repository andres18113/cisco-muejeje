"""Transporte por archivo entre el servidor MCP y el Script Engine de Packet Tracer.

Por qué existe, además del bridge HTTP:
El polling HTTP vive en el webview de la extensión (la ventana). Si el usuario la
cierra, el webview muere y PT deja de ejecutar comandos — aunque la extensión
siga instalada. El Script Engine, en cambio, corre SIEMPRE que PT está abierto
(sin ventana), tiene setInterval y acceso a archivos, pero NO tiene
XMLHttpRequest. Así que el canal con el Script Engine no puede ser HTTP: es un
buzón de archivos.

Coexistencia (no reemplazo): HTTP sigue siendo el canal cuando la ventana está
abierta; este canal toma el relevo cuando está cerrada. El enrutado (elegir uno
por request, nunca ambos) vive en el adaptador; acá solo está el transporte.

Seguridad: el buzón vive bajo %LOCALAPPDATA% con ACL de usuario, igual que el
token. Una página web del navegador no puede escribir un archivo local, así que
este canal no tiene el vector CORS que obligó a autenticar el HTTP. La confianza
es la misma que el modelo de amenaza ya asume: el usuario local.

Protocolo (un archivo por request, escritura atómica tmp+rename):
    Python  ─ escribe req_<seq>.js  (atómico) ─►  Script Engine
    Python  ◄─ lee/borra res_<seq>.txt        ─   escribe res, borra req
    Script Engine toca alive.txt cada tick (heartbeat de vida)

Cancelación y timeout:
Al vencer, Python RETIRA el req en vez de dejarlo. El Script Engine lee y
evalúa dentro del mismo tick y borra el req sólo al terminar, así que un
`unlink` con ENOENT prueba que la ejecución ya se completó. Un `unlink`
exitoso, en cambio, prueba únicamente que NO se había completado: el motor
pudo haber leído el contenido y estar evaluándolo. Ver `RequestDisposition`.

Límite conocido, y por qué ningún valor afirma cancelación:
el Script Engine desplegado no publica marca de *claim*, así que "leído y
evaluando" no se distingue de "nunca leído" por el filesystem. Tampoco existe
cota superior probada del tiempo que puede tardar una evaluación ya empezada,
de modo que no observar la respuesta durante una ventana acotada no prueba que
no vaya a llegar. Por eso el caso se llama WITHDRAWN_NO_EXECUTION_OBSERVED y
no "cancelado": nombra la observación, no una garantía.

Corrección diferida que vuelve esa clasificación demostrable (requiere
recompilar el .pts, cuyas dependencias de PTBuilder no se redistribuyen desde
este repo, por lo que no se aplicó acá): que el Script Engine escriba un
marcador `run_<name>.txt` ANTES de leer el req, y lo borre al terminar.
Entonces Python, tras un `unlink` exitoso, sólo tiene que mirar el marcador:
ausente prueba que la evaluación no había empezado, porque el `getFileContents`
posterior fallaría sobre un archivo ya retirado. Sólo usa APIs ya confirmadas
del systemFileManager (`writePlainTextToFile`, `removeFile`); en particular NO
depende de un `renameFile`, que no está en la superficie medida.
"""

from __future__ import annotations

import os
import secrets
import stat
import time
from enum import Enum, StrEnum
from pathlib import Path

from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from .bridge_token import token_dir
from .transport_outcome import BridgeDispatchOutcome, sanitized_detail

# Subdirectorio del buzón, bajo el mismo dir del token.
_BRIDGE_SUBDIR = "bridge"

# El Script Engine se considera vivo si tocó alive.txt hace menos que esto.
HEARTBEAT_FRESH_S = 6.0

# Ventana acotada para observar si un request cancelado alcanzó a ejecutarse.
# No es un sleep para "arreglar" la carrera: el request ya fue cancelado antes
# de esperar. Es el tiempo que se le da al Script Engine para publicar la
# respuesta de una evaluación que ya estaba en curso. Su tick rápido es de
# 250 ms y la evaluación es síncrona, así que esto cubre varios ciclos.
_CANCEL_OBSERVATION_S = 1.5

# Los req/res propios más viejos que esto se purgan al cancelar. El Script
# Engine ya purga huérfanos a los 60 s; esto sólo cubre lo que quede si PT no
# está corriendo, y nunca toca archivos de otro proceso.
_OWN_STALE_TTL_S = 120.0


class PublicationPhase(StrEnum):
    """Whether one request reached the mailbox, as the sender can prove it.

    PUBLISHED and NOT_PUBLISHED are observations: the `req_` path was seen
    present, or seen absent, after the rename decided. UNKNOWN is the
    fail-closed value for the case where the sender could not look -- the
    rename raised AND the existence probe itself raised -- because failing to
    inspect the path is not an observation that the path is absent. It
    authorizes no claim in either direction, and in particular no replay.
    """

    __str__ = Enum.__str__

    PUBLISHED = "published"
    NOT_PUBLISHED = "not_published"
    UNKNOWN = "unknown"


class RequestDisposition(StrEnum):
    """Qué se OBSERVÓ de un request cuyo resultado no llegó a tiempo.

    Cada nombre dice exactamente lo que la evidencia sostiene, ni un paso más.
    El Script Engine desplegado no publica marca de *claim*, y no existe cota
    superior probada del tiempo que puede tardar una evaluación ya empezada.
    Por lo tanto NINGÚN valor de este enum afirma que el comando no se haya
    ejecutado: sólo el retiro del archivo antes de ser leído garantizaría eso,
    y eso es precisamente lo que no se puede observar desde el filesystem.
    """

    __str__ = Enum.__str__

    COMPLETED = "completed"
    # El archivo se retiró y no se observó ejecución durante la ventana
    # acotada. NO es prueba de cancelación: si el motor ya había leído el
    # contenido, la evaluación pudo terminar después de que dejamos de mirar.
    WITHDRAWN_NO_EXECUTION_OBSERVED = "withdrawn_no_execution_observed"
    # El Script Engine ya lo había ejecutado. La respuesta se descarta, nunca
    # se atribuye a otra operación.
    EXECUTED_LATE = "executed_late"
    # No se pudo decidir. Nunca se afirma que la cancelación haya funcionado.
    IN_FLIGHT_UNKNOWN = "in_flight_unknown"

    @property
    def proves_no_execution(self) -> bool:
        """Ningún valor lo prueba hoy. Existe para que el caller no lo suponga.

        Cuando el .pts publique el marcador de claim descrito en el docstring
        del módulo, `WITHDRAWN_NO_EXECUTION_OBSERVED` podrá dividirse en un
        caso demostrable y otro ambiguo, y esta propiedad dejará de ser
        uniformemente falsa.
        """
        return False


def bridge_dir() -> Path:
    """Return the mailbox directory under the token directory."""
    return token_dir() / _BRIDGE_SUBDIR


def ensure_bridge_dir() -> Path:
    """Create the mailbox directory with user-only permissions."""
    d = bridge_dir()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


class FileBridge:
    """Lado Python del buzón de archivos.

    Sin estado propio salvo un contador de secuencia; el estado real son los
    archivos en disco, para que sobreviva a reinicios del proceso.
    """

    def __init__(
        self,
        directory: Path | None = None,
        *,
        cancel_observation_seconds: float = _CANCEL_OBSERVATION_S,
    ):
        """Bind this bridge to one mailbox directory."""
        self.dir = Path(directory) if directory else bridge_dir()
        self._observation = cancel_observation_seconds
        self._seq = 0
        # Token de arranque: el par (pid, seq) se repite cuando el proceso MCP
        # reinicia y el SO recicla el pid, y entonces un `res_` viejo puede
        # caer justo en el nombre que espera una operación nueva. Con esto, un
        # nombre de request no se repite nunca entre corridas.
        self._boot = secrets.token_hex(4)
        self.last_disposition = RequestDisposition.COMPLETED
        # Nombres de los fire-and-forget todavía sin retirar del buzón.
        self._pending: list[str] = []

    def _ensure(self) -> None:
        # Crea SIEMPRE self.dir, no el default del módulo: si se pasó un
        # directorio propio (tests, config), la creación y la escritura tienen
        # que apuntar al mismo lugar.
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    # -- vida del Script Engine ----------------------------------------

    def pt_alive(self) -> bool:
        """Report whether the Script Engine touched its heartbeat recently.

        Liveness only: a fresh heartbeat says the engine is running, never that
        it read, claimed or executed any particular request.
        """
        alive = self.dir / "alive.txt"
        try:
            pulse = alive.lstat()
        except OSError:
            return False
        return (
            stat.S_ISREG(pulse.st_mode)
            and pulse.st_nlink == 1
            and not getattr(pulse, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and 0 <= time.time() - pulse.st_mtime < HEARTBEAT_FRESH_S
        )

    # -- envío ----------------------------------------------------------

    def _next_name(self) -> str:
        # Secuencia monotónica dentro del proceso + pid para no chocar entre
        # procesos MCP concurrentes que compartan el mismo buzón, + token de
        # arranque para no reusar un nombre tras reiniciar el proceso.
        self._seq += 1
        return f"{os.getpid()}_{self._boot}_{self._seq:06d}"

    def _write_atomic(self, path: Path, text: str) -> None:
        # tmp + replace: el Script Engine, que lista el directorio, nunca ve un
        # archivo a medio escribir (replace es atómico dentro del volumen).
        #
        # Bytes EXACTOS: escribir en binario, no write_text. En Windows el modo
        # texto traduce \n -> \r\n, y un CR/LF real dentro de un string literal
        # JS es SyntaxError. El comando (p.ej. configureIosDevice con \n entre
        # líneas de CLI) debe llegar al Script Engine tal cual se generó.
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(text.encode("utf-8"))
        os.replace(tmp, path)

    def send(self, js_code: str) -> bool:
        """Encola un comando fire-and-forget. No espera resultado.

        El bool dice ENCOLADO, nunca APLICADO: no se observa nada de lo que PT
        haga con el payload. Las mutaciones IOS viajan por acá, así que el
        efecto sólo puede afirmarse releyendo el estado, jamás desde este
        retorno.
        """
        # Antes de encolar, no después: al retirar acá se recogen los envíos
        # ANTERIORES, que ya tuvieron tiempo de ser contestados. Hacerlo
        # después sólo miraba un `res` que todavía no podía existir.
        self.collect_completed()
        try:
            self._ensure()
            name = self._next_name()
            self._write_atomic(self.dir / f"req_{name}.js", js_code)
            self._pending.append(name)
            return True
        except OSError:
            return False

    def collect_completed(self) -> int:
        """Retira los fire-and-forget que el motor ya contestó.

        Nadie espera la respuesta de un `send()`, así que su `req` quedaba en
        el buzón dependiendo por completo de que el Script Engine lo borrara.
        Ese borrado va dentro de un try/catch que traga el error: si falla, el
        mismo payload se reevalúa en cada tick hasta la purga de huérfanos.
        Para un `configureIosDevice` eso es reaplicar la configuración varias
        veces. Devuelve cuántos se retiraron.
        """
        retired = 0
        for name in list(self._pending):
            res_path = self.dir / f"res_{name}.txt"
            try:
                if not res_path.exists():
                    continue
                # A reply still being written cannot be removed. Its name stays
                # pending, or nobody would ever remove the file.
                res_path.unlink(missing_ok=True)
            except OSError:
                continue
            self._discard(self.dir / f"req_{name}.js")
            self._pending.remove(name)
            retired += 1
        return retired

    def has_pending_requests(self) -> bool:
        """Report only whether this bridge still owns unretired sends."""
        return bool(self._pending)

    def dispatch_and_wait(
        self,
        js_code: str,
        timeout: float = 12.0,
    ) -> BridgeDispatchOutcome:
        """Publish one command, wait for its response, and report both facts.

        Publication is the acceptance boundary of this channel, and the phases
        before it are not interchangeable:

        * the directory could not be created, or the temporary file could not
          be written -- nothing reached the mailbox, so NOT_SUBMITTED. The
          `.tmp` residue is discarded best effort; the deployed Script Engine
          lists only `req_*.js` (`EXTENSION/script-engine/main.js:179`), so a
          `.tmp` name is not executable and its survival is untidy rather than
          dangerous. That filter is the engine's, and this slice does not test
          the engine;
        * `os.replace` raised -- the rename is atomic, so the only question is
          whether the `req_` path is there afterwards. Present means the
          engine can see it: ACCEPTED. Absent means it cannot: NOT_SUBMITTED.
          Unobservable, because the existence probe raised too, means
          publication was never decided: ACCEPTANCE_UNKNOWN, which is not a
          proven non-submission and authorizes no replay. This is the one
          phase where `send_and_wait` and this method deliberately differ:
          `send_and_wait` keeps its baseline behavior of giving up on any
          write error, and collapsing the two would change the contract the
          older callers were written against;
        * the replace succeeded -- ACCEPTED, whatever happens next;
        * the response was read -- CORRELATED. A correlated answer settles an
          undecided publication by itself: the engine could only answer a
          request it found, so an UNKNOWN phase that produces a response is
          reported ACCEPTED. That is why the undecided phase still waits
          instead of returning at once;
        * the deadline passed -- NOT_OBSERVED carrying THIS call's
          `RequestDisposition`. No disposition proves the command did not run
          (`proves_no_execution` is uniformly False), so the outcome never
          claims it did not.
        """
        self.collect_completed()
        try:
            self._ensure()
        except OSError as error:
            return BridgeDispatchOutcome(
                dispatch=DispatchFact.NOT_SUBMITTED,
                result=ResultFact.NOT_APPLICABLE,
                detail=sanitized_detail(error),
            )
        name = self._next_name()
        req_path = self.dir / f"req_{name}.js"
        res_path = self.dir / f"res_{name}.txt"
        phase, detail = self._publish(req_path, js_code)
        if phase is PublicationPhase.NOT_PUBLISHED:
            return BridgeDispatchOutcome(
                dispatch=DispatchFact.NOT_SUBMITTED,
                result=ResultFact.NOT_APPLICABLE,
                detail=detail,
            )
        body, disposition = self._await_response(req_path, res_path, timeout)
        self.collect_completed()
        self.last_disposition = disposition
        if body is not None:
            return BridgeDispatchOutcome(
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                body=body,
                disposition=disposition.value,
                detail=detail,
            )
        if phase is PublicationPhase.UNKNOWN:
            return BridgeDispatchOutcome(
                dispatch=DispatchFact.ACCEPTANCE_UNKNOWN,
                result=ResultFact.NOT_OBSERVED,
                disposition=disposition.value,
                detail=detail,
            )
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.NOT_OBSERVED,
            disposition=disposition.value,
            detail=detail or "deadline",
        )

    def _publish(self, path: Path, text: str) -> tuple[PublicationPhase, str]:
        """Write and rename one request, reporting which phase decided.

        Split out of `_write_atomic` because its failures are different facts:
        a failed write never reached the mailbox, while a failed rename might
        have, and only the `req_` path can settle which.

        The third case is the one that must not be collapsed. When the rename
        raises and `path.exists()` ALSO raises, the sender never observed the
        path at all, so publication is UNKNOWN. Reporting that as
        `NOT_PUBLISHED` turned a failure to look into an observation that the
        request is absent, and the caller then reported a proven
        non-submission for a command that may be in the mailbox and may run
        (R4). The `.tmp` residue is still discarded best effort -- it is
        either already gone, because the rename succeeded, or not executable,
        because the deployed engine lists only `req_*.js` -- and the `req_`
        path is never touched HERE, because withdrawing it in this phase would
        be exactly the unprovable claim this branch exists to avoid. The
        deadline in `_await_response` still withdraws it later through
        `_cancel`, under a `RequestDisposition` that claims no non-execution;
        that policy is unchanged and is a different statement from this one.
        """
        tmp = path.with_suffix(path.suffix + ".tmp")
        try:
            tmp.write_bytes(text.encode("utf-8"))
        except OSError as error:
            self._discard(tmp)
            return PublicationPhase.NOT_PUBLISHED, sanitized_detail(error)
        try:
            os.replace(tmp, path)
        except OSError as error:
            detail = sanitized_detail(error)
            try:
                published = path.exists()
            except OSError as probe_error:
                self._discard(tmp)
                return PublicationPhase.UNKNOWN, sanitized_detail(
                    f"rename_failed:{detail} existence_unobservable:"
                    f"{sanitized_detail(probe_error)}"
                )
            if published:
                return PublicationPhase.PUBLISHED, detail
            self._discard(tmp)
            return PublicationPhase.NOT_PUBLISHED, detail
        return PublicationPhase.PUBLISHED, ""

    def _take_finished_reply(self, res_path: Path) -> str | None:
        """Return one reply only once its writer has closed it.

        The Script Engine writes the reply under its final name, so the file
        exists before its text does. Reading first and deleting afterwards
        accepted empty replies. Windows refuses to rename a file while a handle
        that does not share deletion is open, so a rename that succeeds means
        the writer has closed it. Assumption, not observed inside Packet
        Tracer: its writer opens the file that way, as Qt and the C runtime do.
        The claimed name keeps the `res_` prefix, so every mailbox census still
        counts it.

        Raises OSError when a claimed reply cannot be read or removed yet; the
        next call continues from the claimed file.
        """
        claimed = self._claimed(res_path)
        if not claimed.exists():
            if not res_path.exists():
                return None
            os.replace(res_path, claimed)
        # Text mode would turn every CRLF and CR of the reply into LF.
        body = claimed.read_bytes().decode("utf-8")
        claimed.unlink(missing_ok=True)
        return body

    @staticmethod
    def _claimed(res_path: Path) -> Path:
        return res_path.with_name(res_path.name + ".claimed")

    def _await_response(
        self,
        req_path: Path,
        res_path: Path,
        timeout: float,
    ) -> tuple[str | None, RequestDisposition]:
        """Poll for one published request's response until the deadline.

        A failed read or unlink AFTER publication decides nothing: the request
        is in the mailbox and the engine may still answer, so polling
        continues rather than turning one transient syscall error into a
        transport fact.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                body = self._take_finished_reply(res_path)
                if body is not None:
                    # El Script Engine borra el req al terminar, pero ese
                    # borrado va dentro de un try/catch que traga el error: si
                    # falla, el mismo req se vuelve a ejecutar en cada tick
                    # hasta la purga de huerfanos. Retirarlo desde aca cierra
                    # esa reejecucion silenciosa.
                    self._discard(req_path)
                    return body, RequestDisposition.COMPLETED
            except OSError:
                pass
            time.sleep(0.1)
        return None, self._cancel(req_path, res_path)

    def send_and_wait(self, js_code: str, timeout: float = 12.0) -> str | None:
        """Encola un comando y espera su res_<name>.txt.

        El Script Engine envuelve la ejecución y escribe el resultado; acá se
        sondea la aparición del archivo de respuesta y se lo consume.

        Behavior is unchanged: `None` for every way the result did not arrive,
        and `last_disposition` set exactly where it was before. A caller that
        needs to know WHY it got `None` -- and in particular whether the
        command could still be running -- asks `dispatch_and_wait` instead.
        """
        self.collect_completed()
        try:
            self._ensure()
        except OSError:
            return None
        name = self._next_name()
        res_path = self.dir / f"res_{name}.txt"
        req_path = self.dir / f"req_{name}.js"
        try:
            self._write_atomic(req_path, js_code)
        except OSError:
            return None

        body, disposition = self._await_response(req_path, res_path, timeout)
        self.collect_completed()
        self.last_disposition = disposition
        return body

    def _cancel(self, req_path: Path, res_path: Path) -> RequestDisposition:
        """Retira un request vencido y clasifica qué alcanzó a pasar.

        Antes el req se dejaba en disco a propósito, "por si el SE lo procesa
        tarde". Eso significaba que un comando cuyo caller ya se había rendido
        seguía ejecutándose después -- hasta un minuto más tarde, cuando la
        purga de huérfanos del Script Engine lo alcanzaba. Un `enterCommand`
        así se tipea en la terminal sin dueño y contamina la ventana de
        cualquier comando posterior.

        El Script Engine borra el `req` sólo DESPUÉS de escribir su respuesta,
        así que el resultado del `unlink` es informativo por sí mismo.
        """
        try:
            req_path.unlink()
            claimed = False
        except FileNotFoundError:
            # El Script Engine ya lo retiró, y sólo lo hace al terminar.
            claimed = True
        except OSError:
            self._discard_reply(res_path)
            return RequestDisposition.IN_FLIGHT_UNKNOWN

        if claimed:
            self._discard_reply(res_path)
            return RequestDisposition.EXECUTED_LATE

        # El req todavía estaba en disco. O nunca se leyó, o se leyó y la
        # evaluación estaba en curso: desde el filesystem son indistinguibles
        # con el Script Engine desplegado. Se observa acotadamente si aparece
        # la respuesta, que es lo único que probaría que sí se ejecutó.
        observed_until = time.time() + self._observation
        while time.time() < observed_until:
            if res_path.exists() or self._claimed(res_path).exists():
                self._discard_reply(res_path)
                return RequestDisposition.EXECUTED_LATE
            time.sleep(0.05)
        self._purge_own_stale()
        return RequestDisposition.WITHDRAWN_NO_EXECUTION_OBSERVED

    def _discard_reply(self, res_path: Path) -> None:
        self._discard(res_path)
        self._discard(self._claimed(res_path))

    @staticmethod
    def _discard(res_path: Path) -> None:
        """Descarta una respuesta huérfana. Nunca se atribuye a otra operación."""
        try:
            res_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _purge_own_stale(self) -> None:
        """Limpieza acotada de residuos propios; nunca toca los de otro proceso."""
        mine = f"{os.getpid()}_{self._boot}_"
        cutoff = time.time() - _OWN_STALE_TTL_S
        try:
            entries = list(self.dir.iterdir())
        except OSError:
            return
        for entry in entries:
            stem = entry.name
            if not (stem.startswith("req_") or stem.startswith("res_")):
                continue
            if not stem[4:].startswith(mine):
                continue
            try:
                if entry.stat().st_mtime < cutoff:
                    entry.unlink(missing_ok=True)
            except OSError:
                continue
