"""Exercise the WSL job host with synthetic pipes and an independent SQLite witness."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli.mail_lab import host
from packet_tracer_mcp.application.use_cases.mail_flow import (
    Approval,
    Refused,
    canonical,
)

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="WSL host uses POSIX pipe descriptors"
)


@pytest.fixture
def witness(tmp_path):
    """Use a disposable second filesystem without mocking witness isolation."""
    ram = Path("/dev/shm")
    if not ram.is_dir() or ram.stat().st_dev == tmp_path.stat().st_dev:
        pytest.skip("The SQLite witness needs a second local filesystem.")
    with tempfile.TemporaryDirectory(dir=ram, prefix="mail-host-") as directory:
        yield Path(directory)


@pytest.fixture
def grant():
    """Bind this synthetic job to one profile, source and inventory."""
    return Approval(
        "1" * 32, "pair", "2" * 40, "3" * 40, "4" * 64, int(time.time()) + 120
    )


_PROGRAM = r"""
import hashlib, json, os, select, sys, time
from pathlib import Path

frames, mode = json.loads(sys.argv[1])
with open("runs", "ab") as log:
    log.write(b"started\n")
if mode == "pause":
    limit = time.monotonic() + 10
    while not Path("continue").exists() and time.monotonic() < limit:
        time.sleep(0.01)
if mode == "lost":
    os.close(0)
if mode == "timeout":
    os.write(1,b'{"event":')
    if select.select([0], [], [], 4)[0] and os.read(0,1)==b"":
        Path("disconnected").touch()
    sys.exit(0)
for item in frames:
    raw = json.dumps(item, sort_keys=True, separators=(",", ":")).encode("ascii")
    if mode == "truncated":
        os.write(1, raw)
        break
    os.write(1, raw + b"\r\n")
    if mode == "lost":
        break
    ack = sys.stdin.buffer.readline()
    if ack != hashlib.sha256(raw).hexdigest().encode("ascii") + b"\n":
        break
    with open("acks", "ab") as log:
        log.write(b"ack\n")
"""


class _Native:
    def __init__(self, root, grant, *, mode="normal"):
        self.root = root
        self.mode = mode
        self.frames = [
            {"approval": grant.identity, "event": name, "data": data}
            for name, data in (
                ("reserve", {"effect": "private-desktop"}),
                ("reserve", {"effect": "process-launch"}),
                ("birth", {"pid": 51, "tid": 31, "creation_ticks": 8001}),
                ("stage", {"name": "http", "calls": 0, "seconds": 0.01}),
                ("outcome", {"restorations": 2, "http_closed": True, "messages": []}),
                ("exit", {"pid": 51, "ticks": 8001, "code": 0}),
                (
                    "release",
                    {
                        "normal_exit": True,
                        "helpers_absent": True,
                        "desktop_absent": True,
                        "claim_released": True,
                    },
                ),
            )
        ]

    def command(self, mode, approval):
        assert mode == "start" and json.loads(approval)["job"] == "1" * 32
        data = json.dumps([self.frames, self.mode])
        return [sys.executable, "-I", "-B", "-c", _PROGRAM, data]

    def acknowledged(self):
        path = self.root / "acks"
        return len(path.read_bytes().splitlines()) if path.exists() else 0


def _wait(owner):
    limit = time.monotonic() + 10
    while time.monotonic() < limit:
        status = owner.status(owner.approval.job)
        if status["status"] != "RUNNING":
            return status
        time.sleep(0.01)
    pytest.fail("Synthetic worker did not finish.")


@pytest.mark.parametrize("missing", ["birth", "outcome", "exit", "release"])
def test_zero_exit_needs_each_independent_lifecycle_event(
    tmp_path, grant, witness, missing
):
    """Never pass an incomplete success path to the mail evidence evaluator."""
    native = _Native(tmp_path, grant)
    native.frames = [f for f in native.frames if f["event"] != missing]
    owner = host.MailFlowHost(grant, native, witness, enabled=True)
    owner._history.begin(grant)
    with pytest.raises(Refused):
        owner._launch()


@pytest.mark.parametrize(
    "change",
    [
        {"profile": "dhcp3"},
        {"source": "a" * 40},
        {"tree": "b" * 40},
        {"inventory": "c" * 64},
    ],
)
def test_foreign_approval_cannot_read_an_interrupted_job(
    tmp_path, grant, witness, change
):
    """Bind every lookup to all original approval fields except its expiry."""
    native = _Native(tmp_path, grant)
    owner = host.MailFlowHost(grant, native, witness, enabled=True)
    owner._history.begin(grant)
    other = host.MailFlowHost(replace(grant, **change), native, witness, enabled=False)
    assert other.status(grant.job)["status"] == "UNAVAILABLE"


@pytest.mark.parametrize("separate", [False, True])
def test_double_start_and_read_only_reopening(tmp_path, grant, witness, separate):
    """Claim once across threads or hosts and never dispatch during a lookup."""
    native = _Native(tmp_path, grant, mode="pause")
    first = host.MailFlowHost(grant, native, witness, enabled=True)
    second = (
        host.MailFlowHost(grant, native, witness, enabled=True) if separate else first
    )
    reader = host.MailFlowHost(
        replace(grant, expires=grant.expires + 900), native, witness, enabled=False
    )
    barrier = threading.Barrier(2)

    def start(owner):
        barrier.wait(timeout=5)
        return owner, owner.start(grant.job, grant.profile)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(start, [first, second]))
        assert sorted(reply["status"] for _, reply in answers) == ["REFUSED", "STARTED"]
        (winner,) = [owner for owner, r in answers if r["status"] == "STARTED"]
        assert winner.status(grant.job)["status"] == "RUNNING"
        assert reader.status(grant.job)["last_event"] == "approved"
        assert reader.start(grant.job, grant.profile)["status"] == "REFUSED"
    finally:
        (tmp_path / "continue").touch()

    result = _wait(winner)
    # This synthetic worker deliberately omits the product's mail evidence.
    assert result["status"] == "STOPPED" and result["worker_exit"] == 0
    assert result["approval"] == grant.identity
    assert native.acknowledged() == len(native.frames)

    def snapshot():
        return {
            path: (path.stat().st_mtime_ns, path.read_bytes())
            for root in (winner._history.directory, winner._history.authority)
            for path in root.iterdir()
        }

    before = snapshot()
    assert reader.status(grant.job) == reader.status(grant.job) == result
    assert reader.status("a" * 32)["status"] == "REFUSED"
    assert snapshot() == before
    assert winner.start(grant.job, grant.profile)["reason"] == "already_reserved"
    assert (tmp_path / "runs").read_bytes() == b"started\n"


def test_first_failure_survives_secondary_cleanup_failure(tmp_path, grant, witness):
    """Preserve both records and project the original failure."""
    native = _Native(tmp_path, grant)
    for reason in ("initial_stop", "cleanup_failure"):
        native.frames.insert(
            -1,
            dict(event="failure", data=dict(reason=reason), approval=grant.identity),
        )
    owner = host.MailFlowHost(grant, native, witness, enabled=True)
    assert owner.start(grant.job, grant.profile)["status"] == "STARTED"
    result = _wait(owner)
    assert result["status"] == "STOPPED" and result["reason"] == "initial_stop"
    assert native.acknowledged() == len(native.frames)


@pytest.mark.parametrize(
    "phase,change",
    [
        ("birth", {"tid": True}),
        ("birth", {"pid": 0}),
        ("birth", {"creation_ticks": 0}),
        ("outcome", {}),
        ("exit", {"ticks": 8002}),
        ("exit", {"pid": 52}),
        ("exit", {"code": False}),
        ("exit", {"code": 1}),
        ("release", {"claim_released": 1}),
        ("release", {"helpers_absent": False}),
        ("release", {"desktop_absent": False}),
        ("release", {"normal_exit": False}),
    ],
)
def test_unconfirmed_terminal_facts_do_not_reach_result(
    tmp_path, grant, witness, phase, change
):
    """Require identity, strict types, cleanup and normal process retirement."""
    native = _Native(tmp_path, grant)
    target = next(f for f in native.frames if f["event"] == phase)
    if change:
        target["data"].update(change)
    else:
        target["data"].clear()
    owner = host.MailFlowHost(grant, native, witness, enabled=True)
    owner._history.begin(grant)
    with pytest.raises(Refused):
        owner._launch()


@pytest.mark.parametrize("fault", ["lost", "truncated", "replay", "foreign"])
def test_ambiguous_ack_or_replayed_frame_never_restarts(
    tmp_path, grant, witness, fault
):
    """Keep the durable reservation even when the peer misses its answer."""
    native = _Native(tmp_path, grant, mode=fault)
    if fault == "replay":
        native.frames.insert(1, native.frames[0])
    if fault == "foreign":
        native.frames[0]["approval"] = "0" * 64
    owner = host.MailFlowHost(grant, native, witness, enabled=True)
    assert owner.start(grant.job, grant.profile)["status"] == "STARTED"
    result = _wait(owner)
    assert result["status"] == "INTERRUPTED"
    assert native.acknowledged() == int(fault == "replay")
    assert result["events"] == (2 if fault in ("lost", "replay") else 1)
    assert result["last_event"] == ("reserve" if result["events"] == 2 else "approved")
    assert owner.start(grant.job, grant.profile)["reason"] == "already_reserved"
    assert (tmp_path / "runs").read_bytes() == b"started\n"


def test_partial_pipe_data_has_a_deadline_without_killing_the_worker(
    tmp_path, grant, witness
):
    """Stop waiting even if the peer never sends a newline, then let it exit."""
    short = replace(grant, expires=int(time.time()) + 2)
    native = _Native(tmp_path, short, mode="timeout")
    owner = host.MailFlowHost(short, native, witness, enabled=True)
    owner._history.begin(short)
    with pytest.raises(Refused, match="worker_timeout"):
        owner._launch()
    until = time.monotonic() + 2
    while not (tmp_path / "disconnected").exists() and time.monotonic() < until:
        time.sleep(0.01)
    assert (tmp_path / "disconnected").exists()
    assert native.acknowledged() == 0
    assert owner.status(grant.job)["last_event"] == "approved"


@pytest.mark.parametrize(
    "fault",
    ["rewrite", "rollback", "sidecar", "hardlink", "symlink", "directory", "witness"],
)
def test_history_tampering_is_unavailable_without_repair(
    tmp_path, grant, witness, fault
):
    """Detect one-sided rollback, canonical edits and substituted files or roots."""
    native = _Native(tmp_path, grant)
    owner = host.MailFlowHost(grant, native, witness, enabled=True)
    history = owner._history
    history.begin(grant)
    history.append("stage", {"name": "prepared"})
    assert owner.status(grant.job)["last_event"] == "stage"
    row = history.directory / "00001.json"
    if fault == "rewrite":
        row.write_bytes(
            canonical(dict(index=1, event="stage", data=dict(name="drift")))
        )
    if fault == "rollback":
        row.unlink()
    if fault == "sidecar":
        (history.directory / "extra").touch()
    if fault == "hardlink":
        (tmp_path / "copy").hardlink_to(row)
    if fault == "symlink":
        row.symlink_to(row.rename(tmp_path / "copy"))
    if fault == "directory":
        history.directory.symlink_to(history.directory.rename(tmp_path / "moved"))
    if fault == "witness":
        db = history.authority / "mail-witness.sqlite3"
        db.symlink_to(db.rename(witness / "copy"))
    for _ in range(2):
        assert owner.status(grant.job)["status"] == "UNAVAILABLE"
    assert not (tmp_path / "runs").exists()


def test_dangling_event_symlink_is_not_a_write_target(tmp_path, grant, witness):
    """Reject a redirected append even when its destination does not exist."""
    owner = host.MailFlowHost(grant, _Native(tmp_path, grant), witness, enabled=True)
    history = owner._history
    history.begin(grant)
    victim = history.directory / "other"
    (history.directory / "00001.json").symlink_to(victim)
    with pytest.raises(Refused, match="redirected_event"):
        history.append("reserve", {"effect": "send-0"})
    assert not victim.exists()


@pytest.mark.parametrize(
    "key", ["job", "approval", "profile", "tree", "source", "inventory"]
)
def test_witnessed_result_must_belong_to_original_grant(tmp_path, grant, witness, key):
    """Verify terminal provenance even when the persisted digest chain is valid."""
    owner = host.MailFlowHost(grant, _Native(tmp_path, grant), witness, enabled=True)
    history = owner._history
    history.begin(grant)
    result = dict(
        status="STOPPED",
        job=grant.job,
        profile=grant.profile,
        approval=grant.identity,
        source=grant.source,
        tree=grant.tree,
        inventory=grant.inventory,
    )
    result[key] = "other"
    history.append("result", result)
    assert owner.status(grant.job)["status"] == "UNAVAILABLE"
