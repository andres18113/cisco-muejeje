"""Observe one owned HTTP generation without retaining commands, slots or replies."""

import hashlib
import math
import time
from http.server import ThreadingHTTPServer
from socket import socket
from threading import Thread

from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    DEFAULT_PORT,
    MAX_QUEUE_ITEMS,
    MAX_RESULT_ITEMS,
    RESULT_TTL_SECONDS,
    PacketTracerHttpTransport,
    PTCommandBridge,
)
from packet_tracer_mcp.infrastructure.execution.transport_outcome import (
    BridgeDispatchOutcome,
)


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).digest()


def _serving(owner) -> tuple[ThreadingHTTPServer, Thread]:
    # PTCommandBridge acquires these only on start().
    if owner._server is None or owner._thread is None:
        raise RuntimeError("HTTP not started")
    return owner._server, owner._thread


def _counts(owner):
    return owner._registered_total, owner._consumed_total, owner._uncorrelated_total


def _valid(counts):
    return all(type(n) is int and n >= 0 for n in counts)


class _HttpGeneration:
    """Remember the bridge, listener and queue identities across startup and stop."""

    def __init__(self, channel, token, deadline):
        self.owner = owner = channel._bridge
        self.cv = owner._results_cv
        self.queue = owner._queue
        self.slots = owner._results
        self.digest = _digest(token)
        self.until = deadline
        self.bound = False
        self.server: ThreadingHTTPServer
        self.thread: Thread
        self.sock: socket
        self.fd: int
        with self.cv:
            if not (
                owner._server is None
                and owner._thread is None
                and self.queue.empty()
                and not self.slots
                and _valid(_counts(owner))
                and _counts(owner) == (0, 0, 0)
                and _digest(owner.token) == _digest(channel.token) == self.digest
            ):
                raise ValueError("HTTP not new")

    def bind(self) -> None:
        """Pin the listener once under the bridge condition."""
        self.server, self.thread = _serving(self.owner)
        self.sock = self.server.socket
        self.fd = self.sock.fileno()
        self.bound = True

    def owns_listener(self) -> bool:
        """Check the resources that may be revoked after a lost handoff."""
        owner = self.owner
        return (
            self.bound
            and self.server is owner._server
            and owner._results_cv is self.cv
            and owner._results is self.slots
            and owner._queue is self.queue
            and self.thread is owner._thread
            and self.server.socket is self.sock
            and self.fd >= 0
            and self.sock.fileno() == self.fd
        )

    def _identity(self, h) -> bool:
        o = self.owner
        return (
            time.monotonic() < self.until
            and h._bridge is h._owner is o
            and o._results_cv is self.cv
            and o._results is self.slots
            and h.bridge_transport == "http"
            and o.port == h.port == DEFAULT_PORT
            and h.base_url == f"http://127.0.0.1:{DEFAULT_PORT}"
            and _digest(h.token) == _digest(o.token) == self.digest
            and type(o._unauth_count) is int
            and o._unauth_count == 0
            and o._max_result_items == MAX_RESULT_ITEMS
            and o._result_ttl == RESULT_TTL_SECONDS
            and self.queue.maxsize == MAX_QUEUE_ITEMS
        )

    def polling(self, channel) -> bool:
        """Check the same local listener and a fresh poll before using it."""
        return (
            self._identity(channel)
            and self.owns_listener()
            and self.server.server_address
            == self.sock.getsockname()
            == ("127.0.0.1", DEFAULT_PORT)
            and self.thread.is_alive() is True
            and channel.is_connected is True
            and 0 <= time.time() - self.owner._last_poll_time < 10
        )

    def retired(self, channel, closed_queue) -> bool:
        """Recheck the detached generation without mutating bridge state."""
        o = self.owner
        return (
            self.bound
            and self._identity(channel)
            and o._server is None
            and o._thread is self.thread
            and self.thread.is_alive() is False
            and self.sock is self.server.socket
            and self.sock.fileno() == -1
            and self.queue.empty()
            and o._queue is closed_queue
            and closed_queue is not self.queue
            and closed_queue.empty()
            and not self.slots
            and channel.is_connected is False
        )


class HttpCustody:
    """Account for each handoff and own the single bind and shutdown sequence."""

    def __init__(self, channel, token, deadline, *, max_calls):
        """Accept only a new native channel with an explicit bounded scope."""
        if not (
            isinstance(channel, PacketTracerHttpTransport)
            and type(channel._bridge) is PTCommandBridge
            and channel._owner is None
            and type(token) is str
            and token
            and type(max_calls) is int
            and max_calls > 0
            and type(deadline) in (float, int)
            and math.isfinite(deadline)
            and time.monotonic() < deadline
        ):
            raise ValueError("HTTP scope")
        self.http = channel
        self._generation = _HttpGeneration(channel, token, deadline)
        self.limit = max_calls
        self._closed_queue = None
        self.received = self.plain = 0
        self.observed_after = -1
        self.lost = self.busy = self.stopped = self.sealed = False

    def bind(self):
        """Run once immediately after start, including a failed connection poll."""
        generation = self._generation
        try:
            with generation.cv:
                if self.stopped or generation.bound:
                    raise ValueError("rebind")
                generation.bind()
                if _counts(generation.owner) != (0, 0, 0) or generation.slots:
                    self.lost = True
                return self.drained()
        except Exception:
            self.lost = True
            return False

    def _check(self, *, boundary):
        generation = self._generation
        try:
            with generation.cv:
                o = generation.owner
                counts = _counts(o)
                registered, consumed, plain = counts
                valid = (
                    not self.lost
                    and not self.stopped
                    and not self.busy
                    and generation.polling(self.http)
                    and _valid(counts)
                    and registered == consumed >= self.received
                    and plain == self.plain
                    and registered + plain <= self.limit
                    and len(generation.slots) <= consumed
                    and all(
                        slot.state == "consumed"
                        and slot.command is None
                        and slot.body is None
                        and slot.before_handoff is None
                        for slot in generation.slots.values()
                    )
                    and (
                        not boundary
                        or (generation.queue.empty() and consumed > self.observed_after)
                    )
                )
                if valid:
                    self.received = consumed
                    return True
        except Exception:
            pass
        self.lost = True
        return False

    def live(self):
        """Check between sends, including while known E5 batches await a read."""
        return self._check(boundary=False)

    def drained(self):
        """Require exact idle counts and a consumed reply after the last simple send."""
        return self._check(boundary=True)

    def transmit(self, method, *args, plain=False, before_handoff=None):
        """Call a bound method once and return its original result, including failures."""
        h = self.http
        if not (
            self.live()
            and self.received + self.plain < self.limit
            and getattr(method, "__self__", None) is h
            and type(plain) is bool
            and (
                method == h.send
                if plain
                else method in (h.send_and_wait, h.dispatch_and_wait)
            )
        ):
            self.lost = True
            raise RuntimeError("HTTP handoff")
        before = self.received
        self.busy = True
        try:
            if plain:
                value = method(*args)
            else:
                value = method(*args, before_handoff=before_handoff)
            if plain:
                self.plain += 1
                self.observed_after = before
                valid = value is True
            elif method == h.send_and_wait:
                valid = type(value) is str
            else:
                valid = (
                    type(value) is BridgeDispatchOutcome
                    and value.dispatch is DispatchFact.ACCEPTED
                    and value.result is ResultFact.CORRELATED
                    and type(value.body) is str
                )
        except BaseException:
            self.lost = True
            raise
        finally:
            self.busy = False
        if not valid or not self.live() or self.received != before + int(not plain):
            self.lost = True
        return value

    def _shutdown(self):
        generation = self._generation
        return (
            generation.retired(self.http, self._closed_queue)
            and _valid(_counts(generation.owner))
            and _counts(generation.owner) == (self.received, self.received, self.plain)
        )

    def close(self):
        """Distinguish a pre-stop drain from the bridge's unconditional revocation."""
        drained = self.drained()
        closed = False
        generation = self._generation
        try:
            with generation.cv:
                if self.stopped or not generation.owns_listener():
                    raise RuntimeError("foreign HTTP generation")
                self.stopped = True
            generation.owner.stop()
            generation.thread.join(timeout=5)
            with generation.cv:
                self._closed_queue = generation.owner._queue
                closed = self._shutdown()
        except Exception:
            self.lost = True
        self.sealed = drained and closed and not self.lost
        return dict(drained=drained, bridge_closed=closed)

    def released(self):
        """Independently reconfirm the same closed generation before releasing custody."""
        generation = self._generation
        try:
            with generation.cv:
                if self.sealed and not self.lost and self._shutdown():
                    return True
        except Exception:
            pass
        self.sealed = False
        return False
