"""Check ownership and accounting with an inert listener and the real stop sequence."""

import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    DEFAULT_PORT,
    PacketTracerHttpTransport,
    _ResultSlot,
)
from packet_tracer_mcp.infrastructure.execution.mail_lab.http_custody import HttpCustody
from packet_tracer_mcp.infrastructure.execution.transport_outcome import (
    BridgeDispatchOutcome,
)


class _Channel(PacketTracerHttpTransport):
    def __init__(self):
        super().__init__(token="synthetic-only")
        self.calls = []
        self.outcome = BridgeDispatchOutcome(
            DispatchFact.ACCEPTED, ResultFact.CORRELATED, "ok"
        )

    def send(self, js):
        self.calls.append(js)
        self._bridge._uncorrelated_total += 1
        return True

    def send_and_wait(self, js, *, before_handoff):
        self.calls.append(js)
        if before_handoff:
            before_handoff()
        self._bridge._registered_total += 1
        self._bridge._consumed_total += 1
        self._bridge._results[js] = _ResultSlot("consumed", time.monotonic())
        return "ok"

    def dispatch_and_wait(self, js, *, before_handoff):
        self.send_and_wait(js, before_handoff=before_handoff)
        return self.outcome


@pytest.fixture
def lab():
    """Bind the real bridge counters without opening any socket or worker thread."""
    channel = _Channel()
    owner = channel._bridge
    custody = HttpCustody(channel, channel.token, time.monotonic() + 60, max_calls=3)
    thread = Mock()
    thread.is_alive.return_value = True
    server = Mock(server_address=("127.0.0.1", DEFAULT_PORT))
    server.socket.fileno.return_value = 123
    server.socket.getsockname.return_value = server.server_address
    server.shutdown.side_effect = lambda: setattr(
        thread.is_alive, "return_value", False
    )
    server.server_close.side_effect = lambda: setattr(
        server.socket.fileno, "return_value", -1
    )
    owner._server, owner._thread = server, thread
    owner._last_poll_time = time.time()
    channel._owner = owner
    channel.base_url = f"http://127.0.0.1:{DEFAULT_PORT}"
    assert custody.bind()
    return SimpleNamespace(
        custody=custody, channel=channel, owner=owner, server=server, thread=thread
    )


def test_only_a_fresh_reply_after_plain_handoffs_permits_release(lab):
    """Check exact return values, one stop, and loss of evidence after queue drift."""
    h, c = lab.custody, lab.channel
    assert h.transmit(c.send, "plain", plain=True) is True
    assert h.live()
    assert h.transmit(c.send_and_wait, "read") == "ok"
    assert h.transmit(c.dispatch_and_wait, "dispatch") is c.outcome
    assert h.drained() and c.calls == ["plain", "read", "dispatch"]
    assert h.close() == {"drained": True, "bridge_closed": True}
    lab.server.shutdown.assert_called_once_with()
    lab.thread.join.assert_called_once_with(timeout=5)
    assert h.released()
    queue = lab.owner._queue
    lab.owner._queue = type(queue)(queue.maxsize)
    assert not h.released()
    lab.owner._queue = queue
    assert not h.released()


@pytest.mark.parametrize("fault", ["owner", "thread", "socket", "queue", "slots", "cv"])
def test_lost_resource_never_stops_the_replacement(lab, fault):
    """Reused addresses or descriptors cannot transfer authority to another generation."""
    owner = lab.owner
    if fault == "owner":
        owner._server = Mock(socket=lab.server.socket)
    elif fault == "thread":
        owner._thread = Mock()
    elif fault == "socket":
        lab.server.socket = Mock()
        lab.server.socket.fileno.return_value = 123
    elif fault == "queue":
        owner._queue = type(owner._queue)(owner._queue.maxsize)
    elif fault == "slots":
        owner._results = {}
    else:
        owner._results_cv = type(owner._results_cv)()
    assert not lab.custody.live()
    assert lab.custody.close() == {"drained": False, "bridge_closed": False}
    assert not lab.custody.released()
    lab.server.shutdown.assert_not_called()
    lab.thread.join.assert_not_called()


@pytest.mark.parametrize(
    "fault", ["plain", "token", "future", "boolean", "command", "reply", "interrupted"]
)
def test_lost_accounting_allows_only_revoke_of_the_owned_listener(lab, fault):
    """Neither unconditional queue revocation nor a later read repairs uncertainty."""
    h, c, owner = lab.custody, lab.channel, lab.owner
    if fault == "plain":
        h.transmit(c.send, "attempt", plain=True)
    elif fault == "interrupted":
        with pytest.raises(KeyboardInterrupt):
            h.transmit(
                c.send_and_wait,
                "attempt",
                before_handoff=Mock(side_effect=KeyboardInterrupt),
            )
    else:
        if fault == "reply":
            c.outcome = BridgeDispatchOutcome(
                DispatchFact.ACCEPTED, ResultFact.CORRELATED, None
            )
        assert h.transmit(c.dispatch_and_wait, "attempt") is c.outcome
        if fault == "token":
            c.token = "changed"
        elif fault == "future":
            owner._last_poll_time = time.time() + 100
        elif fault == "boolean":
            owner._consumed_total = True
        elif fault == "command":
            owner._results["attempt"].command = "leftover"
    assert not h.drained()
    with pytest.raises(RuntimeError, match="HTTP handoff"):
        h.transmit(c.send_and_wait, "repeat")
    assert c.calls == ["attempt"]
    assert h.close()["drained"] is False and not h.released()
    lab.server.shutdown.assert_called_once_with()
