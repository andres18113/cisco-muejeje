"""Bind one owned worker to a process, complete inventory and expected mail."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import ROOT, pipe, private_contract

RECEIPT_SCRIPT = ROOT / "scripts/sp3/public_qt/Receipt.ps1"

_MODELS = {"PC-PT", "Server-PT", "IE-2000", "1941", "2911", "2960-24TT", "3560-24PS"}
_DIALOG = """
var v={key:c.key,state:'unknown',pid:null,logical:null,accessible:null};
try {
 var a=ipc.appWindow(),dm=a.getDialogManager(),dest=null,other=false;
 v.pid=a.getProcessId();v.logical=a.isLogicalMode();v.accessible=ipc.options().isAccessible();
 if(v.pid===c.pid && v.logical===true && typeof v.accessible==='boolean') {
  for(var i=0;i<c.names.length;i++) {
   var d=dm.getDialog(c.names[i]);
   if(c.names[i]===c.target) dest=d;
   else if(d) other=true;
  }
  if(!other&&!dest) v.state='absent';
  else if(!other&&dest&&dest.hasDesktop()===true) {
   v.state=String(dm.getFocusedDialogName())===c.target?'recipient':'unfocused';
  } else v.state='other';
 }
} catch(ignored) {}
reportResult(JSON.stringify(v));
""".replace("\n", " ")


@dataclass(frozen=True, repr=False)
class NativeTarget:
    """Private launch facts from the desktop owner, never MCP parameters."""

    pid: int
    ticks: int
    document: int
    log: int
    cancel: Path

    def validate(self) -> None:
        """Reject aliases, foreign cancellation paths and impossible handles."""
        if not (
            all(
                type(x) is int and 0 < x < 2**63
                for x in (self.pid, self.ticks, self.document, self.log)
            )
            and self.pid < 2**31
            and self.document != self.log
            and self.cancel.name == "CANCEL"
            and self.cancel.resolve() == self.cancel
            and self.cancel.parent.is_dir()
        ):
            raise ValueError("native target")


@dataclass(frozen=True, repr=False)
class Batch:
    """Immutable per-invocation expectations for both independent readings."""

    recipient: str
    clients: tuple[str, ...]
    devices: int
    messages: int
    payload: str

    def profile(self, target: NativeTarget) -> str:
        """Require the child to bind the entire fresh specification before acting."""
        identity = (target.pid, target.ticks, target.document, target.log)
        bound = "|".join((*map(str, identity), self.payload))
        return "B" + hashlib.sha256(bound.encode("ascii")).hexdigest()

    def dialog(self, pid: int, exchange: Callable[[str, str], dict], label: str) -> str:
        """Read the sole focused PC, with a fresh challenge and process check."""
        key = secrets.token_hex(16)
        params = dict(pid=pid, key=key, target=self.recipient, names=self.clients)
        reply = exchange(label, "var c=" + json.dumps(params) + ";" + _DIALOG)
        if type(reply) is dict:
            values = reply.copy()
            state = values.pop("state", None)
            if (
                values.pop("key", None) == key
                and private_contract.context(values, pid)["status"] == "VERIFIED"
                and state in ("recipient", "unfocused", "absent", "other")
            ):
                return state
        return "unknown"

    def start(self, target: NativeTarget) -> subprocess.Popen[bytes]:
        """Start the single fixed helper on the inherited non-input desktop."""
        if (
            RECEIPT_SCRIPT.resolve(strict=True) != RECEIPT_SCRIPT
            or not RECEIPT_SCRIPT.is_file()
        ):
            raise ValueError("receipt script")
        return subprocess.Popen(
            [
                str(pipe._SHELL),
                "-NoProfile",
                "-NonInteractive",
                "-Mta",
                "-File",
                str(RECEIPT_SCRIPT),
                "-ProcessId",
                str(target.pid),
                "-StartTicks",
                str(target.ticks),
                "-Document",
                str(target.document),
                "-LogHandle",
                str(target.log),
            ],
            env=pipe.desktop_environment(target.cancel) | {"SP3_BATCH": self.payload},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )


def bind(
    devices: Mapping[str, str], recipient: str, expected: Sequence[tuple[str, str]]
) -> Batch:
    """Only encode bounded, delimiter-free fields for the fixed C# reader."""
    if not 3 <= len(devices) <= 32 or not 1 <= len(expected) <= 32:
        raise ValueError("batch size")
    inventory = sorted(devices.items())
    rows = tuple(expected)
    clients = tuple(name for name, model in inventory if model == "PC-PT")
    if not (
        len(inventory) == len(devices)
        and 3 <= len(inventory) <= 32
        and len(rows) == len(expected)
        and 1 <= len(rows) <= 32
        and len(clients) >= 2
        and type(recipient) is str
        and recipient in clients
        and sum(model == "Server-PT" for _, model in inventory) == 1
        and all(
            type(name) is type(model) is str
            and re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,95}", name)
            and model in _MODELS
            for name, model in inventory
        )
        and all(
            type(pair) is tuple
            and len(pair) == 2
            and type(pair[0]) is type(pair[1]) is str
            and re.fullmatch(r"user[0-9]{2}@[a-z0-9][a-z0-9.-]{0,252}", pair[0])
            and re.fullmatch(r"Connectivity Test\.?|SP3 Mail [0-9]{6}", pair[1])
            for pair in rows
        )
    ):
        raise ValueError("batch binding")
    payload = "|".join(
        (
            secrets.token_hex(16),
            recipient,
            ";".join("=".join(row) for row in inventory),
            ";".join("=".join(row) for row in rows),
        )
    )
    return Batch(recipient, clients, len(inventory), len(rows), payload)
