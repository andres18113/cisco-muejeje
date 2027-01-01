"""Check closed record auditing with generated plans and synthetic JSON only."""

import json
from copy import deepcopy

import pytest
from test_closed_evidence import _readback

from scripts.build_closed_agent import PROFILES, ROOT, render
from scripts.closed_audit import _audit, _valid_settle, load_records, main
from scripts.closed_plan import compile_plan

_TRIAL = "f" * 32


@pytest.fixture(scope="module")
def profiles():
    """Build immutable expected inputs for all three profiles."""
    return {
        p: (compile_plan(ROOT, p), json.loads(render(p, _TRIAL)["manifest.json"]))
        for p in PROFILES
    }


def _persistent(manifest):
    return dict(
        manifest, inputs=manifest["inputs"] + [dict(file="deployment/persistence.js")]
    )


def _startup(a):
    total = len(a["commands"]) - a["commands"].count("exit")
    local = a["kind"] == "generate_phone_configuration_files"
    return dict(
        id=a["id"],
        verified=False,
        total=total,
        matched=0 if local else total,
        code="NOT_OBSERVED" if local else "LINES_PRESENT",
        state="UNOBSERVABLE" if local else "MATCH",
        missing=["create_cnf_files"] if local else [],
        different=[],
        ambiguous=[],
    )


def _rip(name):
    remote, left, right = {
        "Router4": (8, 2, 6),
        "Router0": (4, 1, 9),
        "Router3": (0, 10, 5),
    }[name]
    return dict(
        code="RIP_ROUTE",
        scope="RIP_LEARNED_TRANSIT",
        verified=False,
        forwardingVerified=False,
        network=f"10.0.0.{remote}",
        prefix=30,
        paths=[
            dict(
                next_hop=f"10.0.0.{peer}",
                port=f"Serial1/{port}",
                distance=120,
                metric=1,
            )
            for port, peer in enumerate((left, right))
        ],
    )


def _interfaces(plan, name):
    rows = [
        dict(port=x["port"], code="UP_UP", verified=False)
        for x in plan["verification"]["l3"]
        if x["name"] == name
    ]
    return dict(
        code="INTERFACE_STATE",
        scope="INTERFACE_STATE",
        expected=len(rows),
        verified=False,
        forwardingVerified=False,
        rows=rows,
        up=len(rows),
        contradictions=0,
        unobserved=0,
    )


def _registration(plan, name):
    ids = {
        a["phone"]: a["id"]
        for a in plan["actions"]
        if a["kind"] == "bind_phone_to_extension"
    }
    rows = [
        dict(
            id=ids[x["phone"]],
            code="REGISTERED",
            verified=True,
            binding=True,
            sviPresent=True,
            sviMatches=True,
            deviceMatches=None,
            sviDhcp=True,
            deviceDhcp=None,
        )
        for x in plan["verification"]["extensions"]
        if x["name"] == name
    ]
    return dict(
        code="REGISTERED",
        scope="CME_REGISTRATION",
        expected=len(rows),
        verified=True,
        callsVerified=False,
        rows=rows,
        registered=len(rows),
        sviMatched=len(rows),
        unregistered=0,
        contradictions=0,
        unobserved=0,
        network=_network(plan, name),
    )


def _network(plan, name):
    """Summarize every router table up to and including this one."""
    order = list(dict.fromkeys(row["name"] for row in plan["verification"]["l3"]))
    done = order[: order.index(name) + 1]
    rows = plan["verification"]["extensions"]
    seen = sum(x["name"] in done for x in rows)
    return dict(
        scope="CME_AND_VLAN20",
        verified=seen == len(rows),
        callsVerified=False,
        complete=seen == len(rows),
        expected=len(rows),
        compared=seen,
        sharedMacs=0,
        sharedAddresses=0,
        confirmed=seen,
    )


def _view(phones, **values):
    view = dict(phones=phones, vlan20=0, neighbors=0, unread=0, ports=phones)
    view.update(values)
    clean = view["vlan20"] == view["neighbors"] == view["unread"] == 0
    return dict(view, ready=clean and view["ports"] == phones)


def _session(plan, m, role, restart=False):
    deploy = role == "deploy"
    session = ("a" if deploy else "b") * 32
    graph = _readback(plan)
    common = dict(session=session, build=m["build"])
    data = dict(
        engine=dict(
            common,
            module=m["module"],
            version=m["version"],
            pt=m["pt"],
            heartbeat_ms=300000,
            state="stopped",
            v=1,
            capabilities=[],
            last_seq=0,
        ),
        topology=graph,
        document=dict(size=4321, role=role),
    )
    common.update(trial=_TRIAL, role=role)
    tick = 1000 if deploy else 500000
    data["permit"] = dict(common, issued=tick)
    data["entry"] = dict(data["permit"])
    index = 0
    count = 0

    def attempt(step, i):
        nonlocal index
        index += 1
        data[f"attempt-{index}"] = dict(step=step, index=i, time=tick + 10 * index)

    devices = {d["name"]: d for d in graph["devices"]}

    def ap(a):
        return devices[a["name"]]["model"] == "AccessPoint-PT"

    actions = plan["actions"]
    inputs = {x["file"] for x in m["inputs"]}
    persistent = "deployment/persistence.js" in inputs
    uplinks = [i for i, e in enumerate(plan["links"]) if "Switch" in (e["pa"], e["pb"])]
    behind = [e["b"] for e in plan["links"] if e["pa"] == "PC"]
    held = [
        a for a in actions if a["kind"] == "set_endpoint_dhcp" and a["name"] in behind
    ]
    steps = (
        [a for a in actions if a["phase"] != "control" and a not in held]
        + plan["voice_signals"]
        + held
        + [a for a in actions if a["phase"] == "control"]
    )
    ios = [
        d["name"]
        for d in plan["devices"]
        if any(a["commands"] and a["name"] == d["name"] for a in steps)
    ]
    if deploy:
        for i, d in enumerate(plan["devices"]):
            attempt("devices", i)
            row = devices[d["name"]]
            data[f"device-{i}"] = dict(
                created=True,
                plan_type=d["type"],
                input_type=row["type"],
                type=row["type"],
                x=row["x"],
                y=row["y"],
            )
            count += 1
        for i, mod in enumerate(plan["modules"]):
            attempt("modules", i)
            data[f"module-{i}"] = dict(mod)
            count += 1
        for i in range(len(plan["links"])):
            if i not in uplinks:
                attempt("links", i)
            count += 1
        signals = [i for i, a in enumerate(steps) if a["kind"] == "voice_signal"]
        control = next(
            (i for i, a in enumerate(steps) if a["phase"] == "control"), None
        )
        if "deployment/discovery.js" in inputs:
            before = _view(69, **({} if restart else dict(vlan20=69, neighbors=69)))
            data["discovery-gate"] = dict(
                code="READY" if restart else "WITHHELD", verified=False, before=before
            )
        for i, a in enumerate(steps):
            if restart and i == control:
                for k, row in enumerate(plan["cdp_refresh"]):
                    for _ in range(3):
                        attempt("discovery", k)
                    n = sum(s["name"] == row["name"] for s in plan["voice_signals"])
                    data[f"discovery-{k}"] = dict(
                        name=row["name"],
                        code="ACCEPTED",
                        accepted=3,
                        verified=False,
                        before=_view(n, total=2),
                    )
                    count += 1
            code, n = "ACCEPTED", len(a["commands"]) + 1
            if ap(a):
                code, n = "AP_NO_ADDRESS_CHANNEL", 0
            elif a["kind"] == "configure_dial_rule":
                code, n = "LOCAL_DIAL_RULE", 0
            elif a["kind"] == "set_endpoint_static":
                n = 3 + int(bool(a["dns"]))
            for _ in range(max(1, n)):
                attempt("apply", i)
            data[f"action-{i}"] = dict(
                id=a["id"],
                result=dict(done=True, code=code, accepted=n, verified=False),
            )
            count += 1
            if signals and i == signals[-1]:
                for k in uplinks:
                    attempt("cables", k)
        if persistent:
            for i, name in enumerate(ios):
                attempt("persist", i)
                data[f"persist-{i}"] = dict(
                    name=name, result=dict(code="WRITE_ACCEPTED", verified=False)
                )
                count += 1
        data["before-save"] = deepcopy(graph)
        attempt("save", 0)
    else:
        attempt("entry", 0)
        data["document"]["returned"] = None
    count += 2
    for i, mod in enumerate(plan["modules"]):
        data[f"inspected-{i}"] = dict(
            name=mod["name"],
            slot=mod["slot"],
            supply="MATCH" if mod["slot"] == "2/4" else None,
        )
        count += 1
    for i, a in enumerate(actions):
        result = dict(code="UNOBSERVABLE", verified=False)
        if ap(a):
            result.update(code="AP_NO_ADDRESS_CHANNEL")
        elif a["kind"].startswith("set_endpoint"):
            port = next(
                p for p in devices[a["name"]]["ports"] if p.startswith(a["port"] + "=")
            )
            result.update(
                code="MATCH", verified=True, address=port.split("=")[1].split("/")[0]
            )
        elif a["kind"] == "configure_hostname":
            result.update(code="MATCH", verified=True)
        elif a["kind"] == "configure_dial_rule":
            result.update(code="LOCAL_DIAL_RULE")
        elif a["kind"] == "bind_phone_to_extension":
            result.update(code="PHONE_MAC_ONLY")
        data[f"observed-{i}"] = dict(id=a["id"], result=result)
        count += 1
    if persistent or "deployment/inspection.js" in inputs:
        hosts = list(dict.fromkeys(row["name"] for row in plan["verification"]["l3"]))
        for i, serial in enumerate(plan["verification"]["serial"]):
            result = (
                dict(code="LINE_UP", verified=False, up=True, protocol=True, clock=None)
                if persistent
                else dict(code="CONTROLLER", verified=True, role="DTE", clock=None)
            )
            data[f"serial-{i}"] = dict(serial, result=result)
            count += 1
        for i, name in enumerate(hosts):
            data[f"interfaces-{i}"] = dict(name=name, result=_interfaces(plan, name))
            count += 1
            if "deployment/rip.js" in inputs:
                data[f"rip-{i}"] = dict(name=name, result=_rip(name))
                count += 1
            if plan["verification"]["extensions"]:
                data[f"registration-{i}"] = dict(
                    name=name, result=_registration(plan, name)
                )
                count += 1
        for i, name in enumerate(ios):
            rows = [_startup(a) for a in steps if a["name"] == name and a["commands"]]
            prefix = "startup" if persistent else "running"
            result = dict(code=prefix.upper() + "_LINES", verified=False, actions=rows)
            data[f"{prefix}-{i}"] = dict(name=name, result=result)
            count += 1
    data["result"] = dict(
        common, attempts=index, bytes=4321, count=count, verified=False
    )
    if deploy and "deployment/clients.js" in inputs:
        data["network-ready"] = dict(
            code="NETWORK_QUIET", verified=False, sim_ms=50000, elapsed_ms=240000
        )
        started = 0
        for i, a in enumerate(steps):
            if a["kind"] == "set_endpoint_dhcp":
                started += 1
                data[f"client-{i}"] = dict(
                    id=a["id"],
                    code="LEASED",
                    verified=False,
                    sim_ms=500,
                    elapsed_ms=3000,
                    polls=2,
                    held=started,
                )
    if "deployment/settle.js" in inputs:
        for key in (
            ("settle-wired", "settle-before", "settle-after") if deploy else ("settle",)
        ):
            view = dict(
                sim_ms=None,
                svi=69,
                phones_dhcp=69,
                phones_ipv4=69,
                wired_dhcp=107,
                wired_ipv4=107,
                link_local=0,
                duplicates=0,
                unavailable=0,
            )
            if key == "settle-wired":
                view.update(wired_dhcp=105, wired_ipv4=105, svi=0)
                view.update(phones_dhcp=0, phones_ipv4=0)
            data[key] = dict(
                code="OBSERVED",
                samples=1,
                elapsed_ms=0,
                verified=False,
                first=view,
                last=dict(view),
            )
        rows = [
            dict(
                id=a["id"],
                code="MATCH",
                mode=3,
                access=10,
                voice=20,
                up=True,
                protocol=True,
            )
            for a in plan["voice_signals"]
        ]
        data["voice-ports"] = dict(
            code="VOICE_PORTS",
            verified=False,
            expected=69,
            matched=69,
            drift=0,
            unobserved=0,
            rows=rows,
        )
    return data


@pytest.mark.parametrize("role", ["deploy", "reopen"])
def test_voice_port_values_and_totals_must_agree(profiles, role):
    """Report every reading but credit no altered, missing or drifted port."""
    p, m = profiles["full"]

    def audit(change):
        d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
        change(d if role == "deploy" else r)
        report = _audit(p, m, d, r)
        return report["records_consistent"], report[role]

    ok, side = audit(lambda x: None)
    assert ok
    assert side["voice_ports"] == dict(
        matched=69, drift=0, unobserved=0, voice_vlans={"20": 69}, up=69, protocol=69
    )

    def drift(x):
        x["voice-ports"]["rows"][4].update(voice=1, code="DRIFT", protocol=False)
        x["voice-ports"].update(matched=68, drift=1)

    ok, side = audit(drift)
    assert not ok
    assert side["voice_ports"]["voice_vlans"] == {"20": 68, "1": 1}
    assert side["errors"]["diagnostic_drift"] == ["voice-ports"]

    def unread(x):
        x["voice-ports"]["rows"][4].update(voice=None, code="UNOBSERVABLE")
        x["voice-ports"]["rows"][5].update(
            code="WAIT_BOOT", mode=None, access=None, voice=None, up=None, protocol=None
        )
        x["voice-ports"].update(matched=67, unobserved=2)

    ok, side = audit(unread)
    assert not ok
    assert side["errors"]["diagnostic_unobservable"] == ["voice-ports"]

    def field(**values):
        return lambda x: x["voice-ports"]["rows"][4].update(values)

    def unbounded(x):
        drift(x)
        x["voice-ports"]["rows"][4]["voice"] = 70000

    for change in (
        unbounded,
        field(voice=1),
        field(voice=True),
        field(voice="20"),
        field(voice=70000),
        field(up=1),
        field(code="WAIT_BOOT"),
        field(code="UNOBSERVABLE"),
        field(id="other"),
        field(text="private"),
        lambda x: x["voice-ports"]["rows"].pop(),
        lambda x: x["voice-ports"]["rows"].reverse(),
        lambda x: x["voice-ports"].update(verified=True),
        lambda x: x["voice-ports"].update(matched=68),
        lambda x: x["voice-ports"].update(rows=None),
    ):
        ok, side = audit(change)
        assert not ok
        assert "voice-ports" in side["errors"]["invalid"]
        assert side["voice_ports"] is None
    ok, side = audit(lambda x: x.pop("voice-ports"))
    assert not ok
    assert "voice-ports" in side["errors"]["missing"]


def test_cdp_restarts_follow_one_consistent_gate(profiles):
    """Accept a withheld or complete restart but no invented or misplaced one."""
    p, m = profiles["full"]
    r = _session(p, m, "reopen")

    def audit(change=lambda x: None, restart=True):
        d = _session(p, m, "deploy", restart)
        change(d)
        report = _audit(p, m, d, r)
        return report["records_consistent"], report["deploy"]

    ok, side = audit()
    assert ok, side["errors"]
    assert side["cdp_restart"] == dict(gate="READY", accepted=8)
    attempts, completed = (side[k] for k in ("attempts", "expected_completed"))
    ok, side = audit(restart=False)
    assert ok, side["errors"]
    assert side["cdp_restart"] == dict(gate="WITHHELD", accepted=0)
    assert attempts["recorded"] == side["attempts"]["recorded"] + 24
    assert completed == side["expected_completed"] + 8

    def skipped(x):
        """Withhold the last switch, whose one attempt block is then absent."""
        row = x["discovery-7"]
        row.update(code="WITHHELD", accepted=0)
        row["before"].update(vlan20=1, ready=False)

    def without_attempts(x):
        skipped(x)
        keys = [f"attempt-{n}" for n in range(1, attempts["recorded"] + 1)]
        rows = [x.pop(k) for k in keys]
        rows = [a for a in rows if (a["step"], a["index"]) != ("discovery", 7)]
        x.update(zip(keys, rows, strict=False))
        x["result"]["attempts"] = len(rows)

    ok, side = audit(without_attempts)
    assert ok, side["errors"]
    assert side["cdp_restart"] == dict(gate="READY", accepted=7)
    # A journal that still shows the skipped switch contradicts its record.
    ok, side = audit(skipped)
    assert not ok and side["errors"]["attempt_order"]

    def swap(x):
        """Move the first restart after the first control command."""
        n = next(
            k
            for k, v in x.items()
            if isinstance(v, dict) and v.get("step") == "discovery"
        )
        n = int(n.partition("-")[2])
        for k in range(n, n + 24):
            one, two = x[f"attempt-{k}"], x[f"attempt-{k + 1}"]
            for f in ("step", "index"):
                one[f], two[f] = two[f], one[f]

    ok, side = audit(swap)
    assert not ok and side["errors"]["attempt_order"]

    def early(x):
        x["settle-before"], x["settle-after"] = (
            _voiceless_window(),
            _voiceless_window(3),
        )

    # After any restart the final window cannot end early for missing voice.
    ok, side = audit(early)
    assert not ok and side["errors"]["invalid"] == ["settle-after"]

    def gate(**values):
        return lambda x: x["discovery-gate"]["before"].update(values)

    def row(k, **values):
        return lambda x: x[f"discovery-{k}"].update(values)

    def view(k, **values):
        return lambda x: x[f"discovery-{k}"]["before"].update(values)

    for change in (
        gate(vlan20=1),
        gate(neighbors=1),
        gate(unread=1),
        gate(ports=68),
        gate(phones=68),
        gate(ready=False),
        gate(ready=1),
        gate(vlan20=False),
        gate(text="private"),
        lambda x: x["discovery-gate"].update(verified=True),
        lambda x: x["discovery-gate"].update(code="WITHHELD"),
        lambda x: x["discovery-gate"].update(before=None),
        row(0, accepted=2),
        row(0, accepted=True),
        row(0, code="WITHHELD"),
        row(0, name="Switch4"),
        row(0, verified=True),
        row(7, reply="private"),
        view(3, vlan20=1),
        view(3, total=-1),
        view(3, total="2"),
        view(3, phones=69),
    ):
        ok, side = audit(change)
        assert not ok
        assert side["errors"]["invalid"]
    for key in ("discovery-gate", "discovery-0", "discovery-7"):
        ok, side = audit(lambda x, key=key: x.pop(key))
        assert not ok and key in side["errors"]["missing"]
    # Neither an extra record nor the journal may show an unapproved restart.
    ok, side = audit(
        lambda x: x.update({"discovery-0": dict(code="ACCEPTED")}), restart=False
    )
    assert not ok and side["errors"]["unexpected_records"]


def test_address_waits_are_advisory_and_bounded(profiles):
    """No credit for missing, fabricated or unbounded address windows."""
    p, m = profiles["full"]
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    del d["settle-before"]
    d["settle-after"]["verified"] = True
    r["settle"]["samples"] = 37
    report = _audit(p, m, d, r)
    assert "settle-before" in report["deploy"]["errors"]["missing"]
    assert "settle-after" in report["deploy"]["errors"]["invalid"]
    assert "settle" in report["reopen"]["errors"]["invalid"]
    d = _session(p, m, "deploy")
    copy = deepcopy(_session(p, m, "reopen")["settle"])
    for side in ("first", "last"):
        copy[side].update(sim_ms=100, wired_ipv4=0)
    copy.update(samples=18, elapsed_ms=180000, code="TIMEOUT")
    assert _valid_settle(copy, short_window=True)
    assert not _valid_settle(copy)
    assert not _valid_settle(dict(copy, samples=19), short_window=True)
    sample = d["settle-before"]
    for key in ("first", "last"):
        sample[key]["wired_ipv4"] = 0
    sample.update(samples=12, code="TIMEOUT", elapsed_ms=120001)
    assert _audit(p, m, d)["records_consistent"]
    # No observation can start at the deadline if the first clock was absent.
    sample.update(samples=13, elapsed_ms=120000)
    assert not _audit(p, m, d)["records_consistent"]
    sample["last"]["wired_ipv4"] = 107
    sample.update(samples=12, code="OBSERVED")
    assert not _audit(p, m, d)["records_consistent"]
    sample["last"]["wired_ipv4"] = 0
    sample.update(code="TIMEOUT", elapsed_ms=120001)
    # A slow simulator needs 90 simulated seconds or the full real window.
    sample["first"]["sim_ms"], sample["last"]["sim_ms"] = 1000, 37000
    assert not _audit(p, m, d)["records_consistent"]
    sample["last"]["sim_ms"] = 91000
    assert _audit(p, m, d)["records_consistent"]
    sample["last"]["sim_ms"] = 37000
    sample.update(samples=19, elapsed_ms=180000)
    assert not _audit(p, m, d)["records_consistent"]
    sample.update(samples=18, elapsed_ms=180000)
    assert _audit(p, m, d)["records_consistent"]
    sample = d["settle-after"] = deepcopy(sample)
    assert not _audit(p, m, d)["records_consistent"]
    sample.update(samples=30, elapsed_ms=300000)
    assert _audit(p, m, d)["records_consistent"]
    sample["last"]["wired_ipv4"] = True
    assert not _audit(p, m, d)["records_consistent"]


@pytest.mark.parametrize("profile", PROFILES)
def test_complete_copies_and_missing_observations(profiles, profile):
    """Do not confuse a full journal with service or shutdown verification."""
    p, m = profiles[profile]
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    report = _audit(p, m, d, r)
    assert report["records_consistent"], report
    assert report["verified"] is False
    assert report["reopen"]["attempts"]["recorded"] == 1
    if profile == "hardware":
        assert report["deploy"]["expected_completed"] == 20
        assert report["deploy"]["attempts"]["recorded"] == 17
        assert report["reopen"]["expected_completed"] == 4
        r["inspected-1"]["supply"] = "UNOBSERVABLE"
        assert not _audit(p, m, d, r)["records_consistent"]
    else:
        if profile == "full":
            assert report["deploy"]["actions"] == dict(
                ACCEPTED=870, AP_NO_ADDRESS_CHANNEL=17, LOCAL_DIAL_RULE=3
            )
            assert report["reopen"]["reported_matches"] == 133
        del r["observed-0"]
        assert "observed-0" in _audit(p, m, d, r)["reopen"]["errors"]["missing"]


@pytest.mark.parametrize(
    "file,field,value",
    [
        ("permit", "issued", 1001),
        ("entry", "role", "reopen"),
        ("engine", "build", "a" * 64),
        ("engine", "last_seq", False),
        ("document", "size", True),
        ("result", "verified", 0),
        ("result", "count", 19),
        ("result", "attempts", 16),
        ("result", "bytes", 123),
        ("attempt-1", "index", False),
        ("attempt-14", "index", 12),
        ("attempt-17", "step", "entry"),
        ("attempt-1", "time", 500),
        ("device-1", "type", 45),
        ("device-1", "input_type", True),
        ("inspected-0", "slot", "1/2"),
        ("module-0", "model", "other"),
    ],
)
def test_mismatched_records(profiles, file, field, value):
    """Reject mismatched identities, booleans, indices and receipts."""
    p, m = profiles["hardware"]
    d = _session(p, m, "deploy")
    d[file][field] = value
    assert not _audit(p, m, d)["records_consistent"]


def test_failure_and_missing_graph(profiles):
    """Preservation and incomplete records cannot qualify as deployment."""
    p, m = profiles["hardware"]
    d = _session(p, m, "deploy")
    d.update(
        failure=dict(code="ADD_COUNT_MISMATCH", step="devices", position=8, seq=9),
        preserving=dict(step="devices", index=8),
    )
    d["after-failure"] = d.pop("topology")
    del d["attempt-3"], d["device-1"], d["result"]
    d["untrusted-private-record"] = {}
    report = _audit(p, m, d)
    assert not report["records_consistent"]
    assert "untrusted" not in json.dumps(report)
    assert report["deploy"]["failure"]["position"] == 8
    assert set(report["deploy"]["errors"]["missing"]) == {
        "attempt-3",
        "topology",
        "result",
        "device-1",
    }


def test_persistence_and_isolation(profiles):
    """Detect changed coordinates and reusing a session with valid role fields."""
    p, m = profiles["hardware"]
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    for k in ("engine", "permit", "entry", "result"):
        r[k]["session"] = d[k]["session"]
    r["topology"]["devices"][2]["x"] += 1
    report = _audit(p, m, d, r)
    assert not report["records_consistent"]
    assert not report["persistence"]["checks"]["distinct_sessions"]
    assert report["persistence"]["graph"]["differences"] == {"coordinates": 1}


def test_voice_signal_order_and_dhcp(profiles):
    """Detect a displaced signal, forged ID and duplicate lease."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    d["action-598"], d["action-599"] = d["action-599"], d["action-598"]
    d["observed-1"]["id"] = "other"
    i, j = [i for i, a in enumerate(p["actions"]) if a["kind"] == "set_endpoint_dhcp"][
        :2
    ]
    d[f"observed-{j}"]["result"]["address"] = d[f"observed-{i}"]["result"]["address"]
    report = _audit(p, m, d)
    assert not report["records_consistent"]
    assert report["deploy"]["errors"]["action_errors"] == ["action-598", "action-599"]
    assert report["deploy"]["errors"]["observation_errors"] == [
        "observed-1",
        f"observed-{j}",
    ]


def test_phone_cables_follow_every_voice_signal_once(profiles):
    """Reject an early, missing, repeated or misplaced phone cable or client."""
    p, m = profiles["full"]
    base = _session(p, m, "deploy")
    assert _audit(p, m, base)["records_consistent"]
    total = base["result"]["attempts"]
    steps = [base[f"attempt-{n}"]["step"] for n in range(1, total + 1)]
    first, last = steps.index("cables"), total - 1 - steps[::-1].index("cables")
    assert last - first == 68 and steps.count("links") == 150
    signals = [
        i
        for i in range(890)
        if base[f"action-{i}"]["id"].endswith("/voice")
        and base[f"action-{i}"]["result"]["accepted"] == 6
    ]
    assert len(signals) == 69
    assert base[f"attempt-{first}"]["index"] == signals[-1]
    held = [base[f"attempt-{last + n}"]["index"] for n in (2, 3)]
    assert held == [signals[-1] + 1, signals[-1] + 2]

    def moved(source, target):
        d = deepcopy(base)
        rows = [d[f"attempt-{n}"] for n in range(1, total + 1)]
        times = [row["time"] for row in rows]
        rows.insert(target, rows.pop(source))
        for n, (row, time) in enumerate(zip(rows, times, strict=True), 1):
            d[f"attempt-{n}"] = dict(row, time=time)
        return d

    early = moved(first, first - 1)
    before_all = moved(first, steps.index("apply"))
    client_first = moved(last + 1, first)
    renamed = deepcopy(base)
    renamed[f"attempt-{first + 1}"]["step"] = "links"
    for d in (early, before_all, client_first, renamed):
        report = _audit(p, m, d)["deploy"]
        assert report["errors"]["attempt_order"] == ["sequence"]
    repeated = deepcopy(base)
    repeated[f"attempt-{first + 2}"]["index"] = base[f"attempt-{first + 1}"]["index"]
    assert not _audit(p, m, repeated)["records_consistent"]
    window = deepcopy(base)
    for key in ("first", "last"):
        window["settle-wired"][key].update(wired_dhcp=107, wired_ipv4=107)
    assert "settle-wired" in _audit(p, m, window)["deploy"]["errors"]["invalid"]


def test_each_client_settles_before_the_next(profiles):
    """Require one bounded record per start and a proven path per network."""
    p, m = profiles["full"]
    base = _session(p, m, "deploy")
    report = _audit(p, m, base)
    assert report["records_consistent"]
    total = 240000 + 107 * 3000
    assert report["deploy"]["client_starts"] == dict(LEASED=107, elapsed_ms=total)
    keys = [k for k in base if k.startswith("client-")]
    assert len(keys) == 107

    def coded(*changes):
        d, held = deepcopy(base), 0
        for n, code in changes:
            d[keys[n]]["code"] = code
        for k in keys:
            held += d[k]["code"] == "LEASED"
            d[k]["held"] = held
        return _audit(p, m, d)

    assert coded((5, "NO_LEASE"), (105, "PENDING"), (106, "PENDING"))["deploy"][
        "client_starts"
    ] == dict(LEASED=104, NO_LEASE=1, PENDING=2, elapsed_ms=total)
    for change in ((0, "NO_LEASE"), (5, "PENDING"), (104, "PENDING"), (5, "OTHER")):
        assert not coded(change)["records_consistent"]
    slow = deepcopy(base)
    slow["network-ready"].update(code="TIMEOUT", sim_ms=30000, elapsed_ms=360000)
    assert _audit(p, m, slow)["records_consistent"]
    for key, change in (
        (keys[5], dict(sim_ms=499)),
        (keys[5], dict(sim_ms=None)),
        (keys[5], dict(elapsed_ms=10800000)),
        (keys[5], dict(held=107)),
        (keys[5], dict(id="other")),
        (keys[5], dict(verified=True)),
        (keys[5], dict(polls=1)),
        (keys[5], dict(address="10.0.0.1")),
        ("network-ready", dict(sim_ms=49999)),
        ("network-ready", dict(code="TIMEOUT", elapsed_ms=360000)),
        ("network-ready", dict(code="TIMEOUT", sim_ms=29999, elapsed_ms=360000)),
        ("network-ready", dict(code="TIMEOUT", sim_ms=30000, elapsed_ms=359999)),
        ("network-ready", dict(readings=241)),
    ):
        d = deepcopy(base)
        d[key].update(change)
        side = _audit(p, m, d)["deploy"]
        assert side["client_starts"] is None
        assert "network-ready" in side["errors"]["invalid"]
    for key in (keys[5], "network-ready"):
        d = deepcopy(base)
        del d[key]
        assert key in _audit(p, m, d)["deploy"]["errors"]["missing"]


def _voiceless_window(first=1):
    """Build a late window ended by samples first to first + 3."""
    view = dict(
        sim_ms=None,
        svi=0,
        phones_dhcp=0,
        phones_ipv4=0,
        wired_dhcp=107,
        wired_ipv4=107,
        link_local=0,
        duplicates=0,
        unavailable=69,
    )
    rows = [
        dict(sample=n, elapsed_ms=10000 * (n - 1), view=dict(view))
        for n in range(first, first + 4)
    ]
    return dict(
        code="VOICE_MISSING",
        verified=False,
        elapsed_ms=rows[-1]["elapsed_ms"],
        samples=first + 3,
        first=dict(view, wired_ipv4=106) if first > 1 else dict(view),
        last=dict(view),
        missing=rows,
    )


def test_missing_voice_ends_only_late_windows(profiles):
    """Accept the distinct status after deployment windows, and nowhere else."""
    p, m = profiles["full"]
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    d["settle-before"], d["settle-after"] = _voiceless_window(), _voiceless_window(3)
    report = _audit(p, m, d, r)
    assert report["records_consistent"], report
    assert report["verified"] is False
    for key in ("settle-before", "settle-after"):
        assert report["deploy"]["settling"][key]["code"] == "VOICE_MISSING"
    early = deepcopy(d)
    early["settle-wired"] = _voiceless_window()
    errors = _audit(p, m, early, r)["deploy"]["errors"]
    assert errors["invalid"] == ["settle-wired"]
    r["settle"] = _voiceless_window()
    errors = _audit(p, m, d, r)["reopen"]["errors"]
    assert errors["invalid"] == ["settle"]
    assert not _valid_settle(_voiceless_window(), True, late=True)
    assert not _valid_settle(_voiceless_window())


@pytest.mark.parametrize("position", range(4))
def test_each_closing_sample_is_checked(position):
    """Reject one changed closing sample while first and last still agree."""

    def valid(row):
        return _valid_settle(row, short_window=True, late=True)

    for first in (1, 2, 3):
        base = _voiceless_window(first)
        assert valid(base)
        views = [
            {key: value}
            for key, value in (
                ("svi", 1),
                ("svi", False),
                ("phones_dhcp", 1),
                ("phones_ipv4", 1),
                ("wired_dhcp", 106),
                ("wired_ipv4", 106),
                ("link_local", 1),
                ("duplicates", 2),
                ("unavailable", 68),
                ("unavailable", 70),
                ("sim_ms", -1),
                ("extra", 0),
            )
        ]
        for change in views:
            bad = deepcopy(base)
            bad["missing"][position]["view"].update(change)
            assert not valid(bad), change
            # A forged summary cannot hide the changed sample either.
            if position == 3:
                bad["last"] = deepcopy(bad["missing"][3]["view"])
                assert not valid(bad), change
            if position == 0 and first == 1:
                bad["first"] = deepcopy(bad["missing"][0]["view"])
                assert not valid(bad), change
        entry = base["missing"][position]
        for change in (
            dict(sample=entry["sample"] + 1),
            dict(sample=float(entry["sample"])),
            dict(elapsed_ms=entry["elapsed_ms"] - 1),
            dict(elapsed_ms=None),
            dict(view=None),
            dict(extra=0),
        ):
            bad = deepcopy(base)
            bad["missing"][position].update(change)
            assert not valid(bad), change
        bad = deepcopy(base)
        del bad["missing"][position]
        assert not valid(bad)
        bad = deepcopy(base)
        bad["missing"].append(bad["missing"][position])
        assert not valid(bad)


def test_missing_voice_envelope():
    """Bind the closing samples to the window totals, status and time limit."""

    def valid(row, short=True):
        return _valid_settle(row, short_window=short, late=True)

    base = _voiceless_window(3)
    for change in (
        dict(code="OBSERVED"),
        dict(code="TIMEOUT"),
        dict(verified=True),
        dict(samples=5),
        dict(samples=7),
        dict(elapsed_ms=50001),
        dict(missing={}),
        dict(last=dict(base["last"], sim_ms=5)),
    ):
        assert not valid(dict(base, **change)), change
    assert not valid({k: v for k, v in base.items() if k != "missing"})
    # The window would have ended one sample earlier.
    early = _voiceless_window(2)
    assert valid(early)
    assert not valid(dict(early, first=early["last"]))
    # Four samples must start with the window.
    late = _voiceless_window()
    late["elapsed_ms"] += 5
    for row in late["missing"]:
        row["elapsed_ms"] += 5
    assert not valid(late)
    # Gaps can be longer than ten seconds, but never shorter.
    gap = _voiceless_window()
    for row, at in zip(gap["missing"], (0, 10400, 20800, 31200), strict=True):
        row["elapsed_ms"] = at
    gap["elapsed_ms"] = 31200
    assert valid(gap)
    gap["missing"][1]["elapsed_ms"] = 10801
    assert not valid(gap)
    # Three samples cannot stand in for four, whatever their times say.
    short = _voiceless_window()
    del short["missing"][3]
    short["missing"][2]["elapsed_ms"] = 30000
    assert not valid(short)
    # A closing sample cannot start at or after the limit of its window.
    for clock, stop in ((None, 120000), (0, 180000)):
        for at in (stop - 1, stop):
            slow = _voiceless_window()
            for view in (slow["first"], slow["missing"][0]["view"]):
                view["sim_ms"] = clock
            slow["missing"][2]["view"]["sim_ms"] = clock
            slow["elapsed_ms"] = slow["missing"][3]["elapsed_ms"] = at
            assert valid(slow) is (at < stop)
    # Without a clock no sample can start after two minutes. With one, each
    # window keeps its own limit.
    assert valid(_voiceless_window(9))
    last = _voiceless_window(10)
    assert not valid(last)
    last["first"]["sim_ms"] = 0
    assert not valid(last)
    last["missing"][2]["view"]["sim_ms"] = 90000
    assert not valid(last)
    last["missing"][2]["view"]["sim_ms"] = 89999
    assert valid(last)
    last = _voiceless_window(16)
    last["first"]["sim_ms"] = 0
    for entry in last["missing"][:-1]:
        entry["view"]["sim_ms"] = 89999
    assert not valid(last)
    assert valid(last, short=False)


def test_early_window_bounds():
    """Exclude both clients behind phones from both early samples."""
    view = dict(
        sim_ms=None,
        svi=69,
        phones_dhcp=69,
        phones_ipv4=69,
        wired_dhcp=104,
        wired_ipv4=104,
        link_local=0,
        duplicates=0,
        unavailable=0,
    )
    row = dict(
        code="TIMEOUT",
        verified=False,
        elapsed_ms=120000,
        samples=12,
        first=view,
        last=view,
    )
    assert _valid_settle(row, True)
    for key in ("first", "last"):
        for change in (
            dict(wired_dhcp=106),
            dict(wired_ipv4=106),
            dict(unavailable=175),
            dict(link_local=175),
            dict(duplicates=2),
        ):
            bad = dict(row, **{key: dict(view, **change)})
            assert not _valid_settle(bad, True)
            assert _valid_settle(bad, False)


def test_diagnostic_envelopes(profiles):
    """Count each additional query without awarding credit for its result."""
    p, m = profiles["routing-core"]
    m = dict(m, inputs=[dict(file="deployment/inspection.js")])
    d = _session(p, m, "deploy")
    report = _audit(p, m, d)
    assert report["records_consistent"]
    diag = report["deploy"]["diagnostics"]
    assert diag["content_verified"] is False
    assert diag["expected"] == dict(serial=6, interfaces=3, registration=0, running=3)
    assert len(diag["unverified"]) == 12
    d["serial-2"]["port"] = "Serial1/3"
    del d["interfaces-1"]
    d["registration-1"] = {}
    errors = _audit(p, m, d)["deploy"]["errors"]
    assert errors["invalid"] == ["serial-2"]
    assert errors["missing"] == ["interfaces-1"]
    assert errors["unexpected_records"] == [1]


def test_cli_and_duplicate_fields(profiles, tmp_path, capsys):
    """Read plain JSON without modifying records, fail closed on ambiguous keys."""
    p, m = profiles["hardware"]
    files = _session(p, m, "deploy")
    for stem, obj in files.items():
        (tmp_path / f"{stem}.json").write_text(json.dumps(obj))
    args = ["--profile", "hardware", "--trial", _TRIAL, "--deploy", str(tmp_path)]
    assert main(args) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["scope"] == "deploy" and output["verified"] is False
    assert load_records(tmp_path) == files
    (tmp_path / "entry.json").write_text('{"a":1,"a":2}')
    assert main(args) == 2


def test_incomplete_hardware_and_fractional_positions(profiles, tmp_path):
    """Account for trailing missing attempts and allow native coordinate fractions."""
    p, m = profiles["hardware"]
    d = _session(p, m, "deploy")
    for row in (
        d["device-0"],
        d["before-save"]["devices"][0],
        d["topology"]["devices"][0],
    ):
        row["x"] += 0.5
    for stem, record in d.items():
        (tmp_path / f"{stem}.json").write_text(json.dumps(record))
    assert _audit(p, m, load_records(tmp_path))["records_consistent"]
    del d["attempt-17"], d["permit"], d["entry"]
    errors = _audit(p, m, d)["deploy"]["errors"]
    assert set(errors["missing"]) == {"attempt-17", "permit", "entry"}


def _boot_polls(d, step, index, polls, skip=0):
    """Insert marked boot polls ahead of one command and renumber the journal."""
    total = d["result"]["attempts"]
    at = skip + next(
        n
        for n in range(1, total + 1)
        if (d[f"attempt-{n}"]["step"], d[f"attempt-{n}"]["index"]) == (step, index)
    )
    for n in reversed(range(at, total + 1)):
        d[f"attempt-{n + polls}"] = dict(
            d[f"attempt-{n}"], time=d[f"attempt-{n}"]["time"] + 400 * polls
        )
        if mark := d.pop(f"boot-wait-{n}", None):
            d[f"boot-wait-{n + polls}"] = mark
    start = d[f"attempt-{at + polls}"]["time"] - 400 * polls
    for k in range(polls):
        d[f"attempt-{at + k}"] = dict(step=step, index=index, time=start + 400 * k)
        d[f"boot-wait-{at + k}"] = dict(index=index, code="WAIT_BOOT")
    d["result"]["attempts"] += polls
    return at


def test_boot_attempts_are_not_additional_credit(profiles):
    """Count marked boot polls apart from commands and reject unmarked attempts."""
    p, m = profiles["routing-core"]

    def audit(change=lambda d, n: None, **where):
        d = _session(p, m, "deploy")
        where = dict(dict(step="apply", index=0, polls=3), **where)
        change(d, _boot_polls(d, **where))
        report = _audit(p, m, d)
        return report["records_consistent"], report["deploy"]

    d = _session(p, m, "deploy")
    second = next(
        i for i, a in enumerate(p["actions"]) if a["name"] != p["actions"][0]["name"]
    )
    for index in (0, second):
        _boot_polls(d, "apply", index, 2)
    report = _audit(p, m, d)
    assert report["records_consistent"], report["deploy"]["errors"]
    attempts = report["deploy"]["attempts"]
    assert (attempts["boot_waits"], attempts["unclassified_extra_ios_calls"]) == (4, 0)
    assert attempts["recorded"] == attempts["minimum"] + 4

    # A missing marker leaves an ambiguous attempt, whichever poll lost it.
    for k in range(3):
        ok, side = audit(lambda d, n, k=k: d.pop(f"boot-wait-{n + k}"))
        assert not ok and side["errors"]["attempt_count"]
        assert side["attempts"]["unclassified_extra_ios_calls"] == 1
        assert side["attempts"]["boot_waits"] == 0
    for change in (
        lambda d, n: d[f"boot-wait-{n}"].update(index=1),
        lambda d, n: d[f"boot-wait-{n}"].update(code="NEXT"),
        lambda d, n: d[f"boot-wait-{n}"].update(text="private"),
        # The first real command cannot also be a poll.
        lambda d, n: d.update({f"boot-wait-{n + 3}": dict(d[f"boot-wait-{n}"])}),
        lambda d, n: d.update({"boot-wait-1": dict(index=0, code="WAIT_BOOT")}),
        lambda d, n: d.update({"boot-wait-99999": dict(index=0, code="WAIT_BOOT")}),
        lambda d, n: d[f"attempt-{n + 3}"].update(time=d[f"attempt-{n}"]["time"] - 1),
    ):
        assert not audit(change)[0]
    # A poll between two commands, or on a step that never waits, is refused.
    assert not audit(skip=1)[0]
    assert not audit(step="persist")[0]
    assert not audit(step="save", polls=1)[0]
    assert not audit(polls=500)[0]

    d = _session(p, m, "deploy")
    d["observed-0"]["result"] = dict(code="DRIFT", verified=False)
    d["action-1"]["result"]["done"] = False
    report = _audit(p, m, d)
    assert not report["records_consistent"]
    assert report["deploy"]["affected_ids"] == {
        "observed-0": p["actions"][0]["id"],
        "action-1": p["actions"][1]["id"],
    }


def test_restart_boot_waits_and_traffic_share_one_journal(profiles):
    """Accept all three together, but never a boot poll inside a CDP restart."""
    p, _ = profiles["full"]
    m = json.loads(render("full", _TRIAL, traffic=True)["manifest.json"])
    d = _session(p, m, "deploy", restart=True)
    _boot_polls(d, "apply", 0, 5)
    side = _audit(p, m, d)["deploy"]
    # Only the traffic receipts are absent from this session.
    assert set(side["errors"]) == {"missing"}
    assert len(side["errors"]["missing"]) == 28
    assert all(k.startswith("traffic-") for k in side["errors"]["missing"])
    assert side["cdp_restart"] == dict(gate="READY", accepted=8)
    assert side["attempts"]["boot_waits"] == 5
    _boot_polls(d, "discovery", 2, 1)
    assert "attempt_count" in _audit(p, m, d)["deploy"]["errors"]


@pytest.mark.parametrize(
    ("profile", "hosts", "completed", "readbacks"),
    [("routing-core", 3, 74, 41), ("full", 18, 2309, 862)],
)
def test_persistence_receipts_and_reopen(
    profiles, profile, hosts, completed, readbacks
):
    """Bind a single save attempt per IOS host and both startup readbacks."""
    p, manifest = profiles[profile]
    m = _persistent(manifest)
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    report = _audit(p, m, d, r)
    assert report["records_consistent"], report
    assert report["deploy"]["expected_completed"] == completed
    assert report["reopen"]["expected_completed"] == readbacks
    assert report["reopen"]["write_memory"]["expected"] == 0
    assert report["reopen"]["attempts"]["recorded"] == 1
    assert len(report["deploy"]["write_memory"]["unverified"]) == hosts
    for role in ("deploy", "reopen"):
        diag = report[role]["diagnostics"]
        assert diag["expected"]["startup"] == hosts
        assert "running" not in diag["expected"]
        assert diag["serial_states"] == {"LINE_UP": 6}
        assert diag["startup_states"] == (
            {"MATCH": 21} if hosts == 3 else {"MATCH": 752, "UNOBSERVABLE": 3}
        )
    if profile == "full":
        key = next(
            k
            for k, rec in r.items()
            if k.startswith("startup-")
            and any(a["id"].endswith("/voice") for a in rec["result"]["actions"])
        )
        rows = r[key]["result"]["actions"]
        rows[:] = [a for a in rows if not a["id"].endswith("/voice")]
        assert _audit(p, m, d, r)["reopen"]["errors"]["invalid"] == [key]


def test_persistence_omissions_and_wrong_targets(profiles):
    """Keep missing files, invalid claims and unverified receipts disjoint."""
    p, m = profiles["routing-core"]
    m = _persistent(m)
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    d["persist-0"]["result"]["verified"] = True
    d["persist-1"]["name"] = d["persist-0"]["name"]
    del d["persist-2"]
    d["attempt-" + str(d["result"]["attempts"] - 1)]["index"] = 0
    r["persist-0"] = d["persist-0"]
    r["startup-0"]["result"]["actions"].reverse()
    r["startup-1"]["name"] = r["startup-0"]["name"]
    r["running-2"] = r.pop("startup-2")
    report = _audit(p, m, d, r)
    assert not report["records_consistent"]
    errors = report["deploy"]["errors"]
    assert errors["missing"] == ["persist-2"]
    assert errors["persistence_errors"] == ["persist-0", "persist-1"]
    assert errors["attempt_order"]
    assert not report["deploy"]["write_memory"]["unverified"]
    assert report["reopen"]["errors"] == dict(
        invalid=["startup-0", "startup-1"],
        missing=["startup-2"],
        unexpected_records=[2],
    )


def test_serial_state_and_startup_drift(profiles):
    """Expose line-down and startup mismatches without crediting missing facts."""
    p, m = profiles["routing-core"]
    m = _persistent(m)
    d = _session(p, m, "deploy")
    d["serial-0"]["result"] = dict(code="UNOBSERVABLE", verified=False)
    d["serial-1"]["result"].update(code="LINE_DOWN", protocol=False, clock=64000)
    d["serial-2"]["result"]["clock"] = True
    d["serial-3"]["result"]["up"] = False
    d["startup-0"]["result"]["actions"][0].update(state="DRIFT", different=["hostname"])
    d["startup-1"]["result"]["actions"][0].update(total=True)
    report = _audit(p, m, d)["deploy"]
    assert report["errors"]["diagnostic_drift"] == ["serial-1", "startup-0"]
    assert report["errors"]["invalid"] == ["serial-2", "serial-3", "startup-1"]
    assert report["diagnostics"]["serial_states"] == dict(
        LINE_UP=2, LINE_DOWN=1, UNOBSERVABLE=1
    )


def test_nonterminal_observation_and_file_result_shape(profiles):
    """Require the role-specific document fields and terminal observations."""
    p, m = profiles["routing-core"]
    m = _persistent(m)
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    d["document"]["returned"] = None
    del r["document"]["returned"]
    r["observed-0"]["result"] = dict(code="WAIT_BOOT", verified=False)
    report = _audit(p, m, d, r)
    assert not report["records_consistent"]
    assert report["deploy"]["errors"] == dict(invalid=["document"])
    assert report["reopen"]["errors"] == dict(
        invalid=["document"], observation_errors=["observed-0"]
    )


def test_lost_startup_lines_on_reopening(profiles):
    """A consistent individual journal can still disagree across the two copies."""
    p, m = profiles["routing-core"]
    m = _persistent(m)
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    row = r["startup-0"]["result"]["actions"][0]
    row.update(
        state="UNOBSERVABLE", matched=0, code="NOT_OBSERVED", missing=["hostname"]
    )
    report = _audit(p, m, d, r)
    assert not report["records_consistent"]
    assert not report["reopen"]["errors"]
    assert report["persistence"]["changed_startup_ids"] == [row["id"]]


def test_incomplete_diagnostics_are_not_success(profiles):
    """A normal result record cannot grant credit for omitted or blocked evidence."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    for prefix, reason in [
        ("startup", "STARTUP_VECTOR"),
        ("interfaces", "TERMINAL_REPLY"),
        ("registration", "TERMINAL_BLOCKED"),
    ]:
        result = dict(code="UNOBSERVABLE", verified=False, reason=reason)
        if prefix == "startup":
            result["shape"] = {
                "operation": "STARTUP",
                "stage": "VECTOR",
                "form": "STRING",
            }
        d[f"{prefix}-0"]["result"] = result
    d["interfaces-1"]["result"].update(code="INCOMPLETE_TABLE", unobserved=1)
    del d["registration-1"]
    report = _audit(p, m, d)
    assert not report["records_consistent"]
    errors = report["deploy"]["errors"]
    assert set(errors["diagnostic_unobservable"]) == {
        "startup-0",
        "interfaces-0",
        "interfaces-1",
        "registration-0",
    }
    assert errors["missing"] == ["registration-1"]
    assert "result" not in errors.get("invalid", [])


def test_terminal_summary_needs_each_planned_row(profiles):
    """Reject counters at odds with their rows, even with matching summary codes."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    d["interfaces-0"]["result"]["rows"].pop()
    d["interfaces-1"]["result"]["rows"][0]["code"] = "UNOBSERVABLE"
    d["interfaces-2"]["result"] = {"placeholder": 1}
    d["registration-0"]["result"]["rows"].reverse()
    d["registration-1"]["result"]["rows"][0]["binding"] = 1
    d["registration-2"]["result"]["rows"][0]["deviceMatches"] = False
    report = _audit(p, m, d)
    assert not report["records_consistent"]
    assert set(report["deploy"]["errors"]["invalid"]) == {
        f"{prefix}-{i}" for prefix in ("interfaces", "registration") for i in range(3)
    }


def test_terminal_readings_still_allow_absent_phone_getters(profiles):
    """Missing optional endpoint getters carry no device-side proof."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    result = d["registration-0"]["result"]
    result["rows"][0].update(sviPresent=False, sviMatches=None, sviDhcp=None)
    result["sviMatched"] -= 1
    for i in range(3):
        d[f"registration-{i}"]["result"]["network"]["confirmed"] -= 1
    d["registration-2"]["result"]["network"]["verified"] = False
    report = _audit(p, m, d)
    assert report["records_consistent"]
    network = report["deploy"]["registration_network"]
    assert (network["confirmed"], network["verified"]) == (68, False)


@pytest.mark.parametrize("field", ["sharedMacs", "sharedAddresses"])
def test_values_shared_across_routers_are_drift(profiles, field):
    """Three valid tables that repeat a value cannot support the whole network."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    assert _audit(p, m, d)["deploy"]["registration_network"]["verified"] is True
    network = d["registration-2"]["result"]["network"]
    network.update({field: 2, "confirmed": 67, "verified": False})
    report = _audit(p, m, d)
    assert not report["records_consistent"]
    assert report["deploy"]["errors"] == {"diagnostic_drift": ["registration-2"]}
    assert report["deploy"]["registration_network"][field] == 2


@pytest.mark.parametrize(
    "change",
    [
        dict(confirmed=68, verified=False),
        dict(sharedMacs=2),
        dict(sharedMacs=1, confirmed=68, verified=False),
        dict(sharedMacs=70, confirmed=0, verified=False),
        dict(verified=False),
        dict(verified=1),
        dict(complete=False),
        dict(compared=68, confirmed=68, complete=False, verified=False),
        dict(expected=68),
        dict(callsVerified=True),
        dict(confirmed="69"),
        dict(scope="CALLS"),
        dict(mac="0200.0000.0001"),
        None,
    ],
)
def test_network_summary_must_agree_with_its_tables(profiles, change):
    """Reject a missing, malformed or overstated summary across routers."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    result = d["registration-2"]["result"]
    if change is None:
        del result["network"]
    else:
        result["network"].update(change)
    report = _audit(p, m, d)
    assert report["deploy"]["errors"]["invalid"] == ["registration-2"]
    assert report["deploy"]["registration_network"]["complete"] is False


def test_network_summary_cannot_outrun_vlan20_matches(profiles):
    """Reject a full confirmation when one phone has no Vlan20 reading."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    result = d["registration-0"]["result"]
    result["rows"][0].update(sviPresent=False, sviMatches=None, sviDhcp=None)
    result["sviMatched"] -= 1
    errors = _audit(p, m, d)["deploy"]["errors"]
    assert errors["invalid"] == [f"registration-{i}" for i in range(3)]
    # A shared value explains a lower count, never a higher one.
    result = d["registration-2"]["result"]
    for row in result["rows"][:2]:
        row.update(sviPresent=False, sviMatches=None, sviDhcp=None)
    result["sviMatched"] -= 2
    result["network"].update(sharedMacs=2, confirmed=67, verified=False)
    assert "registration-2" in _audit(p, m, d)["deploy"]["errors"]["invalid"]
    result["network"].update(confirmed=66)
    assert "registration-2" not in _audit(p, m, d)["deploy"]["errors"]["invalid"]


@pytest.mark.parametrize("role", ["deploy", "reopen"])
@pytest.mark.parametrize(
    "problem",
    ["absent", "binding", "skipped", "overcount", "lost_macs", "lost_addresses"],
)
def test_registration_requires_the_entire_ordered_prefix(profiles, role, problem):
    """Withhold the global claim across a missing or contradictory router table."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    b = _session(p, m, "reopen") if role == "reopen" else None
    subject = b or d
    result = subject["registration-0"]["result"]
    if problem == "absent":
        del subject["registration-0"]
    elif problem == "binding":
        result["rows"][0]["binding"] = False
    elif problem == "skipped":
        result["code"] = "INCOMPLETE_TABLE"
    elif problem == "overcount":
        result["network"].update(
            compared=69, confirmed=69, complete=True, verified=True
        )
    else:
        middle = subject["registration-1"]["result"]["network"]
        field = "sharedMacs" if problem == "lost_macs" else "sharedAddresses"
        middle.update({field: 2, "confirmed": middle["compared"] - 2})
    report = _audit(p, m, d, b)
    network = report[role].get("registration_network", {})
    assert network.get("verified") is not True
    assert network.get("complete") is not True
    assert not report["records_consistent"]


def test_rip_evidence_validates_remote_network_and_paths(profiles):
    """A single peer suffices, but never infer forwarding or tolerate impossible paths."""
    p, m = profiles["routing-core"]
    d = _session(p, m, "deploy")
    r = _session(p, m, "reopen")
    d["rip-0"]["result"]["paths"].pop()
    r["rip-1"]["result"]["paths"].pop(0)
    report = _audit(p, m, d, r)
    assert report["records_consistent"], report
    assert report["deploy"]["diagnostics"]["expected"]["rip"] == 3
    assert "rip-2" in report["reopen"]["diagnostics"]["unverified"]
    d["rip-0"]["result"]["network"] = "10.0.0.4"
    d["rip-1"]["result"]["paths"][0]["next_hop"] = "10.0.0.9"
    d["rip-2"]["result"]["paths"][0]["metric"] = True
    r["rip-0"]["result"]["paths"] *= 2
    r["rip-1"]["result"]["forwardingVerified"] = True
    r["rip-2"]["result"]["paths"].reverse()
    report = _audit(p, m, d, r)
    assert not report["records_consistent"]
    for role in ("deploy", "reopen"):
        assert report[role]["errors"]["invalid"] == ["rip-0", "rip-1", "rip-2"]


def test_rip_missing_and_blocked_readings(profiles):
    """Preserve the distinction between an absent receipt and an inconclusive read."""
    p, m = profiles["routing-core"]
    d = _session(p, m, "deploy")
    del d["rip-0"]
    d["rip-1"]["result"] = dict(
        code="UNOBSERVABLE", reason="TERMINAL_BLOCKED", verified=False
    )
    d["rip-2"]["result"]["raw"] = "private"
    report = _audit(p, m, d)
    assert not report["records_consistent"]
    errors = report["deploy"]["errors"]
    assert errors["missing"] == ["rip-0"]
    assert errors["diagnostic_unobservable"] == ["rip-1"]
    assert errors["invalid"] == ["rip-2"]
    assert "private" not in json.dumps(report)


def _lease(records, plan, index, address):
    """Change one endpoint in both the topology and its own reading."""
    a = plan["actions"][index]
    row = next(d for d in records["topology"]["devices"] if d["name"] == a["name"])
    i = next(i for i, p in enumerate(row["ports"]) if p.startswith(a["port"]))
    row["ports"][i] = a["port"] + (f"={address}/{a['mask']}" if address else "")
    records[f"observed-{index}"]["result"]["address"] = address or "0.0.0.0"


def _native(plan, manifest):
    """Build a complete pair with the changes a reopened copy may show."""
    m = _persistent(manifest)
    d, r = _session(plan, m, "deploy"), _session(plan, m, "reopen")
    models = {row["name"]: row["model"] for row in plan["devices"]}
    kinds = {
        frozenset(((e["a"], e["pa"]), (e["b"], e["pb"]))): e["type"]
        for e in plan["links"]
    }
    gateways = {
        row["name"]: row["address"].rpartition(".")[0]
        for row in plan["verification"]["l3"]
        if row["port"].endswith("0/0.20")
    }
    phones = {
        x["phone"]: f"{gateways[x['name']]}.{i + 20}"
        for i, x in enumerate(plan["verification"]["extensions"])
    }
    for records in (d, r):
        graph = records["topology"]
        graph["devices"].pop()
        for row in graph["devices"]:
            ports = row["ports"]
            if row["model"] == "AccessPoint-PT":
                row["ports"] = [p.partition("=")[0] for p in ports]
            elif row["name"] in phones:
                ports[ports.index("Vlan20")] += f"={phones[row['name']]}/255.255.255.0"
        for e in graph["links"]:
            if e["device_b"]:
                ends = ((e["device_a"], e["port_a"]), (e["device_b"], e["port_b"]))
                e["type"] = kinds[frozenset(ends)]
    for offset, records in enumerate((d, r)):
        cameras = [x for x in records["topology"]["devices"] if x["model"] == "Webcam"]
        for i, row in enumerate(cameras, 1):
            label = f"Wireless0=169.254.{offset}.{i}/255.255.0.0"
            row["ports"][row["ports"].index("Wireless0")] = label
    d["before-save"] = deepcopy(d["topology"])
    radios = {e["device_a"] for e in r["topology"]["links"] if e["device_b"] is None}
    assert len(radios) == 112
    for row in r["topology"]["devices"]:
        if row["name"] in radios:
            row["x"] -= 1
        elif row["name"] not in models:
            row["x"] -= 1
            row["y"] -= 15
    return m, d, r


def _dhcp(plan):
    return [
        i for i, a in enumerate(plan["actions"]) if a["kind"] == "set_endpoint_dhcp"
    ]


def test_reopened_copy_separates_facts_from_strict_persistence(profiles):
    """Movement and new valid leases fail strictly but stay independently visible."""
    p, manifest = profiles["full"]
    m, d, r = _native(p, manifest)
    first = _dhcp(p)[0]
    old = d[f"observed-{first}"]["result"]["address"]
    _lease(r, p, first, old.rpartition(".")[0] + ".200")
    report = _audit(p, m, d, r)
    assert report["records_consistent"] is report["verified"] is False
    assert not report["deploy"]["errors"] and not report["reopen"]["errors"]
    separate = report["separate_evidence"]
    assert separate["code"] == "REPORTED"
    assert separate["strict"] == dict(
        records_consistent=False,
        failed_checks=["observation_consistency", "graph_consistency"],
    )
    assert separate["structure"]["code"] == "MATCH"
    assert not any(separate["structure"]["differences"].values())
    counts = separate["structure"]["after"]["counts"]
    assert [counts[k] for k in ("devices", "cables", "antennas", "pdus")] == [
        314,
        219,
        112,
        4,
    ]
    assert separate["placement"] == dict(
        code="DRIFT",
        devices=dict(compared=314, changed=112, max_abs_dx=1, max_abs_dy=0),
        pdus=dict(compared=4, changed=4, max_abs_dx=1, max_abs_dy=15),
    )
    addresses = separate["addresses"]
    assert addresses["configured"] == dict(
        code="VALID", before={"VALID": 23}, after={"VALID": 23}, compared=23, changed=0
    )
    assert addresses["wired_leases"] == dict(
        code="VALID",
        before={"VALID": 107},
        after={"VALID": 107},
        compared=107,
        changed=1,
    )
    assert addresses["phone_leases"]["before"] == {"VALID": 69}
    assert addresses["access_points"]["code"] == "NO_CHANNEL"
    assert addresses["untargeted"]["code"] == "NOT_ASSESSED"
    assert addresses["untargeted"]["after"]["link_local"] == 26
    assert {v["code"] for v in separate["services"].values()} == {"OBSERVED"}
    for key in ("verified", "calls_verified", "forwarding_verified"):
        assert separate[key] is False
    text = json.dumps(separate)
    assert "VERIFIED" not in text and "172." not in text and "169.254" not in text
    assert not any(row["name"] in text for row in p["devices"])


@pytest.mark.parametrize("role", ["deploy", "reopen", "both"])
@pytest.mark.parametrize(
    "address,code",
    [
        (None, "MISSING"),
        ("169.254.9.9", "LINK_LOCAL"),
        ("192.0.2.5", "INVALID"),
        ("gateway", "INVALID"),
        ("twin", "DUPLICATE"),
    ],
)
def test_bad_lease_in_either_session_is_never_valid(profiles, role, address, code):
    """Two equally bad sessions are not evidence and neither is a baseline."""
    p, manifest = profiles["full"]
    m, d, r = _native(p, manifest)
    i, j = _dhcp(p)[:2]
    if address == "gateway":
        address = p["actions"][i]["gateway"]
    elif address == "twin":
        address = d[f"observed-{j}"]["result"]["address"]
    for name, records in (("deploy", d), ("reopen", r)):
        if role not in (name, "both"):
            continue
        _lease(records, p, i, address)
        records[f"observed-{i}"]["result"].update(code="DRIFT", verified=False)
    d["before-save"] = deepcopy(d["topology"])
    report = _audit(p, m, d, r)
    separate = report["separate_evidence"]
    assert not report["records_consistent"]
    if address == p["actions"][i]["gateway"]:
        code = "DUPLICATE"
    assert separate["addresses"]["wired_leases"]["code"] == code
    assert separate["structure"]["code"] == "MATCH"


def test_lease_needs_its_own_endpoint_reading(profiles):
    """A plausible topology address cannot stand in for mode, gateway and DNS."""
    p, manifest = profiles["full"]
    m, d, r = _native(p, manifest)
    i = _dhcp(p)[0]
    r[f"observed-{i}"]["result"].update(code="DRIFT", verified=False)
    leases = _audit(p, m, d, r)["separate_evidence"]["addresses"]["wired_leases"]
    assert leases["code"] == "UNCONFIRMED"
    assert leases["after"] == {"VALID": 106, "UNCONFIRMED": 1}
    phone = next(
        row
        for row in r["topology"]["devices"]
        if row["name"] == p["verification"]["extensions"][0]["phone"]
    )
    phone["ports"] = [q.partition("=")[0] for q in phone["ports"]]
    addresses = _audit(p, m, d, r)["separate_evidence"]["addresses"]
    assert addresses["phone_leases"]["code"] == "MISSING"


@pytest.mark.parametrize(
    "fault,code",
    [
        ("type", "DRIFT"),
        ("both_types", "DRIFT"),
        ("untyped", "INCOMPLETE"),
        ("antennas", "INCOMPLETE"),
        ("role", "DRIFT"),
        ("pdu", "DRIFT"),
        ("svi", "DRIFT"),
        ("device", "INCOMPLETE"),
        ("malformed", "INVALID"),
    ],
)
def test_structure_does_not_hide_incomplete_or_changed_facts(profiles, fault, code):
    """Optional facts tolerated by one snapshot check are required here."""
    p, manifest = profiles["full"]
    m, d, r = _native(p, manifest)
    graph = r["topology"]
    if fault in ("type", "both_types"):
        graph["links"][0]["type"] += 1
        if fault == "both_types":
            d["topology"]["links"][0]["type"] += 1
    elif fault == "untyped":
        for records in (d, r):
            del records["topology"]["links"][0]["type"]
    elif fault == "antennas":
        for records in (d, r):
            links = records["topology"]["links"]
            links[:] = [e for e in links if e["device_b"]]
    elif fault == "role":
        next(x for x in graph["devices"] if x["model"] == "Printer-PT")["type"] = 8
    elif fault == "pdu":
        next(x for x in graph["devices"] if x["name"] == "PDU0")["name"] = "PDU9"
    elif fault == "svi":
        phone = next(x for x in graph["devices"] if x["model"] == "7960")
        phone["ports"] = [q for q in phone["ports"] if not q.startswith("Vlan20")]
    elif fault == "device":
        gone = next(x for x in graph["devices"] if x["model"] == "Webcam")
        graph["devices"].remove(gone)
        graph["links"][:] = [
            e
            for e in graph["links"]
            if gone["name"] not in (e["device_a"], e["device_b"])
        ]
    else:
        graph["devices"][0]["ports"] = None
    d["before-save"] = deepcopy(d["topology"])
    report = _audit(p, m, d, r)
    assert not report["records_consistent"]
    separate = report["separate_evidence"]
    assert separate["structure"]["code"] == code
    if fault == "malformed":
        assert separate["addresses"] == dict(code="INVALID")
        assert separate["placement"]["code"] == "INVALID"


def test_services_are_reported_without_affecting_other_dimensions(profiles):
    """Failed, absent, blocked and malformed service readings gain no credit."""
    p, manifest = profiles["full"]
    m, d, r = _native(p, manifest)
    d["serial-0"]["result"].update(code="LINE_DOWN", up=False)
    d["interfaces-0"]["result"] = dict(
        code="UNOBSERVABLE", verified=False, reason="TERMINAL_BLOCKED"
    )
    r["rip-1"]["result"]["raw"] = "private"
    r["registration-0"]["result"]["rows"][0]["code"] = "UNREGISTERED"
    separate = _audit(p, m, d, r)["separate_evidence"]
    services = separate["services"]
    assert {k: v["code"] for k, v in services.items()} == dict(
        serial="DRIFT",
        interfaces="UNOBSERVABLE",
        rip="REJECTED",
        registration="REJECTED",
    )
    assert services["registration"]["before"] == {"OBSERVED": 3}
    assert services["registration"]["after"] == {"OBSERVED": 2, "REJECTED": 1}
    assert separate["structure"]["code"] == "MATCH"
    assert separate["addresses"]["wired_leases"]["code"] == "VALID"
    assert "private" not in json.dumps(separate)


@pytest.mark.parametrize(
    "fault,where",
    [
        ("missing_record", "reopen"),
        ("missing_lease_record", "reopen"),
        ("malformed_reading", "reopen"),
        ("wrong_id", "deploy"),
        ("swapped_roles", "deploy"),
        ("same_session", "pair"),
        ("earlier", "pair"),
        ("size", "pair"),
        ("failure", "reopen"),
        ("unexpected", "deploy"),
        ("before_save", "deploy"),
        ("write", "deploy"),
        ("verified", "reopen"),
    ],
)
def test_defective_records_withhold_every_separate_fact(profiles, fault, where):
    """No dimension survives an incomplete, forged or misbound pair of sessions."""
    p, manifest = profiles["full"]
    m, d, r = _native(p, manifest)
    i = _dhcp(p)[0]
    if fault == "missing_record":
        del r["result"]
    elif fault == "missing_lease_record":
        del r[f"observed-{i}"]
    elif fault == "malformed_reading":
        r[f"observed-{i}"]["result"]["verified"] = 1
    elif fault == "wrong_id":
        d[f"observed-{i}"]["id"] = "other"
    elif fault == "swapped_roles":
        d, r = r, d
    elif fault == "same_session":
        for key in ("engine", "permit", "entry", "result"):
            r[key]["session"] = d[key]["session"]
    elif fault == "earlier":
        for key in ("permit", "entry"):
            r[key]["issued"] = 1500
        r["attempt-1"]["time"] = 1510
    elif fault == "size":
        r["document"]["size"] = r["result"]["bytes"] = 4322
    elif fault == "failure":
        r["failure"] = dict(code="LOST_WORKSPACE", step="inspect", position=1, seq=1)
    elif fault == "unexpected":
        d["extra"] = {}
    elif fault == "before_save":
        d["before-save"] = dict(devices=[], links=[])
    elif fault == "write":
        d["persist-0"]["result"]["code"] = "OTHER"
    else:
        r["result"]["verified"] = True
    report = _audit(p, m, d, r)
    separate = report["separate_evidence"]
    assert not report["records_consistent"]
    assert separate["code"] == "WITHHELD" and separate["faults"][where]
    assert separate["verified"] is False
    assert not {"structure", "placement", "addresses", "services"} & separate.keys()


@pytest.mark.parametrize("profile", PROFILES)
def test_separate_evidence_is_additive(profiles, profile):
    """It needs two sessions and never alters the strict parts of the report."""
    p, m = profiles[profile]
    d, r = _session(p, m, "deploy"), _session(p, m, "reopen")
    assert "separate_evidence" not in _audit(p, m, d)
    report = _audit(p, m, d, r)
    assert report["records_consistent"] and report["verified"] is False
    separate = report["separate_evidence"]
    assert separate["strict"] == dict(records_consistent=True, failed_checks=[])
    # This older fixture supplies no cable types, so it earns no structural match.
    expected = "MATCH" if profile == "hardware" else "INCOMPLETE"
    assert separate["structure"]["code"] == expected


def test_simulated_pc_traffic_is_bound_to_deploy_only(profiles):
    """Require all six fresh directed measurements and refuse copied receipts."""
    plan, _ = profiles["full"]
    manifest = json.loads(render("full", _TRIAL, traffic=True)["manifest.json"])
    deploy = _session(plan, manifest, "deploy")
    reopen = _session(plan, manifest, "reopen")
    assert not _audit(plan, manifest, deploy, reopen)["records_consistent"]
    pcs = {d["name"] for d in plan["devices"] if d["model"] == "PC-PT"}
    endpoints = []
    for name in ("Router0", "Router3", "Router4"):
        gates = {x["address"] for x in plan["verification"]["l3"] if x["name"] == name}
        endpoints.append(
            next(
                x["id"]
                for x in plan["actions"]
                if x["kind"] == "set_endpoint_dhcp"
                and x["name"] in pcs
                and x["gateway"] in gates
            )
        )
    assert len(set(endpoints)) == 3
    endpoints.append(
        next(a["id"] for a in plan["actions"] if a.get("address") == "172.16.30.5")
    )
    paths = ((0, 1), (1, 0), (0, 2), (2, 0), (1, 2), (2, 1), (2, 3))
    for i, (src, dst) in enumerate(paths * 2):
        label = dict(
            source=endpoints[src], destination=endpoints[dst], round=i // 7 + 1
        )
        deploy[f"traffic-intent-{i}"] = label
        deploy[f"traffic-{i}"] = dict(
            label,
            code="ICMP_ECHO",
            sent=4,
            replies=4,
            echoes="1111",
            start_ms=1000 * i,
            end_ms=1000 * i + 400,
            sim_ms=100,
        )
    report = _audit(plan, manifest, deploy, reopen)
    assert report["records_consistent"]
    assert report["deploy"]["traffic"]["matched"] == 14
    assert "traffic" not in report["reopen"]
    reopen["traffic-0"] = deploy["traffic-0"]
    assert not _audit(plan, manifest, deploy, reopen)["records_consistent"]
    del reopen["traffic-0"]
    for change in (
        dict(replies=3),
        dict(destination=endpoints[0]),
        dict(sent=True),
        dict(round=2),
        dict(echoes="0111"),
        dict(end_ms=2000),
        dict(sim_ms=45000),
    ):
        saved = deploy["traffic-0"]
        deploy["traffic-0"] = dict(saved, **change)
        assert not _audit(plan, manifest, deploy, reopen)["records_consistent"]
        deploy["traffic-0"] = saved

    # This control is mandatory only for a manifest that contains its code.
    manifest["inputs"].append(dict(file="deployment/traffic-arp.js"))
    assert not _audit(plan, manifest, deploy, reopen)["records_consistent"]
    for i in (0, 2, 6):
        for phase in ("before", "after"):
            slot = f"{i}-{phase}"
            label = dict(
                router="Router3" if i == 0 else "Router4",
                port="FastEthernet0/0.30" if i == 6 else "FastEthernet0/0.10",
                destination=endpoints[paths[i][1]],
                index=i,
                phase=phase,
            )
            deploy[f"traffic-arp-intent-{slot}"] = label
            deploy[f"traffic-arp-{slot}"] = dict(
                label=label,
                at_ms=i * 1000 + (450 if phase == "after" else 0),
                state="MATCH" if phase == "after" else "ABSENT",
                verified=False,
            )
    assert _audit(plan, manifest, deploy, reopen)["records_consistent"]
    key = "traffic-arp-2-before"
    saved = deploy[key]
    for change in (
        dict(state="EXPLAINED"),
        dict(label=dict(saved["label"], router="Router0")),
        dict(at_ms=True),
        dict(at_ms=2001),
        dict(at_ms=1000),
        dict(verified=True),
    ):
        deploy[key] = dict(saved, **change)
        assert not _audit(plan, manifest, deploy, reopen)["records_consistent"]
    deploy[key] = saved
    # The previous integrated source emitted no descriptor. A new source must.
    arp_input = manifest["inputs"][-1]
    arp_input["sha256"] = (
        "97635b1b1864d949dbae8abaa46cd10b995039fd55e0d574c0c84b7a5ef722cd"
    )
    deploy[key] = dict(saved, state="UNREADABLE")
    assert _audit(plan, manifest, deploy, reopen)["records_consistent"]
    deploy[key]["shape"] = "GATEWAY_PARENT"
    assert not _audit(plan, manifest, deploy, reopen)["records_consistent"]
    arp_input["sha256"] = "a" * 64
    report = _audit(plan, manifest, deploy, reopen)
    assert report["records_consistent"]
    assert report["deploy"]["traffic_arp"]["2-before"] == "UNREADABLE"
    assert report["deploy"]["traffic_arp_shapes"] == {"2-before": "GATEWAY_PARENT"}
    for change in (
        dict(state="UNREADABLE"),
        dict(state="UNREADABLE", shape="unknown raw text"),
        dict(state="UNREADABLE", shape=True),
        dict(state="UNREADABLE", shape="ECHO", raw="text"),
        dict(state="MATCH", shape="ECHO"),
    ):
        deploy[key] = dict(saved, **change)
        assert not _audit(plan, manifest, deploy, reopen)["records_consistent"]
    deploy[key] = dict(saved, state="UNREADABLE", shape="ECHO")
    deploy["traffic-0"].update(replies=3, code="ICMP_LOSS", echoes="0111")
    result = _audit(plan, manifest, deploy, reopen)
    assert not result["records_consistent"]
    assert result["deploy"]["traffic"]["cold_replies"] == 27
    assert result["deploy"]["traffic"]["warm_replies"] == 28


def test_voice_readiness_needs_two_fresh_cuts_and_independent_handsets(profiles):
    """Registration totals cannot substitute for consistent handset observations."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")

    def ready():
        return _audit(p, m, d)["deploy"]["voice_ready"]

    assert not ready()
    window = d["settle-after"]
    window["first"]["sim_ms"] = 100
    window["last"]["sim_ms"] = 600
    window.update(
        samples=2,
        elapsed_ms=10000,
        duplicate_samples=0,
        stable=dict(prior=dict(window["first"]), elapsed_ms=0, matched=176),
    )
    assert ready()
    for field, value in (
        ("matched", 175),
        ("matched", True),
        ("elapsed_ms", 1),
        ("prior", dict(window["first"], sim_ms=101)),
        ("prior", dict(window["first"], phones_dhcp=68)),
    ):
        was = window["stable"][field]
        window["stable"][field] = value
        assert not ready()
        window["stable"][field] = was
    window["last"]["sim_ms"] = 599
    assert not ready()
    window["last"]["sim_ms"] = 600
    window["duplicate_samples"] = 1
    assert not ready()
    window["duplicate_samples"] = 0
    for i in range(3):
        row = d[f"registration-{i}"]["result"]["rows"][-1]
        for field in ("sviDhcp", "sviMatches", "binding", "sviPresent"):
            row[field] = False
            assert not ready()
            row[field] = True
    assert ready()


def test_collision_attribution_keeps_transient_duplicates_blocking(profiles):
    """A fresh stable pair cannot erase a preceding address collision."""
    p, m = profiles["full"]
    d = _session(p, m, "deploy")
    window = d["settle-after"]
    window["first"].update(sim_ms=100, phones_ipv4=68, wired_ipv4=106, duplicates=2)
    window["last"]["sim_ms"] = 1100
    group = dict(link_local=False, members=[1, 70])
    window.update(
        samples=4,
        elapsed_ms=30000,
        duplicate_samples=2,
        collisions=[dict(sample=i, groups=[group]) for i in (1, 2)],
        stable=dict(
            prior=dict(window["last"], sim_ms=600), elapsed_ms=20000, matched=176
        ),
    )
    assert _valid_settle(window, late=True)
    assert not _audit(p, m, d)["deploy"]["voice_ready"]
    for samples in ((1, 1), (1, 3), (2, 1), (True, 2)):
        events = [dict(sample=i, groups=[group]) for i in samples]
        assert not _valid_settle(dict(window, collisions=events), late=True)
    for groups in (
        [],
        [group, group],
        [dict(group, link_local=True)],
        [dict(group, link_local=0)],
        [dict(group, address="redacted")],
        *(
            [dict(group, members=xs)]
            for xs in ([1], [1, 1], [1, 2], [70, 1], [True, 70], [0, 70], [1, 177])
        ),
    ):
        bad = deepcopy(window)
        bad["collisions"][0]["groups"] = groups
        assert not _valid_settle(bad, late=True)
    del window["collisions"]
    assert _valid_settle(window, late=True)
    assert not _audit(p, m, d)["deploy"]["voice_ready"]


def test_remote_peers_need_all_six_startup_sections(profiles):
    """A startup row with missing lines cannot qualify remote call routing."""
    from scripts.closed_audit import _peers_matched
    from scripts.closed_dial import remote_peers

    p, m = profiles["full"]
    p = deepcopy(p)
    if not any(a["kind"] == "remote_dial_peer" for a in p["actions"]):
        p["actions"].extend(remote_peers(p))
    else:
        assert _audit(p, m, _session(p, m, "deploy"))["deploy"]["remote_peers_matched"]
    rows = {
        a["id"]: _startup(a) for a in p["actions"] if a["kind"] == "remote_dial_peer"
    }
    assert _peers_matched(p, rows)
    for row in rows.values():
        row.update(matched=2, code="PARTIAL")
        assert not _peers_matched(p, rows)
        row.update(matched=3, code="LINES_PRESENT")
        row["ambiguous"] = ["session_target"]
        row["state"] = "AMBIGUOUS"
        assert not _peers_matched(p, rows)
        row.update(ambiguous=[], state="MATCH")
    assert _peers_matched(p, rows)


def test_withheld_traffic_is_a_separate_negative_observation(profiles):
    """Blocked terminals explain absence without manufacturing a ping."""
    plan, _ = profiles["full"]
    manifest = json.loads(render("full", _TRIAL, traffic=True)["manifest.json"])
    deploy = _session(plan, manifest, "deploy")
    deploy["traffic-held"] = dict(code="TERMINAL_BLOCKED", verified=False)
    result = _audit(plan, manifest, deploy)
    assert not result["records_consistent"]
    assert result["deploy"]["errors"] == {"traffic_withheld": ["traffic-held"]}
    deploy["traffic-0"] = {}
    assert "unexpected_records" in _audit(plan, manifest, deploy)["deploy"]["errors"]
