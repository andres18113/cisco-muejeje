"""Replay the redacted full-profile radio journal against the sealed plan."""

import json
from collections import defaultdict
from collections.abc import Callable

_READ_FAILURES = frozenset(
    """
    UNSUPPORTED_RADIO RADIO_DOWN MODE_MISMATCH RADIO_UNREADABLE SSID_UNREADABLE
    PROFILE_MISMATCH UPLINK_DOWN AP_CHANGED FILTER_MISMATCH RECEIVER_COUNT
    FOREIGN_RECEIVER RECEIVER_CHANGED WRONG_AP IP_UNREADABLE OUTSIDE_POOL
    DUPLICATE_IP RESPONSE_CHANGED UNREQUESTED PHASE_TIMEOUT
    """.split()
)


def _natural(value):
    return type(value) is int and 0 <= value < 2**53


def _same(value, expected):
    # Python structural equality accepts booleans in place of counts.
    return json.dumps(value, sort_keys=True) == json.dumps(expected, sort_keys=True)


def _assignment(plan):
    """Independently index a sorted list of APs by the canonical zone name."""
    aps = {}
    zones = defaultdict(list)
    sites = {}
    for action in plan["actions"]:
        if action["kind"] == "configure_dhcp_pool":
            name = action["commands"][1].split()[-1]
            sites[name.split("_")[0]] = action["name"]
    names = sorted(d["name"] for d in plan["devices"] if d["type"] in (7, 27))
    for name in names:
        zone, kind, _ = name.rsplit("-", 2)
        if kind == "AP":
            aps[name] = []
            zones[zone].append(name)
    clients, routers = {}, {router: [] for router in sites.values()}
    offset = defaultdict(int)
    for name in names:
        if name in aps:
            continue
        zone = name.rsplit("-", 2)[0]
        group = zones[zone]
        ap = group[offset[zone] % len(group)]
        offset[zone] += 1
        clients[name] = ap
        aps[ap].append(name)
        site = next(site for site in sites if name.startswith(site + "-"))
        routers[sites[site]].append(name)
    return aps, clients, routers


def _lease_table(table, stations):
    """Check every named row, including a failed comparison."""
    if _same(table, {"code": "NO_LINES"}):
        return False
    if not isinstance(table, dict) or set(table) != {
        "code",
        "rows",
        "odd",
        "foreign",
        "header",
        "total",
    }:
        raise ValueError
    if not all(_natural(table[k]) for k in ("odd", "header", "foreign", "total")):
        raise ValueError
    rows = table["rows"]
    if not isinstance(rows, list) or len(rows) != len(stations) or table["header"] > 2:
        raise ValueError
    count = matched = 0
    for row, name in zip(rows, stations, strict=True):
        if (
            not isinstance(row, dict)
            or set(row) != {"name", "lease"}
            or (row["name"] != name or row["lease"] not in ("NONE", "MATCH", "OTHER"))
        ):
            raise ValueError
        count += row["lease"] != "NONE"
        matched += row["lease"] == "MATCH"
    code = "LEASES" if table["total"] else "EMPTY_TABLE"
    if table["header"] != 2 or table["odd"]:
        code = "PARTIAL"
    if table["code"] != code or table["total"] != count + table["foreign"]:
        raise ValueError
    return code == "LEASES" and matched == len(stations) == table["total"]


class _Partial(Exception):
    """The recorded stop occurs exactly at a permitted boundary."""


def audit_iot(
    plan: dict, require: Callable[[str], dict], check: Callable[..., None]
) -> dict:
    """Check record consistency without awarding service or product verification."""
    end = require("iot-end")
    return _walk(plan, require, check, {} if end is None else end)


class _Interrupted(Exception):
    """End of a pinned prefix. Never evidence of execution or cancellation."""


def interrupted_iot(plan: dict, records: dict[str, dict]) -> dict:
    """Read an exact nonterminal radio prefix or raise ValueError on any gap."""
    remaining = records.copy()
    if not remaining or "iot-end" in remaining:
        raise ValueError("Expected interrupted radio journal")
    label, last = "", {}

    def take(key):
        nonlocal label, last
        if not remaining:
            raise _Interrupted
        label, last = key, remaining.pop(key)
        return last

    def invalid(*args):
        raise ValueError("Invalid radio prefix")

    try:
        _walk(plan, take, invalid, None)
    except _Interrupted:
        status = "PREFIX_ONLY"
        if label.startswith("iot-intent-"):
            status = "EFFECT_UNKNOWN"
        elif label.startswith(("iot-request-", "iot-query-")):
            status = "RESPONSE_UNKNOWN"
        return dict(
            status=status,
            events=len(records),
            last_record=label,
            target=last.get("name") or last.get("router"),
            method=last.get("method"),
            station=last.get("station"),
            expected_ap=last.get("ap"),
            verified=False,
            replay_allowed=False,
        )
    raise ValueError("Unexpected radio tail")


def _valid_scan(sample, target):
    scan = sample["scan"]
    if scan is None:
        return sample["visible"] == "UNKNOWN"
    if not isinstance(scan, dict) or set(scan) != {"count", "aps"}:
        return False
    count, ids = scan["count"], scan["aps"]
    return (
        _natural(count)
        and isinstance(ids, list)
        and len(ids) <= count <= 17
        and all(_natural(i) and 1 <= i <= 17 for i in ids)
        and ids == sorted(set(ids))
        and sample["visible"] == ("YES" if target in ids else "NO")
    )


def _location(row):
    if not isinstance(row, dict) or set(row) != {
        "same",
        "known",
        "shared",
        "apChannel",
        "clientChannel",
    }:
        return False
    known, shared, same = row["known"], row["shared"], row["same"]
    if not _natural(known) or known > 17:
        return False
    if any(
        x is not None and (not _natural(x) or x > 255)
        for x in (row["apChannel"], row["clientChannel"])
    ):
        return False
    if shared is None:
        return same is None
    if not _natural(shared) or shared > known:
        return False
    if same is None:
        return known < 17
    return type(same) is bool and (shared > 0 if same else known > shared)


def _surface(row):
    if not isinstance(row, dict) or set(row) != {
        "device",
        "wire",
        "radio",
        "host",
        "svis",
    }:
        return False
    return (
        all(_natural(row[k]) and row[k] <= 3 for k in ("device", "wire", "radio"))
        and (row["host"] is None or type(row["host"]) is bool)
        and (row["svis"] is None or (_natural(row["svis"]) and row["svis"] <= 4096))
    )


def _prefix(binding, names):
    """Compare only rechecked clients of the affected router, never a final cut."""
    state, table = binding["state"], binding["table"]
    checks = (binding["before"], binding["after"])
    checked = len(names) - 1
    matches = None
    expected = "UNKNOWN"
    if state == "BLOCKED":
        if checks != (None, None) or table is not None:
            raise ValueError
        expected = "BLOCKED"
    elif any(type(value) is not bool for value in checks):
        raise ValueError
    elif table is not None:
        _lease_table(table, names)
        if "rows" in table:
            last = table["rows"][-1]["lease"]
            if last == "MATCH":
                raise ValueError
            if (
                all(checks)
                and not table["foreign"]
                and table["code"] in ("LEASES", "EMPTY_TABLE")
                and all(row["lease"] == "MATCH" for row in table["rows"][:-1])
            ):
                matches = checked
                expected = "ABSENT" if last == "NONE" else "PRESENT"
    if state != expected:
        raise ValueError
    return dict(eligible=checked, matches=matches)


def _radio(row):
    return (
        isinstance(row, dict)
        and set(row) == {"apBand", "apType", "clientBand", "clientType"}
        and all(x is None or (_natural(x) and x <= 255) for x in row.values())
    )


def _valid_sample(sample, index, target, diagnostics, control=False):
    counts = (
        ("index", "distance")
        if control
        else ("index", "distance", "polls", "simMs", "wallMs")
    )
    keys = {*counts, "carrier", "associated", "address", "receiver", "visible"}
    if diagnostics:
        keys.add("location")
    if target is not None:
        keys.add("scan")
    if diagnostics == 2:
        keys.add("radio")
        if control:
            keys.update(
                ("name", "ap", "sameAddress", "sameClientCloset", "sameApCloset")
            )
        else:
            keys.add("controls")
    if not isinstance(sample, dict) or set(sample) != keys:
        return False
    if diagnostics and not _location(sample["location"]):
        return False
    if diagnostics == 2 and not _radio(sample["radio"]):
        return False
    if target is not None and not _valid_scan(sample, target):
        return False
    if not all(_natural(sample[key]) for key in counts):
        return False
    if not control and (
        sample["polls"] < 1 or (sample["simMs"] < 90000 and sample["wallMs"] < 120000)
    ):
        return False
    return (
        sample["index"] == index
        and type(sample["receiver"]) is bool
        and sample["visible"] in ("YES", "NO", "UNKNOWN")
        and (
            (
                sample["carrier"] is False
                and sample["associated"] is None
                and sample["address"] == "UNKNOWN"
            )
            or (
                sample["carrier"] is True
                and type(sample["associated"]) is bool
                and sample["address"] in ("POOL", "LINK_LOCAL", "NONE")
            )
        )
    )


def _controls(sample, prior, clients, aps):
    """Bind the comparison to the two completed requests in the original round."""
    rows = sample["controls"]
    indexes = (5, 7) if len(prior) == 8 else ()
    if not isinstance(rows, list) or len(rows) != len(indexes):
        return False
    for row, index in zip(rows, indexes, strict=True):
        name = prior[index]
        ap = clients[name]
        if _same(row, dict(index=index, name=name, ap=ap, unavailable=True)):
            continue
        if not _valid_sample(row, index, list(aps).index(ap) + 1, 2, control=True):
            return False
        location = row["location"]
        primary = sample["location"]
        both_known = location["shared"] is not None and primary["shared"] is not None
        if (
            row["name"] != name
            or row["ap"] != ap
            or location["known"] != primary["known"]
            or (row["sameClientCloset"] is not None) != both_known
            or (
                row["sameClientCloset"] is True
                and location["shared"] != primary["shared"]
            )
            or (primary["known"] == 17 and row["sameApCloset"] is None)
            or (primary["known"] < 2 and row["sameApCloset"] is not None)
            or type(row["sameAddress"]) is not bool
            or (row["sameAddress"] and row["address"] != "POOL")
            or any(
                row[k] is not None and type(row[k]) is not bool
                for k in ("sameClientCloset", "sameApCloset")
            )
        ):
            return False
    return True


def _walk(plan, require, check, end):
    aps, clients, routers = _assignment(plan)
    key = "iot-end"
    seq = intent = aligned = stable = cuts = corroborated = last = 0

    def expect(condition):
        if not condition:
            raise ValueError

    def take(suffix, *reasons):
        nonlocal key, seq
        key = "iot-end"
        if end is not None and seq + 1 == end["seq"]:
            expect(end["code"] == "PARTIAL")
            reason = end["reason"]
            expect(reason in _READ_FAILURES or reason in reasons)
            raise _Partial
        key = "iot-" + suffix
        seq += 1
        row = require(key)
        expect(isinstance(row, dict) and _natural(row.get("seq")) and row["seq"] == seq)
        return {k: v for k, v in row.items() if k != "seq"}

    def timestamp(value):
        nonlocal last
        expect(_natural(value) and value >= last)
        last = value
        return value

    waiting = None
    rotated = False
    diagnostics = 0
    prior = []

    def replay():
        nonlocal waiting, rotated, diagnostics
        nonlocal intent, aligned, stable, cuts, corroborated, key
        first = take("intent-1")
        rotated = first.get("activation") == "ROTATE_8"
        setup = list(aps)
        if rotated:
            del first["activation"]
            if "diagnostics" in first:
                diagnostics = first.pop("diagnostics")
                expect(_natural(diagnostics) and diagnostics in (1, 2))
            setup = setup[8:] + setup[:8]
        for ap in setup:
            group = aps[ap]
            steps = ["entry"] * len(group) + ["allow", "enable", "label"]
            while steps:
                intent += 1
                row = first if intent == 1 else take(f"intent-{intent}")
                # An empty disabled filter can already be in allow mode.
                if steps[0] == "allow" and row.get("method") == "enable":
                    steps.pop(0)
                method = steps.pop(0)
                n = len(group) - steps.count("entry")
                station = group[n - 1] if method == "entry" else None
                expect(_same(row, dict(name=ap, method=method, station=station)))
                result = take(f"ap-{intent}")
                if diagnostics and method == "label":
                    expect(_surface(result.pop("surface")))
                expect(
                    _same(
                        result,
                        dict(name=ap, method=method, entries=n, aligned=not steps),
                    )
                )
            aligned += 1
        order = list(clients)
        for i in range(len(order)):
            intent += 1
            row = take(f"intent-{intent}", "RESPONSE_TIMEOUT")
            # Legacy traces have no marker. Only a first intent can select
            # rounds, and every station remains bound to its original AP.
            if rotated and i == 0:
                expect(row.get("schedule") == "AP_ROUNDS")
            if i == 0 and row.get("schedule") == "AP_ROUNDS":
                del row["schedule"]
                order.sort(
                    key=lambda name: (aps[clients[name]].index(name), clients[name])
                )
            name = order[i]
            ap = clients[name]
            expect(_same(row, dict(name=name, method="discovery", station=None)))
            request = take(f"request-{i}", "RESPONSE_TIMEOUT")
            start = timestamp(request["at"])
            expect(_same(request, dict(name=name, ap=ap, at=start)))
            waiting = name
            response = take(f"response-{i}", "RESPONSE_TIMEOUT")
            waiting = None
            first = timestamp(response["first"])
            second = timestamp(response["second"])
            expect(500 <= second - first and second - start < 90000)
            expect(_same(response, dict(name=name, ap=ap, first=first, second=second)))
            # The response journal itself can exhaust the handoff window.
            if (
                end is not None
                and seq + 1 == end["seq"]
                and end["reason"] == "RESPONSE_TIMEOUT"
                and end["stable"] == i
            ):
                raise _Partial
            prior.append(name)
            stable += 1
        for i in range(1, 4):
            cut = take(f"cut-{i}", "CUT_TIMEOUT")
            before = last
            at = timestamp(cut["at"])
            expect(at - before >= 500 and _same(cut, dict(at=at, stable=95)))
            cuts += 1
        for i, (router, stations) in enumerate(routers.items()):
            expect(_same(take(f"query-{i}", "TERMINAL_BLOCKED"), dict(router=router)))
            leases = take(
                f"leases-{i}",
                "DUPLICATE_LEASE",
                "IOS_INCOMPLETE",
                "IOS_REJECTED",
                "IOS_HISTORY",
                "IOS_NOT_IDLE",
                "IOS_STATE",
                "IOS_BUSY",
                "IOS_UNAVAILABLE",
            )
            expect(set(leases) == {"router", "result"} and leases["router"] == router)
            if not _lease_table(leases["result"], stations):
                expect(end["reason"] == "LEASE_MISMATCH" and seq + 1 == end["seq"])
                raise _Partial
            corroborated += len(stations)
        if end is None:
            require("iot-end")
        if end["reason"] in _READ_FAILURES:
            raise _Partial

    try:
        expect(end is None or (isinstance(end, dict) and _natural(end.get("seq"))))
        expect((len(aps), len(clients), len(routers)) == (17, 95, 3))
        try:
            if (
                end is not None
                and end["seq"] == 1
                and end["reason"]
                in (
                    "UNREADABLE",
                    "NO_DISCOVERY",
                    "NO_FILTER_API",
                    "AP_PRESET",
                )
            ):
                raise _Partial
            replay()
            code, reason = "CORROBORATED", None
        except _Partial:
            code, reason = "PARTIAL", end["reason"]
        key = "iot-end"
        result = dict(
            code=code,
            reason=reason,
            aligned=aligned,
            stable=stable,
            cuts=cuts,
            corroborated=corroborated,
            verified=False,
        )
        if "pending" in end:
            expect(reason == "RESPONSE_TIMEOUT" and waiting is not None)
            sample = end["pending"]
            target = list(aps).index(clients[waiting]) + 1 if rotated else None
            expect(_valid_sample(sample, stable, target, diagnostics))
            if diagnostics == 2:
                expect(_controls(sample, prior, clients, aps))
            result["pending"] = sample
        expect(_same(end, dict(result, seq=seq + 1)))
        if "pending" in end:
            router = next(r for r, names in routers.items() if waiting in names)
            binding = require("iot-timeout-binding")
            state = binding["state"]
            expect(state in ("BLOCKED", "PRESENT", "ABSENT", "UNKNOWN"))
            if state != "BLOCKED":
                query = require("iot-timeout-query")
                expect(_same(query, dict(router=router, seq=seq + 2)))
            final = seq + (2 if state == "BLOCKED" else 3)
            expected = dict(router=router, state=state, seq=final)
            if diagnostics:
                names = [name for name in prior if name in routers[router]]
                expected.update(
                    {key: binding[key] for key in ("table", "before", "after")}
                )
                result["prefix"] = _prefix(binding, [*names, waiting])
            expect(_same(binding, expected))
            result["binding"] = state
        check(code == "CORROBORATED", key, "iot_partial")
        return result
    except (KeyError, TypeError, ValueError):
        check(False, key)
        return {"code": "INVALID", "verified": False}
