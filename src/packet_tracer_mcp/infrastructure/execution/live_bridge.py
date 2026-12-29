"""Authenticated HTTP command bridge for Packet Tracer.

The Packet Tracer webview polls this loopback server for JavaScript commands.
Every endpoint except ``/ping`` requires the shared bridge token. Loopback is
not an authentication boundary: browser pages can send CORS-simple requests to
it, so the token, Host validation, body limit, and queue limit are mandatory.

Result-bearing commands are registered with a unique ``rid`` before they are
queued. Packet Tracer returns that same ``rid`` with the result, and a waiter
can consume only the result registered for its own operation.
"""

from __future__ import annotations

import hmac
import http.client
import http.server
import json
import math
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import ThreadingHTTPServer
from queue import Empty, Full, Queue
from urllib.parse import parse_qs, urlencode, urlparse

from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from .bridge_token import get_bridge_token, token_fingerprint
from .transport_outcome import (
    BridgeDispatchOutcome,
    HttpPostOutcome,
    PostPhase,
    sanitized_detail,
)

DEFAULT_PORT = 54321

# 1 MiB. Real commands are only a few KiB; this bounds abusive input.
MAX_BODY_BYTES = 1 << 20

# Both queues and correlated-result storage remain bounded if PT stalls.
MAX_QUEUE_ITEMS = 1000
MAX_RESULT_ITEMS = 256

# The caller owns the operation budget, subject to one global server ceiling.
MAX_RESULT_WAIT_SECONDS = 60.0
RESULT_SOCKET_GRACE_SECONDS = 5.0
DEFAULT_RESULT_WAIT_SECONDS = 9.0

# Consumed, timed-out, and orphaned results retain a short tombstone so late or
# duplicate writes fail deterministically instead of being reassigned.
RESULT_TTL_SECONDS = 120.0

# /next waits briefly for the first command, then drains a bounded batch.
NEXT_LONGPOLL_SECONDS = 2.0
MAX_BATCH_COMMANDS = 200

_RID_PATTERN = re.compile(r"[0-9a-f]{32}")


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """A signed bridge request has exactly one destination."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Leave the reply to the existing HTTP error handling."""
        return None


def bridge_urlopen(request: str | urllib.request.Request, *, timeout: float):
    """Send a signed request directly to the local bridge, ignoring system proxies."""
    url = request if isinstance(request, str) else request.full_url
    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
        raise ValueError("Expected a loopback bridge URL.")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _RefuseRedirects()
    )
    return opener.open(request, timeout=timeout)


@dataclass(eq=False, frozen=True)
class _Ticket:
    """An object identity, distinct even when a RID is reused after eviction."""

    rid: str


@dataclass
class _ResultSlot:
    state: str
    updated_at: float
    body: str | None = field(default=None, repr=False)
    command: str | None = field(default=None, repr=False)
    ticket: _Ticket | None = None
    permit: str = field(default="", repr=False)
    deadline: float = math.inf
    before_handoff: Callable[[], bool] | None = field(default=None, repr=False)

    def discard_command(self) -> None:
        self.command = None
        self.before_handoff = None

    def authorized(self) -> bool:
        try:
            return self.before_handoff is None or self.before_handoff() is True
        except Exception:
            return False

    def expire(self) -> None:
        self.discard_command()
        self.body = None
        self.state = "timed_out"
        self.updated_at = time.monotonic()


def next_rid() -> str:
    """Return a unique identity for one result-bearing HTTP operation."""
    return secrets.token_hex(16)


def bounded_result_wait(wait: float) -> float:
    """Normalize a caller wait budget while preserving the global ceiling."""
    value = float(wait)
    if not math.isfinite(value):
        raise ValueError("result wait must be finite")
    return min(max(value, 0.0), MAX_RESULT_WAIT_SECONDS)


def _valid_rid(rid: str) -> bool:
    return _RID_PATTERN.fullmatch(rid) is not None


def report_result_js(port: int, token: str, rid: str) -> str:
    """Build the single-line JS callback that returns one correlated result.

    Packet Tracer executes this function in the Script Engine, while the XHR
    itself must run in the webview. Every serialized field passes through JSON
    encoding; ``JSON.stringify`` serializes the dynamic result into the nested
    webview program.
    """
    if not _valid_rid(rid):
        raise ValueError("invalid bridge result rid")
    query = urlencode({"t": token, "rid": rid})
    result_url = "http://127.0.0.1:" + str(int(port)) + "/result?" + query
    inner_prefix = (
        "var x=new XMLHttpRequest();"
        "x.open('POST'," + json.dumps(result_url) + ",true);"
        "x.setRequestHeader('Content-Type','text/plain');"
        "x.send("
    )
    return (
        "function reportResult(d){var s=String(d);"
        "window.webview.evaluateJavaScriptAsync("
        + json.dumps(inner_prefix)
        + "+JSON.stringify(s)+"
        + json.dumps(");")
        + ")}"
    )


#: POST /queue statuses the bridge handler returns when it refuses to queue a
#: command. Each one is the server's own answer, so the command definitively
#: was not accepted: 400 malformed, 401 unauthorized, 409 duplicate rid, 503
#: queue or result table full with the registration discarded.
_QUEUE_REFUSED = frozenset({400, 401, 409, 503})

#: GET /result statuses that mean the slot existed and is gone.
_RESULT_LOST = frozenset({404, 410})


def correlated_http_dispatch(
    js_code: str,
    timeout: float,
    *,
    base_url: str,
    port: int,
    token: str,
    http_connect_post: Callable[[str, str, float], HttpPostOutcome],
    http_get: Callable[[str, float], tuple[int | None, str | None]],
    owner: PTCommandBridge | None = None,
    before_handoff: Callable[[], bool] | None = None,
) -> BridgeDispatchOutcome:
    """Queue one operation and report the two facts its channel established.

    ACCEPTED here means the LOCAL bridge queue accepted the command. It does
    not mean the Packet Tracer webview has fetched it, and it certainly does
    not mean Packet Tracer executed anything: the webview polls `/next` on its
    own schedule and this function never sees that happen.

    The phase split is what separates a definite local failure from an
    ambiguous one. A refused connection proves the bytes never left, so the
    command cannot run later and FAILED is honest. A connection that was
    established and then broke proves nothing either way, so it is
    ACCEPTANCE_UNKNOWN and the caller must not retry a mutation on it.

    An answered status the table does not list is not decided in either
    direction: it is reported ACCEPTANCE_UNKNOWN with the status named, never
    REJECTED, because REJECTED is a positive claim that the command was not
    queued and an unknown code does not support it.
    """
    if before_handoff is not None and owner is None:
        raise ValueError("Handoff validation requires an owned bridge")
    rid = next_rid()
    wait = bounded_result_wait(timeout)
    # The webview evaluates a /next batch as one program. Top-level
    # reportResult declarations would all bind to the last RID by hoisting.
    # Give each command a lexical scope but keep the shared engine receiver
    # for claims that must survive the call.
    wrapped = (
        ";(function(){"
        + report_result_js(port, token, rid)
        + ";"
        + js_code
        + "}).call(this);"
    )
    query = {"rid": rid}
    if owner is not None:
        # An owner can revoke a lost or delayed POST synchronously. Its POST
        # contains no executable bytes, even if handled after slot eviction.
        if (
            base_url != f"http://127.0.0.1:{owner.port}"
            or port != owner.port
            or not hmac.compare_digest(token, owner.token)
        ):
            return BridgeDispatchOutcome(
                dispatch=DispatchFact.REJECTED,
                result=ResultFact.NOT_APPLICABLE,
                detail="rejected:401",
            )
        code, permit = owner._stage(rid, wrapped, wait, before_handoff)
        if code != 200:
            return BridgeDispatchOutcome(
                dispatch=DispatchFact.REJECTED,
                result=ResultFact.NOT_APPLICABLE,
                detail=f"rejected:{code}",
            )
        query["claim"] = permit
        wrapped = ""
    try:
        posted = http_connect_post(
            base_url + "/queue?" + urlencode(query), wrapped, 3.0
        )
        return _read_outcome(posted, base_url, rid, wait, http_get)
    finally:
        if owner is not None:
            owner._revoke(rid, query["claim"])


def _read_outcome(
    posted: HttpPostOutcome,
    base_url: str,
    rid: str,
    wait: float,
    http_get: Callable[[str, float], tuple[int | None, str | None]],
) -> BridgeDispatchOutcome:
    if posted.status is None:
        if posted.phase is PostPhase.NOT_SUBMITTED:
            return BridgeDispatchOutcome(
                dispatch=DispatchFact.NOT_SUBMITTED,
                result=ResultFact.NOT_APPLICABLE,
                detail=sanitized_detail(posted.detail or "not_submitted"),
            )
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.ACCEPTANCE_UNKNOWN,
            result=ResultFact.NOT_OBSERVED,
            detail=sanitized_detail(posted.detail or "no_response_after_send"),
        )
    if posted.status in _QUEUE_REFUSED:
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.REJECTED,
            result=ResultFact.NOT_APPLICABLE,
            detail=f"rejected:{posted.status}",
        )
    if posted.status != 200:
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.ACCEPTANCE_UNKNOWN,
            result=ResultFact.NOT_OBSERVED,
            detail=f"status_unclassified:{posted.status}",
        )

    result_url = base_url + "/result?" + urlencode({"rid": rid, "wait": wait})
    status_get, body = http_get(result_url, wait + RESULT_SOCKET_GRACE_SECONDS)
    if status_get == 200:
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.CORRELATED,
            body=body,
        )
    if status_get == 204:
        # The slot is now `timed_out`, so a result posted later is refused 410
        # and can never be attributed to this or any other operation.
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.NOT_OBSERVED,
            detail="timed_out",
        )
    if status_get in _RESULT_LOST:
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.LOST,
            detail=f"lost:{status_get}",
        )
    if status_get is None:
        return BridgeDispatchOutcome(
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.NOT_OBSERVED,
            detail="socket_error",
        )
    return BridgeDispatchOutcome(
        dispatch=DispatchFact.ACCEPTED,
        result=ResultFact.NOT_OBSERVED,
        detail=f"status_unclassified:{status_get}",
    )


def _undecidable_post_phase(
    http_post: Callable[[str, str, float], tuple[int | None, str | None]],
) -> Callable[[str, str, float], HttpPostOutcome]:
    """Adapt a status-only POST callable to the phase-reporting contract.

    A caller that reports only `(status, body)` cannot say whether a failed
    request left the process, so every failure is UNDECIDABLE rather than
    NOT_SUBMITTED. That is the fail-closed direction: it yields
    ACCEPTANCE_UNKNOWN, which claims nothing, instead of a definite local
    failure this callable cannot actually prove.
    """

    def post(url: str, body: str, timeout: float) -> HttpPostOutcome:
        status, response = http_post(url, body, timeout)
        return HttpPostOutcome(
            status=status,
            body=response,
            phase=PostPhase.SENT if status is not None else PostPhase.UNDECIDABLE,
            detail="" if status is not None else "post_phase_undecidable",
        )

    return post


def correlated_http_send_and_wait(
    js_code: str,
    timeout: float,
    *,
    base_url: str,
    port: int,
    token: str,
    http_post: Callable[[str, str, float], tuple[int | None, str | None]],
    http_get: Callable[[str, float], tuple[int | None, str | None]],
    owner: PTCommandBridge | None = None,
    before_handoff: Callable[[], bool] | None = None,
) -> str | None:
    """Queue one HTTP operation and consume only its correlated result.

    The signature and the return contract are unchanged for every existing
    caller: a body only when a correlated result came back, `None` otherwise.
    It is now a projection of `correlated_http_dispatch`, so the two cannot
    drift apart, and a caller that needs to know WHY it got `None` asks for
    the outcome instead.
    """
    outcome = correlated_http_dispatch(
        js_code,
        timeout,
        base_url=base_url,
        port=port,
        token=token,
        http_connect_post=_undecidable_post_phase(http_post),
        http_get=http_get,
        owner=owner,
        before_handoff=before_handoff,
    )
    return outcome.body if outcome.result is ResultFact.CORRELATED else None


class PacketTracerHttpTransport:
    """Reusable authenticated product transport for one fixed HTTP channel.

    The MCP registry and operator-only LIVE runners need the same semantics:
    one authenticated bridge, guarded fire-and-forget mutations, correlated
    result-bearing reads, and no transport fallback after an ambiguous send.
    """

    bridge_transport = "http"

    def __init__(self, port: int = DEFAULT_PORT, token: str | None = None) -> None:
        """Bind one authenticated bridge to this transport."""
        self._bridge = PTCommandBridge(port=port, token=token)
        self.port = port
        self.token = self._bridge.token
        self.base_url = ""
        self._owner: PTCommandBridge | None = None

    @property
    def is_connected(self) -> bool:
        """Whether the webview polled the bridge recently."""
        return self._bridge.is_connected

    def status_dict(self) -> dict:
        """Return the bridge status as the webview and diagnostics see it."""
        return self._bridge.status_dict()

    def start(
        self,
        *,
        wait_for_connection: bool = True,
        timeout_seconds: float = 8.0,
        poll_interval_seconds: float = 0.1,
    ) -> bool:
        """Start the bridge and optionally wait for the webview to poll."""
        self._bridge.start()
        self._owner = self._bridge
        self.port = self._bridge.port
        self.base_url = f"http://127.0.0.1:{self.port}"
        if not wait_for_connection:
            return True
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while not self.is_connected and time.monotonic() < deadline:
            time.sleep(max(0.01, poll_interval_seconds))
        return self.is_connected

    def stop(self) -> None:
        """Stop the bridge server."""
        self._bridge.stop()

    def send(self, js_code: str) -> bool:
        """Queue one guarded fire-and-forget command; True means queued."""
        guarded = "try{" + js_code + "}catch(__pterr){}"
        status, _ = self._http_post(self.base_url + "/queue", guarded, 3.0)
        return status == 200

    def send_and_wait(
        self,
        js_code: str,
        timeout: float = 12.0,
        *,
        before_handoff: Callable[[], bool] | None = None,
    ) -> str | None:
        """Queue one command and return only its correlated result body."""
        guarded = (
            "try{" + js_code + "}catch(__pterr){reportResult('PT_ERROR: '+__pterr);}"
        )
        return correlated_http_send_and_wait(
            guarded,
            timeout,
            base_url=self.base_url,
            port=self.port,
            token=self.token,
            http_post=self._http_post,
            http_get=self._http_get,
            owner=self._owner,
            before_handoff=before_handoff,
        )

    def _http_connect_post(
        self,
        url: str,
        body: str,
        timeout: float,
    ) -> HttpPostOutcome:
        """POST with an explicit connect, so the failure phase is knowable.

        `urllib` collapses "could not connect" and "connected, then the peer
        vanished" into one exception, and those two facts decide opposite
        things about a mutation. Connecting first separates them:

        * `connect()` raised -- no request byte left this process, so the
          command cannot run later. NOT_SUBMITTED.
        * `request()` raised -- headers or body were being written, so a
          partial send is possible. UNDECIDABLE, never NOT_SUBMITTED.
        * `getresponse()` raised -- the bytes went out and the answer did not
          come back. SENT.
        """
        parsed = urlparse(self._signed_url(url))
        target = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        connection = http.client.HTTPConnection(
            parsed.hostname or "127.0.0.1",
            parsed.port,
            timeout=timeout,
        )
        try:
            try:
                connection.connect()
            except OSError as error:
                return HttpPostOutcome(
                    status=None,
                    body=None,
                    phase=PostPhase.NOT_SUBMITTED,
                    detail=sanitized_detail(error),
                )
            try:
                connection.request(
                    "POST",
                    target,
                    body=body.encode("utf-8"),
                    headers={"Content-Type": "text/plain"},
                )
            except OSError as error:
                return HttpPostOutcome(
                    status=None,
                    body=None,
                    phase=PostPhase.UNDECIDABLE,
                    detail=sanitized_detail(error),
                )
            try:
                response = connection.getresponse()
                return HttpPostOutcome(
                    status=response.status,
                    body=response.read().decode("utf-8", "replace"),
                    phase=PostPhase.SENT,
                )
            except OSError as error:
                return HttpPostOutcome(
                    status=None,
                    body=None,
                    phase=PostPhase.SENT,
                    detail=sanitized_detail(error),
                )
        finally:
            connection.close()

    def dispatch_and_wait(
        self,
        js_code: str,
        timeout: float = 12.0,
        *,
        before_handoff: Callable[[], bool] | None = None,
    ) -> BridgeDispatchOutcome:
        """Queue one guarded command and report its typed dispatch outcome."""
        guarded = (
            "try{" + js_code + "}catch(__pterr){reportResult('PT_ERROR: '+__pterr);}"
        )
        return correlated_http_dispatch(
            guarded,
            timeout,
            base_url=self.base_url,
            port=self.port,
            token=self.token,
            http_connect_post=self._http_connect_post,
            http_get=self._http_get,
            owner=self._owner,
            before_handoff=before_handoff,
        )

    def _signed_url(self, url: str) -> str:
        separator = "&" if "?" in url else "?"
        return url + separator + urlencode({"t": self.token})

    def _http_get(
        self,
        url: str,
        timeout: float,
    ) -> tuple[int | None, str | None]:
        try:
            with bridge_urlopen(
                self._signed_url(url),
                timeout=timeout,
            ) as response:
                return response.status, response.read().decode("utf-8")
        except (OSError, urllib.error.URLError):
            return None, None

    def _http_post(
        self,
        url: str,
        body: str,
        timeout: float,
    ) -> tuple[int | None, str | None]:
        request = urllib.request.Request(
            self._signed_url(url),
            data=body.encode("utf-8"),
            method="POST",
        )
        request.add_header("Content-Type", "text/plain")
        try:
            with bridge_urlopen(request, timeout=timeout) as response:
                return response.status, response.read().decode("utf-8")
        except (OSError, urllib.error.URLError):
            return None, None


class PTCommandBridge:
    """HTTP bridge between Python and Packet Tracer's webview extension."""

    def __init__(self, port: int = DEFAULT_PORT, token: str | None = None):
        """Prepare the bridge state; `start` binds the socket."""
        self.port = port
        self.token = token or get_bridge_token()
        self.token_id = token_fingerprint(self.token)
        self._queue: Queue[str | _Ticket] = Queue(maxsize=MAX_QUEUE_ITEMS)
        self._results: dict[str, _ResultSlot] = {}
        self._results_cv = threading.Condition()
        # Instance totals under _results_cv survive eviction and shutdown.
        # A discarded registration is deliberately never a consumption.
        self._registered_total = 0
        self._consumed_total = 0
        self._uncorrelated_total = 0
        self._lifecycle = threading.Lock()
        self._result_ttl = RESULT_TTL_SECONDS
        self._max_result_items = MAX_RESULT_ITEMS
        self._server = None
        self._thread = None
        self._connected = False
        self._last_poll_time = 0.0
        self._unauth_count = 0
        self._unauth_last = 0.0
        self._unauth_paths: set[str] = set()
        self._client_headers: dict[str, str] = {}

    @property
    def is_connected(self) -> bool:
        """Whether Packet Tracer polled `/next` within the freshness window."""
        if self._last_poll_time == 0:
            return False
        return time.time() - self._last_poll_time < 10.0

    @property
    def saw_recent_unauthorized(self) -> bool:
        """Whether an unauthenticated request was observed recently."""
        return self._unauth_last > 0 and time.time() - self._unauth_last < 30.0

    def status_dict(self) -> dict:
        """Return connection, unauthorized-request and token-identity state."""
        ago = time.time() - self._last_poll_time
        return {
            "connected": self._last_poll_time > 0 and ago < 10.0,
            "last_poll_ago": round(ago, 1) if self._last_poll_time else None,
            "unauth_recent": self.saw_recent_unauthorized,
            "unauth_count": self._unauth_count,
            "unauth_paths": sorted(self._unauth_paths),
            "client_headers": dict(self._client_headers),
            "token_id": self.token_id,
        }

    def _purge_results_locked(self, *, sweep: bool = False) -> None:
        now = time.monotonic()
        for rid, slot in list(self._results.items()):
            if now - slot.updated_at >= self._result_ttl:
                # An idle sweep frees payloads. Keep metadata until the next
                # request, preserving registration even with a zero TTL.
                slot.discard_command()
                slot.body = None
                # Keep a completed handoff distinguishable from a lost
                # response until ordinary eviction removes its metadata.
                if slot.state != "consumed":
                    slot.state = "timed_out"
                if not sweep:
                    del self._results[rid]
                self._results_cv.notify_all()
            elif now >= slot.deadline:
                # Keep the queue acknowledgement and timeout semantics even
                # for wait=0, without allowing an expired command to run.
                slot.discard_command()

    def _make_result_capacity_locked(self) -> bool:
        """Evict only terminal tombstones when admitting a new operation."""
        if len(self._results) < self._max_result_items:
            return True
        terminal = sorted(
            (
                (rid, slot.updated_at)
                for rid, slot in self._results.items()
                if slot.state in {"consumed", "timed_out"}
            ),
            key=lambda item: item[1],
        )
        for rid, _ in terminal:
            del self._results[rid]
            if len(self._results) < self._max_result_items:
                return True
        return False

    def register_result(self, rid: str) -> str:
        """Register a result-bearing operation before queueing its command."""
        with self._results_cv:
            self._purge_results_locked()
            if rid in self._results:
                return "duplicate"
            if not self._make_result_capacity_locked():
                return "full"
            self._results[rid] = _ResultSlot("pending", time.monotonic())
            self._registered_total += 1
            return "registered"

    def discard_registered_result(self, rid: str) -> None:
        """Roll back registration when the command queue rejects a command."""
        with self._results_cv:
            slot = self._results.get(rid)
            if slot is not None and slot.state == "pending":
                slot.expire()
                del self._results[rid]
                self._results_cv.notify_all()

    def _stage(
        self,
        rid: str,
        command: str,
        wait: float,
        before_handoff: Callable[[], bool] | None = None,
    ) -> tuple[int, str]:
        """Reserve a local payload. Only its authenticated POST can queue it."""
        if len(command.encode("utf-8")) > MAX_BODY_BYTES:
            return 413, ""
        with self._results_cv:
            if self._server is None:
                return 503, ""
            admission = self.register_result(rid)
            if admission != "registered":
                return (409 if admission == "duplicate" else 503), ""
            slot = self._results[rid]
            slot.state = "reserved"
            slot.command = command
            slot.before_handoff = before_handoff
            slot.permit = secrets.token_hex(16)
            slot.deadline = slot.updated_at + wait
            return 200, slot.permit

    def _revoke(self, rid: str, permit: str) -> None:
        """Do not affect a replacement slot if the original has been evicted."""
        with self._results_cv:
            slot = self._results.get(rid)
            if (
                slot is not None
                and slot.permit == permit
                and slot.state in {"reserved", "pending", "ready"}
            ):
                slot.expire()
                self._results_cv.notify_all()

    def _enqueue(self, server, query: dict[str, list[str]], body: str) -> int:
        rids, claims = query.get("rid", []), query.get("claim", [])
        if rids and (len(rids) != 1 or not _valid_rid(rids[0])):
            return 400
        if claims and (
            not rids or len(claims) != 1 or not _valid_rid(claims[0]) or body
        ):
            return 400
        if rids and not claims and not body:
            return 400
        with self._results_cv:
            if self._server is not server:
                return 503
            self._purge_results_locked()
            item: str | _Ticket = body
            if rids:
                rid = rids[0]
                if claims:
                    slot = self._results.get(rid)
                    if (
                        slot is None
                        or slot.state != "reserved"
                        or not hmac.compare_digest(slot.permit, claims[0])
                    ):
                        return 409
                    slot.state = "pending"
                else:
                    admission = self.register_result(rid)
                    if admission != "registered":
                        return 409 if admission == "duplicate" else 503
                    slot = self._results[rid]
                    slot.command = body
                item = slot.ticket = _Ticket(rid)
            if item:
                try:
                    self._queue.put_nowait(item)
                except Full:
                    if rids:
                        self.discard_registered_result(rids[0])
                    return 503
                if not rids:
                    self._uncorrelated_total += 1
            return 200

    def put_result(self, rid: str, body: str, *, server=None) -> str:
        """Associate a PT result with its known pending operation."""
        with self._results_cv:
            self._purge_results_locked()
            slot = self._results.get(rid)
            if slot is None or (server is not None and server is not self._server):
                return "unknown"
            if slot.state == "timed_out" or time.monotonic() >= slot.deadline:
                return "late"
            if slot.state != "pending":
                return "duplicate"
            slot.discard_command()
            slot.state = "ready"
            slot.body = body
            slot.updated_at = time.monotonic()
            self._results_cv.notify_all()
            return "stored"

    def take_result(
        self, rid: str, wait: float, *, server=None
    ) -> tuple[str, str | None]:
        """Wait for and consume only the original slot registered to this RID."""
        deadline = time.monotonic() + bounded_result_wait(wait)
        with self._results_cv:
            self._purge_results_locked()
            slot = self._results.get(rid)
            if slot is None or (server is not None and server is not self._server):
                return "unknown", None
            while self._results.get(rid) is slot:
                if slot.state == "ready":
                    body = slot.body
                    slot.state = "consumed"
                    self._consumed_total += 1
                    slot.body = None
                    slot.updated_at = time.monotonic()
                    return "result", body
                if slot.state != "pending":
                    return "gone", None
                slot.deadline = min(deadline, slot.deadline)
                remaining = slot.deadline - time.monotonic()
                if remaining <= 0.0:
                    slot.expire()
                    self._results_cv.notify_all()
                    return "timeout", None
                self._results_cv.wait(remaining)
            return "unknown", None

    def drain_commands(self, *, server=None) -> list[str]:
        """Long poll outside the lock, then atomically claim each ticket once."""
        commands: list[str] = []
        with self._results_cv:
            if server is not None and self._server is not server:
                return []
            queue = self._queue
        try:
            item = queue.get(timeout=NEXT_LONGPOLL_SECONDS)
        except Empty:
            return []
        with self._results_cv:
            if queue is not self._queue:
                return []
            self._purge_results_locked()
            while True:
                if isinstance(item, str):
                    commands.append(item)
                else:
                    slot = self._results.get(item.rid)
                    if (
                        slot is not None
                        and slot.ticket is item
                        and slot.state == "pending"
                        and slot.command is not None
                    ):
                        # Only a short, local check may run under this lock.
                        # Recheck time after it, before releasing executable bytes.
                        if slot.authorized() and time.monotonic() < slot.deadline:
                            commands.append(slot.command)
                            slot.discard_command()
                        else:
                            slot.expire()
                            self._results_cv.notify_all()
                if len(commands) >= MAX_BATCH_COMMANDS:
                    return commands
                try:
                    item = queue.get_nowait()
                except Empty:
                    return commands

    def start(self) -> None:
        """Start the loopback HTTP command server."""
        bridge = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def end_headers(self) -> None:
                """Never let a webview cache private commands or their replies."""
                self.send_header("Cache-Control", "no-store")
                super().end_headers()

            def _parse(self):
                parsed = urlparse(self.path)
                return parsed.path, parse_qs(parsed.query, keep_blank_values=True)

            def _host_ok(self) -> bool:
                host = (self.headers.get("Host") or "").strip().lower()
                return host in (
                    f"127.0.0.1:{bridge.port}",
                    f"localhost:{bridge.port}",
                    f"[::1]:{bridge.port}",
                )

            def _token_from(self, query: dict) -> str:
                return query.get("t", [""])[0] or self.headers.get("X-PT-Token", "")

            def _authorized(self, query: dict) -> bool:
                if not self._host_ok():
                    return False
                return hmac.compare_digest(self._token_from(query), bridge.token)

            def _note_unauth(self, path: str) -> None:
                bridge._unauth_count += 1
                bridge._unauth_last = time.time()
                bridge._unauth_paths.add(path)

            def _remember_client(self) -> None:
                if bridge._client_headers:
                    return
                for header in (
                    "Origin",
                    "Sec-Fetch-Site",
                    "Sec-Fetch-Mode",
                    "User-Agent",
                ):
                    value = self.headers.get(header)
                    if value:
                        bridge._client_headers[header] = value

            def _read_body(self) -> str | None:
                try:
                    length = int(self.headers.get("Content-Length", 0) or 0)
                except ValueError:
                    self._deny(400)
                    return None
                if length < 0 or length > MAX_BODY_BYTES:
                    self._deny(413)
                    return None
                if not length:
                    return ""
                return self.rfile.read(length).decode("utf-8", "replace")

            def _deny(
                self,
                code: int = 401,
                path: str = "",
                *,
                body_already_read: bool = False,
            ) -> None:
                if code == 401 and path:
                    self._note_unauth(path)
                if not body_already_read:
                    try:
                        length = int(self.headers.get("Content-Length", 0) or 0)
                    except ValueError:
                        length = 0
                    if 0 < length <= 65536:
                        try:
                            self.rfile.read(length)
                        except OSError:
                            pass
                self.close_connection = True
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()

            def _required_rid(
                self,
                query: dict,
                *,
                body_already_read: bool = False,
            ) -> str | None:
                values = query.get("rid", [])
                if len(values) != 1 or not _valid_rid(values[0]):
                    self._deny(400, body_already_read=body_already_read)
                    return None
                return values[0]

            def do_GET(self):
                path, query = self._parse()

                if path == "/ping":
                    self._respond(
                        200,
                        json.dumps(
                            {
                                "service": "pt-mcp-bridge",
                                "proto": 1,
                                "id": bridge.token_id,
                            }
                        ),
                    )
                    return

                if not self._authorized(query):
                    self._deny(401, path)
                    return

                if path == "/next":
                    with bridge._results_cv:
                        if self.server is bridge._server:
                            self._remember_client()
                            bridge._connected = True
                            bridge._last_poll_time = time.time()
                    self._respond(
                        200, "\n".join(bridge.drain_commands(server=self.server))
                    )
                elif path == "/status":
                    self._respond(200, json.dumps(bridge.status_dict()))
                elif path == "/result":
                    rid = self._required_rid(query)
                    if rid is None:
                        return
                    try:
                        wait_values = query.get(
                            "wait",
                            [str(DEFAULT_RESULT_WAIT_SECONDS)],
                        )
                        if len(wait_values) != 1:
                            raise ValueError
                        wait = bounded_result_wait(float(wait_values[0]))
                    except (TypeError, ValueError):
                        self._deny(400)
                        return
                    outcome, result = bridge.take_result(rid, wait, server=self.server)
                    if outcome == "result":
                        self._respond(200, result or "")
                    elif outcome == "timeout":
                        self._respond(204, "")
                    elif outcome == "unknown":
                        self._deny(404)
                    else:
                        self._deny(410)
                else:
                    self._deny(404)

            def do_POST(self):
                path, query = self._parse()

                if not self._authorized(query):
                    self._deny(401, path)
                    return

                body = self._read_body()
                if body is None:
                    return

                if path == "/result":
                    rid = self._required_rid(query, body_already_read=True)
                    if rid is None:
                        return
                    outcome = bridge.put_result(rid, body, server=self.server)
                    if outcome == "stored":
                        self._respond(200, "ok")
                    elif outcome == "unknown":
                        self._deny(404, body_already_read=True)
                    elif outcome == "late":
                        self._deny(410, body_already_read=True)
                    else:
                        self._deny(409, body_already_read=True)
                elif path == "/queue":
                    code = bridge._enqueue(self.server, query, body)
                    if code != 200:
                        self._deny(code, body_already_read=True)
                        return
                    self._respond(200, "queued")
                else:
                    self._deny(404, body_already_read=True)

            def do_OPTIONS(self):
                self.send_response(200)
                self._cors_headers()
                self.end_headers()

            def _respond(self, code: int, body: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self._cors_headers()
                self.end_headers()
                self.wfile.write(body.encode("utf-8"))

            def _cors_headers(self) -> None:
                # PT's observed webview origin requires readable successful
                # responses. Authentication, not CORS, protects the bridge.
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Content-Type, X-PT-Token",
                )

            def log_message(self, format, *args):
                pass

        class Server(ThreadingHTTPServer):
            def service_actions(self) -> None:
                # Reclaim even orphaned payloads when no more requests arrive.
                with bridge._results_cv:
                    bridge._purge_results_locked(sweep=True)

        with self._lifecycle, self._results_cv:
            if self._server is not None:
                raise RuntimeError("bridge already running")
            self._server = Server(("127.0.0.1", self.port), Handler)
            self.port = self._server.server_address[1]
            self._thread = threading.Thread(
                target=self._server.serve_forever,
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        """Detach this generation and revoke its outstanding work before shutdown."""
        with self._lifecycle:
            with self._results_cv:
                server, self._server = self._server, None
                self._queue = Queue(maxsize=MAX_QUEUE_ITEMS)
                for slot in self._results.values():
                    slot.expire()
                self._results.clear()
                self._results_cv.notify_all()
                self._connected = False
                self._last_poll_time = 0.0
                self._client_headers.clear()
            if server is not None:
                server.shutdown()
                server.server_close()

    # Result-bearing callers use the HTTP endpoints through
    # ``correlated_http_send_and_wait``. A second in-process send/wait path
    # would duplicate the correlation contract and permit drift.
