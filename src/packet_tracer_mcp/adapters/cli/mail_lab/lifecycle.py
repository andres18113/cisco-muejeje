"""Observe, bind and normally retire one owned, disposable PT process."""

from __future__ import annotations

import ctypes as c
import os
import subprocess
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast

from packet_tracer_mcp.adapters.cli.server_pt_commissioning import (
    _answer_save_prompt_once,
    _await_no_packet_tracer,
)
from packet_tracer_mcp.adapters.cli.sp2_registered_authority import (
    launch_reservation_matches,
)
from packet_tracer_mcp.application.use_cases.mail_flow import Refused, require
from packet_tracer_mcp.application.use_cases.server_pt_process_evidence import (
    BLANK_DOCUMENT_TITLE,
    EXTENSION_LOG_WINDOW_TITLE,
    PT_WINDOW_SIGNATURES,
    SERVER_PT_BUILD,
    incarnation_ticks,
    launched_blank,
    observed_process_findings,
    packet_tracer_process_role,
    select_document_window,
)
from packet_tracer_mcp.infrastructure.execution.file_bridge import (
    FileBridge,
    bridge_dir,
)
from packet_tracer_mcp.infrastructure.execution.server_pt_process_control import (
    OwnedWindow,
    PowerShellOwnedProcessControl,
)
from packet_tracer_mcp.infrastructure.execution.service_qualification_lifecycle import (
    PacketTracerDiagnosticLifecycleReader,
)
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    LOCK_NAME,
    FileCampaignCoordinator,
)

EXE = Path(r"C:\Program Files\Cisco Packet Tracer 9.0.1\bin\PacketTracer.exe")
SIGNATURE = PT_WINDOW_SIGNATURES[SERVER_PT_BUILD]
CONTROL = PowerShellOwnedProcessControl()
COORDINATOR = FileCampaignCoordinator()


def now():
    """Record a timezone-aware observation."""
    return datetime.now(UTC).isoformat()


def census():
    """Observe all native Packet Tracer processes, mailbox files and the campaign lock."""
    processes = CONTROL.packet_tracer_processes()
    pending = sorted(
        path.name
        for path in bridge_dir().glob("*")
        if path.is_file() and path.name != "alive.txt"
    )
    return {
        "error": processes.error,
        "processes": [asdict(row) for row in processes.processes],
        "pending": pending,
        "campaign_lock_present": (COORDINATOR.scope / LOCK_NAME).exists(),
    }


def quiet(reading):
    """Check for an empty, readable process and mailbox census."""
    return not (reading["error"] or reading["processes"] or reading["pending"])


def desktop_api():
    """Load Win32 bindings only in the private Windows worker."""
    from packet_tracer_mcp.infrastructure.execution.mail_lab import placement as desktop

    return desktop


def private_windows(launch):
    """Require the main thread's windows on this exact non-input desktop."""
    desktop = desktop_api()
    expected = desktop.ensure()
    broker = desktop.broker
    desk = broker.getdesk(broker.gettid())
    require(
        desk and broker.name_of(desk) == expected and not broker.receiving(desk),
        "private desktop identity changed",
    )
    handles = [launch["document_handle"]]
    if launch["log_handle"] is not None:
        handles.append(launch["log_handle"])
    for handle in handles:
        require(
            handle
            and broker.on_desktop(
                desk, dict(hwnd=handle, pid=launch["pid"], tid=launch["main_tid"])
            ),
            "window left private desktop or owner changed",
        )


def creation_ticks(proc):
    """Read FILETIME from the retained CreateProcessW handle, down to 100 ns."""
    from ctypes import wintypes as w

    broker = desktop_api().broker
    times = broker.api(
        broker.kernel,
        "GetProcessTimes",
        w.BOOL,
        w.HANDLE,
        *([c.POINTER(w.FILETIME)] * 4),
    )
    values = [w.FILETIME() for _ in range(4)]
    require(
        times(proc.process, *(c.byref(v) for v in values)), "creation time unavailable"
    )
    created = values[0]
    ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
    require(ticks > 0 and proc.pid > 0 and proc.tid > 0, "incomplete birth record")
    return ticks + 504911232000000000


def private_identity(launch, observed):
    """Match the private process in an independent diagnostic census."""
    return (
        launch["launch_method"] == "CreateProcessW"
        and launch["workspace_kind"] == "disposable_declared"
        and launch["created_by_campaign"] is True
        and not observed.error
        and launch["pid"] == observed.process_id
        and launch["process_path"] == observed.process_path
        and launch["process_incarnation"] == observed.process_incarnation
        and SERVER_PT_BUILD in (observed.product_version, observed.file_version)
    )


def qt_count():
    """Count only helpers from the installed Packet Tracer directory."""
    data = subprocess.check_output(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference='Stop';"
            "$expected=Join-Path (Split-Path $env:SP3_IMAGE) 'QtWebEngineProcess.exe';"
            "$all=Get-CimInstance Win32_Process -Filter \"Name='QtWebEngineProcess.exe'\";"
            "$total=0; foreach($proc in $all){"
            "if(!$proc.ExecutablePath){throw 'unreadable helper'};"
            "if($proc.ExecutablePath -eq $expected){$total++}}; $total",
        ],
        env=dict(os.environ, SP3_IMAGE=str(EXE)),
        timeout=12,
    )
    count = int(data.strip())
    require(count >= 0, "helper reading")
    return count


def confirm_exit(proc, ticks, save):
    """Keep handle-based exit evidence separate from process and helper absence."""
    code = desktop_api().broker.finished(proc, 5000)
    save(
        "native-exit",
        dict(pid=proc.pid, creation_ticks=ticks, exit_code=code, at=now()),
    )
    require(code == 0, "normal native exit unverified")


def process_guard(launch, ticks, claim, closing=False):
    """Require the original process, all identified helpers, lock and empty mailbox."""
    processes = CONTROL.packet_tracer_processes()
    roles = [
        packet_tracer_process_role(launch, ticks, row) for row in processes.processes
    ]
    require(
        not processes.error
        and roles.count("owned") == 1
        and not set(roles) - {"owned", "owned_helper"}
        and not COORDINATOR.verify(claim)
        and not census()["pending"]
        and not observed_process_findings(launch, CONTROL.observe(launch["pid"])),
        "process, lock, or mailbox is no longer exclusively owned",
    )
    if not closing:
        private_windows(launch)
    return asdict(processes)


def identify(proc, ticks, started, opening, claim, save):
    """Bind two stable OS readings, tracker birth receipt and blank document."""
    pid = proc.pid
    deadline = time.monotonic() + 60
    previous = None
    while time.monotonic() < deadline:
        observed = CONTROL.observe(pid)
        born = incarnation_ticks(observed.process_incarnation)
        require(not observed.present or born is None or born == ticks, "PID reused")
        windows = CONTROL.windows(pid)
        selected, issues = select_document_window(
            pid, windows, signature=SIGNATURE, start_ticks=ticks
        )
        doc = cast(OwnedWindow | None, selected)
        titles = {w.title for w in windows.windows if w.visible}
        try:
            heartbeat = (
                FileBridge().pt_alive()
                and (bridge_dir() / "alive.txt").stat().st_mtime >= started
            )
        except OSError:
            heartbeat = False
        if (
            born == ticks
            and observed.present
            and not observed.error
            and doc
            and not issues
            and titles <= {BLANK_DOCUMENT_TITLE, EXTENSION_LOG_WINDOW_TITLE}
            and observed.main_window_title in titles
            and observed.process_path.casefold() == str(EXE).casefold()
        ):
            pair = (observed, doc.handle, windows.visible_set_digest)
            if previous == pair and (
                (heartbeat and EXTENSION_LOG_WINDOW_TITLE in titles)
                or time.monotonic() >= deadline - 10
            ):
                break
            previous = pair
        else:
            previous = None
        time.sleep(1)
    else:
        save(
            "unresolved-identification",
            dict(
                at=now(),
                owned_birth=born == ticks,
                process_present=observed.present,
                owned_path=observed.process_path.casefold() == str(EXE).casefold(),
                heartbeat=heartbeat,
                issues=issues,
                document=bool(doc),
                visible_count=sum(w.visible for w in windows.windows),
                extension_log=EXTENSION_LOG_WINDOW_TITLE in titles,
            ),
        )
        raise RuntimeError("owned blank windows did not stabilize")
    launch = dict(
        opening,
        pid=pid,
        process_path=observed.process_path,
        process_incarnation=observed.process_incarnation,
        command_line=observed.command_line,
        main_window_title=observed.main_window_title,
        observed_command_line=observed.command_line,
        observed_main_window_title=observed.main_window_title,
        created_by_campaign=True,
        workspace_kind="disposable_declared",
        launch_method="CreateProcessW",
        main_tid=proc.tid,
        fresh_heartbeat=heartbeat,
        log_handle=next(
            (w.handle for w in windows.windows if w.visible and w.handle != doc.handle),
            None,
        ),
        document_handle=doc.handle,
        document_identity=doc.identity_digest,
        observed_at_utc=now(),
    )
    diagnostic = PacketTracerDiagnosticLifecycleReader().read(time.monotonic() + 10)
    require(
        launched_blank(launch)
        and private_identity(launch, diagnostic)
        and launch_reservation_matches(COORDINATOR, opening, claim.attempt_id, launch),
        "blank launch or reservation mismatch",
    )
    save(
        "launch-census",
        dict(windows=asdict(windows), processes=process_guard(launch, ticks, claim)),
    )
    return launch


def retire(launch, ticks, claim, opening, cutoff, save, guard):
    """Post one guarded close to the same blank document. Never terminate a process."""
    pid = launch["pid"]
    require(
        launch_reservation_matches(COORDINATOR, opening, claim.attempt_id, launch),
        "reservation changed before retirement",
    )
    require(cutoff - time.monotonic() > 45, "insufficient retirement allowance")
    cohort = process_guard(launch, ticks, claim)
    windows = CONTROL.windows(pid)
    selected, issues = select_document_window(
        pid, windows, signature=SIGNATURE, start_ticks=ticks
    )
    save(
        "retirement-census",
        dict(
            observed_at_utc=now(),
            processes=cohort,
            windows=asdict(windows),
            issues=issues,
        ),
    )
    if not selected:
        raise Refused("document changed or obstructed")
    document = cast(OwnedWindow, selected)
    require(
        not issues
        and document.handle == launch["document_handle"]
        and document.identity_digest == launch["document_identity"],
        "document changed or obstructed",
    )
    require(
        not COORDINATOR.verify(claim)
        and not observed_process_findings(launch, CONTROL.observe(pid)),
        "process changed before close",
    )
    save(
        "close-intent",
        dict(pid=pid, ticks=ticks, document_handle=document.handle, at=now()),
    )
    control = Retirement(CONTROL, guard, pid, document.handle, ticks)
    response = control.close_window(
        pid,
        document.handle,
        document.identity_digest,
        set_digest=windows.visible_set_digest,
        start_ticks=ticks,
    )
    save("close", dict(response=asdict(response), at=now()))
    require(response.sent is True, "owned close not delivered")
    deadline = time.monotonic() + 30
    observations = []
    try:
        while time.monotonic() < deadline:
            time.sleep(1)
            observation = CONTROL.observe(pid)
            if not observation.present or observation.error:
                break
            try:
                process_guard(launch, ticks, claim, True)
            except RuntimeError:
                # The owned document can already have exited since observe().
                # Stop all input. An unchanged pre-close helper may still be exiting.
                current = CONTROL.observe(pid)
                reading = census()
                save("guard-after-close", dict(process=asdict(current), census=reading))
                helpers = [
                    row
                    for row in cohort["processes"]
                    if row["command_line"]
                    and row["executable_path"]
                    and packet_tracer_process_role(
                        launch, ticks, SimpleNamespace(**row)
                    )
                    == "owned_helper"
                ]
                if (
                    current.present
                    or current.error
                    or reading["error"]
                    or reading["pending"]
                    or not reading["campaign_lock_present"]
                    or any(row not in helpers for row in reading["processes"])
                    or COORDINATOR.verify(claim)
                ):
                    raise
                break
            require(
                guard("observe"),
                "save prompt revoked",
            )
            answer = _answer_save_prompt_once(
                control, pid, launch, document, SIGNATURE, ticks, (COORDINATOR, claim)
            )
            observations.append(answer)
            # Only an observed absence can justify another census. Never repeat a click.
            if answer["sent"] is not False or answer["modal_visible"] is not False:
                break
    finally:
        save("owned-save-prompt", dict(observations=observations))
    readings: list[dict[str, object]] = []
    count, findings = _await_no_packet_tracer(
        CONTROL,
        launch,
        ticks,
        max(0, min(120, cutoff - time.monotonic() - 10)),
        readings,
    )
    final = CONTROL.observe(pid)
    save(
        "retirement",
        dict(
            process=asdict(final),
            readings=readings,
            count=count,
            findings=findings,
            observed_at_utc=now(),
            pid=pid,
            start_ticks=ticks,
        ),
    )
    require(
        count == 0 and not findings and not final.present and not final.error,
        "owned retirement not observed; no forced termination",
    )


def same_frame(b, launch):
    """Reject hidden or renamed document and log after the initial full census."""
    from ctypes import wintypes as w

    visible = b.api(b.user, "IsWindowVisible", w.BOOL, w.HWND)
    title = b.api(b.user, "GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
    for h, t in [
        (launch["document_handle"], BLANK_DOCUMENT_TITLE),
        (launch["log_handle"], EXTENSION_LOG_WINDOW_TITLE),
    ]:
        value = c.create_unicode_buffer(256)
        if not visible(h) or title(h, value, 256) != len(t) or value.value != t:
            return False
    return True


def cohort(b):
    """Require the exact same PT process set between two full OS observations."""
    from ctypes import wintypes as w

    class Entry(c.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("usage", w.DWORD),
            ("pid", w.DWORD),
            ("heap", c.c_size_t),
            ("module", w.DWORD),
            ("threads", w.DWORD),
            ("parent", w.DWORD),
            ("priority", w.LONG),
            ("flags", w.DWORD),
            ("exe", w.WCHAR * 260),
        ]

    snap = b.api(b.kernel, "CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)(2, 0)
    require(snap and snap != w.HANDLE(-1).value, "snapshot")
    try:
        first = b.api(b.kernel, "Process32FirstW", w.BOOL, w.HANDLE, c.POINTER(Entry))
        more = b.api(b.kernel, "Process32NextW", w.BOOL, w.HANDLE, c.POINTER(Entry))
        e = Entry()
        e.size = c.sizeof(e)
        rows = set()
        ok = first(snap, c.byref(e))
        while ok:
            if e.exe.lower().startswith("packettracer") and e.exe.lower().endswith(
                ".exe"
            ):
                rows.add(e.pid)
            ok = more(snap, c.byref(e))
        require(c.get_last_error() == 18, "partial snapshot")
        return rows
    finally:
        require(b.close(snap), "snapshot release")


class Retirement:
    """Gate each real lifecycle handoff, including the fresh prompt observation."""

    def __init__(self, control, guard, pid, document, ticks):
        """Fix the native document and time guard."""
        self._target = (pid, document, ticks)
        self._base = control
        self._guard = guard
        self._phase = "ready"

    def __getattr__(self, name):
        """Keep existing process observations."""
        return getattr(self._base, name)

    def close_window(self, pid, handle, digest, *, set_digest, start_ticks):
        """Post at most one guarded close. An uncertain answer stops all input."""
        require(
            self._phase == "ready" and (pid, handle, start_ticks) == self._target,
            "retirement_guard",
        )
        self._phase = "spent"
        require(self._guard("close"), "retirement_guard")
        result = self._base.close_window(
            pid, handle, digest, set_digest=set_digest, start_ticks=start_ticks
        )
        if result.sent is True:
            self._phase = "posted"
        return result

    def answer_owned_save_prompt_no(
        self, pid, handle, document, digest, *, set_digest, start_ticks
    ):
        """Allow one existing helper call for the matched document only."""
        require(
            self._phase == "posted" and (pid, document, start_ticks) == self._target,
            "retirement_guard",
        )
        self._phase = "spent"
        require(self._guard("answer"), "retirement_guard")
        return self._base.answer_owned_save_prompt_no(
            pid,
            handle,
            document,
            digest,
            set_digest=set_digest,
            start_ticks=start_ticks,
        )
