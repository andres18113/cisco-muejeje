"""Run only the paired synthetic Qt and UIA workers in a non-input desktop."""

from __future__ import annotations

import ctypes as c
import json
import secrets
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as w
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = Path(sys.executable)
PS = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
READ = 1
CREATE = 2
WRITE = 128


class Startup(c.Structure):
    """Win32 STARTUPINFOW layout with an explicit desktop."""

    _fields_ = [
        ("cb", w.DWORD),
        ("reserved", w.LPWSTR),
        ("desktop", w.LPWSTR),
        ("title", w.LPWSTR),
        ("layout", w.DWORD * 8),
        ("show", w.WORD),
        ("cbReserved2", w.WORD),
        ("reserved2", w.LPVOID),
        ("streams", w.HANDLE * 3),
    ]


class Process(c.Structure):
    """Win32 handles and process and thread identifiers."""

    _fields_ = [
        ("process", w.HANDLE),
        ("thread", w.HANDLE),
        ("pid", w.DWORD),
        ("tid", w.DWORD),
    ]


def api(library, name, result, *params):
    """Bind an explicitly typed Win32 call."""
    method = getattr(library, name)
    method.restype = result
    method.argtypes = params
    return method


close = api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
wait = api(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
code = api(kernel, "GetExitCodeProcess", w.BOOL, w.HANDLE, c.POINTER(w.DWORD))
start = api(
    kernel,
    "CreateProcessW",
    w.BOOL,
    w.LPCWSTR,
    w.LPWSTR,
    w.LPVOID,
    w.LPVOID,
    w.BOOL,
    w.DWORD,
    w.LPVOID,
    w.LPCWSTR,
    c.POINTER(Startup),
    c.POINTER(Process),
)
new = api(
    user,
    "CreateDesktopW",
    w.HANDLE,
    w.LPCWSTR,
    w.LPCWSTR,
    w.LPVOID,
    w.DWORD,
    w.DWORD,
    w.LPVOID,
)
drop = api(user, "CloseDesktop", w.BOOL, w.HANDLE)
opened = api(user, "OpenDesktopW", w.HANDLE, w.LPCWSTR, w.DWORD, w.BOOL, w.DWORD)
info = api(
    user,
    "GetUserObjectInformationW",
    w.BOOL,
    w.HANDLE,
    c.c_int,
    w.LPVOID,
    w.DWORD,
    c.POINTER(w.DWORD),
)
getdesk = api(user, "GetThreadDesktop", w.HANDLE, w.DWORD)
gettid = api(kernel, "GetCurrentThreadId", w.DWORD)
inputdesk = api(user, "OpenInputDesktop", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
foreground = api(user, "GetForegroundWindow", w.HWND)


def require(test, reason):
    """Fail the synthetic run on missing evidence."""
    if not test:
        raise RuntimeError(reason)


def name_of(h):
    """Read the desktop name only for in-memory identity checks."""
    length = w.DWORD()
    name = c.create_unicode_buffer(260)
    require(h and info(h, 2, name, c.sizeof(name), c.byref(length)), "name")
    return name.value


def receiving(h):
    """Require a readable input desktop flag."""
    flag = w.BOOL()
    length = w.DWORD()
    require(
        h
        and info(h, 6, c.byref(flag), c.sizeof(flag), c.byref(length))
        and length.value == c.sizeof(flag),
        "input",
    )
    return bool(flag.value)


def on_desktop(desktop, data):
    """Match the fixture window and owner inside the private desktop."""
    visitor = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    enum = api(user, "EnumDesktopWindows", w.BOOL, w.HANDLE, visitor, w.LPARAM)
    owner = api(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    matches = []

    @visitor
    def examine(window, _):
        if window == data["hwnd"]:
            pid = w.DWORD()
            matches.append(
                owner(window, c.byref(pid)) == data["tid"] and pid.value == data["pid"]
            )
        return True

    return bool(enum(desktop, examine, 0)) and matches == [True]


def input_name():
    """Sample the current input desktop and release the borrowed access."""
    h = inputdesk(0, False, READ)
    try:
        return name_of(h)
    finally:
        if h:
            require(drop(h), "input handle")


def launch(desk, cmd):
    """Launch a fixture child with no inherited handles or new console."""
    startup = Startup()
    startup.cb = c.sizeof(startup)
    startup.desktop = "WinSta0\\" + desk
    proc = Process()
    args = c.create_unicode_buffer(subprocess.list2cmdline([str(v) for v in cmd]))
    require(
        start(
            str(cmd[0]),
            args,
            None,
            None,
            False,
            0x08000000,
            None,
            str(HERE),
            c.byref(startup),
            c.byref(proc),
        ),
        "spawn",
    )
    close(proc.thread)
    return proc


def finished(proc, ms):
    """Distinguish a process exit from an expired wait."""
    rc = w.DWORD()
    if wait(proc.process, ms) != 0:
        return None
    require(code(proc.process, c.byref(rc)), "status")
    return int(rc.value)


def run(case):
    """Exercise a single disposable Qt fixture."""
    name = "SP3D" + secrets.token_hex(16)
    root = Path(tempfile.mkdtemp(prefix="sp3-table-"))
    previous = opened(name, 0, False, READ)
    if previous:
        drop(previous)
        raise RuntimeError("desktop collision")
    require(c.get_last_error() == 2, "desktop lookup")
    results = {"stage": "init", "case": case, "started": datetime.now(UTC).isoformat()}
    print("record", root.name, flush=True)
    original = input_name()
    initial = foreground()
    current = getdesk(gettid())
    require(name_of(current) == original and receiving(current), "original")
    desk = new(name, None, None, 0, READ | CREATE | WRITE, None)
    require(desk, "create")
    processes = {}

    def confirm():
        require(
            name_of(desk) == name
            and not receiving(desk)
            and input_name() == original
            and name_of(getdesk(gettid())) == original,
            "identity",
        )
        observed = foreground()
        results["initialKnown"] = bool(initial)
        results["foregroundKnown"] = results.get("foregroundKnown", True) and bool(
            observed
        )
        results["sameForeground"] = (
            bool(initial)
            and initial == observed
            and results.get("sameForeground", True)
        )

    try:
        confirm()
        results["stage"] = "table"
        table = launch(name, [PY, "-I", "-B", HERE / "table.py", name, root, case])
        processes["table"] = table
        end = time.monotonic() + 8
        while (
            not (root / "ready.json").is_file()
            and time.monotonic() < end
            and finished(table, 0) is None
        ):
            confirm()
            time.sleep(0.08)
        if (root / "ready.json").is_file():
            time.sleep(0.1)
            data = json.loads((root / "ready.json").read_bytes())
            require(
                (data["parent"] == table.pid or data["pid"] == table.pid)
                and finished(table, 0) is None,
                "table identity",
            )
            results["onDesktop"] = on_desktop(desk, data)
            require(results["onDesktop"], "table placement")
            confirm()
            results["stage"] = "observe"
            observer = launch(
                name,
                [
                    PS,
                    "-NoProfile",
                    "-NonInteractive",
                    "-Mta",
                    "-File",
                    HERE / "view.ps1",
                    "-Desk",
                    name if case != "wrong-desktop" else "SP3D" + secrets.token_hex(16),
                    "-Root",
                    root,
                ],
            )
            processes["observer"] = observer
            end = time.monotonic() + 12
            while time.monotonic() < end and finished(observer, 0) is None:
                confirm()
                time.sleep(0.1)
            require(finished(observer, 0) == (0 if case == "pair" else 1), "observer")
            results["stage"] = "observed"
        else:
            raise RuntimeError(
                "table timeout" if finished(table, 0) is None else "early table exit"
            )
    except Exception as error:
        results["reason"] = (
            str(error) if type(error) is RuntimeError else type(error).__name__
        )
    finally:
        (root / "done").touch()
        for label, proc in processes.items():
            results[label + "Exit"] = finished(proc, 18000)
            close(proc.process)
        try:
            confirm()
            results["separate"] = True
        finally:
            results["desktopClosed"] = bool(drop(desk))
            c.set_last_error(0)
            check = opened(name, 0, False, READ)
            results["absent"] = not check and c.get_last_error() == 2
            if check:
                drop(check)
            results["ended"] = datetime.now(UTC).isoformat()
            (root / "broker.json").write_text(json.dumps(results), encoding="ascii")
            print(
                "stage",
                results["stage"],
                "reason",
                results.get("reason", "none"),
                "absent",
                results["absent"],
            )
    require(
        results["stage"] == "observed"
        and results.get("tableExit") == 0
        and results.get("separate")
        and results["desktopClosed"]
        and results["absent"],
        "check records",
    )
    final = json.loads((root / "final.json").read_bytes())
    ui = json.loads((root / "ui.json").read_bytes())
    expected = int(case == "pair")
    require(
        final
        == dict(
            cleaned=True,
            isolated=True,
            captureFree=True,
            cellPressed=expected,
            cellClicked=expected,
            wrongTarget=0,
        ),
        "signal mismatch",
    )
    require(
        ui["Stage"]
        == {"pair": "complete", "wrong-desktop": "desktop", "wrong-row": "pair"}[case]
        and all(
            ui[k] is bool(expected) for k in ("Down", "Up", "Bound", "CaptureFree")
        ),
        "unexpected delivery",
    )
    print("VERIFIED", case)


if __name__ == "__main__":
    require(
        len(sys.argv) == 2 and sys.argv[1] in ("pair", "wrong-desktop", "wrong-row"),
        "expected synthetic case",
    )
    run(sys.argv[1])
