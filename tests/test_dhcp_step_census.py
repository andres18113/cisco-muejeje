"""Between two starts, recovery reads a fixed amount and misses no contradiction."""

import json
from dataclasses import replace
from itertools import pairwise

import pytest

from packet_tracer_mcp.adapters.cli.sp2_mixed_qualification import (
    sp2_capacity_product_contract,
    sp2_mixed_product_contract,
)
from packet_tracer_mcp.application.use_cases.dhcp_recovery_census import (
    DhcpStep,
    compose_dhcp_cohort_reads,
)
from packet_tracer_mcp.application.use_cases.recover_dhcp_clients import (
    ProductDhcpRecovery,
    _client_doubts,
    _next_doubts,
    recover_dhcp_clients,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import SetEndpointDhcp
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    RuntimeActionMutation,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    FootprintFact,
    PostconditionFact,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_ACQUISITION_WAIT_SECONDS,
    SP2_START_SAMPLES,
)
from packet_tracer_mcp.domain.enterprise.services.dhcp_lease_evidence import (
    DhcpServerSubject,
    classify_lease_scan,
    normalized_mac,
)
from packet_tracer_mcp.domain.enterprise.services.dhcp_table_tail import (
    extended_scans,
    lease_tails,
)
from packet_tracer_mcp.domain.enterprise.services.sp2_eligible_acquisition import (
    classify_recovery_clients,
)
from packet_tracer_mcp.infrastructure.execution.dhcp_lease_reader import decode_scan
from tests.test_dhcp_recovery_subject import (
    ARCHIVE,
    SEALED,
    _payloads,
    _reading,
    _sealed_target,
)

SUBJECT = DhcpServerSubject("srv", "FastEthernet0")
#: How both native readers show a client that is still asking (E14 to E22).
ASKING = "0.0.0.0", "0.0.0.0"


def _entry(index: int, row: tuple[str, str] | None, port: str = "FastEthernet0"):
    if row is None:
        return {"index": index, "return_kind": "null", "error": "", "row": None}
    return {
        "index": index,
        "return_kind": "object",
        "error": "",
        "row": {
            "ipAddress": row[0],
            "ipAddress_type": "string",
            "macAddress": row[1],
            "macAddress_type": "string",
            "leaseTime": 86400000,
            "leaseTime_type": "number",
            "port": port,
            "port_type": "string",
        },
    }


def _window(name, rows, capacity, first, count, *, tail=True):
    table = [*rows, *([None] * (first + count))]
    scan = {
        "requested": name,
        "found": True,
        "name": name,
        "max": capacity,
        "max_type": "number",
        "window": count,
        "error": "",
        "entries": [
            _entry(index, table[index]) for index in range(first, first + count)
        ],
        **({"first": first} if tail else {}),
    }
    return decode_scan(scan, None, first=first)


def _mac(index: int) -> str:
    return f"0011.2233.{index:04x}"


KNOWN = {
    "a": [("10.0.0.2", _mac(1)), ("10.0.0.3", _mac(2))],
    "b": [("10.1.0.2", _mac(3))],
    "c": [],
}


def _known():
    return {
        name: classify_lease_scan(
            _window(name, rows, 5, 0, 7, tail=False), pool_name=name
        )
        for name, rows in KNOWN.items()
    }


def _reply(tables, growing="a"):
    tails = lease_tails(_known(), growing)
    return tails, {
        "device": "srv",
        "interface": "FastEthernet0",
        "found": True,
        "process_found": True,
        "error": "",
        "pools": [
            _window(name, tables[name], 5, tail.first, tail.count)
            for name, tail in tails.items()
        ],
    }


NEW = ("10.0.0.4", _mac(9))


@pytest.mark.parametrize(
    ("growing", "tables"),
    [
        ("a", KNOWN),
        ("a", {**KNOWN, "a": [*KNOWN["a"], NEW]}),
        ("c", {**KNOWN, "c": [("10.2.0.2", _mac(9))]}),
        ("", KNOWN),
    ],
    ids=["exchange open", "one new lease", "first lease of a pool", "no start"],
)
def test_the_expected_table_ends_are_confirmed(growing, tables):
    """The joined scans equal a complete reading of the same tables (S15)."""
    tails, reply = _reply(tables, growing)
    assert sum(tail.count for tail in tails.values()) <= 3 * len(tails) + 1
    scans = extended_scans(reply, SUBJECT, tails, _mac(9))
    assert all(scan.observed for scan in scans.values())
    assert {
        name: [(row.ip, row.mac) for row in scan.rows] for name, scan in scans.items()
    } == {name: list(rows) for name, rows in tables.items()}


CHANGED_TABLES = {
    "last row replaced": {"a": [KNOWN["a"][0], ("10.0.0.9", _mac(2))]},
    "last row has another client": {"a": [KNOWN["a"][0], ("10.0.0.3", _mac(8))]},
    "row removed": {"a": KNOWN["a"][:1]},
    "earlier row removed": {"a": KNOWN["a"][1:]},
    "table emptied": {"b": []},
    "two new rows": {"a": [*KNOWN["a"], NEW, ("10.0.0.5", _mac(10))]},
    "new row for another client": {"a": [*KNOWN["a"], ("10.0.0.4", _mac(8))]},
    "new row in another pool": {"b": [*KNOWN["b"], ("10.1.0.3", _mac(9))]},
    "new row in an empty pool": {"c": [("10.2.0.2", _mac(8))]},
    "address leased twice": {"a": [*KNOWN["a"], ("10.0.0.2", _mac(9))]},
    "address of another pool": {"a": [*KNOWN["a"], ("10.1.0.2", _mac(9))]},
    "row after the end": {"a": [*KNOWN["a"], None, NEW]},
}


@pytest.mark.parametrize("case", CHANGED_TABLES)
def test_any_other_change_of_a_table_is_not_confirmed(case):
    """Each unexpected shape needs a complete census."""
    tails, reply = _reply({**KNOWN, **CHANGED_TABLES[case]})
    scans = extended_scans(reply, SUBJECT, tails, _mac(9))
    refused = [scan for scan in scans.values() if not scan.observed]
    assert refused and all(scan.cause for scan in refused)


def _edit(pool, field, value):
    def apply(reply):
        reply["pools"][pool][field] = value

    return apply


CHANGED_REPLIES = {
    "another server": lambda reply: reply.update(device="foreign"),
    "another port": lambda reply: reply.update(interface="FastEthernet1"),
    "process missing": lambda reply: reply.update(process_found=False),
    "pool missing": lambda reply: reply["pools"].pop(),
    "pool repeated": lambda reply: reply["pools"].append(reply["pools"][0]),
    "pool not requested": _edit(0, "requested", "d"),
    "another start index": _edit(0, "first", 0),
    "start index missing": lambda reply: reply["pools"][0].pop("first"),
    "start index is a boolean": _edit(2, "first", False),
    "another count": _edit(0, "window", 3),
    "entries missing": lambda reply: reply["pools"][0]["entries"].pop(),
    "capacity changed": _edit(0, "max", 6),
    "pool absent": _edit(0, "found", False),
    "scan error": _edit(0, "scan_error", "boom"),
}


@pytest.mark.parametrize("case", CHANGED_REPLIES)
def test_a_reply_for_other_indices_is_not_confirmed(case):
    """A tail must answer exactly the requested server, pools and indices."""
    tails, reply = _reply(KNOWN)
    CHANGED_REPLIES[case](reply)
    scans = extended_scans(reply, SUBJECT, tails, _mac(9))
    assert any(not scan.observed and scan.cause for scan in scans.values())


@pytest.mark.parametrize(("episode", "pattern", "count", "clients"), SEALED)
def test_every_sealed_native_start_is_confirmed_by_a_short_read(
    episode, pattern, count, clients
):
    """Cut each sealed census down to a short read; both give one verdict."""
    found = list((ARCHIVE / episode).glob(pattern))
    if not found:
        pytest.skip("the sealed archive exists only on the governed computer")
    record = json.loads(found[0].read_text(encoding="utf-8"))
    frames = [
        {step: read["payload"] for step, read in frame["reads"].items()}
        for item in record["measurements"]
        for frame in item["facts"].get("recovery_censuses", [])
    ]
    target = _sealed_target(clients)

    def complete(frame):
        sample, server = target.assemble(
            1, {step: _reading(step, payload) for step, payload in frame.items()}
        )
        return sample, classify_recovery_clients(
            target.client_pools, sample, server, target.subject
        )

    confirmed = 0
    for before, after in pairwise(frames):
        earlier, cohort = complete(before)
        _later, decided = complete(after)
        started = next(iter(set(cohort.eligible) - set(decided.eligible)))
        if not decided.eligible:
            continue  # The last start is always followed by a complete census.
        step = DhcpStep(
            earlier.scans,
            started,
            earlier.readings[started].mac,
            decided.eligible[0],
        )
        sample, server = target.assemble_step(2, step, _cut(target, step, after))
        short = classify_recovery_clients(
            target.client_pools, sample, server, target.subject, step.clients
        )
        macs = {
            name: normalized_mac(item.mac) for name, item in earlier.readings.items()
        }
        assert short.causes == decided.causes == ()
        assert _client_doubts(step.started, sample, short, ("assigned_observer",)) == ()
        assert _next_doubts(step, sample, short, macs) == ()
        assert short.observations == {
            name: decided.observations[name] for name in step.clients
        }
        confirmed += 1
    assert confirmed == count - 2


def _cut(target, step, frame):
    """Keep only what the short read would have requested from this census."""
    tails = target._step_tails(step)
    pools = []
    for pool in frame["leases"]["pools"]:
        tail = tails[pool["requested"]]
        pools.append(
            {
                **pool,
                "first": tail.first,
                "window": tail.count,
                "entries": pool["entries"][tail.first : tail.first + tail.count],
            }
        )
    rows = {
        name: {
            "clients": [
                row for row in frame[name]["clients"] if row["device"] in step.clients
            ]
        }
        for name in ("clients", "bindings")
    }
    payloads = {**frame, **rows, "leases": {**frame["leases"], "pools": pools}}
    return {name: _reading(name, payload) for name, payload in payloads.items()}


class _Server:
    """A deployed cohort whose leases change only when a test says so."""

    def __init__(self, factory):
        contract = factory("9.0.1.0858", "step-census")
        names = {
            item.semantic_device_id: item.deployed_name
            for item in contract.manifest.bindings
        }
        self.reads = compose_dhcp_cohort_reads(self, self.sleep)
        self.recovery = ProductDhcpRecovery.bind(
            contract.service_plan,
            [
                item
                for item in contract.configuration_plan.actions
                if isinstance(item, SetEndpointDhcp)
            ],
            names,
            self.reads.census,
            self.reads.short,
        )
        self.target = self.recovery.target
        self.payloads = _payloads(self.target)
        self.pools = {
            item.effective_pool_name: item for item in self.target.client_pools.values()
        }
        self.leases = {name: [] for name, _window_size in self.target.pool_windows}
        self.clients = {
            row["device"]: row for row in self.payloads["clients"]["clients"]
        }
        self.bindings = {
            row["device"]: row for row in self.payloads["bindings"]["clients"]
        }
        self.started, self.events, self.log, self.clock = [], [], [], 0.0
        #: Called after each start with this server and the start's number.
        self.after_start = lambda _server, _number: None
        #: Called before each complete lease reading with its number.
        self.before_census = lambda _server, _number: None
        self.assigns = True

    def sleep(self, seconds):
        self.clock += seconds

    def address(self, name, ipv4, netmask):
        """Show one address in both client readers, as Packet Tracer does."""
        for rows in (self.clients, self.bindings):
            rows[name].update(ipv4=ipv4, netmask=netmask)

    def assign(self, name, *, ip=None):
        """Give one client the next address of its pool."""
        pool = self.target.client_pools[name]
        rows = self.leases[pool.effective_pool_name]
        if ip is None:
            head, last = pool.lease_start.rsplit(".", 1)
            ip = f"{head}.{int(last) + len(rows)}"
        rows.append((ip, self.clients[name]["mac"]))
        for row in (self.clients[name], self.bindings[name]):
            row.update(ipv4=ip, netmask=pool.netmask)
        self.bindings[name].update(
            gateway_reads=[{"api": True, "value": pool.gateway, "error": ""}],
            dns_server=pool.dns_server,
        )

    def read_dhcp_clients(self, clients):
        self.log.append(("clients", len(clients), self.clock))
        return _reading(
            "clients", {"clients": [dict(self.clients[name]) for name, _ in clients]}
        )

    def read_client_bindings(self, clients):
        self.log.append(("bindings", len(clients), self.clock))
        return _reading(
            "bindings", {"clients": [dict(self.bindings[name]) for name in clients]}
        )

    def read_dhcp_server_policy(self, _server, _interface):
        self.log.append(("server", 1, self.clock))
        return _reading("server", self.payloads["server"])

    def _tables(self, windows, kind, *, tail):
        self.log.append(
            (kind, sum(count for _name, _first, count in windows), self.clock)
        )
        head = {**self.payloads["leases"]}
        head["pools"] = [
            _window(
                name,
                self.leases[name],
                self.pools[name].max_users,
                first,
                count,
                tail=tail,
            )
            for name, first, count in windows
        ]
        return _reading("leases", head)

    def read_dhcp_lease_calibration(self, _server, _interface, windows):
        self.before_census(self, self.count("census") + 1)
        return self._tables(
            [(name, 0, window) for name, window in windows], "census", tail=False
        )

    def read_dhcp_lease_tail(self, _server, _interface, tails):
        return self._tables(tails, "tail", tail=True)

    def count(self, kind):
        return sum(1 for item, _size, _clock in self.log if item == kind)

    def size(self, kind):
        return sum(size for item, size, _clock in self.log if item == kind)

    def start(self, actions):
        [action] = actions
        self.started.append((action.host_device_name, self.clock))
        if self.assigns:
            self.assign(action.host_device_name)
        self.after_start(self, len(self.started))
        return [
            RuntimeActionMutation(
                action_id=action.id,
                applied=True,
                operation=action.operation,
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                postcondition=PostconditionFact.UNOBSERVED,
                footprint=FootprintFact.PARTIAL,
                attempted=True,
            )
        ]

    def recover(self, *, forwarding=lambda _identifier: True, short=True):
        return recover_dhcp_clients(
            self.target,
            self.recovery.clients,
            read_census=self.reads.census,
            forwarding_ready=forwarding,
            persist=lambda event: self.events.append(event) or True,
            apply_actions=self.start,
            nonce=lambda: f"nonce-{len(self.started)}",
            short=self.reads.short if short else None,
        )

    def named(self, event):
        return [item for item in self.events if item["event"] == event]


@pytest.fixture(
    params=[(sp2_mixed_product_contract, 11), (sp2_capacity_product_contract, 54)],
    ids=["mixed", "capacity"],
)
def server(request):
    """Build each registered cohort with every client on link-local."""
    factory, size = request.param
    built = _Server(factory)
    assert len(built.target.clients) == size
    return built


def test_the_work_for_each_start_does_not_grow_with_the_cohort(server):
    """Two complete censuses and one fixed short read for each other start."""
    result = server.recover()
    size, pools = len(server.target.clients), len(server.pools)
    assert not result.blocked and not result.outcome_unknown
    assert len(result.expected_macs) == len(server.started) == size
    assert (server.count("census"), server.count("tail")) == (2, size - 1)
    for kind in ("clients", "bindings"):
        assert server.size(kind) == 2 * size + 2 * (size - 1)
    assert server.size("tail") <= (3 * pools + 1) * (size - 1)
    [confirmed] = server.named("recovery_ended")
    assert (confirmed["complete_censuses"], confirmed["short_reads"]) == (2, size - 1)
    assert sum(confirmed["leases"].values()) == size
    assert not server.named("step_unconfirmed")
    times = [clock for _name, clock in server.started]
    assert all(
        later - earlier >= SP2_ACQUISITION_WAIT_SECONDS
        for earlier, later in pairwise(times)
    )


def test_the_result_equals_that_of_complete_censuses_only(server):
    """The private profile, without short reads, reaches the same result."""
    with_short = server.recover()
    other = _Server(
        sp2_mixed_product_contract
        if len(server.target.clients) == 11
        else sp2_capacity_product_contract
    )
    complete = other.recover(short=False)
    assert with_short == complete
    assert [name for name, _ in server.started] == [name for name, _ in other.started]
    assert other.count("tail") == 0
    assert other.count("census") == len(other.target.clients) + 1


def _others(server):
    done = {name for name, _clock in server.started}
    return [name for name, _port in server.target.clients if name not in done]


def _pool_changed(field, value):
    def apply(server):
        server.payloads["server"]["pools"][0][field] = value

    return apply


def _duplicate_address(server):
    started = server.started[-1][0]
    pool = server.target.client_pools[started].effective_pool_name
    earlier, mac = server.leases[pool][0][0], server.clients[started]["mac"]
    server.leases[pool][-1] = (earlier, mac)
    server.clients[started]["ipv4"] = server.bindings[started]["ipv4"] = earlier


def _drop_first_lease(server):
    next(rows for rows in server.leases.values() if len(rows) > 1).pop(0)


NEXT_READ = {
    "server disabled": lambda server: server.payloads["server"].update(enabled=False),
    "server foreign": lambda server: server.payloads["server"].update(device="x"),
    "pool range changed": _pool_changed("end", "10.80.1.250"),
    "pool capacity changed": _pool_changed("max", 99),
    "exclusion removed": lambda server: server.payloads["server"].update(
        exclusions=[], excluded_count=0
    ),
    "one address leased twice": _duplicate_address,
    "started client changed identity": lambda server: server.clients[
        server.started[-1][0]
    ].update(mac="00aa.00aa.00aa"),
}


@pytest.mark.parametrize("case", NEXT_READ)
def test_a_contradiction_after_a_start_stops_at_the_next_read(server, case):
    """No further client starts, and the record names the reason."""
    server.after_start = lambda item, number: (
        NEXT_READ[case](item) if number == 2 else None
    )
    result = server.recover()
    assert len(server.started) == 2
    assert set(result.blocked.values()) == {"dhcp_recovery_shared_refusal"}
    assert len(result.blocked) == len(server.target.clients)
    assert server.named("step_unconfirmed")[0]["causes"]
    assert server.named("shared_refusal")[0]["causes"]


def test_a_lease_for_a_client_that_was_not_started_is_decided_by_a_census(server):
    """A client that leases by itself is seen at once and never started."""
    chosen = []

    def lease_alone(item, number):
        if number == 2:
            chosen.append(_others(item)[-1])
            item.assign(chosen[0])

    server.after_start = lease_alone
    result = server.recover()
    assert not result.blocked
    assert server.named("step_unconfirmed")[0]["sample"] == 3
    assert chosen[0] not in {name for name, _clock in server.started}
    assert len(server.started) == len(server.target.clients) - 1
    assert server.count("census") == 3


def test_a_removed_lease_stops_every_later_start(server):
    """A confirmed lease must stay in the table (S15)."""
    server.after_start = lambda item, number: (
        _drop_first_lease(item) if number == 3 else None
    )
    result = server.recover()
    assert server.named("step_unconfirmed")[0]["sample"] == 4
    [refusal] = server.named("shared_refusal")
    assert any(
        cause.startswith("dhcp_recovery_lease_lost:") for cause in refusal["causes"]
    )
    assert len(server.started) == 3
    assert len(result.blocked) == len(server.target.clients)


def test_one_identity_in_two_pools_stops_every_later_start(server):
    """The complete census applies the same rule as the short read (S11)."""

    def repeat(item, number):
        if number == 1:
            last = list(item.leases)[-2:]
            for name, ip in zip(last, ("10.80.33.90", "10.80.1.60"), strict=True):
                item.leases[name].append((ip, "0011.2233.00fa"))

    server.after_start = repeat
    result = server.recover()
    assert len(server.started) == 1
    assert set(result.blocked.values()) == {"dhcp_recovery_shared_refusal"}
    refused = server.named("shared_refusal")[0]["refused_scans"]
    assert {item["cause"] for item in refused.values()} == {"repeated_lease_identity"}


@pytest.mark.parametrize("reply", ["clients", "bindings"])
def test_a_client_missing_from_the_final_census_is_blocked_alone(server, reply):
    """The last census must still show each recovered client with its lease."""
    lost = server.target.clients[0][0]
    rows = server.clients if reply == "clients" else server.bindings

    def hide(item, number):
        if number == len(item.target.clients):
            rows[lost]["found"] = False

    server.after_start = hide
    result = server.recover()
    lease = server.recovery.clients[lost].lease.id
    assert list(result.blocked) == [lease]
    assert result.blocked[lease].startswith("dhcp_recovery_final:")
    assert server.named("recovery_ended")[0]["blocked"] == 1


def test_a_client_unread_before_its_start_is_blocked_alone(server):
    """It is not evidence about the others, so they still recover."""
    lost = server.target.clients[-1][0]
    server.clients[lost]["found"] = False
    result = server.recover()
    assert result.blocked == {
        server.recovery.clients[lost].lease.id: "dhcp_recovery:unobserved"
    }
    assert len(server.started) == len(server.target.clients) - 1


def test_an_unread_binding_is_recorded_and_decided_by_a_census(server):
    """A reading without one of its parts confirms nothing (S16)."""
    started = server.target.clients[0][0]
    restore = server.read_client_bindings

    def once(clients):
        server.read_client_bindings = restore
        reading = restore(clients)
        rows = [row for row in reading.payload["clients"] if row["device"] != started]
        return replace(reading, payload={"clients": rows})

    server.after_start = lambda item, number: (
        setattr(item, "read_client_bindings", once) if number == 1 else None
    )
    result = server.recover()
    assert not result.blocked
    [doubt] = server.named("step_unconfirmed")
    assert f"binding_unobserved:{started}" in doubt["causes"]
    assert server.count("census") == 3


def test_an_unrecorded_settlement_recovers_no_client(server):
    """The started client is not reported as recovered either."""
    result = recover_dhcp_clients(
        server.target,
        server.recovery.clients,
        read_census=server.reads.census,
        forwarding_ready=lambda _identifier: True,
        persist=lambda event: event["event"] != "start_settled",
        apply_actions=server.start,
        nonce=lambda: "nonce",
        short=server.reads.short,
    )
    assert len(server.started) == 1
    assert len(result.blocked) == len(server.target.clients)
    assert set(result.blocked.values()) == {"dhcp_recovery_settling_unpersisted"}


def test_an_absent_pool_in_the_passive_window_stays_in_the_record(server):
    """A pool the server did not hold was not a complete scan (S16)."""
    first = server.target.clients[0][0]
    pool = server.target.client_pools[first].effective_pool_name
    link_local = server.clients[first]["ipv4"], server.clients[first]["netmask"]
    server.address(first, *ASKING)
    tables = server._tables

    def absent(windows, kind, *, tail):
        reading = tables(windows, kind, tail=tail)
        if server.count("census") == 1:
            for item in reading.payload["pools"]:
                if item["requested"] == pool:
                    item.update(found=False, name="", max=None, entries=[])
        return reading

    def settle(item, number):
        if number == 2:
            item.address(first, *link_local)

    server._tables, server.before_census = absent, settle
    result = server.recover()
    assert not result.blocked
    reading = server.named("passive_readings_replaced")[0]["readings"][0]
    refused = reading["refused_scans"]
    assert refused[pool]["cause"] == "pool_absent"


@pytest.mark.parametrize("field", ["mac", "mode"])
def test_a_changed_next_client_is_not_started_from_a_short_read(server, field):
    """Its state in the last complete census no longer describes it."""
    changed = []

    def change(item, number):
        if number == 2:
            changed.append(_others(item)[0])
            item.clients[changed[0]][field] = (
                "00bb.00bb.00bb" if field == "mac" else False
            )

    server.after_start = change
    server.recover()
    doubts = server.named("step_unconfirmed")
    assert [item["reading"] for item in doubts].count("short") == 1
    assert all(changed[0] in item["causes"][0] for item in doubts)
    started = {name for name, _clock in server.started}
    # A new identity is accepted only because a complete census then read it.
    assert (changed[0] in started) is (field == "mac")


def test_an_earlier_row_changed_in_place_stops_at_the_final_census(server):
    """The one late detection still precedes every dependent check."""

    def rewrite(item, number):
        if number == len(item.target.clients) // 2 + 2:
            rows = next(rows for rows in item.leases.values() if len(rows) > 2)
            rows[0] = (rows[0][0], "00cc.00cc.00cc")

    server.after_start = rewrite
    result = server.recover()
    assert set(result.blocked.values()) == {"dhcp_recovery_shared_refusal"}
    assert not server.named("recovery_ended")
    assert server.count("census") == 2


def test_failed_exchanges_do_not_repeat_the_complete_census(server):
    """Clients that all fall back to link-local still need only short reads."""
    server.assigns = False
    result = server.recover()
    size = len(server.target.clients)
    assert not result.blocked and len(server.started) == size
    assert server.count("tail") == (size - 1) * SP2_START_SAMPLES
    assert server.count("census") == 1 + SP2_START_SAMPLES
    assert {item["state"] for item in server.named("start_settled")} == {"eligible"}


def test_an_exchange_that_never_ends_is_confirmed_by_a_complete_census(server):
    """The unsettled verdict rests on the whole cohort, as before."""

    def keep_asking(item, _number):
        item.address(item.started[-1][0], *ASKING)

    server.assigns = False
    server.after_start = keep_asking
    result = server.recover()
    assert len(server.started) == 1
    assert set(result.blocked.values()) == {"dhcp_recovery_start_unsettled"}
    assert server.count("census") == 2
    [event] = server.named("start_unsettled")
    assert event["samples"] == SP2_START_SAMPLES


def test_a_scan_refused_in_the_passive_window_stays_in_the_record(server):
    """A clean later census continues, and the earlier contradiction is kept (S16)."""
    first, second = (name for name, _port in server.target.clients[:2])
    pool = server.target.client_pools[first].effective_pool_name
    link_local = server.clients[first]["ipv4"], server.clients[first]["netmask"]
    server.address(first, *ASKING)
    server.leases[pool] = [
        ("10.80.16.9", server.clients[first]["mac"]),
        ("10.80.16.9", server.clients[second]["mac"]),
    ]

    def clear(item, number):
        if number == 2:
            item.leases[pool] = []
            item.address(first, *link_local)

    server.before_census = clear
    result = server.recover()
    assert not result.blocked
    assert server.events[0]["event"] == "passive_readings_replaced"
    reading = server.events[0]["readings"][0]
    refused = reading["refused_scans"]
    assert refused[pool]["scan_error"] == "duplicate_or_conflicting_lease_identity"
    assert [row["ip"] for row in refused[pool]["repeated_rows"]] == ["10.80.16.9"] * 2


def test_an_unrecorded_contradiction_starts_nothing(server):
    """Evidence that cannot be kept withholds every start."""
    first = server.target.clients[0][0]
    pool = server.target.client_pools[first].effective_pool_name
    link_local = server.clients[first]["ipv4"], server.clients[first]["netmask"]
    server.address(first, *ASKING)
    server.leases[pool] = [("10.80.16.9", _mac(0)), ("10.80.16.9", _mac(1))]

    def clear(item, number):
        if number == 2:
            item.leases[pool] = []
            item.address(first, *link_local)

    server.before_census = clear
    result = recover_dhcp_clients(
        server.target,
        server.recovery.clients,
        read_census=server.reads.census,
        forwarding_ready=lambda _identifier: True,
        persist=lambda event: event["event"] != "passive_readings_replaced",
        apply_actions=server.start,
        nonce=lambda: "nonce",
        short=server.reads.short,
    )
    assert not server.started
    assert set(result.blocked.values()) == {"dhcp_recovery_observation_unpersisted"}


def test_a_step_that_cannot_be_spaced_from_a_start_reads_nothing(server):
    """The short read keeps the interval of S8."""
    reads = compose_dhcp_cohort_reads(server, server.sleep, lambda: 0)
    server.reads = replace(server.reads, short=reads.short)
    server.recover()
    assert len(server.started) == 1
    assert server.count("tail") == 0
    assert server.events[-1] == {
        "event": "census_unobserved",
        "exception": "StartPaceBudgetExhausted",
    }


def test_a_seventh_reading_cannot_settle_an_exchange(server):
    """Six readings decide, even when the next census shows the lease (S8)."""
    held = {}

    def keep_asking(item, _number):
        name = item.started[-1][0]
        held[name] = item.clients[name]["ipv4"], item.clients[name]["netmask"]
        item.address(name, *ASKING)

    recheck = server.reads.short.recheck

    def acquire_first(target, index):
        for name, address in held.items():
            server.address(name, *address)
        return recheck(target, index)

    server.reads = replace(
        server.reads, short=replace(server.reads.short, recheck=acquire_first)
    )
    server.after_start = keep_asking
    result = server.recover()
    assert len(server.started) == 1
    assert "dhcp_recovery_start_unsettled" in set(result.blocked.values())
    [event] = server.named("start_unsettled")
    assert event["samples"] == SP2_START_SAMPLES


def test_a_stop_still_checks_the_clients_that_already_recovered(server):
    """An early stop ends with the same final check as a complete run (S15)."""
    first = server.target.clients[0][0]

    def stop_at_two(item, number):
        if number == 2:
            item.address(item.started[-1][0], *ASKING)
            item.bindings[first]["found"] = False

    server.after_start = stop_at_two
    result = server.recover()
    lease = server.recovery.clients[first].lease.id
    assert len(server.started) == 2
    assert result.blocked[lease].startswith("dhcp_recovery_final:")
    [ended] = server.named("recovery_ended")
    assert ended["blocked"] == len(result.blocked)
