"""A disposable Windows Qt target for an external observer on the same private desktop."""

import ctypes as c
import ctypes.wintypes as w
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

deadline = time.monotonic() + 17
if (
    sys.platform != "win32"
    or len(sys.argv) != 4
    or not re.fullmatch(r"SP3D[0-9a-fA-F]{32}", sys.argv[1])
):
    raise SystemExit(2)
desktop, folder = sys.argv[1], Path(sys.argv[2])
if (
    not folder.is_absolute()
    or not folder.is_dir()
    or folder.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    or any(folder.iterdir())
):
    raise SystemExit(2)

user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.GetCurrentThreadId.argtypes, kernel.GetCurrentThreadId.restype = (), w.DWORD
user.GetThreadDesktop.argtypes, user.GetThreadDesktop.restype = (w.DWORD,), w.HANDLE
info = user.GetUserObjectInformationW
info.argtypes = (w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD))
info.restype = w.BOOL
user.GetCapture.argtypes, user.GetCapture.restype = (), w.HWND
user.IsWindow.argtypes, user.IsWindow.restype = (w.HWND,), w.BOOL
tid = kernel.GetCurrentThreadId()
facts = dict(
    cleaned=False,
    isolated=False,
    captureFree=False,
    cellPressed=0,
    cellClicked=0,
    wrongTarget=0,
)


def private():
    """Verify the exact non-input desktop of the Qt thread."""
    if kernel.GetCurrentThreadId() != tid:
        return False
    handle = user.GetThreadDesktop(tid)
    name, receiving, size = c.create_unicode_buffer(128), w.BOOL(1), w.DWORD()
    return bool(
        handle
        and info(handle, 2, name, c.sizeof(name), c.byref(size))
        and name.value == desktop
        and info(handle, 6, c.byref(receiving), c.sizeof(receiving), c.byref(size))
        and not receiving.value
    )


def publish(name, data):
    """Write a one-time record for the local fixture."""
    stage = folder / (name + ".tmp")
    with stage.open("x", encoding="ascii") as stream:
        json.dump(data, stream)
    stage.rename(folder / (name + ".json"))


def run():
    """Exercise a single disposable Qt fixture."""
    facts["isolated"] = private()
    if not facts["isolated"]:
        return
    from PySide6 import QtCore, QtWidgets
    from shiboken6 import delete

    facts["isolated"] = private()
    if not facts["isolated"] or time.monotonic() >= deadline:
        return
    app = QtWidgets.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    window = QtWidgets.QWidget()
    table = QtWidgets.QTableWidget(2, 2, window)
    QtWidgets.QVBoxLayout(window).addWidget(table)
    window.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
    table.setHorizontalHeaderLabels(["Name", "Model"])
    for row, name in enumerate(
        ("SP3A", "SP3X" if sys.argv[3] == "wrong-row" else "SP3B")
    ):
        table.setItem(row, 0, QtWidgets.QTableWidgetItem(name))
        table.setItem(row, 1, QtWidgets.QTableWidgetItem("PC-PT"))
    window.resize(360, 200)
    table.setCurrentCell(0, 0)
    ready = False
    hwnd = 0

    def guard(*unused):
        # Local Qt activation alone does not say whether this is the input desktop.
        facts["isolated"] = facts["isolated"] and private()
        if not facts["isolated"] or time.monotonic() >= deadline:
            app.quit()
            return False
        return True

    def record(event, row, column):
        guard()
        facts[event if (row, column) == (1, 0) else "wrongTarget"] += 1

    def poll():
        nonlocal ready
        if not guard() or (folder / "done").exists():
            app.quit()
        elif (
            not ready
            and table.isVisible()
            and table.viewport().isVisible()
            and user.IsWindow(hwnd)
        ):
            publish(
                "ready", dict(hwnd=hwnd, tid=tid, pid=os.getpid(), parent=os.getppid())
            )
            ready = True

    table.cellPressed.connect(lambda r, col: record("cellPressed", r, col))
    table.cellClicked.connect(lambda r, col: record("cellClicked", r, col))
    app.applicationStateChanged.connect(guard)
    timer = QtCore.QTimer(app)
    timer.timeout.connect(poll)
    try:
        if not guard():
            return
        window.show()
        hwnd = int(window.winId())
        timer.start(40)
        QtCore.QTimer.singleShot(
            max(1, int((deadline - time.monotonic()) * 1000)), app.quit
        )
        app.exec()
    finally:
        timer.stop()
        free = not user.GetCapture()
        window.close()
        delete(window)
        facts["cleaned"] = bool(hwnd and not user.IsWindow(hwnd))
        facts["captureFree"] = free and not user.GetCapture()
        facts["isolated"] = facts["isolated"] and private()


try:
    run()
finally:
    publish("final", facts)
if not (
    facts["cleaned"]
    and facts["captureFree"]
    and facts["isolated"]
    and not facts["wrongTarget"]
):
    raise SystemExit(1)
