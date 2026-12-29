"""Bind the private A1 worker to recorder-owned readings and one witnessed retrieval."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from dataclasses import asdict

from packet_tracer_mcp.application.use_cases.record_mail_receipt import (
    A1ReceiptRecorder,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import AccountGrant
from packet_tracer_mcp.infrastructure.execution.mail_lab.qt import (
    private_contract,
    proof,
)
from scripts.sp3.private_qt.mail import reader, worker

from .receipt_session_binding import Flight, require

Reading = tuple[str, str]
_DIALOG = """
var state='unknown';
try {
 var app=ipc.appWindow();
 if(app.getProcessId()===c.pid){
  var dm=app.getDialogManager(),a=dm.getDialog('HQ-DEFAULT-PC-01'),b=dm.getDialog('HQ-DEFAULT-PC-02');
  if(!a && !b)state='absent';
  else if(!a && b && b.hasDesktop()===true && String(dm.getFocusedDialogName())==='HQ-DEFAULT-PC-02')state='recipient';
 }
} catch(ignored) {}
reportResult(JSON.stringify({nonce:c.nonce,state:state}));
"""


def _confirmed(result: dict, checks: dict) -> bool:
    tab = result.get("Tab") or {}
    mail = tab.get("Mail")
    return (
        result.get("Protocol")
        == asdict(worker.Trace(phase="returned", sent=5, complete=True, exited=True))
        and result.get("DialogStatus") == "VERIFIED"
        and result.get("Dialog") == "recipient"
        and result.get("Diagnostic", {}).get("Phase") == "complete"
        and result.get("Restored") is True
        and tab.get("EmailAttempted") is True
        and tab.get("EmailReturned") is True
        and tab.get("ScopedButton") == "VERIFIED"
        and type(mail) is dict
        and proof.matches(mail, checks)
    )


class Client:
    """Only the maintained worker protocol can ask for Save and Receive."""

    def __init__(self, flight: Flight):
        """Bind one guarded recorder to the real A1 reader and worker."""
        self.flight = flight
        self.recorder = A1ReceiptRecorder(
            flight.ledger,
            flight.grant,
            flight.binding.campaign,
            authorize=flight.authority.approval,
            current=flight.current,
            reader=self._read,
        )
        self.samples: list[Reading] = []
        self.checks: dict[str, tuple[bool, str]] = {}

    def _allowed(self) -> bool:
        """Keep SDK intake closed throughout every private read and UI operation."""
        return self.flight.revoked() and self.flight.active()

    def _send(self, script: str, timeout: float) -> str | None:
        e = self.flight.lab.execution
        require(self._allowed())
        left = min(
            timeout,
            e.cutoff - time.monotonic(),
            self.flight.permission.expires_at - time.time(),
        )
        require(left > 0)
        answer = e.transport.send_and_wait(script, left, before_handoff=self._allowed)
        require(self._allowed())
        return answer

    def _read(self, grant: AccountGrant, slot: int, seed: str) -> Reading:
        return reader.read_a1(
            grant, slot, seed, pid=self.flight.lab.target.pid, send_and_wait=self._send
        )

    def _dialog(self) -> str:
        nonce = secrets.token_hex(16)
        config = json.dumps(dict(nonce=nonce, pid=self.flight.lab.target.pid))
        raw = self._send("var c=" + config + ";" + _DIALOG, 5.0)
        require(type(raw) is str and len(raw) <= 256)
        row = json.loads(raw or "", object_pairs_hook=reader._unique)
        if (
            type(row) is dict
            and set(row) == {"nonce", "state"}
            and row["nonce"] == nonce
            and row["state"] in ("recipient", "absent")
        ):
            return row["state"]
        return "unknown"

    def _sample(self, slot: int) -> Reading:
        row = self.recorder.sample(slot)
        if row is None:
            raise ValueError("Unconfirmed mailbox")
        self.samples.append(row)
        self.flight.readings.append(
            (hashlib.sha256(row[0].encode()).hexdigest(), row[1])
        )
        return row

    def baseline(self) -> None:
        """Require the original empty PC before SMTP and consume the journal once."""
        require(self.recorder.current())
        self.flight.start()
        self.flight.stage = "baseline"
        require(self.recorder.baseline(self._sample(0)))

    def _phase(self, name: str) -> bool:
        f = self.flight
        require(self._allowed() and self.recorder.current())
        if name == "authorize":
            return True
        if name == "save":
            pair = self._sample(2), self._sample(3)
            require(self.recorder.allow_save(*pair))
            f.mark("save", head=f.head.hex())
        elif name == "baseline":
            # The reviewed worker reaches this request only after observing Save.
            require(self.recorder.saved())
            pair = self._sample(4), self._sample(5)
            require(self.recorder.allow_receive(*pair, saved=True))
            f.mark("receive", head=f.head.hex())
        elif name == "fetched":
            pair = self._sample(6), self._sample(7)
            require((pair[0][1], pair[1][1]) == ("empty", "exact"))
        else:
            return False
        self.checks[name] = (pair[0][1] == "exact", pair[1][1])
        return self._allowed() and self.recorder.current()

    def observe(self) -> str:
        """Record the exact transition only after UI closure and fresh PC and server checks."""
        f = self.flight
        f.stage = "reserve"
        second = self._sample(1)
        require(self._allowed() and self.recorder.reserve(second))
        f.advance()
        f.stage = "worker"
        f.mark("worker", head=f.head.hex())
        result = worker.run(
            f.lab.target,
            inspect=False,
            deadline=f.lab.execution.cutoff,
            cancelled=lambda: not self._allowed(),
            authorize=self._phase,
            sample=self._dialog,
            decode=lambda raw, state: private_contract.decode_configured(
                raw, state, profile="A1"
            ),
        )
        # The profile decoder supplies bounded facts only. Keep them even when
        # incomplete so the supervisor can distinguish a lost handoff from a refusal.
        worker_digest = f.mark("worker_result", **result)
        require(_confirmed(result, self.checks))
        f.stage = "closure"
        require(
            self._dialog() == "absent"
            and self.recorder.closed(returned=True, restored=True)
        )
        closed = self._sample(8), self._sample(9)
        require((closed[0][1], closed[1][1]) == ("empty", "exact"))
        f.check_setup()
        digest = f.mark(
            "observation",
            head=f.head.hex(),
            worker_sha256=worker_digest,
            dialog="absent",
            restored=True,
            readings=f.readings,
        )
        require(
            self._allowed()
            and self.recorder.finish(
                fetched=(self.samples[6], self.samples[7]),
                closed=closed,
                returned=True,
                restored=True,
                confirmed=True,
                evidence_sha256=digest,
            )
        )
        f.advance()
        return digest
