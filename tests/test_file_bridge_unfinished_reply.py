"""A mailbox reply is accepted only after its writer has closed it.

Packet Tracer writes `res_<name>.txt` under its final name, so the file exists
before its text does. E20 accepted one reply that was not a JSON object.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

import pytest

from packet_tracer_mcp.domain.enterprise.models.execution import ResultFact
from packet_tracer_mcp.infrastructure.execution import file_bridge
from packet_tracer_mcp.infrastructure.execution.file_bridge import (
    FileBridge,
    RequestDisposition,
)

WHOLE = json.dumps({"started": True, "blocked": False, "before": "C:\\>"})


class OpenReply:
    """One reply held by a writer that shares reads but not rename or delete.

    This is the Windows sharing rule, imitated so every host checks it.
    """

    def __init__(self, monkeypatch, written_so_far: str) -> None:
        """Refuse rename and delete of the reply while it is open."""
        self.path: Path | None = None
        self.written_so_far = written_so_far
        self.open = False
        self.reads_while_open = 0
        real_replace, real_unlink = os.replace, Path.unlink
        real_read = Path.read_bytes

        def replace(source, target):
            self._refuse(Path(source))
            result = real_replace(source, target)
            if Path(target).name.startswith("req_"):
                self._create(Path(target))
            return result

        def unlink(path, missing_ok=False):
            self._refuse(path)
            return real_unlink(path, missing_ok=missing_ok)

        def read_bytes(path):
            content = real_read(path)
            if self.open and path == self.path:
                self.reads_while_open += 1
                self.finish()
            return content

        monkeypatch.setattr(os, "replace", replace)
        monkeypatch.setattr(Path, "unlink", unlink)
        monkeypatch.setattr(Path, "read_bytes", read_bytes)

    def _refuse(self, path: Path) -> None:
        if self.open and path == self.path:
            raise PermissionError(32, "The file is in use by another process")

    def _create(self, request: Path) -> None:
        self.path = request.with_name(f"res_{request.name[4:-3]}.txt")
        self.path.write_bytes(self.written_so_far.encode("utf-8"))
        self.open = True

    def finish(self) -> None:
        """Write the whole reply and close it."""
        assert self.path is not None
        self.path.write_bytes(WHOLE.encode("utf-8"))
        self.open = False


@pytest.mark.parametrize("written", ["", WHOLE[:1], WHOLE[:20], WHOLE[:-1]])
@pytest.mark.parametrize("call", ["dispatch_and_wait", "send_and_wait"])
def test_a_reply_still_being_written_is_never_accepted(
    tmp_path, monkeypatch, written, call
):
    """The writer finishes right after an early read, as measured natively."""
    reply = OpenReply(monkeypatch, written)
    pauses = []

    def pause(_seconds):
        pauses.append(1)
        if reply.open and len(pauses) >= 2:
            reply.finish()

    monkeypatch.setattr(file_bridge.time, "sleep", pause)
    result = getattr(FileBridge(tmp_path), call)("x", 5.0)

    body = result if call == "send_and_wait" else result.body
    assert body == WHOLE
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "body",
    [
        "",
        "OK",
        "PT_ERROR: x",
        "[1]",
        WHOLE,
        "ñ\n",
        "one\r\ntwo\r\n",
        "one\rtwo",
        "one\r\ntwo\rthree\nfour\n\r",
        "\ufeffmarked",
    ],
)
def test_every_finished_reply_is_still_returned_unchanged(tmp_path, monkeypatch, body):
    """An empty reply is what a command that reports nothing produces."""
    reply = OpenReply(monkeypatch, body)
    monkeypatch.setattr(
        file_bridge.time, "sleep", lambda _s: setattr(reply, "open", False)
    )
    outcome = FileBridge(tmp_path).dispatch_and_wait("x", 5.0)

    assert outcome.result is ResultFact.CORRELATED
    assert outcome.body == body
    assert outcome.disposition == RequestDisposition.COMPLETED.value


def test_a_claimed_reply_survives_one_failed_read(tmp_path, monkeypatch):
    """A scanner can hold the claimed file; the reply must not be lost."""
    reply = OpenReply(monkeypatch, WHOLE)
    reading, failures = Path.read_bytes, []

    def read_bytes(path):
        if path.name.startswith("res_") and not failures:
            failures.append(path)
            raise PermissionError(32, "in use")
        return reading(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(
        file_bridge.time, "sleep", lambda _s: setattr(reply, "open", False)
    )
    outcome = FileBridge(tmp_path).dispatch_and_wait("x", 5.0)

    assert failures and outcome.body == WHOLE
    assert list(tmp_path.iterdir()) == []


def test_a_reply_that_never_closes_is_not_observed(tmp_path, monkeypatch):
    """No partial text is reported when the writer outlives the deadline."""
    OpenReply(monkeypatch, WHOLE[:20])
    bridge = FileBridge(tmp_path, cancel_observation_seconds=0.0)
    outcome = bridge.dispatch_and_wait("x", 0.15)

    assert outcome.result is ResultFact.NOT_OBSERVED
    assert outcome.body is None


def test_a_fire_and_forget_reply_in_progress_stays_owned(tmp_path, monkeypatch):
    """Forgetting it would leave a mailbox file that nobody removes."""
    reply = OpenReply(monkeypatch, "")
    bridge = FileBridge(tmp_path)
    assert bridge.send("x")

    assert bridge.collect_completed() == 0
    assert bridge.has_pending_requests()
    reply.finish()
    assert bridge.collect_completed() == 1
    assert not bridge.has_pending_requests()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing rule")
def test_a_native_open_handle_delays_the_reply_until_it_closes(tmp_path):
    """The imitation above must match what Windows does with a real handle."""
    bridge = FileBridge(tmp_path)

    def engine():
        while not (requests := list(tmp_path.glob("req_*.js"))):
            pass
        target = tmp_path / f"res_{requests[0].name[4:-3]}.txt"
        with target.open("w", encoding="utf-8") as stream:
            stream.write(WHOLE[:20])
            stream.flush()
            threading.Event().wait(0.3)
            stream.write(WHOLE[20:])

    thread = threading.Thread(target=engine)
    thread.start()
    outcome = bridge.dispatch_and_wait("x", 5.0)
    thread.join()
    assert outcome.body == WHOLE
