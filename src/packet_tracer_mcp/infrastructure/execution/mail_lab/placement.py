"""Place the Windows product worker and verify its non-input desktop."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import desktop as broker

ROOT = Path(__file__).resolve().parents[5]


def eligible(expected, actual, active):
    """Require the exact non-input desktop name."""
    return (
        bool(re.fullmatch("SP3D[0-9a-f]{32}", expected))
        and expected == actual
        and active is False
    )


def ensure():
    """Check the current thread before any handoff."""
    name = os.environ["SP3_DESK"]
    h = broker.getdesk(broker.gettid())
    broker.require(eligible(name, broker.name_of(h), broker.receiving(h)), "placement")
    return name


def measured_chain(name, supervisor):
    """Resolve only the observed Windows redirector, before any Packet Tracer work."""
    if not re.fullmatch("[1-9][0-9]{0,9}", supervisor):
        raise RuntimeError("invalid supervisor")
    launcher = os.getppid()
    raw = subprocess.check_output(
        [
            str(broker.PS),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
            "$p=Get-CimInstance Win32_Process -Filter 'ProcessId="
            + str(launcher)
            + "';"
            "$p|Select-Object ProcessId,ParentProcessId,ExecutablePath|ConvertTo-Json -Compress",
        ],
        timeout=10,
    )
    observed = json.loads(raw.decode("utf-8-sig"))
    expected = ROOT / ".venv" / "Scripts" / "python.exe"
    broker.require(
        type(observed) is dict
        and type(observed.get("ProcessId")) is int
        and observed["ProcessId"] == launcher
        and type(observed.get("ParentProcessId")) is int
        and observed["ParentProcessId"] == int(supervisor)
        and Path(observed["ExecutablePath"]).resolve(strict=True) == expected
        and Path(sys.executable).resolve(strict=True) == expected
        and len({os.getpid(), launcher, int(supervisor)}) == 3,
        "worker lineage",
    )
    return dict(
        desktop=name,
        worker=os.getpid(),
        parent=launcher,
        redirector=dict(
            pid=launcher, worker=os.getpid(), supervisor=int(supervisor), venv=True
        ),
    )


def operator_worker(desk, cmd):
    """Pass only command streams to this Python worker, never to PT."""
    import msvcrt

    b = broker
    startup = b.Startup()
    startup.cb = b.c.sizeof(startup)
    startup.desktop = "WinSta0\\" + desk
    startup.layout[7] = 0x100
    proc = b.Process()
    args = b.c.create_unicode_buffer(subprocess.list2cmdline([str(v) for v in cmd]))
    fds = []
    try:
        for i, stream in enumerate((sys.stdin, sys.stdout, sys.stderr)):
            fd = os.dup(stream.fileno())
            fds.append(fd)
            os.set_inheritable(fd, True)
            startup.streams[i] = msvcrt.get_osfhandle(fd)
        b.require(
            b.start(
                str(cmd[0]),
                args,
                None,
                None,
                True,
                0x08000000,
                None,
                None,
                b.c.byref(startup),
                b.c.byref(proc),
            ),
            "operator child",
        )
        b.close(proc.thread)
    finally:
        for fd in fds:
            os.close(fd)
    return proc
