"""Windows entry point owned by the public mail server. No stand-alone PT driver."""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

from packet_tracer_mcp.adapters.cli.sp2_registered_authority import launch_reservation
from packet_tracer_mcp.application.use_cases.mail_flow import (
    Approval,
    Refused,
    canonical,
    digest,
    require,
)
from packet_tracer_mcp.infrastructure.execution.mail_lab import access
from packet_tracer_mcp.shared.utils import resolve_within

from . import lifecycle as pt
from .identity import ROOT, configure, fingerprint, preflight, validate


def exchange(identity: str, event: str, data: dict) -> None:
    """Wait for the WSL process to witness this exact frame before proceeding."""
    frame = {"approval": identity, "event": event, "data": data}
    print(canonical(frame).decode("ascii"), flush=True)
    require(sys.stdin.readline(70).rstrip("\r\n") == digest(frame), "missing_ack")


def failure(exc: Exception) -> str:
    """Do not relay bridge output, command text, paths, accounts or credentials."""
    if isinstance(exc, Refused) and re.fullmatch("[a-z_0-9]{2,80}", str(exc)):
        return str(exc)
    return type(exc).__name__


def _absent(b, name):
    b.c.set_last_error(0)
    h = b.opened(name, 0, False, b.READ)
    if h:
        require(b.drop(h), "desktop_probe")
        return False
    return b.c.get_last_error() == 2


def _desktop(git: str, payload: str, limit: float) -> int:
    from packet_tracer_mcp.infrastructure.execution.mail_lab import placement

    b = placement.broker
    name = "SP3D" + secrets.token_hex(16)
    require(_absent(b, name) and "SP3_DESK" not in os.environ, "desktop_collision")
    original = b.input_name()
    handle = b.new(name, None, None, 0, b.READ | b.CREATE | b.WRITE, None)
    require(handle, "desktop_creation")
    proc = None
    try:
        require(
            not b.receiving(handle) and b.name_of(handle) == name, "desktop_isolation"
        )
        os.environ["SP3_DESK"] = name
        cmd = [
            sys.executable,
            "-I",
            "-B",
            "-m",
            __spec__.name,
            "worker",
            git,
            str(os.getpid()),
            payload,
        ]
        proc = placement.operator_worker(name, cmd)
        while True:
            code = b.finished(proc, 500)
            if code is not None:
                break
            require(
                time.monotonic() < limit
                and not b.receiving(handle)
                and b.input_name() == original,
                "desktop_scope_changed",
            )
    finally:
        os.environ.pop("SP3_DESK", None)
        closed = proc is None or b.close(proc.process)
        require(b.drop(handle) and closed, "desktop_handle")
    for _ in range(20):
        if _absent(b, name):
            break
        time.sleep(0.25)
    require(_absent(b, name) and b.input_name() == original, "desktop_remains")
    return code


def _claim(job: str):
    c = pt.COORDINATOR
    opened = pt.now()
    lifetime = c.claim_lifecycle(attempt_id=job)
    try:
        c.reserve_launch(lifetime)
        marker, _ = launch_reservation(c, job)
    finally:
        require(not c.release(lifetime), "lifetime_release")
    claim = c.claim(attempt_id=job, holder=lifetime.holder)
    return claim, dict(
        opened_at_utc=opened, attempt_id=job, launch_reservation_sha256=marker
    )


def _marker(path: Path):
    require(
        path.is_file()
        and path.resolve(strict=True) == path
        and path.stat().st_size <= 4096,
        "claim_file",
    )
    return json.loads(path.read_bytes())


def held(claim, owner: int, opening: dict) -> bool:
    """Check the lock, permanent attempt and launch reservation on every handoff."""
    c = pt.COORDINATOR
    job = claim.attempt_id
    rows = [
        _marker(p)
        for p in (
            claim.lock_path,
            claim.attempt_path,
            resolve_within(c.scope, f"launch-{job}.json"),
        )
    ]
    return (
        rows[0] == rows[1]
        and all(
            r["holder"] == claim.holder
            and r["attempt_id"] == job
            and type(r["pid"]) is int
            and r["pid"] == owner
            for r in rows
        )
        and not c.verify(claim)
        and launch_reservation(c, job)[0] == opening["launch_reservation_sha256"]
    )


def workdir(job: str) -> Path:
    """Keep cancellation and mutable setup data separate from the witnessed history."""
    path = resolve_within(ROOT, "data", "mail-worker", job)
    require(path == ROOT / "data" / "mail-worker" / job, "redirected_workspace")
    return path


def _start(git, raw):
    grant = Approval(**json.loads(raw))

    def commit(event, data):
        exchange(grant.identity, event, data)

    commit("stage", {"name": "native_preflight"})
    validate(grant)
    pulse = preflight()
    cutoff = min(
        time.monotonic() + grant.limit.seconds,
        time.monotonic() + grant.expires - time.time(),
    )
    workdir(grant.job).mkdir(parents=True)
    commit("reserve", {"effect": "private-desktop"})
    claim, opening = _claim(grant.job)
    require(
        held(claim, os.getpid(), opening) and pulse.check() and pulse.idle(),
        "claim_lost",
    )
    payload = canonical(
        {"approval": json.loads(raw), "opening": opening, "cutoff": cutoff}
    ).decode("ascii")
    code = _desktop(git, payload, cutoff + 10)
    require(code in (0, 20), "worker_interrupted")
    validate(grant)
    c = pt.COORDINATOR
    # A normal worker exit is necessary but never sufficient for release.
    require(
        pulse.check()
        and pulse.quiet()
        and held(claim, os.getpid(), opening)
        and pt.quiet(pt.census())
        and pt.qt_count() == 0,
        "release_scope",
    )
    require(not c.release(claim), "release_failed")
    final = pt.census()
    require(
        not final["campaign_lock_present"]
        and pt.quiet(final)
        and pt.qt_count() == 0
        and pulse.quiet(),
        "release_unconfirmed",
    )
    closure = dict(
        normal_exit=code == 0,
        helpers_absent=True,
        desktop_absent=True,
        claim_released=True,
    )
    # Preserve the broker verdict on Windows even if the SDK connection is lost now.
    with (workdir(grant.job) / "broker.json").open("xb") as output:
        output.write(
            canonical({"approval": grant.identity, "exit": code, "release": closure})
        )
        output.flush()
        os.fsync(output.fileno())
    commit("release", closure)
    return code


def _worker(supervisor, payload):
    from packet_tracer_mcp.infrastructure.execution.mail_lab import placement

    for stream in (sys.stdin, sys.stdout, sys.stderr):
        os.set_inheritable(stream.fileno(), False)
    place = placement.measured_chain(placement.ensure(), supervisor)
    if payload == "control":
        preflight()
        exchange(
            "control", "isolated", dict(venv=place["redirector"]["venv"], private=True)
        )
        return 0
    details = json.loads(payload)
    grant = Approval(**details["approval"])

    def commit(event, data):
        exchange(grant.identity, event, data)

    state = {"launched": False}
    try:
        from .worker import execute

        commit("stage", {"name": "private_worker"})
        validate(grant)
        monitor = preflight(locked=True)
        c = pt.COORDINATOR
        lock = _marker(resolve_within(c.scope, pt.LOCK_NAME))
        claim = c.recover(attempt_id=grant.job, holder=lock["holder"])
        directory = workdir(grant.job)
        access.directory(directory)
        require(
            claim and held(claim, int(supervisor), details["opening"]), "unbound_worker"
        )
        execute(
            grant,
            claim,
            details["opening"],
            int(supervisor),
            monitor,
            details["cutoff"],
            directory,
            commit,
            state,
            held,
        )
        return 0
    except Exception as exc:
        commit("failure", {"reason": failure(exc)})
        # Refuse release after any ambiguity following a launch.
        return 21 if state["launched"] else 20


def main() -> int:
    """Inspect and test placement without PT, or run one journal-bound job."""
    mode, git, *args = sys.argv[1:]
    configure(git)
    if mode == "inspect" and not args:
        stamp = fingerprint()
        preflight()
        print(canonical(stamp).decode("ascii"))
        return 0
    if mode == "control" and not args:
        preflight()
        return _desktop(git, "control", time.monotonic() + 90)
    if mode == "worker" and len(args) == 2:
        return _worker(*args)
    if mode == "start" and len(args) == 1:
        return _start(git, args[0])
    raise Refused("invalid_mode")


if __name__ == "__main__":
    raise SystemExit(main())
