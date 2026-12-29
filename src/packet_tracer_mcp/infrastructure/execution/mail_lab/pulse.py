"""Read-only campaign custody for the extension heartbeat on FILE and HTTP."""

import hashlib
import json
import math
import stat
import time
from copy import deepcopy
from itertools import islice
from pathlib import Path
from threading import Lock

from packet_tracer_mcp.infrastructure.execution.file_bridge import (
    HEARTBEAT_FRESH_S,
    FileBridge,
)
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    CAMPAIGN_SUBDIR,
)

from . import access as winacl


def drained(folder):
    """Allow only alive.txt and the exact ordinary product coordination directory."""
    entries = tuple(islice(folder.iterdir(), 3))
    if len(entries) > 2:
        return False
    for path in entries:
        if path.name == CAMPAIGN_SUBDIR:
            winacl.directory(path)
        elif path.name != "alive.txt":
            return False
    return True


class Pulse:
    """Pin one operator and mailbox. A failed observation permanently denies work."""

    def __init__(self, root: Path, uid: str):
        """Bind the original local directories and ACL before the first launch."""
        self._uid = uid
        self._root = root
        self._folder = winacl.mailbox()
        self._bridge = FileBridge(self._folder)
        self._lock = Lock()
        self._started = None
        self._campaign: tuple[tuple[int, int], str] | None = None
        self._pulse = None
        self._valid = False
        identity = self._identity()
        self._roles = deepcopy(winacl.check(uid, (self._folder,)))
        self._descriptor = winacl.policy(self._folder, self._roles)
        self._directories = identity
        if not self._descriptor or not self._current():
            raise ValueError("pulse admission")
        self._valid = True

    def _identity(self):
        if winacl.mailbox() != self._folder:
            raise ValueError("mailbox changed")
        return tuple(
            winacl.directory(p)
            for p in (
                self._root,
                self._folder.parent.parent,
                self._folder.parent,
                self._folder,
            )
        )

    def _coordinator(self):
        # The default coordinator may first create its directory on reservation.
        # Never adopt a replacement, a redirected root or a different ACL.
        path = self._folder / CAMPAIGN_SUBDIR
        try:
            path.lstat()
        except FileNotFoundError:
            return self._campaign is None
        identity = winacl.directory(path)
        descriptor = winacl.policy(path, self._roles)
        if not descriptor or winacl.directory(path) != identity:
            return False
        if self._campaign is None and self._started is None:
            self._campaign = identity, descriptor
        return self._campaign == (identity, descriptor)

    def _current(self):
        return (
            self._identity() == self._directories
            and self._coordinator()
            and winacl.policy(self._folder, self._roles) == self._descriptor
        )

    def _observe(self, read):
        with self._lock:
            if not self._valid:
                return False
            self._valid = False
            try:
                if self._current() and read() is True and self._current():
                    self._valid = True
            except Exception:
                return False
            return self._valid

    def check(self) -> bool:
        """Recheck the expensive local group census at a stage boundary."""
        return self._observe(
            lambda: winacl.check(self._uid, (self._folder,)) == self._roles
        )

    def _read(self, started, *, live, idle=False):
        if started is None:
            if live or self._started is not None:
                return False
        elif (
            type(started) not in (int, float)
            or not math.isfinite(started)
            or started <= 0
            or (self._started is not None and self._started != started)
        ):
            return False
        if not live:
            if not drained(self._folder):
                return False
            try:
                (self._folder / "alive.txt").lstat()
            except FileNotFoundError:
                return started is None
        previous = self._pulse
        for sample in range(2 if live else 1):
            if sample and self._bridge.pt_alive() is not True:
                return False
            current = self._stamp(started, live, idle)
            if previous and (current[0] != previous[0] or current[1] < previous[1]):
                return False
            previous = current
        if started is not None:
            self._pulse = previous
            self._started = started
        return True

    def _stamp(self, started, live, idle):
        pulse = (self._folder / "alive.txt").lstat()
        age = time.time() - pulse.st_mtime
        if (
            not stat.S_ISREG(pulse.st_mode)
            or pulse.st_nlink != 1
            or not pulse.st_ino
            or getattr(pulse, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not math.isfinite(age)
            or age < 0
            or (live and age >= HEARTBEAT_FRESH_S)
            or (idle and age < HEARTBEAT_FRESH_S)
            or (started is not None and pulse.st_mtime < started)
        ):
            raise ValueError("heartbeat identity")
        return (pulse.st_dev, pulse.st_ino), pulse.st_mtime_ns

    def idle(self) -> bool:
        """Before launch, also reject any recent heartbeat from a previous writer."""
        return self._observe(lambda: self._read(None, live=False, idle=True))

    @property
    def tick(self):
        """Expose the last validated post-launch mtime in nanoseconds."""
        if not self._valid or self._pulse is None:
            return None
        return self._pulse[1]

    def witness(self):
        """Compare final worker and supervisor readings without persisting any SID."""
        if self.tick is None or self._campaign is None:
            raise ValueError("pulse admission")
        facts = (
            self._directories,
            self._descriptor,
            self._roles,
            self._campaign,
            self._started,
            self._pulse,
        )
        return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()

    def quiet(self, started: float | None = None) -> bool:
        """Require a drained mailbox before launch or after the engine has exited."""
        return self._observe(lambda: self._read(started, live=False))

    def live(self, started: float) -> bool:
        """Check liveness without adopting or settling any in-flight FILE request."""
        return self._observe(lambda: self._read(started, live=True))
