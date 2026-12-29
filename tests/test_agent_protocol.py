"""Exercise the real host against an independent file peer, without Packet Tracer."""

import hashlib
import json
import time
from pathlib import Path
from threading import Event, Thread

import pytest

from packet_tracer_mcp.infrastructure.agent import (
    AgentError,
    AgentRequest,
    MailboxAgent,
)

BUILD = "a" * 64
SOURCE_SHA = hashlib.sha256(b"module").hexdigest()
SESSION = "b" * 32
QUERY = AgentRequest("topology.observe", {})
CREATE = AgentRequest(
    "device.create", {"name": 'Lab "試"', "model": "2911", "type": 0, "x": 1, "y": 2}
)


def make_session(root: Path, name: str = SESSION, **changes) -> Path:
    """Create the peer-owned directories and initial identity."""
    folder = root / name
    folder.mkdir()
    (folder / "loaded.txt").write_bytes(b"module")
    for child in ("in", "out", "mark"):
        (folder / child).mkdir(parents=True)
    fields = dict(
        v=1,
        module="org.ciscomuejeje.agent",
        version="1.0.0",
        build=BUILD,
        session=name,
        pt="9.0.1.0858",
        state="ready",
        last_seq=0,
        capabilities=["topology.observe", "device.create"],
        heartbeat_ms=int(time.time() * 1000),
    )
    fields.update(changes)
    (folder / "engine.json").write_text(json.dumps(fields), encoding="utf-8-sig")
    return folder


class Peer:
    """Simple external responder with an observable history and delayed results."""

    def __init__(self, folder: Path):
        """Prepare a deterministic responder."""
        self.folder = folder
        self.requests = []
        self.responses = {}
        self.pause = False
        self.outcomes = {}
        self.stop = Event()
        self.thread = Thread(target=self._serve)

    def _serve(self):
        while not self.stop.wait(0.002):
            for path in (self.folder / "in").glob("*.json"):
                if path.stem in self.responses:
                    continue
                body = path.read_text(encoding="utf-8")
                request = json.loads(body)
                self.requests.append(request)
                identity = json.loads(
                    (self.folder / "engine.json").read_text(encoding="utf-8-sig")
                )
                identity["last_seq"] = request["seq"]
                hello = request["name"] == "hello"
                reply = {
                    key: request[key] for key in ("v", "session", "seq", "op", "name")
                }
                reply.update(
                    build=BUILD,
                    request=body,
                    outcome="COMPLETED",
                    started=not hello,
                    code="OK",
                    value=identity if hello else {"observed": True},
                    end=path.stem,
                )
                self.responses[path.stem] = reply
                if not self.pause or hello:
                    self.publish(path.stem, **self.outcomes.get(request["name"], {}))

    def publish(self, file_id, **overrides):
        """Publish a controlled result including optional corruptions."""
        (self.folder / "out" / f"{file_id}.json").write_text(
            json.dumps({**self.responses[file_id], **overrides}), encoding="utf-8-sig"
        )


@pytest.fixture
def peer(tmp_path):
    """Keep the simulated engine alive for exactly one test."""
    engine = Peer(make_session(tmp_path))
    engine.thread.start()
    try:
        yield engine
    finally:
        engine.stop.set()
        engine.thread.join()


@pytest.mark.usefixtures("fake_preflight")
def test_one_handshake_and_exclusive_controller(peer, tmp_path):
    """A second controller cannot reset or reuse the same engine's sequence."""
    client = MailboxAgent(BUILD, tmp_path, source_sha256=SOURCE_SHA)
    assert client.identity().session == SESSION
    with pytest.raises(AgentError):
        MailboxAgent(BUILD, tmp_path).dispatch(QUERY)
    first = client.dispatch(QUERY)
    assert first.started and first.outcome == "COMPLETED"
    assert first.value == {"observed": True}
    assert first.identity.build == BUILD
    second = client.dispatch(CREATE)
    assert second.key.seq == 3
    assert [r["name"] for r in peer.requests] == [
        "hello",
        "topology.observe",
        "device.create",
    ]
    assert peer.requests[-1]["args"] == CREATE.args
    assert not list((peer.folder / "in").glob("*.json"))


@pytest.mark.parametrize(
    "changes",
    [
        {"v": True},
        {"pt": "9.0.0"},
        {"module": "other"},
        {"version": "0.9.0"},
        {"build": "c" * 64},
        {"state": "blocked"},
        {"heartbeat_ms": 0},
        {"last_seq": 1},
        {"capabilities": ["hello"]},
    ],
)
def test_mismatched_identity_never_publishes(tmp_path, changes):
    """Every identity field is checked before the host exposes work."""
    folder = make_session(tmp_path, **changes)
    with pytest.raises(AgentError):
        MailboxAgent(BUILD, tmp_path).dispatch(QUERY)
    assert not list((folder / "in").iterdir())


@pytest.mark.parametrize("offset_ms", [1, 90_000])
def test_future_heartbeat_never_publishes(tmp_path, monkeypatch, offset_ms):
    """A future timestamp must stay in the future regardless of collection time."""
    now = 1_800_000_000
    monkeypatch.setattr(time, "time", lambda: now)
    folder = make_session(tmp_path, heartbeat_ms=now * 1000 + offset_ms)
    with pytest.raises(AgentError, match="STALE_ENGINE"):
        MailboxAgent(BUILD, tmp_path).dispatch(QUERY)
    assert not list((folder / "in").iterdir())
    assert not (folder / "controller").exists()


def test_two_instances_refused(tmp_path):
    """A caller must not select the first matching directory by chance."""
    make_session(tmp_path)
    make_session(tmp_path, "d" * 32)
    with pytest.raises(AgentError):
        MailboxAgent(BUILD, tmp_path).identity()


@pytest.mark.parametrize(
    "request_body",
    [
        AgentRequest("hello", {}),
        AgentRequest("developer.raw", {}),
        AgentRequest("topology.observe", {"source": "untrusted"}),
        AgentRequest("device.create", {**CREATE.args, "type": True}),
        AgentRequest("device.create", {**CREATE.args, "x": float("nan")}),
        AgentRequest("device.create", {**CREATE.args, "password": "canary"}),
        AgentRequest("endpoint.static", {"name": "pc", "port": "unknown"}),
    ],
)
def test_closed_registry(peer, tmp_path, request_body):
    """Unsupported or malformed payloads never reach disk."""
    with pytest.raises(AgentError):
        MailboxAgent(BUILD, tmp_path).dispatch(request_body)
    assert peer.requests == []


@pytest.mark.usefixtures("fake_preflight")
def test_late_receipts_cannot_cross_operations(peer, tmp_path):
    """A missing reply leaves one pending operation and permits only settlement."""
    peer.pause = True
    client = MailboxAgent(
        BUILD, tmp_path, source_sha256=SOURCE_SHA, timeout=0.25, poll=0.002
    )
    pending = client.dispatch(CREATE)
    assert pending.outcome == "UNKNOWN" and pending.started is None
    assert client.pending == pending.key
    op = pending.key.op
    for invalid in (
        {"op": "d" * 32},
        {"build": "f" * 64},
        {"end": ""},
        {"seq": True},
        {"session": "d" * 32},
        {"request": "{}"},
        {"started": 1},
        {"outcome": "VERIFIED"},
        {"name": "topology.observe"},
    ):
        peer.publish(op, **invalid)
        assert client.settle(pending.key).outcome == "UNKNOWN"
    with pytest.raises(AgentError):
        client.dispatch(CREATE)
    assert len(peer.requests) == 2
    peer.publish(op)
    assert client.settle(pending.key).outcome == "COMPLETED"
    assert client.pending is None
    assert len(peer.requests) == 2


@pytest.mark.usefixtures("fake_preflight")
def test_lost_mutation_remains_quarantined_after_restart(peer, tmp_path):
    """A fresh controller may not mutate past unresolved earlier work."""
    peer.pause = True
    client = MailboxAgent(BUILD, tmp_path, source_sha256=SOURCE_SHA, timeout=0.25)
    assert client.dispatch(CREATE).outcome == "UNKNOWN"
    identity = peer.folder / "engine.json"
    old = json.loads(identity.read_text(encoding="utf-8-sig"))
    identity.write_text(json.dumps({**old, "state": "stopped"}))
    new = Peer(make_session(tmp_path, "d" * 32))
    new.thread.start()
    try:
        restarted = MailboxAgent(BUILD, tmp_path, source_sha256=SOURCE_SHA)
        assert restarted.dispatch(QUERY).outcome == "COMPLETED"
        with pytest.raises(AgentError):
            restarted.dispatch(CREATE)
        assert all(r["name"] != "device.create" for r in new.requests)
    finally:
        new.stop.set()
        new.thread.join()


@pytest.fixture
def fake_preflight(monkeypatch):
    """Model the process guard solely for requests sent to the temporary peer."""
    from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
        ImportIsolationPreflight,
        ImportIsolationResult,
        ImportIsolationState,
    )

    def allow_emulator(self):
        return ImportIsolationResult(ImportIsolationState.ISOLATED)

    monkeypatch.setattr(ImportIsolationPreflight, "ensure_isolated", allow_emulator)


def test_never_dispatch_from_pytest(peer, tmp_path):
    """Real process-isolation preflight must block even a valid synthetic build."""
    client = MailboxAgent(BUILD, tmp_path, source_sha256=SOURCE_SHA)
    with pytest.raises(AgentError, match="TEST_PROCESS"):
        client.dispatch(CREATE)
    assert peer.requests == []


@pytest.mark.usefixtures("fake_preflight")
@pytest.mark.parametrize(
    "digest,source",
    [
        (None, b"module"),
        (SOURCE_SHA, b"\xef\xbb\xbfmodule"),
        (SOURCE_SHA, None),
        (SOURCE_SHA, b"changed"),
        (SOURCE_SHA, b"module\r\n"),
    ],
)
def test_mutation_needs_loaded_source(peer, tmp_path, digest, source):
    """Neither a self-declared build nor a changed readback is enough."""
    client = MailboxAgent(BUILD, tmp_path, source_sha256=digest)
    path = peer.folder / "loaded.txt"
    if source is None:
        path.unlink()
    else:
        path.write_bytes(source)
    with pytest.raises(AgentError, match="SOURCE"):
        client.dispatch(CREATE)
    assert all(r["name"] != "device.create" for r in peer.requests)


def test_unreadable_and_malformed_receipts_stay_unknown(peer, tmp_path):
    """Only a validated receipt permits removing inputs or accepting any result."""
    peer.pause = True
    client = MailboxAgent(BUILD, tmp_path, timeout=0.25)
    pending = client.dispatch(QUERY)
    reply = peer.folder / "out" / f"{pending.key.op}.json"
    for data, expected in [
        (b'{"v":1,"v":1}', "MALFORMED_DOCUMENT"),
        (b'{"value":NaN}', "MALFORMED_DOCUMENT"),
        (b"[" * 2048, "MALFORMED_DOCUMENT"),
        (b" " * (1024 * 1024 + 1), "DOCUMENT_TOO_LARGE"),
    ]:
        reply.write_bytes(data)
        assert client.settle(pending.key).code == expected
    reply.unlink()
    reply.mkdir()
    assert client.settle(pending.key).code == "RECEIPT_UNREADABLE"
    assert client.pending == pending.key
    assert list((peer.folder / "in").glob("*.json"))


def test_cleanup_failure_recovers_without_publishing(peer, tmp_path, monkeypatch):
    """A cleanup retry can only settle the already observed request."""
    client = MailboxAgent(BUILD, tmp_path, timeout=0.25)
    client.identity()
    original = Path.unlink

    def deny_cleanup(path, *args, **kwargs):
        if path.parent == peer.folder / "in":
            raise PermissionError
        return original(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "unlink", deny_cleanup)
        result = client.dispatch(QUERY)
        assert result.outcome == "UNKNOWN" and result.code == "CLEANUP_PENDING"
        assert client.pending == result.key
    assert client.settle(result.key).outcome == "COMPLETED"
    assert len(peer.requests) == 2


def test_mutating_result_stays_unverified(peer, tmp_path, fake_preflight):
    """Even a fully bound success is only completion. A handler error blocks replay."""
    peer.pause = True
    client = MailboxAgent(BUILD, tmp_path, source_sha256=SOURCE_SHA, timeout=0.25)
    pending = client.dispatch(CREATE)
    peer.publish(
        pending.key.op,
        outcome="UNKNOWN",
        started=True,
        code="HANDLER_FAILED",
        value=None,
    )
    result = client.settle(pending.key)
    assert (result.outcome, result.started, result.code) == (
        "UNKNOWN",
        True,
        "HANDLER_FAILED",
    )
    assert client.pending is None
    assert (peer.folder / f"mutation-{pending.key.op}.pending").is_file()
    assert not (peer.folder / "in" / f"{pending.key.op}.json").exists()
    with pytest.raises(AgentError, match="PRIOR_MUTATION_UNRESOLVED"):
        client.dispatch(CREATE)
    assert len(peer.requests) == 2
    peer.pause = False
    assert client.dispatch(QUERY).outcome == "COMPLETED"
    with pytest.raises(AgentError, match="PRIOR_MUTATION_UNRESOLVED"):
        client.dispatch(CREATE)
    assert len(peer.requests) == 3


@pytest.mark.parametrize(
    "name,valid,invalid",
    [
        (
            "module.install",
            {"name": "R1", "slot": "0", "model": "NM-1", "power_cycle": True},
            {"power_cycle": 1},
        ),
        (
            "module.install",
            {"name": "R1", "slot": "255", "model": "NM-1", "power_cycle": True},
            {"slot": "01"},
        ),
        ("module.observe", {"name": "S1"}, {"name": "\t"}),
        (
            "ios.query",
            {"name": "S1", "query": "show_interfaces_trunk"},
            {"query": "show running-config"},
        ),
        ("ios.hostname", {"name": "S1", "hostname": "A-1"}, {"hostname": "bad-"}),
        (
            "link.create",
            {
                "device_a": "a",
                "port_a": "p",
                "device_b": "b",
                "port_b": "p",
                "cable": 8100,
            },
            {"cable": 8115},
        ),
        (
            "endpoint.static",
            {
                "name": "pc",
                "port": "p",
                "address": "10.0.0.1",
                "mask": "255.0.0.0",
                "gateway": "0.0.0.0",
                "dns": "0.0.0.0",
            },
            {"mask": "255.0.255.0"},
        ),
        ("endpoint.dhcp", {"name": "pc", "port": "p"}, {"port": "  "}),
    ],
)
def test_typed_operations(name, valid, invalid):
    """Exercise the exact keys and reject deliberately invalid boundary arguments."""
    from packet_tracer_mcp.infrastructure.agent.protocol import arguments

    assert arguments(AgentRequest(name, valid)) == valid
    with pytest.raises(AgentError):
        arguments(AgentRequest(name, {**valid, **invalid}))


@pytest.mark.parametrize(
    ("outcome", "code"),
    [
        ("UNKNOWN", "HANDLER_FAILED"),
        ("UNKNOWN", "RESULT_NOT_SERIALIZABLE"),
        ("UNKNOWN", "RESULT_TOO_LARGE"),
        ("REFUSED", "UNKNOWN_SLOT_PATH"),
        ("REFUSED", "MODULE_UNOBSERVABLE"),
    ],
)
def test_bound_read_error_releases_controller(peer, tmp_path, outcome, code):
    """A known failed observation cannot permanently consume the dispatch slot."""
    path = peer.folder / "engine.json"
    identity = json.loads(path.read_text(encoding="utf-8-sig"))
    identity["capabilities"].append("module.observe")
    path.write_text(json.dumps(identity), encoding="utf-8")
    peer.outcomes["module.observe"] = dict(
        outcome=outcome, code=code, value=None, started=True
    )
    client = MailboxAgent(BUILD, tmp_path, timeout=0.3)
    result = client.dispatch(AgentRequest("module.observe", {"name": "NOPE"}))
    assert (result.outcome, result.started, result.code, result.value) == (
        outcome,
        True,
        code,
        None,
    )
    assert client.pending is None
    assert not list(peer.folder.glob("*.pending"))
    assert not list((peer.folder / "in").iterdir())
    assert client.dispatch(QUERY).outcome == "COMPLETED"
    assert [r["seq"] for r in peer.requests] == [1, 2, 3]


def test_only_bound_terminal_error_releases_a_late_read(peer, tmp_path):
    """Neither a foreign handler error nor inconsistent response fields settle."""
    peer.pause = True
    client = MailboxAgent(BUILD, tmp_path, timeout=0.25)
    key = client.dispatch(QUERY).key
    error = dict(outcome="UNKNOWN", started=True, code="HANDLER_FAILED", value=None)
    for bad in (
        {"op": "0" * 32},
        {"request": "{}"},
        {"seq": 123},
        {"started": False},
        {"value": {}},
        {"code": "UNRECOGNIZED"},
        {"outcome": "REFUSED"},
    ):
        peer.publish(key.op, **{**error, **bad})
        result = client.settle(key)
        assert result.started is None and result.outcome == "UNKNOWN"
        assert client.pending == key
        with pytest.raises(AgentError, match="SETTLEMENT_REQUIRED"):
            client.dispatch(QUERY)
    peer.publish(key.op, **error)
    assert client.settle(key).code == "HANDLER_FAILED"
    assert client.pending is None
    peer.pause = False
    assert client.dispatch(QUERY).outcome == "COMPLETED"


@pytest.mark.usefixtures("fake_preflight")
def test_cleanup_retry_cannot_downgrade_a_mutation_error(peer, tmp_path, monkeypatch):
    """After host cleanup fails, a replacement success cannot clear quarantine."""
    peer.pause = True
    client = MailboxAgent(BUILD, tmp_path, source_sha256=SOURCE_SHA, timeout=0.25)
    key = client.dispatch(CREATE).key
    peer.publish(
        key.op, outcome="UNKNOWN", started=True, code="HANDLER_FAILED", value=None
    )
    with monkeypatch.context() as context:

        def deny_cleanup(*args, **kwargs):
            raise PermissionError

        context.setattr(Path, "unlink", deny_cleanup)
        assert client.settle(key).code == "CLEANUP_PENDING"
    peer.publish(key.op)
    assert client.settle(key).code == "HANDLER_FAILED"
    assert client.pending is None
    assert (peer.folder / f"mutation-{key.op}.pending").is_file()


@pytest.mark.usefixtures("fake_preflight")
def test_only_operation_specific_pre_effect_refusals_clear_the_journal(peer, tmp_path):
    """A known duplicate may be refused after the handler starts but before effects."""
    peer.pause = True
    client = MailboxAgent(BUILD, tmp_path, source_sha256=SOURCE_SHA, timeout=0.25)
    key = client.dispatch(CREATE).key
    for code in (
        "HANDLER_FAILED",
        "DEVICE_MISSING",
        "SLOT_OCCUPIED",
        "EXPIRED",
        "UNRECOGNIZED",
    ):
        peer.publish(key.op, outcome="REFUSED", started=True, code=code, value=None)
        assert client.settle(key).code == "INVALID_RECEIPT"
        assert client.pending == key
    peer.publish(
        key.op, outcome="REFUSED", started=True, code="DUPLICATE_NAME", value=None
    )
    result = client.settle(key)
    assert (result.outcome, result.started, result.code) == (
        "REFUSED",
        True,
        "DUPLICATE_NAME",
    )
    assert client.pending is None
    assert not list(peer.folder.glob("mutation-*.pending"))
    peer.pause = False
    assert client.dispatch(QUERY).outcome == "COMPLETED"
    assert [r["name"] for r in peer.requests] == [
        "hello",
        "device.create",
        "topology.observe",
    ]


def test_controlled_build_refuses_self_reported_source(peer, tmp_path, fake_preflight):
    """A matching self-assertion is insufficient on a 1.1 installation."""
    file = peer.folder / "engine.json"
    identity = json.loads(file.read_bytes())
    identity["version"] = "1.1.0"
    file.write_text(json.dumps(identity))
    client = MailboxAgent(BUILD, tmp_path, source_sha256=SOURCE_SHA)
    with pytest.raises(AgentError, match="INSTALL_REQUIRED"):
        client.dispatch(CREATE)
    assert all(item["name"] == "hello" for item in peer.requests)


@pytest.mark.parametrize(
    "bad",
    [
        {"slot": "0/1"},
        {"slot": "0/0/0"},
        {"slot": "0/00"},
        {"slot": "0/0\n"},
        {"model": "HWIC-4ESW"},
        {"power_cycle": False},
    ],
)
def test_only_bounded_nested_slot(bad):
    """The measured 2911 path never authorizes a different nested card."""
    from packet_tracer_mcp.infrastructure.agent.protocol import arguments

    args = dict(name="R1", slot="0/0", model="HWIC-2T", power_cycle=True)
    assert arguments(AgentRequest("module.install", args)) == args
    with pytest.raises(AgentError, match="INVALID_REQUEST"):
        arguments(AgentRequest("module.install", {**args, **bad}))
