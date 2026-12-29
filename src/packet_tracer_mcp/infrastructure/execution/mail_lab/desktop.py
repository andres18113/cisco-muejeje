"""Create and inspect an isolated desktop without activating it."""

from __future__ import annotations

import ctypes as c
import subprocess
from ctypes import wintypes as w
from pathlib import Path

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
    """Fail the operation on missing evidence."""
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
    """Match the target window and owner inside the private desktop."""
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
    """Launch a desktop process with no inherited handles or new console."""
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
            None,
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
    state = wait(proc.process, ms)
    if state == 258:
        return None
    require(state == 0, "process wait")
    require(code(proc.process, c.byref(rc)), "status")
    return int(rc.value)
