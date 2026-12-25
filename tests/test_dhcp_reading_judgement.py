"""What one recovery reading may decide, and what a refusal must keep (S18 to S22)."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.application.use_cases import (
    dhcp_recovery_census,
    recover_dhcp_clients,
)
from packet_tracer_mcp.application.use_cases.apply_services import (
    _check_recovery_lease_identity,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_ACQUISITION_WAIT_SECONDS,
    SP2_START_SAMPLES,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import (
    ServiceVerificationResult,
)
from tests.test_dhcp_step_census import _reading, server  # noqa: F401

ASKING = {"ipv4": "0.0.0.0", "netmask": "0.0.0.0"}
WAITING = {"ipv4": "169.254.9.9", "netmask": "255.255.0.0"}


def _set(item, name, **values):
    """Change what both client readers answer about one client."""
    for rows in (item.clients, item.bindings):
        rows[name].update(values)


class _Exchange:
    """Change the first started client per paced reading and before each recheck."""

    def __init__(self, item, paced, recheck):
        self.item, self.paced, self.name, self.readings = item, paced, "", 0
        short = item.reads.short
        item.after_start = self._after_start

        def step(target, planned, index):
            if planned.started == self.name:
                self.readings += 1
                paced(self, self.readings)
            return short.step(target, planned, index)

        def decide(target, index):
            recheck(self)
            return short.recheck(target, index)

        item.reads = replace(
            item.reads, short=replace(short, step=step, recheck=decide)
        )

    def _after_start(self, item, number):
        if number == 1:
            self.name = item.started[-1][0]
            self.mac = item.clients[self.name]["mac"]
            self.held = dict(item.clients[self.name])
            self.bound = dict(item.bindings[self.name])

    def restore(self):
        self.item.clients[self.name].update(self.held)
        self.item.bindings[self.name].update(self.bound)


def _read(evidence, part):
    """Return the rows of one part of a kept reading, by client."""
    return {row["device"]: row for row in evidence["reads"][part]["payload"]["clients"]}


def _second_start(item):
    return item.started[1][1] - item.started[0][1]


# --- S18: only a paced reading settles a start -------------------------------


def _foreign_identity(exchange):
    exchange.item.clients[exchange.name]["mac"] = "00fa.00fa.00fa"


def _unread_client(exchange):
    exchange.item.clients[exchange.name]["found"] = False


def _unread_binding(exchange):
    exchange.item.bindings[exchange.name]["found"] = False


def _binding_address(exchange):
    exchange.item.bindings[exchange.name]["ipv4"] = "192.0.2.55"


def _binding_mask(exchange):
    exchange.item.bindings[exchange.name]["netmask"] = "255.0.0.0"


DOUBTS = [
    _foreign_identity,
    _unread_client,
    _unread_binding,
    _binding_address,
    _binding_mask,
]


@pytest.mark.parametrize("doubt", DOUBTS)
@pytest.mark.parametrize("readings", [1, 4, SP2_START_SAMPLES])
def test_a_recheck_never_settles_the_start(server, doubt, readings):  # noqa: F811
    """Each doubtful paced reading leaves the start open, up to six (S18)."""

    def paced(exchange, number):
        exchange.restore()
        if number <= readings:
            doubt(exchange)

    exchange = _Exchange(server, paced, _Exchange.restore)
    result = server.recover()
    doubts = server.named("step_unconfirmed")
    assert len(doubts) == readings
    if readings == SP2_START_SAMPLES:
        assert len(server.started) == 1
        [event] = server.named("start_unsettled")
        assert event["samples"] == SP2_START_SAMPLES
        lease = server.recovery.clients[exchange.name].lease.id
        assert set(result.blocked) == {
            item.lease.id for item in server.recovery.clients.values()
        } - {lease}
        # The closing census shows a lease; it is not a confirmed one.
        assert lease in result.expected_macs
        assert lease not in result.expected_addresses
        return
    settled = server.named("start_settled")[0]
    assert settled["samples"] == readings + 1
    assert _second_start(server) == (readings + 1) * SP2_ACQUISITION_WAIT_SECONDS
    assert not result.blocked


def test_a_link_local_foreign_identity_at_the_sixth_reading(server):  # noqa: F811
    """The reviewed input: the lease appears only before the recheck."""
    server.assigns = False

    def paced(exchange, number):
        if number < SP2_START_SAMPLES:
            _set(server, exchange.name, **ASKING)
        else:
            _set(server, exchange.name, **WAITING)
            _foreign_identity(exchange)

    def recheck(exchange):
        if not server.leases[
            server.target.client_pools[exchange.name].effective_pool_name
        ]:
            server.clients[exchange.name]["mac"] = exchange.mac
            server.assign(exchange.name)

    _Exchange(server, paced, recheck)
    result = server.recover()
    assert len(server.started) == 1
    assert len(server.named("start_unsettled")) == 1
    assert "dhcp_recovery_start_unsettled" in set(result.blocked.values())


def test_a_doubt_about_the_next_client_does_not_hold_the_settled_one(
    server,  # noqa: F811
):
    """The census removes the next client, and the settled start stays settled."""
    second = server.target.clients[1][0]
    server.after_start = lambda item, number: (
        item.clients[second].update(mode=False) if number == 1 else None
    )
    result = server.recover()
    assert server.named("start_settled")[0]["samples"] == 1
    assert _second_start(server) == SP2_ACQUISITION_WAIT_SECONDS
    assert list(result.blocked) == [server.recovery.clients[second].lease.id]


@pytest.mark.parametrize("asking", [1, 5])
def test_a_client_that_is_still_asking_is_not_a_doubt(server, asking):  # noqa: F811
    """Waiting is the normal course of an exchange, so it costs no census."""
    server.assigns = False

    def paced(exchange, number):
        if number <= asking:
            _set(server, exchange.name, **ASKING)
        elif number == asking + 1:
            server.assign(exchange.name)
            server.assigns = True

    _Exchange(server, paced, lambda _exchange: None)
    result = server.recover()
    assert not result.blocked and not server.named("step_unconfirmed")
    assert server.named("start_settled")[0]["samples"] == asking + 1
    assert server.count("census") == 2


# --- S19: a confirmed lease keeps its address, MAC, port and pool ------------


def _pool_of(item, name):
    return item.leases[item.target.client_pools[name].effective_pool_name]


def _exchange_addresses(item, first, second):
    rows = _pool_of(item, first)
    (ip_a, mac_a), (ip_b, mac_b) = rows[0], rows[1]
    rows[0], rows[1] = (ip_a, mac_b), (ip_b, mac_a)
    _set(item, first, ipv4=ip_b)
    _set(item, second, ipv4=ip_a)


def _move_address(item, first, _second):
    head = item.target.client_pools[first].lease_start.rsplit(".", 1)[0]
    address = head + ".200"  # No client of these cohorts is given it.
    _pool_of(item, first)[0] = (address, item.clients[first]["mac"])
    _set(item, first, ipv4=address)


def _change_identity(item, first, _second):
    address = _pool_of(item, first)[0][0]
    _pool_of(item, first)[0] = (address, "00cc.00cc.00cc")
    item.clients[first]["mac"] = "00cc.00cc.00cc"


@pytest.mark.parametrize(
    "change", [_exchange_addresses, _move_address, _change_identity]
)
def test_a_consistent_change_of_a_confirmed_lease_is_refused(
    server,  # noqa: F811
    change,
):
    """The client and the table agree with each other, not with the history."""
    names = [name for name, _port in server.target.clients[:2]]
    server.after_start = lambda item, number: (
        change(item, *names) if number == 5 else None
    )
    result = server.recover()
    assert set(result.blocked.values()) == {"dhcp_recovery_shared_refusal"}
    [refusal] = server.named("shared_refusal")
    assert any(names[0] in cause for cause in refusal["causes"])
    changed = refusal["changed_rows"]
    assert changed[0]["known"] and changed[0]["read"] != changed[0]["known"]


def test_the_result_pins_the_address_and_the_mac_of_each_lease(
    server,  # noqa: F811
):
    """The stable lease check compares the services' readings with these."""
    result = server.recover()
    assert result.expected_addresses == {
        server.recovery.clients[name].lease.id: row["ipv4"]
        for name, row in server.clients.items()
    }
    assert result.expected_addresses.keys() == result.expected_macs.keys()


# --- S20: an address and its binding must agree -------------------------------


@pytest.mark.parametrize("doubt", DOUBTS[1:])
def test_a_disagreement_after_the_last_start_is_recorded(
    server,  # noqa: F811
    doubt,
):
    """That reading is a complete census, and the next one is clean."""
    last = SimpleNamespace(item=server, name=server.target.clients[-1][0])
    clean = {}

    def change(item, number):
        if number == len(item.target.clients):
            clean["client"] = dict(item.clients[last.name])
            clean["binding"] = dict(item.bindings[last.name])
            doubt(last)

    def restore(item, number):
        # The lease tables are the last part of the second complete census.
        if number == 2:
            item.clients[last.name].update(clean["client"])
            item.bindings[last.name].update(clean["binding"])

    server.after_start, server.before_census = change, restore
    result = server.recover()
    [event] = server.named("step_unconfirmed")
    assert event["reading"] == "complete"
    assert event["causes"] and all(last.name in cause for cause in event["causes"])
    assert _read(event, "clients").keys() == dict(server.target.clients).keys()
    assert not result.blocked
    assert server.named("start_settled")[-1]["samples"] == 2


# --- S21: a refusal keeps what was read --------------------------------------


def test_rows_that_share_an_identity_across_pools_are_named(server):  # noqa: F811
    """Counting inside each pool lost both rows."""
    pools = list(server.leases)[-2:]
    shared = {pools[0]: "10.80.33.90", pools[1]: "10.80.1.60"}

    def repeat(item, number):
        if number == 1:
            for pool, address in shared.items():
                item.leases[pool].append((address, "0011.2233.00fa"))

    server.after_start = repeat
    server.recover()
    refused = server.named("shared_refusal")[0]["refused_scans"]
    assert {
        pool: [(row["ip"], row["mac"]) for row in refused[pool]["repeated_rows"]]
        for pool in shared
    } == {pool: [(ip, "0011.2233.00fa")] for pool, ip in shared.items()}


def test_an_unexpected_row_is_named(server):  # noqa: F811
    """The cause alone does not say which lease appeared."""
    server.after_start = lambda item, number: (
        item.assign(item.target.clients[-1][0]) if number == 1 else None
    )
    server.recover()
    other = server.target.clients[-1][0]
    changed = server.named("step_unconfirmed")[0]["changed_rows"]
    assert server.clients[other]["mac"] in {
        (row["read"] or {}).get("mac") for row in changed
    }


def test_a_policy_refusal_keeps_the_policy(server):  # noqa: F811
    """`server_pools_changed` alone does not say what the server held."""

    def disable(item, number):
        if number == 1:
            item.payloads["server"] = {**item.payloads["server"], "enabled": False}

    server.after_start = disable
    server.recover()
    for event in ("step_unconfirmed", "shared_refusal"):
        policy = server.named(event)[0]["reads"]["server"]["payload"]
        assert policy["enabled"] is False


def test_a_clean_recovery_records_no_doubt(server):  # noqa: F811
    """Evidence is kept for refusals, not for every reading."""
    server.recover()
    assert not server.named("step_unconfirmed")
    assert "refused_scans" not in json.dumps(server.events)


# --- S22: an error keeps what was read before it ------------------------------


def _raise(*_args, **_named):
    raise TimeoutError("budget")


def _repeated(item):
    item.leases[next(iter(item.leases))].extend(
        [("10.80.16.9", "0011.2233.0a01"), ("10.80.16.9", "0011.2233.0a02")]
    )


def _observed(item):
    [event] = item.named("census_unobserved")
    assert event["exception"] == "TimeoutError"
    return event.get("observed", [])


def test_an_error_in_the_passive_window_keeps_the_refused_table(
    server,  # noqa: F811
):
    """The first census was refused and the second one failed."""
    _set(server, server.target.clients[0][0], **ASKING)
    _repeated(server)
    server.before_census = lambda _item, number: _raise() if number == 2 else None
    server.recover()
    pool = next(iter(server.leases))
    rows = _observed(server)[0]["refused_scans"][pool]["repeated_rows"]
    assert [row["ip"] for row in rows] == ["10.80.16.9"] * 2
    assert not server.started


@pytest.mark.parametrize("reading", ["passive", "short", "last"])
def test_an_error_keeps_the_disagreement_read_before_it(
    server,  # noqa: F811
    reading,
):
    """The clients are read before the policy, and the policy read fails."""
    size = len(server.target.clients)
    number = {"passive": 0, "short": 1, "last": size}[reading]
    name = server.target.clients[max(number - 1, 0)][0]

    def fail(item, _number=0):
        item.bindings[name]["ipv4"] = "192.0.2.55"
        item.read_dhcp_server_policy = _raise

    if number:
        server.after_start = lambda item, count: fail(item) if count == number else 0
    else:
        fail(server)
    server.recover()
    shown = _observed(server)[-1]
    assert _read(shown, "bindings")[name]["ipv4"] == "192.0.2.55"
    assert _read(shown, "clients")[name]["ipv4"] != "192.0.2.55"
    assert shown["reads"].keys() == {"clients", "bindings"}


def test_an_error_before_any_reading_records_only_its_type(server):  # noqa: F811
    """Nothing was read, so there is nothing to keep."""
    server.read_dhcp_clients = _raise
    server.recover()
    assert server.events == [
        {"event": "census_unobserved", "exception": "TimeoutError"}
    ]


READS = {
    "clients": "read_dhcp_clients",
    "bindings": "read_client_bindings",
    "server": "read_dhcp_server_policy",
    "leases": "read_dhcp_lease_calibration",
}


@pytest.mark.parametrize("position", [1, 2, 3])
def test_every_part_read_before_an_error_is_kept(server, position):  # noqa: F811
    """Whatever was read stays, without a rule that selects it (S22)."""
    server.payloads["server"] = {**server.payloads["server"], "enabled": False}
    setattr(server, list(READS.values())[position], _raise)
    server.recover()
    [shown] = _observed(server)
    assert list(shown["reads"]) == list(READS)[:position]
    assert all(part["observed"] for part in shown["reads"].values())
    if position == 3:
        assert shown["reads"]["server"]["payload"]["enabled"] is False


@pytest.mark.parametrize("part", ["clients", "leases"])
def test_a_reading_that_cannot_be_joined_is_kept(server, part, monkeypatch):  # noqa: F811
    """An error while the parts are joined or judged is the same loss (S22)."""
    name = {"clients": "client_readings", "leases": "requested_scans"}[part]
    monkeypatch.setattr(dhcp_recovery_census, name, _raise)
    server.recover()
    [shown] = _observed(server)
    assert list(shown["reads"]) == list(READS)
    assert not server.started


def test_a_reading_that_cannot_be_judged_is_kept(server, monkeypatch):  # noqa: F811
    """The judgement itself can fail after a complete census (S22)."""
    monkeypatch.setattr(recover_dhcp_clients, "classify_recovery_clients", _raise)
    server.recover()
    [shown] = _observed(server)
    assert list(shown["reads"]) == list(READS)
    assert not server.started


# --- The inputs of the repeated review, and their variants --------------------


@pytest.mark.parametrize("number", [1, SP2_START_SAMPLES])
@pytest.mark.parametrize("change", ["address", "mac", "lost"])
def test_a_recheck_cannot_replace_the_lease_that_settled(
    server,  # noqa: F811
    number,
    change,
):
    """Both readings say `assigned`; only one lease can be the confirmed one (S18)."""
    following = server.target.clients[1][0]
    server.assigns = False

    def paced(exchange, reading):
        if reading < number:
            _set(exchange.item, exchange.name, **ASKING)
            return
        exchange.item.assign(exchange.name)
        exchange.item.bindings[following]["found"] = False

    def recheck(exchange):
        item, name = exchange.item, exchange.name
        item.bindings[following]["found"] = True
        rows = _pool_of(item, name)
        if not rows or exchange.readings < number:
            return
        if change == "address":
            _move_address(item, name, "")
        elif change == "mac":
            _change_identity(item, name, "")
        else:
            rows.clear()

    _Exchange(server, paced, recheck)
    result = server.recover()
    assert len(server.started) == 1
    assert not server.named("start_settled")
    assert set(result.blocked.values()) == {"dhcp_recovery_shared_refusal"}


def test_a_client_that_disagrees_in_the_first_census_is_recorded(server):  # noqa: F811
    """It is blocked before any start, and both of its values stay (S20)."""
    name = server.target.clients[0][0]
    server.bindings[name]["ipv4"] = "192.0.2.55"
    result = server.recover()
    lease = server.recovery.clients[name].lease.id
    assert result.blocked.keys() == {lease}
    event = server.events[0]
    assert event["event"] == "step_unconfirmed"
    assert event["causes"] == (f"binding_differs:{name}",)
    assert _read(event, "bindings")[name]["ipv4"] == "192.0.2.55"
    assert _read(event, "clients")[name]["ipv4"].startswith("169.254.")


def test_a_foreign_identity_is_shown_in_the_record(server):  # noqa: F811
    """The client looks eligible, so its state alone did not name it (S21)."""
    exchange = _Exchange(
        server,
        lambda item, number: _foreign_identity(item) if number == 1 else None,
        _Exchange.restore,
    )
    server.recover()
    event = server.named("step_unconfirmed")[0]
    assert _read(event, "clients")[exchange.name]["mac"] == "00fa.00fa.00fa"


def test_rows_after_an_empty_entry_stay_in_the_record(server):  # noqa: F811
    """The decoder drops what follows the end of a table; the record may not (S21)."""
    pools = list(server.leases)[-2:]
    server.leases[pools[1]].append(("10.80.1.61", "0011.2233.00fa"))
    server.leases[pools[0]].append(("10.80.33.90", "0011.2233.00fa"))
    tables = server._tables

    def interrupted(windows, kind, *, tail):
        reading = tables(windows, kind, tail=tail)
        for item in reading.payload["pools"]:
            if item["requested"] == pools[1]:
                empty = {**item["entries"][-1], "index": 0}
                [row] = [dict(row) for row in item["entries"][:1]]
                item["entries"] = [empty, {**row, "index": 1}]
        return reading

    server._tables = interrupted
    server.recover()
    kept = json.dumps(server.named("shared_refusal")[0]["reads"]["leases"])
    assert "10.80.33.90" in kept and "10.80.1.61" in kept
    assert not server.started


@pytest.mark.parametrize("failure", ["census", "persist", "outcome", "refused"])
def test_a_withheld_client_keeps_its_cause(server, failure):  # noqa: F811
    """A later failure of the others does not explain why it was withheld (S24)."""
    name = server.target.clients[0][0]
    lease = server.recovery.clients[name].lease.id
    persist = lambda event: failure != "persist"  # noqa: E731
    if failure == "census":
        server.read_dhcp_clients = _raise
    elif failure == "refused":
        _repeated(server)
    result = recover_dhcp_clients.recover_dhcp_clients(
        server.target,
        server.recovery.clients,
        read_census=server.reads.census,
        forwarding_ready=lambda _identifier: True,
        persist=persist,
        apply_actions=_raise if failure == "outcome" else server.start,
        nonce=lambda: "nonce",
        short=server.reads.short,
        withheld={lease: "dhcp_relay_failed:relay"},
    )
    assert len(result.blocked) == len(server.recovery.clients)
    assert result.blocked.pop(lease) == "dhcp_relay_failed:relay"
    assert "dhcp_relay_failed:relay" not in result.blocked.values()
    assert name not in dict(server.started)


LEASE = {"mac": "0001.42AA.0001", "ipv4": "10.80.16.3", "join": "exact"}
OTHER_ADDRESS = {**LEASE, "ipv4": "10.80.16.4"}
OTHER_MAC = {**LEASE, "mac": "0001.42AA.0002"}
ABSENT = {**LEASE, "join": "absent"}
UNREADABLE = {"sample": 1, "reading": "unreadable"}


@pytest.mark.parametrize(
    ("readings", "client", "pinned", "verdict"),
    [
        ([LEASE, LEASE], LEASE, True, "accepted"),
        ([LEASE, LEASE], LEASE, False, "accepted"),
        ([OTHER_ADDRESS, OTHER_ADDRESS], OTHER_ADDRESS, True, "changed"),
        ([LEASE, OTHER_ADDRESS], LEASE, True, "changed"),
        ([OTHER_ADDRESS, LEASE], LEASE, True, "changed"),
        ([LEASE, LEASE], OTHER_ADDRESS, True, "changed"),
        ([LEASE, OTHER_MAC], LEASE, True, "changed"),
        ([LEASE, OTHER_MAC], LEASE, False, "changed"),
        ([ABSENT, LEASE, LEASE], LEASE, True, "changed"),
        ([LEASE, {**LEASE, "join": "foreign"}], LEASE, True, "changed"),
        # A start that did not settle may still receive its lease in this window.
        ([ABSENT, LEASE, LEASE], LEASE, False, "accepted"),
        # What was not read is unknown, and it does not hide what was read.
        ([UNREADABLE, LEASE, LEASE], LEASE, True, "unobserved"),
        ([UNREADABLE, OTHER_ADDRESS], LEASE, True, "changed"),
        ([LEASE], LEASE, True, "unobserved"),
        ([], LEASE, True, "unobserved"),
    ],
)
def test_the_stable_lease_check_requires_the_confirmed_lease(
    readings, client, pinned, verdict
):
    """The services must see the lease that recovery confirmed (S19)."""
    row = ServiceVerificationResult(
        expectation_id="lease",
        service_id="dhcp",
        status=ActionExecutionStatus.VERIFIED,
        evidence_kind="behavioral",
        observed={
            "client_readings_json": json.dumps(readings),
            "client_mac": client["mac"],
            "client_ipv4": client["ipv4"],
        },
    )
    result = _check_recovery_lease_identity(
        row, LEASE["mac"], LEASE["ipv4"] if pinned else ""
    )
    if verdict == "accepted":
        assert result is row
        return
    assert result.cause == f"dhcp_recovery_lease_identity_{verdict}"
    assert result.status is (
        ActionExecutionStatus.FAILED
        if verdict == "changed"
        else ActionExecutionStatus.UNKNOWN
    )
