"""Observe each SMTP deposit and exact, nonduplicated client receipt on the same job."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from types import ModuleType

from packet_tracer_mcp.application.use_cases.mail_flow import Refused, digest, require
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.services.mail_exchange import compare_mailboxes
from packet_tracer_mcp.domain.enterprise.services.mail_receipt import Mailbox
from packet_tracer_mcp.infrastructure.execution.mail_lab.envelopes import (
    census_script,
    submission_script,
)

from .identity import ROOT


def native_receipt() -> ModuleType:
    """Bind the canonical Qt modules and fixed helper to the reviewed checkout."""
    from packet_tracer_mcp.infrastructure.execution.mail_lab import qt
    from packet_tracer_mcp.infrastructure.execution.mail_lab.qt import (
        binding,
        pipe,
        private_contract,
        proof,
        receipt,
        tab_contract,
    )

    directory = ROOT / "src/packet_tracer_mcp/infrastructure/execution/mail_lab/qt"
    for filename, module in (
        ("__init__.py", qt),
        ("binding.py", binding),
        ("pipe.py", pipe),
        ("private_contract.py", private_contract),
        ("proof.py", proof),
        ("receipt.py", receipt),
        ("tab_contract.py", tab_contract),
    ):
        expected = directory / filename
        require(
            module.__file__ is not None
            and Path(module.__file__).resolve() == expected
            and expected.is_file(),
            "qt_origin",
        )
    helper = ROOT / "scripts/sp3/public_qt/Receipt.ps1"
    require(
        qt.ROOT == receipt.ROOT == ROOT
        and binding.RECEIPT_SCRIPT == helper
        and helper.resolve() == helper
        and helper.is_file(),
        "qt_origin",
    )
    return receipt


def _unique(items):
    require(len(dict(items)) == len(items), "duplicate_response_field")
    return dict(items)


def _read(raw):
    require(type(raw) is str and 0 < len(raw) < 32768, "invalid_mail_response")
    doc = json.loads(raw, object_pairs_hook=_unique)
    require(type(doc) is dict, "invalid_mail_object")
    return doc


class Mailboxes:
    """Compare all accounts on both sides to a complete, immutable delivery plan."""

    def __init__(self, pid, server, clients, addresses, planned, wire, record):
        """Bind the reader once before any submission."""
        self.wire = wire
        self.record = record
        self.rows = planned
        self.script = census_script(pid, server, clients, addresses, planned)
        self.scopes = {
            "server": tuple((server, a) for a in addresses),
            "clients": tuple(zip(clients, addresses, strict=True)),
        }
        self.remote = []
        self.local = []
        self.reads = 0

    def _matches(self, current, key, indices):
        scope = self.scopes[key]
        rows = current[key]
        require(type(rows) is list and len(rows) == len(scope), "mailbox_cardinality")
        boxes = []
        for (device, address), box in zip(scope, rows, strict=True):
            require(
                type(box) is list
                and len(box) <= 100
                and all(type(i) is int and 0 <= i < len(self.rows) for i in box),
                "invalid_mail_index",
            )
            boxes.append(
                Mailbox(device, address, len(box), tuple(self.rows[i] for i in box))
            )
        empty = tuple(Mailbox(d, a, 0, ()) for d, a in scope)
        return compare_mailboxes(
            scope, empty, tuple(boxes), (self.rows[i] for i in indices)
        ).is_valid

    def check(self, phase, *, deposit=None, fetch=()):
        """Poll observations only. Refuse a third state, duplicate, loss or wrong account."""
        remote = [i for i in self.remote if i not in fetch]
        local = self.local + list(fetch)
        if deposit is not None:
            remote.append(deposit)
        until = time.monotonic() + 15
        while True:
            sample = _read(self.wire.send_and_wait(self.script, 8))
            self.reads += 1
            if sample.get("ok") is not True:
                reason = sample.get("reason")
                if reason in {
                    "process",
                    "server",
                    "owner",
                    "profile",
                    "account",
                    "mailbox",
                    "message",
                    "plan",
                }:
                    raise Refused("mail_" + reason)
                raise Refused("mail_snapshot")
            require(set(sample) == {"ok", "server", "clients"}, "mail_snapshot_shape")
            if self._matches(sample, "server", remote) and self._matches(
                sample, "clients", local
            ):
                self.remote, self.local = remote, local
                self.record(
                    "mail_snapshot",
                    dict(
                        phase=phase,
                        server=len(remote),
                        clients=len(local),
                        sha256=digest(sample),
                        read=self.reads,
                    ),
                )
                return True
            require(
                (deposit is not None or fetch)
                and time.monotonic() < until
                and self._matches(sample, "server", self.remote)
                and self._matches(sample, "clients", self.local),
                "mailbox_change",
            )
            time.sleep(0.4)


def retrieve(qt, target, devices, recipient, index, batch, boxes, reserve, record):
    """Bind one native Save and Receive to the expected set and its IPC observations."""
    wire = boxes.wire
    expected = tuple((boxes.rows[k][0], boxes.rows[k][2]) for k in batch)
    captured: list[str] = []
    effects: list[str] = []

    def capture(phase):
        require(
            len(captured) < 4
            and phase == ("save", "baseline", "fetched", "closed")[len(captured)]
            and len(effects) == min(3, len(captured) + 1),
            "capture_order",
        )
        boxes.check(phase, fetch=batch if phase == "fetched" else ())
        captured.append(phase)
        return True

    def authorize(effect):
        require(
            len(effects) == len(captured) < 3
            and effect == ("open", "save", "receive")[len(effects)],
            "receipt_order",
        )
        wire.pending = True
        require(reserve(f"pc-{index}-{effect}") is True, "receipt_reservation")
        effects.append(effect)
        return True

    result = qt.receive(
        target,
        devices=devices,
        recipient=recipient,
        expected=expected,
        exchange=lambda label, script: _read(wire.send_and_wait(script, 6)),
        reserve=authorize,
        capture=capture,
        deadline=time.monotonic() + wire.left(),
        cancelled=lambda: wire.guard() is not True,
    )
    record(
        "qt_receipt",
        dict(
            recipient=index,
            verified=result.verified,
            restored=result.restored,
            captures=captured,
            effects=effects,
            reason=result.reason,
            observations=result.observations,
            protocol=result.protocol,
        ),
    )
    if result.restored is True and ("receive" not in effects or "closed" in captured):
        wire.pending = False
    require(
        result.verified is True
        and result.restored is True
        and len(effects) == 3
        and len(captured) == 4
        and not wire.pending,
        "qt_receipt_unconfirmed",
    )


def deliver(
    plan, f, accounts, resolver, wire, reserve, target, qt, leases, commit, record
):
    """Receive each batch when its last planned message has been deposited."""
    mapping = {a.host_device_name: a for a in accounts}
    ordered = tuple(mapping[c] for c in f.clients)
    addresses = tuple(c.mail_id for c in ordered)
    devices = {d.name: d.model for d in f.topology.devices}
    ops = tuple(plan.messages())
    rows = tuple(op.envelope(addresses) for op in ops)
    boxes = Mailboxes(target.pid, f.mail_host, f.clients, addresses, rows, wire, record)
    boxes.check("initial")
    batches = {
        i: tuple(op.index for op in ops if op.recipient == i)
        for i in range(len(f.clients))
    }
    committed = []
    for op in ops:
        i = op.index
        sender = ordered[op.sender]
        commit("stage", {"name": f"send_{i + 1}_of_{plan.count}"})
        leases("before_send")
        boxes.check("before_send")
        js = submission_script(
            target.pid,
            f.mail_host,
            f.clients[op.sender],
            rows[i],
            resolver.resolve(sender.secret_ref).reveal(),
            sender.smtp_server,
            int(time.time() * 1000) + 10000,
        )
        response = wire.submit(i, js, reserve)
        require(
            response.dispatch is DispatchFact.ACCEPTED
            and response.result is ResultFact.CORRELATED
            and response.disposition == ""
            and _read(response.body).get("ok") is True,
            "submission_unconfirmed",
        )
        boxes.check("deposited", deposit=i)
        boxes.check("settled")
        wire.pending = False
        leases("after_send")
        commit("deposit", {"index": i, "sender": op.sender, "recipient": op.recipient})
        batch = batches[op.recipient]
        if batch[-1] != i:
            continue
        commit("stage", {"name": f"receive_pc_{op.recipient + 1}"})
        leases("before_receive")
        retrieve(
            qt,
            target,
            devices,
            f.clients[op.recipient],
            op.recipient,
            batch,
            boxes,
            reserve,
            record,
        )
        leases("after_receive")
        committed.append(op.recipient)
        commit("receipt", {"recipient": op.recipient, "indices": list(batch)})
    boxes.check("final")
    require(
        len(committed) == len(f.clients)
        and not boxes.remote
        and sorted(boxes.local) == list(range(plan.count)),
        "incomplete_exchange",
    )
    messages = [
        dict(
            index=op.index,
            **{"from": op.sender, "to": op.recipient},
            sender_pc=f.clients[op.sender],
            recipient_pc=f.clients[op.recipient],
            subject=op.subject,
            body_sha256=hashlib.sha256(op.body.encode("ascii")).hexdigest(),
            delivery="VERIFIED",
            client_receipt="VERIFIED",
        )
        for op in ops
    ]
    return dict(
        messages=messages,
        mailboxes=len(committed),
        reads=boxes.reads,
        duplicates=0,
        missing=0,
    )
