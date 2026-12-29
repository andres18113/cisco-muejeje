"""Own a single fresh PT process from import preflight to confirmed normal exit."""

from __future__ import annotations

import os
import time

from packet_tracer_mcp.adapters.cli.sp2_registered_authority import (
    launch_reservation_matches,
)
from packet_tracer_mcp.application.use_cases.mail_flow import digest, require
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
)

from . import lifecycle as pt
from .identity import ROOT, validate


def execute(
    grant, claim, opening, owner, monitor, cutoff, directory, commit, state, held
):
    """Never click through an unowned window or retry a possibly effective launch."""
    from .session import run

    def save(label, reading):
        commit("lifecycle", {"step": label, "sha256": digest(reading)})

    def authority():
        return (
            time.monotonic() < cutoff
            and time.time() < grant.expires
            and not os.path.lexists(directory / "CANCEL")
            and held(claim, owner, opening)
        )

    desk = pt.desktop_api()
    broker = desk.broker
    name = desk.ensure()
    validate(grant)
    require(
        monitor.check()
        and monitor.idle()
        and pt.quiet(pt.census())
        and not pt.qt_count(),
        "launch_scope",
    )
    commit("reserve", {"effect": "process-launch"})
    require(
        ImportIsolationPreflight(ROOT).ensure_isolated().isolated
        and authority()
        and desk.ensure() == name,
        "launch_revoked",
    )
    started = time.time()
    state["launched"] = True
    proc = broker.launch(name, [pt.EXE])
    try:
        ticks = pt.creation_ticks(proc)
        commit("birth", {"pid": proc.pid, "tid": proc.tid, "creation_ticks": ticks})
        launch = pt.identify(proc, ticks, started, opening, claim, save)
        require(
            launch["fresh_heartbeat"]
            and launch["log_handle"]
            and monitor.check()
            and monitor.quiet(started)
            and monitor.live(started),
            "extension_not_ready",
        )
        first = monitor.tick
        wait = time.monotonic() + 8
        while first == monitor.tick:
            require(time.monotonic() < wait, "stationary_heartbeat")
            time.sleep(0.25)
            require(monitor.quiet(started) and monitor.live(started), "stale_heartbeat")
        require(monitor.tick > first, "regressed_heartbeat")
        allowed = {
            row["process_id"]
            for row in pt.process_guard(launch, ticks, claim)["processes"]
        }

        def live():
            pt.private_windows(launch)
            return (
                authority()
                and broker.finished(proc, 0) is None
                and pt.creation_ticks(proc) == ticks
                and launch_reservation_matches(
                    pt.COORDINATOR, opening, grant.job, launch
                )
                and monitor.quiet(started)
                and monitor.live(started)
            )

        def guard():
            require(
                live()
                and pt.same_frame(broker, launch)
                and pt.cohort(broker) == allowed,
                "lost_native_ownership",
            )
            return True

        guard()
        result = run(grant, guard, cutoff, launch, ticks, directory, commit)
        require(
            result["restorations"] == 2 and result["http_closed"] is True,
            "restoration_unverified",
        )
        commit("outcome", result)
        commit("stage", {"name": "retirement"})
        require(monitor.check() and guard(), "retirement_scope")

        def retiring(stage):
            if stage != "observe":
                commit("reserve", {"effect": "process-" + stage})
            return live() and time.monotonic() < cutoff - (
                75 if stage == "close" else 40
            )

        pt.retire(launch, ticks, claim, opening, cutoff, save, retiring)
        pt.confirm_exit(proc, ticks, save)
        for _ in range(5):
            if pt.qt_count() == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("helpers_remain")
    finally:
        require(broker.close(proc.process), "process_handle")
    require(
        monitor.check()
        and monitor.quiet(started)
        and authority()
        and pt.quiet(pt.census()),
        "exit_census",
    )
    validate(grant)
    commit("exit", dict(code=0, pid=proc.pid, ticks=ticks))
