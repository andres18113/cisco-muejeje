"""Audit copies of closed session JSON files without contacting Packet Tracer.

From the source checkout that produced the kit, run
python -m scripts.closed_audit --profile hardware --trial HEX32 --deploy COPY
[--reopen SECOND_COPY]. Supply separate, flat directories of archived JSON.
Exit 0 means consistent records within the requested scope, 1 an inconsistency
and 2 unreadable inputs. Neither the packet files nor process exits are checked.
"""

import argparse
import json
import math
import re
import stat
from collections import Counter, defaultdict
from ipaddress import IPv4Address, IPv4Network
from itertools import groupby
from pathlib import Path

from scripts.build_closed_agent import PROFILES, ROOT, render
from scripts.closed_evidence import check_graph, compare_graphs, separate_graphs
from scripts.closed_iot import audit_iot
from scripts.closed_plan import compile_plan

_AP = "AP_NO_ADDRESS_CHANNEL"
_LOCAL = "LOCAL_DIAL_RULE"
_ENDPOINTS = ("set_endpoint_static", "set_endpoint_dhcp")
_SERVICES = ("serial", "interfaces", "rip", "registration")
_SERVICE_CODES = ("MISSING", "REJECTED", "UNOBSERVABLE", "DRIFT", "OBSERVED")
_READINGS = {
    "configure_hostname": {"MATCH", "DRIFT"},
    "bind_phone_to_extension": {"PHONE_MAC_ONLY"},
    "configure_access_port": {"MATCH", "DRIFT", "UNOBSERVABLE"},
    "configure_trunk": {"TRUNK_MODE_ONLY", "DRIFT", "UNOBSERVABLE"},
    "configure_routed_interface": {"IP_MASK_ONLY", "DRIFT", "UNOBSERVABLE"},
    "configure_subinterface": {"IP_MASK_ONLY", "DRIFT", "UNOBSERVABLE"},
}


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


def _reject(value):
    raise ValueError("Invalid number")


def _number(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("Invalid number")
    return value


def load_records(folder: Path) -> dict[str, dict]:
    """Load bounded flat JSON copies or raise ValueError or OSError."""
    root = folder.absolute()
    if root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Invalid directory")
    records: dict[str, dict] = {}
    budget = 32_000_000
    for file in root.iterdir():
        info = file.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or file.resolve() != file
        ):
            raise ValueError("Expected individual copies of JSON files")
        if file.suffix != ".json" or len(records) >= 40000:
            raise ValueError("Invalid archive")
        limit = (
            1_000_000
            if file.stem in ("before-save", "after-failure", "topology")
            else 131072
        )
        if info.st_size > min(budget, limit):
            raise ValueError("Record too large")
        with file.open("rb") as stream:
            data = stream.read(info.st_size + 1)
        if len(data) != info.st_size:
            raise ValueError("Record changed")
        budget -= len(data)
        obj = json.loads(
            data.decode("utf-8-sig"),
            object_pairs_hook=_unique,
            parse_constant=_reject,
            parse_float=_number,
        )
        if not isinstance(obj, dict):
            raise ValueError("Invalid record")
        records[file.stem] = obj
    return records


def _natural(n):
    return type(n) is int and 0 <= n < 2**53


def _same(a, b):
    # Python ordinarily treats JSON booleans and small integers as equal.
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _phone_cables(plan):
    """Return the late uplink positions and the clients cabled through a phone."""
    phones = {d["name"] for d in plan["devices"] if d["model"] == "7960"}
    late, behind = set(), set()
    for i, e in enumerate(plan["links"]):
        for name, port, other in (
            (e["a"], e["pa"], e["b"]),
            (e["b"], e["pb"], e["a"]),
        ):
            if name in phones and port == "Switch":
                late.add(i)
            elif name in phones:
                behind.add(other)
    return late, behind


def _steps(plan):
    actions = plan["actions"]
    cut = next(
        (i for i, a in enumerate(actions) if a["phase"] == "control"), len(actions)
    )
    behind = _phone_cables(plan)[1]
    held = [
        a
        for a in actions[:cut]
        if a["kind"] == "set_endpoint_dhcp" and a["name"] in behind
    ]
    first = [a for a in actions[:cut] if a not in held]
    return first + plan["voice_signals"] + held + actions[cut:]


def _ios_actions(plan):
    ordered = _steps(plan)
    grouped = defaultdict(list)
    for a in ordered:
        if a["commands"]:
            grouped[a["name"]].append(a)
    return {
        d["name"]: grouped[d["name"]] for d in plan["devices"] if d["name"] in grouped
    }


def _extras(plan, inputs, ios):
    persistent = "deployment/persistence.js" in inputs
    if not persistent and "deployment/inspection.js" not in inputs:
        return {}
    targets = plan["verification"]
    routers = [dict(name=n) for n in dict.fromkeys(t["name"] for t in targets["l3"])]
    return dict(
        serial=targets["serial"],
        interfaces=routers,
        **({"rip": routers} if "deployment/rip.js" in inputs else {}),
        registration=routers if targets["extensions"] else [],
    ) | {"startup" if persistent else "running": [dict(name=n) for n in ios]}


def _line_state(row, action):
    if not isinstance(row, dict) or row.keys() != {
        "id",
        "verified",
        "state",
        "code",
        "matched",
        "total",
        "missing",
        "different",
        "ambiguous",
    }:
        return None
    total = sum(line != "exit" for line in action["commands"])
    matched = row["matched"]
    if (
        row["id"] != action["id"]
        or row["verified"] is not False
        or not _natural(matched)
        or matched > total
        or not _natural(row["total"])
        or row["total"] != total
    ):
        return None
    code = (
        "LINES_PRESENT"
        if matched == total
        else "PARTIAL"
        if matched
        else "NOT_OBSERVED"
    )
    for key in ("missing", "different", "ambiguous"):
        labels = row[key]
        if (
            not isinstance(labels, list)
            or any(type(x) is not str or not x for x in labels)
            or len(set(labels)) != len(labels)
        ):
            return None
    if action["kind"] == "generate_phone_configuration_files":
        state = "UNOBSERVABLE"
    elif row["ambiguous"]:
        state = "AMBIGUOUS"
    elif row["different"]:
        state = "DRIFT"
    elif row["missing"]:
        state = "PARTIAL" if matched else "UNOBSERVABLE"
    else:
        state = "MATCH"
    return state if row["state"] == state and row["code"] == code else None


def _startup(result, actions):
    rows = result.get("actions")
    if (
        not isinstance(rows, list)
        or len(rows) != len(actions)
        or not _same(result, dict(code="STARTUP_LINES", verified=False, actions=rows))
    ):
        return None
    states = [_line_state(row, a) for row, a in zip(rows, actions, strict=True)]
    return None if None in states else states


def _serial(result):
    if _same(result, dict(code="UNOBSERVABLE", verified=False)):
        return "UNOBSERVABLE"
    up, protocol, clock = (result.get(k) for k in ("up", "protocol", "clock"))
    if (
        type(up) is not bool
        or type(protocol) is not bool
        or (clock is not None and not _natural(clock))
    ):
        return None
    code = "LINE_UP" if up and protocol else "LINE_DOWN"
    expected = dict(code=code, verified=False, up=up, protocol=protocol, clock=clock)
    return code if _same(result, expected) else None


def _interfaces(plan, name, result):
    rows = [
        dict(port=target["port"], code="UP_UP", verified=False)
        for target in plan["verification"]["l3"]
        if target["name"] == name
    ]
    return _same(
        result,
        dict(
            code="INTERFACE_STATE",
            verified=False,
            expected=len(rows),
            scope="INTERFACE_STATE",
            forwardingVerified=False,
            up=len(rows),
            unobserved=0,
            contradictions=0,
            rows=rows,
        ),
    )


def _rip(plan, name, result):
    """Derive the sole remote /30 and the exact two possible peers from the plan."""
    addresses = {
        (r["name"], r["port"]): r["address"]
        for r in plan["verification"]["l3"]
        if r["mask"] == "255.255.255.252"
    }
    remote = []
    peers = {}
    for link in plan["links"]:
        if link["type"] != 8106:
            continue
        a = (link["a"], link["pa"])
        b = (link["b"], link["pb"])
        if b[0] == name:
            a, b = b, a
        if a[0] == name:
            peers[a[1]] = addresses[b]
        else:
            remote.append(IPv4Network((addresses[a], 30), strict=False))
    paths = result.get("paths")
    if (
        len(remote) != 1
        or len(peers) != 2
        or not isinstance(paths, list)
        or not 1 <= len(paths) <= 2
    ):
        return False
    allowed = [
        dict(next_hop=addr, port=port, distance=120, metric=1)
        for port, addr in sorted(peers.items())
    ]
    return any(
        _same(
            result,
            dict(
                code="RIP_ROUTE",
                scope="RIP_LEARNED_TRANSIT",
                verified=False,
                forwardingVerified=False,
                network=str(remote[0].network_address),
                prefix=30,
                paths=choice,
            ),
        )
        for choice in ([allowed[0]], [allowed[1]], allowed)
    )


def _registration(plan, name, result):
    phones = {
        a["phone"]: a["id"]
        for a in plan["actions"]
        if a["kind"] == "bind_phone_to_extension" and a["name"] == name
    }
    ids = [
        phones[x["phone"]]
        for x in plan["verification"]["extensions"]
        if x["name"] == name
    ]
    rows = result.get("rows")
    if not isinstance(rows, list) or len(rows) != len(ids) or not ids:
        return False
    matched = 0
    for identifier, row in zip(ids, rows, strict=True):
        if not isinstance(row, dict):
            return False
        # Device-side getters may be absent. A contradictory address cannot
        # support a positive registration even with a matching aggregate.
        flags = ("sviPresent", "sviMatches", "deviceMatches", "sviDhcp", "deviceDhcp")
        if any(
            k not in row or (row[k] is not None and type(row[k]) is not bool)
            for k in flags
        ):
            return False
        if (
            row["sviPresent"] is None
            or row["sviMatches"] is False
            or row["deviceMatches"] is False
        ):
            return False
        if not row["sviPresent"] and (
            row["sviMatches"] is not None or row["sviDhcp"] is not None
        ):
            return False
        if not _same(
            row,
            dict(
                id=identifier,
                code="REGISTERED",
                verified=True,
                binding=True,
                **{k: row[k] for k in flags},
            ),
        ):
            return False
        matched += row["sviMatches"] is True
    return _same(
        {k: v for k, v in result.items() if k != "network"},
        dict(
            code="REGISTERED",
            verified=True,
            expected=len(ids),
            scope="CME_REGISTRATION",
            callsVerified=False,
            sviMatched=matched,
            registered=len(ids),
            unregistered=0,
            unobserved=0,
            contradictions=0,
            rows=rows,
        ),
    )


def _network(total, result, rows, matched, previous):
    """Check the summary across routers against the records accepted so far.

    One table cannot show that a MAC or address is unique across the network.
    An absent Vlan20 reading lowers the confirmed count but is not an error.
    """
    value = result.get("network")
    counts = ("compared", "sharedMacs", "sharedAddresses", "confirmed")
    if not isinstance(value, dict) or not all(_natural(value.get(k)) for k in counts):
        return None
    compared, *shared, confirmed = (value[k] for k in counts)
    if not rows <= compared <= total or 1 in shared:
        return None
    if confirmed > compared - max(shared):
        return None
    # When an earlier table was unavailable, later local readings still
    # stand on their own. The caller withholds the cumulative summary.
    if compared == rows and not matched - sum(shared) <= confirmed <= matched:
        return None
    # Once two rows collide, later tables cannot make either of them unique.
    if previous and any(value[k] < previous[k] for k in counts[1:3]):
        return None
    complete = compared == total
    expected = dict(
        scope="CME_AND_VLAN20",
        verified=complete and confirmed == total,
        callsVerified=False,
        complete=complete,
        expected=total,
        **{k: value[k] for k in counts},
    )
    return expected if _same(value, expected) else None


def _accepted(row, code, ap):
    kind = row["kind"]
    if kind == "configure_dial_rule":
        return _LOCAL, 0
    if ap and code == _AP:
        return _AP, 0
    if kind == "set_endpoint_static":
        return "ACCEPTED", 4 if row["dns"] else 3
    if kind == "set_endpoint_dhcp":
        return "ACCEPTED", 1
    return "ACCEPTED", len(row["commands"]) + 1


def _reading(row, result, ap):
    kind = row["kind"]
    code = result.get("code")
    if kind in _ENDPOINTS:
        allowed = {"MATCH", "DRIFT", "UNOBSERVABLE"}
        if ap:
            allowed.add(_AP)
    elif kind == "configure_dial_rule":
        allowed = {_LOCAL}
    else:
        allowed = _READINGS.get(kind, {"UNOBSERVABLE"}) | {"WAIT_BOOT"}
    fields = {"code", "verified"}
    if kind in _ENDPOINTS and code in ("MATCH", "DRIFT"):
        fields.add("address")
    if (
        type(code) is str
        and code in allowed
        and result.keys() == fields
        and result["verified"] is (code == "MATCH")
    ):
        return code
    return "INVALID"


def _valid_address(row, address):
    try:
        ip = IPv4Address(str(address))
    except ValueError:
        return False
    if "address" in row:
        return address == row["address"]
    pool = IPv4Network((row["network"], row["prefix"]))
    return (
        ip in pool
        and ip not in (pool.network_address, pool.broadcast_address)
        and address != row["gateway"]
    )


def _summary(graph):
    # Do not copy untrusted device labels or command output into portable reports.
    return {
        k: graph[k] for k in ("code", "counts", "coverage", "reason") if k in graph
    } | {"differences": {k: len(v) for k, v in graph["drift"].items() if v}}


_ACQUIRED = dict(
    svi=69,
    phones_dhcp=69,
    phones_ipv4=69,
    wired_dhcp=107,
    wired_ipv4=107,
    link_local=0,
    duplicates=0,
    unavailable=0,
)
# Every wired client holds its own lease and no phone has a voice interface.
_VOICELESS = _ACQUIRED | dict(svi=0, phones_dhcp=0, phones_ipv4=0, unavailable=69)


def _voiceless(view):
    return isinstance(view, dict) and _same(
        {k: v for k, v in view.items() if k != "sim_ms"}, _VOICELESS
    )


def _valid_missing(row):
    """Check the four closing samples themselves, not the first and last views."""
    rows, n = row["missing"], row["samples"]
    if not isinstance(rows, list) or len(rows) != 4:
        return False
    previous = None
    start = row["first"]["sim_ms"]
    previous_sim = start
    for number, entry in enumerate(rows, n - 3):
        if not isinstance(entry, dict) or set(entry) != {
            "sample",
            "elapsed_ms",
            "view",
        }:
            return False
        at, view = entry["elapsed_ms"], entry["view"]
        if not (
            number >= 1
            and _same(entry["sample"], number)
            and _natural(at)
            and at >= 10000 * (number - 1)
            and (previous is None or at - previous >= 10000)
            and _voiceless(view)
            and set(view) == set(_VOICELESS) | {"sim_ms"}
            and (view["sim_ms"] is None or _natural(view["sim_ms"]))
        ):
            return False
        # poll() checks the last available clock before sampling. Beyond
        # two minutes a missing clock or 90 simulated seconds ends the wait.
        if at >= 120000 and (
            start is None or previous_sim is None or previous_sim - start >= 90000
        ):
            return False
        previous = at
        previous_sim = view["sim_ms"]
    if previous != row["elapsed_ms"] or not _same(rows[-1]["view"], row["last"]):
        return False
    if n == 4:
        return rows[0]["elapsed_ms"] == 0 and _same(rows[0]["view"], row["first"])
    # With five samples, a matching first one would have ended the window earlier.
    return n > 5 or not _voiceless(row["first"])


def _valid_collisions(row):
    """Check anonymous plan ordinals, including both retained boundary samples."""
    events = row["collisions"]
    if not isinstance(events, list) or len(events) != row["duplicate_samples"]:
        return False
    last = row["samples"]
    limit = last - 2 if row["code"] == "OBSERVED" else last
    bounds = {1: row["first"], last: row["last"]}
    previous = 0
    for event in events:
        if not isinstance(event, dict) or set(event) != {"sample", "groups"}:
            return False
        sample, groups = event["sample"], event["groups"]
        if not _natural(sample) or not previous < sample <= limit:
            return False
        previous = sample
        if not isinstance(groups, list) or not groups:
            return False
        seen = set()
        local = first = 0
        for group in groups:
            if not isinstance(group, dict) or set(group) != {"link_local", "members"}:
                return False
            members = group["members"]
            if (
                not isinstance(group["link_local"], bool)
                or not isinstance(members, list)
                or not 2 <= len(members) <= 176
                or not all(_natural(x) and 1 <= x <= 176 for x in members)
                or members != sorted(set(members))
                or first >= members[0]
                or seen.intersection(members)
            ):
                return False
            first = members[0]
            seen.update(members)
            if group["link_local"]:
                local += len(members)
        view = bounds.pop(sample, None)
        if view:
            phones = sum(x <= 69 for x in seen)
            if (
                len(seen) != view["duplicates"]
                or local > view["link_local"]
                or phones + view["phones_ipv4"] > view["svi"]
                or len(seen) - phones + view["wired_ipv4"] > 107
            ):
                return False
    return all(view["duplicates"] == 0 for view in bounds.values())


def _valid_settle(row, wired_only=False, short_window=False, late=False):
    ceiling = 120000 if wired_only else 180000 if short_window else 300000
    fields = {"code", "verified", "elapsed_ms", "samples", "first", "last"}
    final = "duplicate_samples" in row
    if final:
        if not late or short_window or wired_only:
            return False
        fields.add("duplicate_samples")
        if "collisions" in row:
            fields.add("collisions")
        if row.get("code") == "OBSERVED":
            fields.add("stable")
    ended = late and not wired_only and row.get("code") == "VOICE_MISSING"
    if set(row) != (fields | {"missing"} if ended else fields):
        return False
    n, elapsed = row["samples"], row["elapsed_ms"]
    if not (
        row["verified"] is False
        and _natural(n)
        and 1 <= n <= ceiling // 10000
        and _natural(elapsed)
        and 10000 * (n - 1) <= elapsed < 10800000
    ):
        return False
    total = 174 if wired_only else 176
    for view in (row["first"], row["last"]):
        if not isinstance(view, dict) or set(view) != set(_ACQUIRED) | {"sim_ms"}:
            return False
        if view["sim_ms"] is not None and not _natural(view["sim_ms"]):
            return False
        if not all(
            _natural(view[k]) and view[k] <= (v or total) for k, v in _ACQUIRED.items()
        ):
            return False
        if wired_only and max(view["wired_dhcp"], view["wired_ipv4"]) > 105:
            return False
        if max(view["phones_ipv4"], view["phones_dhcp"]) > view["svi"]:
            return False
        if (
            view["duplicates"] == 1
            or view["wired_ipv4"] + view["phones_ipv4"] + view["duplicates"] > total
        ):
            return False
    if n == 1 and row["first"] != row["last"]:
        return False

    def acquired(view):
        if wired_only:
            # The two clients behind phones start after this window.
            return view["wired_dhcp"] == view["wired_ipv4"] == 105
        return all(view[key] == expected for key, expected in _ACQUIRED.items())

    if not final and n > 1 and acquired(row["first"]):
        return False
    start, end = (row[key]["sim_ms"] for key in ("first", "last"))
    if start is None and n > 12:
        return False
    limit = 120000 if start is None else ceiling
    if final:
        duplicates = row["duplicate_samples"]
        if not _natural(duplicates) or not 0 <= duplicates <= n:
            return False
        if "collisions" in row and not _valid_collisions(row):
            return False
        visible = int(bool(row["first"]["duplicates"]))
        if n > 1:
            visible += bool(row["last"]["duplicates"])
        if duplicates < visible or duplicates > visible + max(0, n - 2):
            return False
        if row["code"] == "OBSERVED":
            pair = row["stable"]
            if not isinstance(pair, dict) or set(pair) != {
                "elapsed_ms",
                "prior",
                "matched",
            }:
                return False
            at, prior = pair["elapsed_ms"], pair["prior"]
            return (
                n >= 2
                and elapsed < limit
                and _natural(at)
                and 10000 * (n - 2) <= at <= elapsed - 10000
                and isinstance(prior, dict)
                and _natural(prior.get("sim_ms"))
                and _same(prior, _ACQUIRED | {"sim_ms": prior["sim_ms"]})
                and (n != 2 or (at == 0 and _same(prior, row["first"])))
                and _natural(start)
                and _natural(end)
                and start <= prior["sim_ms"] <= end - 500
                and _same(pair["matched"], 176)
                and acquired(row["last"])
                and (n == 2 or duplicates <= visible + n - 3)
            )
    if ended:
        return not final and elapsed < limit and _valid_missing(row)
    if not final and acquired(row["last"]):
        return row["code"] == "OBSERVED" and elapsed < limit
    enough = start is None or end is None or end - start >= 90000
    return (
        row["code"] == "TIMEOUT"
        and elapsed >= 120000
        and (enough or elapsed >= ceiling)
    )


def _restart_view(view, phones, keys=()):
    """Recompute readiness from the counts, or return None for a bad reading."""
    fields = ("phones", "vlan20", "neighbors", "unread", "ports")
    if (
        not isinstance(view, dict)
        or any(not _natural(view.get(k)) or view[k] > phones for k in fields)
        or view["phones"] != phones
        or view["neighbors"] + view["unread"] > phones
        or any(
            view.get(k) is not None and not (_natural(view[k]) and view[k] <= 1024)
            for k in keys
        )
    ):
        return None
    ready = (
        view["vlan20"] == view["neighbors"] == view["unread"] == 0
        and view["ports"] == phones
    )
    expected = {k: view.get(k) for k in (*fields, *keys)} | dict(ready=ready)
    return ready if _same(view, expected) else None


def _voice_ports(plan, record):
    """Derive every code and total from the bounded port values, or return None."""
    rows = record.get("rows")
    signals = plan["voice_signals"]
    if not isinstance(rows, list) or len(rows) != len(signals):
        return None
    codes: Counter[str] = Counter()
    vlans: Counter[str] = Counter()
    for signal, row in zip(signals, rows, strict=True):
        if not isinstance(row, dict):
            return None
        values = [row.get(k) for k in ("mode", "access", "voice")]
        flags = [row.get(k) for k in ("up", "protocol")]
        if any(
            v is not None and (type(v) is not int or abs(v) >= 65536) for v in values
        ) or any(v is not None and type(v) is not bool for v in flags):
            return None
        wanted = [3, *(int(signal["commands"][n].split()[-1]) for n in (2, 3))]
        code = (
            "UNOBSERVABLE"
            if None in values
            else "MATCH"
            if values == wanted
            else "DRIFT"
        )
        if row.get("code") == "WAIT_BOOT" and not any(
            v is not None for v in values + flags
        ):
            code = "WAIT_BOOT"
        expected = dict(
            id=signal["id"],
            code=code,
            mode=values[0],
            access=values[1],
            voice=values[2],
            up=flags[0],
            protocol=flags[1],
        )
        if not _same(row, expected):
            return None
        codes[code] += 1
        vlans["unread" if values[2] is None else str(values[2])] += 1
    totals = dict(
        matched=codes["MATCH"],
        drift=codes["DRIFT"],
        unobserved=codes["UNOBSERVABLE"] + codes["WAIT_BOOT"],
    )
    if not _same(
        record,
        dict(
            totals, code="VOICE_PORTS", verified=False, expected=len(signals), rows=rows
        ),
    ):
        return None
    links = {k: sum(row[k] is True for row in rows) for k in ("up", "protocol")}
    return dict(totals, voice_vlans=dict(vlans), **links)


def _clients(plan, steps, take):
    """Check that each client settled alone, or return None for a bad record."""
    phones = {d["name"] for d in plan["devices"] if d["model"] == "7960"}
    behind = {
        far
        for e in plan["links"]
        for near, port, far in ((e["a"], e["pa"], e["b"]), (e["b"], e["pb"], e["a"]))
        if near in phones and port == "PC"
    }

    def timed(row, **fields):
        times = {k: row.get(k) for k in ("sim_ms", "elapsed_ms")}
        return all(_natural(v) and v < 10800000 for v in times.values()) and _same(
            row, dict(fields, verified=False, **times)
        )

    ready = take("network-ready")
    code = ready.get("code")
    valid = timed(ready, code=code) and (
        (code == "NETWORK_QUIET" and ready["sim_ms"] >= 50000)
        or (
            code == "TIMEOUT"
            and 30000 <= ready["sim_ms"] < 50000
            and ready["elapsed_ms"] >= 360000
        )
    )
    counts: Counter[str] = Counter()
    proven = set()
    elapsed = ready["elapsed_ms"] if valid else 0
    for i, a in enumerate(steps):
        if a["kind"] != "set_endpoint_dhcp":
            continue
        row = take(f"client-{i}")
        code, polls = row.get("code"), row.get("polls")
        if code not in ("LEASED", "NO_LEASE", "PENDING") or not _natural(polls):
            valid = False
            continue
        counts[code] += 1
        if code == "LEASED":
            proven.add(a["network"])
        fields = dict(id=a["id"], code=code, polls=polls, held=counts["LEASED"])
        if not (
            timed(row, **fields)
            and polls >= (2 if code == "LEASED" else 1)
            and (code != "LEASED" or row["sim_ms"] >= 500)
            and a["network"] in proven
            and (code != "PENDING" or a["name"] in behind)
        ):
            valid = False
            continue
        elapsed += row["elapsed_ms"]
    return dict(counts, elapsed_ms=elapsed) if valid else None


class _Session:
    def __init__(self, plan, manifest, records, role):
        self.plan = plan
        self.manifest = manifest
        self.data = records
        self.role = role
        self.deploy = role == "deploy"
        self.inputs = {x["file"] for x in manifest["inputs"]}
        self.ios = _ios_actions(plan)
        self.extras = _extras(plan, self.inputs, self.ios)
        self.persist = self.extras.get("startup", []) if self.deploy else []
        self.steps = _steps(plan) if self.deploy else []
        self.aps = {
            d["name"] for d in plan["devices"] if d["model"] == "AccessPoint-PT"
        }
        self.expected = set()
        self.errors = defaultdict(list)
        self.report = {}
        self.readings = {}
        self.supplies = {}
        self.startup = {}
        self.dispatch = {}

    def require(self, key):
        self.expected.add(key)
        if key not in self.data:
            self.errors["missing"].append(key)
        return self.data.get(key, {})

    def check(self, ok, key, category="invalid"):
        if not ok and key in self.data:
            self.errors[category].append(key)

    def identity(self):
        m = self.manifest
        engine = self.require("engine")
        self.session = engine.get("session")
        common = dict(build=m["build"], session=self.session)
        state = engine.get("state")
        stamp = engine.get("heartbeat_ms")
        self.check(
            type(self.session) is str
            and re.fullmatch("[0-9a-f]{32}", self.session)
            and state in ("ready", "stopped")
            and _natural(stamp)
            and _same(
                engine,
                dict(
                    common,
                    v=m["protocol"],
                    module=m["module"],
                    version=m["version"],
                    pt=m["pt"],
                    heartbeat_ms=stamp,
                    state=state,
                    last_seq=0,
                    capabilities=[],
                ),
            ),
            "engine",
        )
        self.report["engine_state"] = (
            state if state in ("ready", "stopped") else "UNKNOWN"
        )
        common.update(role=self.role, trial=m["trial"])
        self.common = common
        issued = self.require("entry").get("issued")
        self.issued = issued if _natural(issued) else 0
        ticket = dict(common, issued=issued)
        self.check(self.issued > 0 and _same(self.data.get("entry"), ticket), "entry")
        self.check(_same(self.require("permit"), ticket), "permit")
        document = self.require("document")
        self.size = document.get("size")
        expected = dict(role=self.role, size=self.size)
        returned = document.get("returned")
        if not self.deploy:
            expected.update(returned=returned)
        self.check(
            _natural(self.size)
            and self.size > 0
            and (returned is None or _natural(returned))
            and _same(document, expected),
            "document",
        )
        self.report["document_bytes"] = self.size if _natural(self.size) else None

    def graph(self):
        graph = self.require("topology")
        result = check_graph(self.plan, graph)
        self.report["topology"] = _summary(result)
        self.check(result["ok"], "topology", "graph")
        rows = graph["devices"] if result["ok"] else []
        self.ports = {
            (d["name"], p.partition("=")[0]): p.partition("=")[2].split("/")[0]
            for d in rows
            for p in d["ports"]
            if "=" in p
        }
        if not self.deploy:
            return
        comparison = compare_graphs(self.plan, self.require("before-save"), graph)
        self.report["before_save"] = _summary(comparison["before"])
        self.report["save_comparison"] = _summary(comparison)
        self.check(comparison["ok"], "before-save", "graph")
        first = self.data.get("before-save", {})
        observed = (
            {d["name"]: d for d in first["devices"]}
            if comparison["before"]["ok"]
            else {}
        )
        for i, d in enumerate(self.plan["devices"]):
            key = f"device-{i}"
            rec = self.require(key)
            actual = observed.get(d["name"], rec)
            kind = {"Printer-PT": 10, "Laptop-PT": 18}.get(
                d["model"], 39 if d["type"] == 27 else d["type"]
            )
            self.check(
                actual.get("type") in (d["type"], kind)
                and type(actual.get("type")) is int
                and all(type(actual.get(f)) in (int, float) for f in ("x", "y"))
                and _same(
                    rec,
                    dict(
                        created=True,
                        plan_type=d["type"],
                        input_type=kind,
                        type=actual["type"],
                        x=actual["x"],
                        y=actual["y"],
                    ),
                ),
                key,
            )

    def discovery(self):
        """Check the one gate and each CDP restart that it allowed."""
        self.restarts = []
        self.restart_rows = 0
        if not self.deploy or "deployment/discovery.js" not in self.inputs:
            return
        rows = self.plan["cdp_refresh"]
        phones = Counter(s["name"] for s in self.plan["voice_signals"])
        gate = self.require("discovery-gate")
        view = gate.get("before")
        ready = _restart_view(view, phones.total())
        code = "READY" if ready else "WITHHELD"
        valid = ready is not None and _same(
            gate, dict(code=code, verified=False, before=view)
        )
        self.check(valid, "discovery-gate")
        self.report["cdp_restart"] = dict(gate=code if valid else None, accepted=0)
        if not valid or not ready:
            return
        self.restart_rows = len(rows)
        for i, row in enumerate(rows):
            key = f"discovery-{i}"
            rec = self.require(key)
            view = rec.get("before")
            sent = _restart_view(view, phones[row["name"]], ("total",))
            valid = sent is not None and _same(
                rec,
                dict(
                    name=row["name"],
                    code="ACCEPTED" if sent else "WITHHELD",
                    accepted=len(row["commands"]) + 1 if sent else 0,
                    verified=False,
                    before=view,
                ),
            )
            self.check(valid, key)
            if valid and sent:
                self.restarts.append(("discovery", i, len(row["commands"]) + 1, False))
        self.report["cdp_restart"]["accepted"] = len(self.restarts)

    def modules(self):
        for i, module in enumerate(self.plan["modules"]):
            if self.deploy:
                key = f"module-{i}"
                self.check(_same(self.require(key), module), key)
            key = f"inspected-{i}"
            item = self.require(key)
            supply = item.get("supply")
            allowed = (
                ("MATCH", "UNOBSERVABLE")
                if module["model"] == "AC-POWER-SUPPLY"
                else (None,)
            )
            valid = supply in allowed and _same(
                item, dict(name=module["name"], slot=module["slot"], supply=supply)
            )
            self.check(valid, key)
            self.supplies[key] = (supply or "SERIAL_PORTS_ONLY") if valid else "UNKNOWN"
        self.report["inspections"] = self.supplies

    def actions(self):
        accepted: Counter[str] = Counter()
        rows = []
        for i, row in enumerate(self.steps):
            key = f"action-{i}"
            rec = self.require(key)
            result = rec.get("result")
            code = result.get("code") if isinstance(result, dict) else None
            status, n = _accepted(row, code, row["name"] in self.aps)
            expected = dict(done=True, code=status, accepted=n, verified=False)
            valid = _same(rec, dict(id=row["id"], result=expected))
            self.check(valid, key, "action_errors")
            if valid:
                accepted[status] += 1
                self.dispatch[row["id"]] = status
            rows.append(("apply", i, max(n, 1), bool(row["commands"])))
        self.report["actions"] = dict(accepted)
        writes = []
        for i, target in enumerate(self.persist):
            key = f"persist-{i}"
            expected = dict(target, result=dict(code="WRITE_ACCEPTED", verified=False))
            valid = _same(self.require(key), expected)
            self.check(valid, key, "persistence_errors")
            if valid:
                writes.append(key)
            rows.append(("persist", i, 1, False))
        self.report["write_memory"] = dict(
            expected=len(self.persist), unverified=writes
        )
        return rows

    def attempts(self, rows):
        late = _phone_cables(self.plan)[0]
        sequence = [
            (k, i, 1, False)
            for k in ("devices", "modules", "links")
            for i in range(len(self.plan[k]))
            if k != "links" or i not in late
        ]
        # Every phone uplink follows the last voice signal and nothing else.
        cut = max(
            (i + 1 for i, a in enumerate(self.steps) if a["kind"] == "voice_signal"),
            default=0,
        )
        cables = [("cables", i, 1, False) for i in sorted(late)]
        # CDP restarts precede the first control action.
        control = next(
            (i for i, a in enumerate(self.steps) if a["phase"] == "control"), len(rows)
        )
        middle = cables + rows[cut:control] + self.restarts + rows[control:]
        sequence = (
            sequence + rows[:cut] + middle + [("save", 0, 1, False)]
            if self.deploy
            else [("entry", 0, 1, False)]
        )
        actual = []
        last = self.issued
        deadline = last + (10800000 if self.plan["profile"] == "full" else 1200000)
        indices = [
            int(m[1])
            for key in self.data
            if (m := re.fullmatch(r"attempt-([1-9][0-9]{0,4})", key))
        ]
        minimum = sum(r[2] for r in sequence)
        for n in range(1, max(minimum, max(indices, default=0)) + 1):
            key = f"attempt-{n}"
            item = self.require(key)
            t = item.get("time")
            valid = (
                item.keys() == {"step", "index", "time"}
                and type(item["step"]) is str
                and _natural(item["index"])
                and _natural(t)
                and self.issued <= t < deadline
                and t >= last - 1000
            )
            self.check(valid, key)
            if valid:
                actual.append(((item["step"], item["index"]), t, key))
                last = t
        self.last_attempt = last
        blocks = [list(group) for _, group in groupby(actual, key=lambda a: a[0])]
        if [a[0][0] for a in blocks] != [r[:2] for r in sequence]:
            self.errors["attempt_order"].append("sequence")
        waits = unmarked = 0
        expected = {r[:2]: r[2:] for r in sequence}
        for block in blocks:
            required, ios = expected.get(block[0][0], (0, False))
            extra = len(block) - required
            # An additional row must be a boot poll with its own marker, and
            # every marker must precede the first command of the same action.
            polls = [
                key
                for (_, index), _, attempt in block
                if (key := "boot-wait-" + attempt.partition("-")[2]) in self.data
                and _same(self.data[key], dict(index=index, code="WAIT_BOOT"))
            ]
            first = ["boot-wait-" + a[2].partition("-")[2] for a in block]
            self.expected.update(polls)
            unmarked += max(0, extra - len(polls))
            if (extra or polls) and not (
                ios
                and 0 < extra <= 1200
                and polls == first[:extra]
                and block[extra][1] - block[0][1] < 180000
                and all(block[i][1] >= block[i - 1][1] for i in range(1, extra + 1))
            ):
                self.errors["attempt_count"].append(block[0][2])
            elif extra:
                waits += extra
        self.report["attempts"] = dict(
            recorded=len(indices),
            minimum=minimum,
            boot_waits=waits,
            unclassified_extra_ios_calls=unmarked,
        )
        return len(indices)

    def _arp_sample(self, i, destination, phase, earliest, latest=None):
        slot = f"{i}-{phase}"
        label = dict(
            index=i,
            phase=phase,
            router="Router3" if i == 0 else "Router4",
            port="FastEthernet0/0.30" if i == 6 else "FastEthernet0/0.10",
            destination=destination,
        )
        intent = f"traffic-arp-intent-{slot}"
        started = _same(self.require(intent), label)
        self.check(started, intent)
        key = f"traffic-arp-{slot}"
        row = self.require(key)
        stamp = row.get("at_ms")
        state = row.get("state")
        expected = dict(label=label, at_ms=stamp, state=state, verified=False)
        # Only the original ARP reader predates failure descriptors.
        legacy = [
            item.get("sha256")
            for item in self.manifest["inputs"]
            if item["file"] == "deployment/traffic-arp.js"
        ] == ["97635b1b1864d949dbae8abaa46cd10b995039fd55e0d574c0c84b7a5ef722cd"]
        if state == "UNREADABLE" and not legacy:
            shape = row.get("shape")
            categories = (
                "CR_ONLY NO_ROWS ROW_LIMIT ECHO SYSLOG HEADER_AGE HEADER_HARDWARE "
                "HEADER BLANK PROMPT INCOMPLETE ROW_WIDTH PROTOCOL ADDRESS "
                "DUPLICATE AGE MAC TYPE INTERFACE GATEWAY_MISSING GATEWAY_AGE "
                "GATEWAY_PARENT GATEWAY_PORT"
            ).split()
            if shape not in categories:
                self.check(False, key)
                return earliest
            expected["shape"] = shape
        valid = (
            started
            and _natural(stamp)
            and earliest <= stamp
            and (latest is None or stamp <= latest)
            and state in ("MATCH", "ABSENT", "CONFLICT", "UNREADABLE")
            and _same(row, expected)
        )
        self.check(valid, key)
        if valid:
            self.report.setdefault("traffic_arp", {})[slot] = state
            if "shape" in expected:
                self.report.setdefault("traffic_arp_shapes", {})[slot] = row["shape"]
            return stamp
        return earliest

    def traffic(self):
        if "traffic-held" in self.data:
            key = "traffic-held"
            valid = _same(
                self.require(key), dict(code="TERMINAL_BLOCKED", verified=False)
            )
            self.check(False, key, "traffic_withheld" if valid else "invalid")
            self.report["traffic"] = dict(
                scope="DEPLOY_ICMP",
                expected=14,
                matched=0,
                code="WITHHELD" if valid else "INVALID",
            )
            return
        pcs = {d["name"] for d in self.plan["devices"] if d["model"] == "PC-PT"}
        targets = []
        for site in ("Router0", "Router3", "Router4"):
            gates = {
                x["address"]
                for x in self.plan["verification"]["l3"]
                if x["name"] == site
                and x["port"] == "FastEthernet0/0.10"
                and x["mask"] == "255.255.255.0"
            }
            targets.append(
                next(
                    x["id"]
                    for x in self.plan["actions"]
                    if x["kind"] == "set_endpoint_dhcp"
                    and x["name"] in pcs
                    and x["port"] == "FastEthernet0"
                    and x["prefix"] == 24
                    and x["gateway"] in gates
                    and x["gateway"].endswith(".1")
                )
            )
        printers = {
            d["name"] for d in self.plan["devices"] if d["model"] == "Printer-PT"
        }
        targets.append(
            next(
                x["id"]
                for x in self.plan["actions"]
                if x["name"] in printers
                and x["kind"] == "set_endpoint_static"
                and x["gateway"] == "172.16.30.1"
                and x["port"] == "FastEthernet0"
            )
        )
        paths = ((0, 1), (1, 0), (0, 2), (2, 0), (1, 2), (2, 1), (2, 3))
        hits = 0
        totals = [0, 0]
        previous_end = 0
        for i, (src, dst) in enumerate(paths * 2):
            block = i // len(paths)
            label = dict(source=targets[src], destination=targets[dst], round=block + 1)
            intent, key = f"traffic-intent-{i}", f"traffic-{i}"
            started = _same(self.require(intent), label)
            row = self.require(key)
            bits = row.get("echoes") if type(row) is dict else None
            valid = isinstance(bits, str) and re.fullmatch("[01]{4}", bits)
            count = bits.count("1") if valid else 0
            code = "ICMP_ECHO" if count == 4 else "ICMP_LOSS"
            times = (
                {k: row.get(k) for k in ("start_ms", "end_ms", "sim_ms")}
                if type(row) is dict
                else {}
            )
            valid = (
                valid
                and all(_natural(t) for t in times.values())
                and previous_end
                <= times["start_ms"]
                <= times["end_ms"]
                < times["start_ms"] + 180000
                and times["sim_ms"] < 45000
            )
            if valid:
                end = times["end_ms"]
                if "deployment/traffic-arp.js" in self.inputs and i in (0, 2, 6):
                    self._arp_sample(
                        i, targets[dst], "before", previous_end, times["start_ms"]
                    )
                    end = self._arp_sample(i, targets[dst], "after", end)
                previous_end = end
            expected = dict(
                label, sent=4, replies=count, echoes=bits, code=code, **times
            )
            self.check(started, intent)
            bound = bool(valid) and _same(row, expected)
            self.check(bound, key)
            if started and bound:
                totals[block] += count
                hits += int(count == 4)
                self.check(count == 4, key, "unexplained_loss")
        self.report["traffic"] = dict(
            scope="DEPLOY_ICMP",
            expected=2 * len(paths),
            matched=hits,
            cold_replies=totals[0],
            warm_replies=totals[1],
        )

    def observations(self):
        assigned = {p: key for key, p in self.ports.items()}
        reserved = {
            a["address"]: (a["name"], a["port"])
            for a in self.plan["verification"]["l3"] + self.plan["actions"]
            if "address" in a
        }
        summary: defaultdict[str, Counter[str]] = defaultdict(Counter)
        for i, a in enumerate(self.plan["actions"]):
            key = f"observed-{i}"
            rec = self.require(key)
            result = rec.get("result")
            if (
                rec.keys() != {"id", "result"}
                or rec["id"] != a["id"]
                or not isinstance(result, dict)
            ):
                self.check(False, key, "observation_errors")
                continue
            code = _reading(a, result, a["name"] in self.aps)
            # The diagnostic runner polls booting devices without journaling a read.
            if code == "WAIT_BOOT" and self.extras:
                code = "INVALID"
            if self.deploy and (self.dispatch.get(a["id"]) == _AP) != (code == _AP):
                code = "INVALID"
            address = None
            if code == "MATCH" and a["kind"] in _ENDPOINTS:
                address = result["address"]
                binding = (a["name"], a["port"])
                if (
                    not _valid_address(a, address)
                    or self.ports.get(binding, address) != address
                    or assigned.get(address, binding) != binding
                    or reserved.get(address, binding) != binding
                ):
                    code = "INVALID"
                else:
                    assigned[address] = binding
            self.check(code not in ("INVALID", "DRIFT"), key, "observation_errors")
            summary[a["kind"]][code] += 1
            self.readings[a["id"]] = (code, address)
        self.report["observations"] = dict(summary)
        self.report["reported_matches"] = sum(c["MATCH"] for c in summary.values())

    def inspect(self):
        counts = {}
        unverified = []
        states: Counter[str] = Counter()
        serial: Counter[str] = Counter()
        rows = matched = 0
        contiguous = True
        for prefix, targets in self.extras.items():
            for i, target in enumerate(targets):
                key = f"{prefix}-{i}"
                rec = self.require(key)
                result = rec.get("result")
                valid = (
                    isinstance(result, dict)
                    and bool(result)
                    and _same(rec, dict(target, result=result))
                )
                if (
                    valid
                    and prefix in ("startup", "interfaces", "rip", "registration")
                    and result.get("code") in ("UNOBSERVABLE", "INCOMPLETE_TABLE")
                ):
                    self.errors["diagnostic_unobservable"].append(key)
                    if prefix == "registration":
                        contiguous = False
                    continue
                if valid and prefix == "interfaces":
                    valid = _interfaces(self.plan, target["name"], result)
                elif valid and prefix == "rip":
                    valid = _rip(self.plan, target["name"], result)
                elif valid and prefix == "registration":
                    valid = _registration(self.plan, target["name"], result)
                    if valid:
                        rows += result["expected"]
                        matched += result["sviMatched"]
                        total = len(self.plan["verification"]["extensions"])
                        network = _network(
                            total,
                            result,
                            rows,
                            matched,
                            self.report.get("registration_network"),
                        )
                        valid = network is not None and (
                            not contiguous or network["compared"] == rows
                        )
                    if valid and contiguous:
                        self.report["registration_network"] = network
                        shared = network["sharedMacs"] or network["sharedAddresses"]
                        self.check(not shared, key, "diagnostic_drift")
                elif valid and prefix == "startup":
                    outcomes = _startup(result, self.ios[target["name"]])
                    valid = outcomes is not None
                    if valid:
                        states.update(outcomes)
                        for row in result["actions"]:
                            self.startup[row["id"]] = row
                        self.check("DRIFT" not in outcomes, key, "diagnostic_drift")
                elif valid and prefix == "serial" and "startup" in self.extras:
                    code = _serial(result)
                    valid = code is not None
                    if valid:
                        serial[code] += 1
                        self.check(code != "LINE_DOWN", key, "diagnostic_drift")
                        self.check(
                            code != "UNOBSERVABLE", key, "diagnostic_unobservable"
                        )
                if prefix == "registration" and not valid:
                    contiguous = False
                self.check(valid, key)
                if valid:
                    unverified.append(key)
            counts[prefix] = len(targets)
        self.report["diagnostics"] = dict(
            expected=counts,
            content_verified=False,
            unverified=unverified,
            startup_states=dict(states),
            serial_states=dict(serial),
        )
        return sum(counts.values())

    def run(self):
        self.identity()
        self.graph()
        self.modules()
        self.discovery()
        if "deployment/settle.js" in self.inputs:
            windows = (
                ("settle-wired", "settle-before", "settle-after")
                if self.deploy
                else ("settle",)
            )
            self.report["settling"] = {}
            for key in windows:
                sample = self.require(key)
                if not (
                    self.restarts
                    and key == "settle-after"
                    and sample.get("code") == "VOICE_MISSING"
                ) and _valid_settle(
                    sample,
                    key == "settle-wired",
                    key in ("settle-before", "settle"),
                    key in ("settle-before", "settle-after"),
                ):
                    self.report["settling"][key] = sample
                else:
                    self.check(False, key)
            ports = _voice_ports(self.plan, self.require("voice-ports"))
            self.report["voice_ports"] = ports
            self.check(ports is not None, "voice-ports")
            if ports:
                self.check(not ports["drift"], "voice-ports", "diagnostic_drift")
                self.check(
                    not ports["unobserved"], "voice-ports", "diagnostic_unobservable"
                )
        if self.deploy and "deployment/clients.js" in self.inputs:
            clients = _clients(self.plan, self.steps, self.require)
            self.report["client_starts"] = clients
            self.check(clients is not None, "network-ready")
        if self.deploy and "deployment/iot.js" in self.inputs:
            self.report["iot"] = audit_iot(self.plan, self.require, self.check)
        if self.deploy and "deployment/traffic.js" in self.inputs:
            self.traffic()
        attempts = self.attempts(self.actions())
        self.observations()
        expected = (
            2 + len(self.plan["modules"]) + len(self.plan["actions"]) + self.inspect()
        )
        if self.deploy:
            expected += (
                sum(len(self.plan[k]) for k in ("devices", "modules", "links"))
                + len(self.steps)
                + len(self.persist)
                + self.restart_rows
            )
        result = self.require("result")
        self.report["expected_completed"] = expected
        self.check(
            _same(
                result,
                dict(
                    self.common,
                    attempts=attempts,
                    bytes=self.size,
                    count=expected,
                    verified=False,
                ),
            ),
            "result",
        )
        for key in (
            "failure",
            "preserving",
            "creation-evidence",
            "after-failure",
            "cancel",
        ):
            if key in self.data:
                self.expected.add(key)
                self.errors["failure_markers"].append(key)
        if "failure" in self.data:
            failure = self.data["failure"]
            self.report["failure"] = {
                k: v
                for k, v in failure.items()
                if (k in ("seq", "position") and _natural(v))
                or (
                    k in ("step", "code")
                    and type(v) is str
                    and re.fullmatch("[A-Za-z0-9_-]{1,61}", v)
                )
            }
        if "after-failure" in self.data:
            self.report["partial"] = _summary(
                check_graph(self.plan, self.data["after-failure"])
            )
        extras = len(self.data.keys() - self.expected - {"panel"})
        if extras:
            self.errors["unexpected_records"].append(extras)
        issues = {
            k
            for group in ("missing", "action_errors", "observation_errors")
            for k in self.errors.get(group, ())
        }
        self.report["affected_ids"] = {
            key: row["id"]
            for prefix, rows in (
                ("action", self.steps),
                ("observed", self.plan["actions"]),
            )
            for i, row in enumerate(rows)
            if (key := f"{prefix}-{i}") in issues
        }
        self.report["errors"] = dict(self.errors)
        return self.report


def _pair(plan, left, right):
    graph = compare_graphs(plan, left.data.get("topology"), right.data.get("topology"))
    changed = [
        i
        for i, a in enumerate(plan["actions"])
        if left.readings.get(a["id"]) != right.readings.get(a["id"])
    ]
    startup_changes = sorted(
        identifier
        for identifier in left.startup.keys() | right.startup.keys()
        if left.startup.get(identifier) != right.startup.get(identifier)
    )
    checks = dict(
        distinct_sessions=left.session != right.session,
        reopen_after_deployment=right.issued >= left.last_attempt,
        same_document_size=left.size == right.size,
        inspection_consistency=left.supplies == right.supplies,
        observation_consistency=not changed,
        startup_consistency=not startup_changes,
        graph_consistency=graph["ok"],
    )
    return dict(
        checks=checks,
        changed_observation_indices=changed,
        changed_startup_ids=startup_changes,
        graph=_summary(graph),
    )


def _faults(session):
    """Name defects that leave a session unable to support any separate evidence.

    Well-formed drift, inconclusive diagnostics and rejected service readings
    are excluded because the dimension that owns each one reports it.
    """
    faults = set()
    for category, keys in session.errors.items():
        for key in keys:
            if category in (
                "graph",
                "diagnostic_drift",
                "diagnostic_unobservable",
                "unexplained_loss",
                "traffic_withheld",
                "iot_partial",
            ):
                continue
            if category == "invalid" and key.partition("-")[0] in _SERVICES:
                continue
            if category == "observation_errors":
                a = session.plan["actions"][int(key.partition("-")[2])]
                code = session.readings.get(a["id"], ("INVALID", None))[0]
                if a["id"] in session.readings and a["kind"] in _ENDPOINTS:
                    ap = a["name"] in session.aps
                    code = _reading(a, session.data[key]["result"], ap)
                if code != "INVALID":
                    continue
            faults.add(category)
    saved = session.report.get("before_save", {}).get("code")
    if saved in ("INVALID", "INCOMPLETE"):
        faults.add("before_save")
    return sorted(faults)


def _service_state(session, prefix, key):
    if key in session.errors.get("missing", ()):
        return "MISSING"
    if key in session.errors.get("diagnostic_unobservable", ()):
        return "UNOBSERVABLE"
    if key in session.errors.get("diagnostic_drift", ()):
        return "DRIFT"
    if key not in session.report["diagnostics"]["unverified"]:
        return "REJECTED"
    if prefix == "serial" and _serial(session.data[key]["result"]) != "LINE_UP":
        return "REJECTED"
    return "OBSERVED"


def _service_evidence(left, right):
    result = {}
    for prefix in _SERVICES:
        sides = [
            Counter(
                _service_state(session, prefix, f"{prefix}-{i}")
                for i in range(len(session.extras.get(prefix, ())))
            )
            for session in (left, right)
        ]
        seen = sides[0] + sides[1]
        result[prefix] = dict(
            code=next((c for c in _SERVICE_CODES if seen[c]), "NOT_EXPECTED"),
            before=dict(sides[0]),
            after=dict(sides[1]),
        )
    return result


def _separate(plan, left, right, checks, consistent):
    """Add independent facts beside the strict verdict without changing it."""
    needed = (
        "distinct_sessions",
        "reopen_after_deployment",
        "same_document_size",
        "inspection_consistency",
    )
    faults = dict(
        deploy=_faults(left),
        reopen=_faults(right),
        pair=[key for key in needed if not checks[key]],
    )
    strict = dict(
        records_consistent=consistent,
        failed_checks=[key for key, passed in checks.items() if not passed],
    )
    withheld = any(faults.values())
    report = dict(
        code="WITHHELD" if withheld else "REPORTED",
        strict=strict,
        faults=faults,
        verified=False,
        calls_verified=False,
        forwarding_verified=False,
    )
    if withheld:
        return report
    readings = tuple(
        {
            (a["name"], a["port"]): session.readings[a["id"]]
            for a in plan["actions"]
            if a["kind"] in _ENDPOINTS
        }
        for session in (left, right)
    )
    graphs = separate_graphs(
        plan, left.data["topology"], right.data["topology"], readings
    )
    return report | graphs | dict(services=_service_evidence(left, right))


def audit(
    profile: str,
    trial: str,
    deploy: dict[str, dict],
    reopen: dict[str, dict] | None = None,
    *,
    traffic: bool = False,
    integrated: bool = False,
) -> dict:
    """Rebuild expected inputs and compare JSON copies. Raise ValueError for bad pins."""
    if integrated and reopen is not None:
        raise ValueError("An integrated trial accepts only original-session evidence")
    manifest = json.loads(
        render(profile, trial, traffic=traffic, integrated=integrated)["manifest.json"]
    )
    plan = compile_plan(ROOT, profile)
    return _audit(plan, manifest, deploy, reopen)


def _peers_matched(plan, startup):
    """Compare all six complete startup rows independently of registration."""
    peers = [a for a in plan["actions"] if a["kind"] == "remote_dial_peer"]
    return len(peers) == 6 and all(
        (row := startup.get(a["id"], {})).get("state") == "MATCH"
        and row["matched"] == row["total"] == 3
        for a in peers
    )


def _voice_ready(session):
    """Require a stable original deployment and complete, independent CME reads."""
    settle = session.report.get("settling", {}).get("settle-after", {})
    network = session.report.get("registration_network", {})
    if (
        not session.deploy
        or _faults(session)
        or not settle.get("stable")
        or settle["duplicate_samples"]
        or network.get("verified") is not True
        or network["confirmed"] != 69
        or len(session.extras.get("registration", ())) != 3
    ):
        return False
    # The in-order, cumulative network was reconstructed only after checking
    # every expected extension, handset identity, SVI and cross-site collision.
    return all(
        row["sviDhcp"] is True
        for i in range(3)
        for row in session.data[f"registration-{i}"]["result"]["rows"]
    )


def _audit(plan, manifest, deploy, reopen=None):
    left = _Session(plan, manifest, deploy, "deploy")
    report = dict(
        profile=plan["profile"],
        build=manifest["build"],
        plan_sha256=manifest["plan_sha256"],
        scope="deploy" if reopen is None else "deploy_and_reopen",
        verified=False,
        mode="offline_records_only",
        deploy=left.run(),
        expected=dict(
            devices=len(plan["devices"]),
            modules=len(plan["modules"]),
            links=len(plan["links"]),
            actions=len(plan["actions"]),
            voice_signals=len(plan["voice_signals"]),
        ),
    )
    if plan["profile"] == "full":
        report["deploy"]["voice_ready"] = _voice_ready(left)
        report["deploy"]["remote_peers_matched"] = not _faults(left) and _peers_matched(
            plan, left.startup
        )
    ok = not left.errors
    if reopen is not None:
        right = _Session(plan, manifest, reopen, "reopen")
        report["reopen"] = right.run()
        report["persistence"] = _pair(plan, left, right)
        ok = ok and not right.errors and all(report["persistence"]["checks"].values())
        report["separate_evidence"] = _separate(
            plan, left, right, report["persistence"]["checks"], ok
        )
    report["records_consistent"] = ok
    return report


def main(argv: list[str] | None = None) -> int:
    """Print a JSON assessment of copied records and return a structural exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--trial", required=True)
    parser.add_argument("--deploy", type=Path, required=True)
    parser.add_argument("--reopen", type=Path)
    parser.add_argument("--integrated", action="store_true")
    parser.add_argument("--traffic", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = audit(
            args.profile,
            args.trial,
            load_records(args.deploy),
            load_records(args.reopen) if args.reopen else None,
            traffic=args.traffic,
            integrated=args.integrated,
        )
    except (ValueError, OSError, RecursionError, OverflowError):
        print(json.dumps(dict(error="INVALID_INPUT", verified=False)))
        return 2
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if report["records_consistent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
