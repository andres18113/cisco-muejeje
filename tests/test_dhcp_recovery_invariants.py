"""Rules that hold for every recovery, checked against generated faults.

A test with one example proves that example. This file generates faults in the
replies, slow clients and leases that change, and checks each run from the
replies that were delivered, never from the state of the recovery code. A new
finding about recovery becomes a rule or a fault here, not one more example.
"""

import json
import random
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, replace

import pytest

from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_START_SAMPLES,
)
from tests.test_dhcp_step_census import ASKING, _Server, sp2_mixed_product_contract

READERS = {
    "clients": "read_dhcp_clients",
    "bindings": "read_client_bindings",
    "server": "read_dhcp_server_policy",
    "leases": "read_dhcp_lease_calibration",
    "tail": "read_dhcp_lease_tail",
}
FOREIGN = {"mac": "00fa.00fa.00fa", "ipv4": "192.0.2.55", "netmask": "255.0.0.0"}
FOREIGN_LEASE = "192.0.2.77"
DISABLED = '"enabled": false'
DOUBT_EVENTS = {
    "census_unobserved",
    "shared_refusal",
    "start_unsettled",
    "step_unconfirmed",
}


@dataclass(frozen=True)
class _Fault:
    """One change of one reply: a foreign value, a missing part or an error."""

    part: str
    call: int
    kind: str
    row: int


class _Run:
    """One recovery with generated faults, and every reply that it received."""

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.server = _Server(sp2_mixed_product_contract)
        self.calls, self.history = Counter(), []
        self.foreign: list[str] = []
        self.moved, self.shown_before = "", False
        self.waiting: dict[str, int] = {}
        pick = self.random
        self.faults = [
            _Fault(
                pick.choice(list(READERS)),
                pick.randint(1, 14),
                pick.choice(["value", "value", "missing", "raise"]),
                pick.randint(0, 1),
            )
            for _ in range(pick.randint(0, 3))
        ]
        self.slow = {
            number: pick.randint(1, SP2_START_SAMPLES + 1)
            for number in range(1, 12)
            if pick.random() < 0.15
        }
        # A lease may change after a start, or just before a recheck.
        self.move_after = pick.randint(2, 11) if pick.random() < 0.2 else 0
        self.move_at_recheck = pick.random() < 0.3
        for part, name in READERS.items():
            setattr(self.server, name, self._reader(part, getattr(self.server, name)))
        reads = self.server.reads
        self.server.reads = replace(
            reads,
            census=self._reading("census", reads.census),
            short=replace(
                reads.short,
                step=self._reading("step", reads.short.step),
                recheck=self._reading("recheck", reads.short.recheck),
            ),
        )
        self.server.assigns = False
        self.server.after_start = self._after_start
        self.result = self.server.recover()

    def _reader(self, part, read):
        def call(*arguments):
            self.calls[part] += 1
            reading = read(*arguments)
            reading = replace(reading, payload=deepcopy(reading.payload))
            for fault in self.faults:
                if (fault.part, fault.call) == (part, self.calls[part]):
                    self._apply(fault, reading.payload)
            self.history[-1][part] = reading.payload
            return reading

        return call

    def _apply(self, fault, payload):
        if fault.kind == "raise":
            raise TimeoutError("generated")
        if fault.part in ("clients", "bindings"):
            row = payload["clients"][min(fault.row, len(payload["clients"]) - 1)]
            if fault.kind == "missing":
                row["found"] = False
                return
            fields = ["ipv4", "netmask"] + ["mac"] * (fault.part == "clients")
            field = self.random.choice(fields)
            row[field] = FOREIGN[field]
            self.foreign.append(FOREIGN[field])
        elif fault.part == "server":
            payload["enabled"] = False
            self.foreign.append(DISABLED)
        else:
            pool = self.random.choice(payload["pools"])
            if fault.kind == "missing":
                pool.update(found=False, entries=[])
                return
            for entry in pool["entries"][:1]:
                for key, value in entry.items():
                    if isinstance(value, str) and value.count(".") == 3:
                        entry[key] = FOREIGN_LEASE
                        self.foreign.append(FOREIGN_LEASE)

    def _reading(self, kind, read):
        def call(*arguments):
            self.history.append({"kind": kind})
            if kind == "recheck":
                if self.move_at_recheck and self.server.started:
                    self._move(self.server.started[-1][0])
                return read(*arguments)
            for name in list(self.waiting):
                self.waiting[name] -= 1
                if not self.waiting[name]:
                    del self.waiting[name]
                    self.server.assign(name)
            return read(*arguments)

        return call

    def _after_start(self, server, number):
        name = server.started[-1][0]
        self.history.append(
            {"kind": "start", "name": name, "mac": server.clients[name]["mac"]}
        )
        if number in self.slow:
            self.waiting[name] = self.slow[number]
            server.address(name, *ASKING)
        else:
            server.assign(name)
        if number == self.move_after:
            self._move(server.started[0][0])

    def _move(self, name):
        """Give one lease another free address of its range, in every reader.

        An address outside the range is refused anyway and would prove nothing.
        """
        pool = self.server.target.client_pools[name]
        rows = self.server.leases[pool.effective_pool_name]
        mac = self.server.clients[name]["mac"]
        head, first = pool.lease_start.rsplit(".", 1)
        last = pool.lease_end.rsplit(".", 1)[1]
        used = {address for address, _owner in rows}
        free = [
            address
            for number in range(int(first), int(last) + 1)
            if (address := f"{head}.{number}") not in used
        ]
        for position, (previous, owner) in enumerate(rows):
            if owner == mac and free and not self.moved:
                self.moved = name
                self.shown_before = self._shown(name, previous)
                rows[position] = (free[-1], mac)
                self.server.address(name, free[-1], pool.netmask)

    def _shown(self, name, address):
        """Whether a paced reading of this client already showed this lease."""
        paced = [item for item in self.history if item["kind"] in ("census", "step")]
        return any(
            (row := _of(item, part, name)) and row["ipv4"] == address and row["found"]
            for item in paced
            for part in ("clients", "bindings")
            if part in item
        )

    def exchanges(self):
        """Yield each settled start with the paced readings that followed it."""
        starts = [
            position
            for position, item in enumerate(self.history)
            if item["kind"] == "start"
        ]
        ends = [*starts[1:], len(self.history)]
        settled = self.server.named("start_settled")
        for start, end, event in zip(starts, ends, settled, strict=False):
            paced = [
                item
                for item in self.history[start + 1 : end]
                if item["kind"] != "recheck"
            ]
            yield self.history[start], paced[: event["samples"]], event


def _of(reading, part, name):
    return next(
        (row for row in reading[part]["clients"] if row["device"] == name), None
    )


def _broken_rules(run):
    """Return every rule that this run broke."""
    broken = set()
    for start, paced, event in run.exchanges():
        if len(paced) != event["samples"] or len(paced) > SP2_START_SAMPLES:
            broken.add("a start settles within six paced readings")
            continue
        client = _of(paced[-1], "clients", start["name"])
        binding = _of(paced[-1], "bindings", start["name"])
        shown = (client["ipv4"], client["mac"], client["found"], binding["found"])
        if shown != (event["ipv4"], start["mac"], True, True) or (
            (binding["ipv4"], binding["netmask"]) != (client["ipv4"], client["netmask"])
        ):
            broken.add("the last paced reading shows the lease that settled")
    record = json.dumps(run.server.events)
    if any(value not in record for value in run.foreign):
        broken.add("a foreign value that was read is in the record")
    doubted = any(event["event"] in DOUBT_EVENTS for event in run.server.events)
    if run.foreign and not doubted:
        broken.add("a foreign value never passes as a clean recovery")
    if run.moved and run.shown_before:
        lease = run.server.recovery.clients[run.moved].lease.id
        settled = {
            event["expectation_id"] for event in run.server.named("start_settled")
        }
        if lease in settled and lease not in run.result.blocked:
            broken.add("a confirmed lease that changed is refused")
    return broken


@pytest.mark.parametrize("block", range(20))
def test_generated_faults_break_no_rule(block):
    """Twenty blocks of cases with fixed seeds, so a failure can be repeated."""
    size = 20
    broken = {
        seed: rules
        for seed in range(block * size, (block + 1) * size)
        if (rules := _broken_rules(_Run(seed)))
    }
    assert broken == {}


def test_the_generator_reaches_every_kind_of_result():
    """Without this, rules that nothing exercises would also pass."""
    seen = Counter()
    for seed in range(120):
        run = _Run(seed)
        seen.update({event["event"] for event in run.server.events})
        seen["clean"] += not run.result.blocked
        seen["moved"] += bool(run.moved)
        seen["slow"] += any(
            event["samples"] > 1 for event in run.server.named("start_settled")
        )
    assert {*DOUBT_EVENTS, "start_settled", "clean", "moved", "slow"} <= {
        name for name, count in seen.items() if count
    }
