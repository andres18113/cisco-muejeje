"""Authentication, cancellation and contention on the real loopback HTTP queue."""

import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from urllib.parse import parse_qs, urlparse

import pytest

from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.infrastructure.execution import live_bridge as live
from packet_tracer_mcp.infrastructure.execution.transport_outcome import (
    HttpPostOutcome,
    PostPhase,
)


@pytest.fixture
def channel(monkeypatch):
    """Keep the service local and independent of the operator's token."""
    token = secrets.token_hex(32)
    monkeypatch.setenv("PT_MCP_BRIDGE_TOKEN", token)
    monkeypatch.setattr(live, "NEXT_LONGPOLL_SECONDS", 0.04)
    t = live.PacketTracerHttpTransport(port=0, token=token)
    t.start(wait_for_connection=False)
    try:
        yield t
    finally:
        t.stop()


def _request(t, path, body=None):
    conn = HTTPConnection("127.0.0.1", t.port, timeout=3)
    try:
        conn.request(
            "GET" if body is None else "POST", path, body, {"X-PT-Token": t.token}
        )
        r = conn.getresponse()
        return r.status, r.read().decode()
    finally:
        conn.close()


def test_rid_reuse_does_not_reanimate_a_timed_out_ticket(channel):
    """A stale ticket must not move a replacement slot ahead of earlier work."""
    b = channel._bridge
    b._max_result_items = 1
    rid = live.next_rid()
    assert _request(channel, "/queue?rid=" + rid, "expired()")[0] == 200
    assert _request(channel, "/result?rid=" + rid + "&wait=0")[0] == 204
    assert _request(channel, "/queue", "first()")[0] == 200
    assert _request(channel, "/queue?rid=" + live.next_rid(), "other()")[0] == 200
    b._result_ttl = 0
    assert b.put_result(live.next_rid(), "") == "unknown"
    b._result_ttl = 120
    assert _request(channel, "/queue?rid=" + rid, "fresh()")[0] == 200
    assert _request(channel, "/next") == (200, "first()\nfresh()")
    assert _request(channel, "/next") == (200, "")


@pytest.mark.parametrize("fault", ["delayed", "post_lost", "get_lost", "interrupt"])
def test_owner_revokes_on_every_exit(channel, monkeypatch, fault):
    """A delayed queue POST can carry a spent permit, never executable bytes."""
    real_post = channel._http_connect_post
    reads = []

    def post(url, body, timeout):
        reads.append((url, body))
        if fault != "delayed":
            response = real_post(url, body, timeout)
            assert response.status == 200
            if fault == "interrupt":
                raise KeyboardInterrupt
            if fault == "get_lost":
                return response
        return HttpPostOutcome(status=None, body=None, phase=PostPhase.UNDECIDABLE)

    monkeypatch.setattr(channel, "_http_connect_post", post)
    monkeypatch.setattr(channel, "_http_get", lambda *_: (None, None))
    if fault == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            channel.dispatch_and_wait("sensitive()", 2)
    else:
        outcome = channel.dispatch_and_wait("sensitive()", 2)
        assert outcome.result is ResultFact.NOT_OBSERVED
    ((url, body),) = reads
    rid = parse_qs(urlparse(url).query)["rid"][0]
    assert _request(channel, "/next") == (200, "")
    assert body == ""
    assert real_post(url, body, 1).status == 409
    assert _request(channel, "/queue?rid=" + rid, "")[0] == 400
    assert _request(channel, "/next") == (200, "")
    assert all(slot.command is None for slot in channel._bridge._results.values())


@pytest.mark.parametrize("winner", ["timeout", "dequeue", "shutdown"])
def test_pending_payload_has_a_single_atomic_handoff(channel, monkeypatch, winner):
    """Block a worker after ticket removal to force each ordering at ownership check."""
    b = channel._bridge
    rid = live.next_rid()
    assert _request(channel, "/queue?rid=" + rid, "leased()")[0] == 200
    original = b._queue.get
    removed = threading.Event()
    resume = threading.Event()

    def hold(*args, **kwargs):
        item = original(*args, **kwargs)
        removed.set()
        assert resume.wait(3)
        return item

    monkeypatch.setattr(b._queue, "get", hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(b.drain_commands)
        try:
            assert removed.wait(3)
            if winner == "timeout":
                assert b.take_result(rid, 0) == ("timeout", None)
            if winner == "shutdown":
                b.stop()
        finally:
            resume.set()
        assert job.result(timeout=3) == (["leased()"] if winner == "dequeue" else [])
    if winner == "dequeue":
        assert b.take_result(rid, 0) == ("timeout", None)
    assert b.drain_commands() == []


def test_owner_timeout_bounds_work_even_without_a_waiter(channel, monkeypatch):
    """Socket delay after POST must not keep an expired command collectible."""

    def stalled_get(*_):
        time.sleep(0.05)
        assert _request(channel, "/next") == (200, "")
        return None, None

    monkeypatch.setattr(channel, "_http_get", stalled_get)
    receipt = channel.dispatch_and_wait("expired()", 0.01)
    assert receipt.dispatch is DispatchFact.ACCEPTED
    assert receipt.result is ResultFact.NOT_OBSERVED


def test_loopback_round_trip_retains_one_delivery_and_has_no_ticket_bytes(channel):
    """A real owner call can be consumed once and receive the exact answer."""
    bridge = channel._bridge
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(channel.dispatch_and_wait, "real()", 2)
        for _ in range(100):
            if not bridge._queue.empty():
                break
            time.sleep(0.01)
        with bridge._queue.mutex:
            (ticket,) = bridge._queue.queue
        assert not isinstance(ticket, str)
        status, script = _request(channel, "/next")
        assert status == 200 and script.count("real()") == 1
        (rid,) = bridge._results
        assert bridge._results[rid].command is None
        assert _request(channel, "/next") == (200, "")
        assert _request(channel, "/result?rid=" + rid, "one")[0] == 200
        report = future.result(timeout=3)
    assert report.body == "one" and report.result is ResultFact.CORRELATED


def test_idle_orphan_payload_is_freed_without_a_followup_request(channel):
    """The server reclaims a disconnected external caller's unclaimed bytes."""
    b = channel._bridge
    rid = live.next_rid()
    assert _request(channel, "/queue?rid=" + rid, "orphan()")[0] == 200
    with b._results_cv:
        slot = b._results[rid]
        b._result_ttl = 0
        assert b._results_cv.wait_for(lambda: slot.command is None, timeout=3)
    assert _request(channel, "/next") == (200, "")


def test_all_orderings_of_first_claim_completion_and_timeout(channel, monkeypatch):
    """At most one claim wins and a terminal result always removes the command."""
    from itertools import permutations

    monkeypatch.setattr(live, "NEXT_LONGPOLL_SECONDS", 0)
    bridge = channel._bridge
    for events in set(permutations(("claim", "claim", "answer", "timeout"))):
        rid = live.next_rid()
        assert _request(channel, "/queue?rid=" + rid, "probe()")[0] == 200
        output = []
        for event in events:
            if event == "claim":
                output.extend(bridge.drain_commands())
            elif event == "timeout":
                bridge.take_result(rid, 0)
            else:
                bridge.put_result(rid, "result")
        expected = ["probe()"] if events[0] == "claim" else []
        assert output == expected, events
        assert bridge._results[rid].command is None


@pytest.mark.parametrize("handed_off", [False, True])
def test_lookup_after_response_loss_requires_no_bridge(
    channel, monkeypatch, tmp_path, handed_off
):
    """A lost GET conserves the same reservation on both sides of handoff."""
    from test_sp3b5_submission import _grant, _service

    from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
        MailOperationStore,
    )

    grant = _grant()
    store = MailOperationStore.create(tmp_path, "a" * 64)
    calls = []

    def lose(*args):
        if handed_off:
            assert _request(channel, "/next")[1].count("once()") == 1
        return None, None

    def perform(current):
        assert current()
        calls.append("submit")
        fact = channel.dispatch_and_wait("once()", 2)
        assert fact.result is ResultFact.NOT_OBSERVED
        return "UNKNOWN", "UNKNOWN"

    monkeypatch.setattr(channel, "_http_get", lose)
    first = _service(store, grant, calls, perform=perform).execute(grant.request)
    assert first.dispatch == first.delivery == "UNKNOWN"
    assert _request(channel, "/next") == (200, "")
    channel.stop()
    restarted = _service(MailOperationStore(tmp_path, "a" * 64), grant, calls)
    assert restarted.execute(grant.request) == first
    assert calls == ["submit"]
