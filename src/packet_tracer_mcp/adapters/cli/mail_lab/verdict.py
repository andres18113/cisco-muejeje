"""Cross-check the public result against the witnessed operation sequence."""

from __future__ import annotations

import hashlib
import re

from packet_tracer_mcp.adapters.cli.mail_lab.routing import _layout
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import mail_exchange_fixture
from packet_tracer_mcp.application.use_cases.mail_flow import (
    Approval,
    Refused,
    canonical,
    require,
)
from packet_tracer_mcp.domain.enterprise.services.mail_dhcp import plan_mail_dhcp


def _leases(f, events, outcome, phases):
    readings = [d for k, d in events if k == "leases"]
    valid, plan = plan_mail_dhcp(
        f.configuration_plan, f.clients, f.mail_host, tuple(f.inventory)
    )
    if not (
        valid.is_valid
        and plan
        and outcome["dhcp"] == "VERIFIED"
        and len(readings) == outcome["lease_samples"] == len(phases)
        and [d["phase"] for d in readings] == phases
        and readings[0]["clients"] == outcome["initial_leases"]
        and readings[-1]["clients"] == outcome["leases"]
    ):
        return False
    before = tuple(r["ipv4"] for r in outcome["initial_leases"])
    if len(set(before)) != len(f.clients):
        return False
    for data in readings:
        if tuple(r["client"] for r in data["clients"]) != tuple(f.clients):
            return False
        for ip, row in zip(before, data["clients"], strict=True):
            if not (
                row["mode"] is row["mac_matches"] is True
                and row["ipv4"] == ip
                and row["netmask"] == plan.pool.netmask
                and row["server"] == plan.server.device_name
                and row["pool"] == plan.pool.effective_pool_name
                and row["server_ipv4"] == plan.server.ipv4
                and row["gateway"] == plan.pool.gateway
                and row["dns_server"] == plan.pool.dns_server
                and type(row["server_lease"]) in (float, int)
                and row["server_lease"] > 0
                and type(row["client_lease"]) is str
                and any(ch in "123456789" for ch in row["client_lease"])
            ):
                return False
    return True


def complete(grant: Approval, events: list[tuple[str, dict]], out: dict) -> bool:
    """Demand both the expected message data and independently witnessed transitions."""
    try:
        return _complete(grant, events, out)
    except (KeyError, TypeError, AttributeError, IndexError, ValueError, Refused):
        return False


def _routing_trace(f, events, routes):
    """Reconstruct the gate and each settled attempt from the same topology."""
    plan, _ = _layout(f)
    n = len(f.clients)
    groups = dict(
        clients=n, access_groups=len(plan.requirements), routed_groups=len(plan.routed)
    )
    report = dict(
        **groups,
        pings=n,
        vlan_forwarding=True,
        bidirectional_paths=True,
        ip_reachability=True,
    )
    require(canonical(routes) == canonical(report), "route_summary")
    (gate,) = (d for k, d in events if k == "routing_gate")
    calls = gate["calls"]
    ios = sum(
        k == "reserve" and d["effect"].startswith("routing.ios.") for k, d in events
    )
    switches = {r.switch_device_name for r in plan.requirements}
    routers = {device for group in plan.routed for device in group.device_ids}
    require(
        type(calls) is int and calls >= ios >= len(switches) + len(routers),
        "route_dispatches",
    )
    trace: list[object] = [f"routing.ios.{i + 1}" for i in range(ios)]
    trace.append(["routing_gate", dict(**groups, pings=0, calls=calls)])
    pc, attempt = 0, 1
    for key, row in events:
        if key != "routing_ping":
            continue
        state = row["state"]
        require(pc < n and state in ("startup", "reachable"), "route_ping")
        ios += 1
        trace.extend(
            [
                f"routing.ping.{ios}",
                ["routing_ping", dict(pc=pc, attempt=attempt, state=state)],
            ]
        )
        if state == "reachable":
            pc, attempt = pc + 1, 1
        else:
            require(attempt < 3, "route_startup")
            attempt += 1
    require(pc == n, "route_coverage")
    return trace


def _complete(grant, events, out):
    n = len(grant.limit.sites)
    f = mail_exchange_fixture(n, grant.job)
    plan = grant.limit.plan(grant.job)
    ops = tuple(plan.messages())
    if not (
        out["http_closed"] is True
        and out["configured"] == out["mailboxes"] == n
        and out["restorations"] == 2
        and out["duplicates"] == out["missing"] == 0
        and len(out["messages"]) == plan.count
        and re.fullmatch("[0-9a-f]{64}", out["setup_sha256"])
        and [d.get("record_sha256") for k, d in events if k == "durable"]
        == [out["setup_sha256"]]
    ):
        return False
    trace = []
    for k, d in events:
        if k == "reserve":
            trace.append(d["effect"])
        elif k == "durable":
            trace.append([k])
        elif k.startswith("routing_"):
            trace.append([k, d])
        elif k == "qt_receipt":
            if not (
                d["verified"] is d["restored"] is True
                and d["effects"] == ["open", "save", "receive"]
                and d["captures"] == ["save", "baseline", "fetched", "closed"]
            ):
                return False
            trace.append([k, d["recipient"]])
        elif k in ("deposit", "receipt", "restored"):
            trace.append([k, d])
        elif k == "leases":
            trace.append("lease-" + d["phase"])
    expected: list[object] = ["private-desktop", "process-launch"]
    expected.extend(f"device-{i}" for i in range(len(f.topology.devices)))
    expected.extend(f"link-{i}" for i in range(len(f.topology.links)))
    expected.append("configure-e5")
    phases = []

    def lease(phase):
        if grant.limit.dhcp:
            phases.append(phase)
            expected.append("lease-" + phase)

    if grant.limit.dhcp:
        expected.extend(
            [
                "dhcp-pool",
                *(f"dhcp-mode-PC{i + 1:02d}" for i in range(n)),
                "dhcp-enable",
            ]
        )
        lease("acquired")
    expected.extend(["configure-e6", ["durable"]])
    lease("accounts_configured")
    expected.extend(_routing_trace(f, events, out["routes"]))
    for op, row in zip(ops, out["messages"], strict=True):
        i = op.index
        r = op.recipient
        planned = {
            "index": i,
            "from": op.sender,
            "to": r,
            "sender_pc": f.clients[op.sender],
            "recipient_pc": f.clients[r],
            "subject": op.subject,
            "body_sha256": hashlib.sha256(op.body.encode("ascii")).hexdigest(),
            "delivery": "VERIFIED",
            "client_receipt": "VERIFIED",
        }
        if canonical(row) != canonical(planned):
            return False
        lease("before_send")
        expected.append(f"send-{i}")
        lease("after_send")
        expected.append(["deposit", dict(index=i, sender=op.sender, recipient=r)])
        batch = [o.index for o in ops if o.recipient == r]
        if batch[-1] == i:
            lease("before_receive")
            expected.extend(f"pc-{r}-{step}" for step in ("open", "save", "receive"))
            expected.append(["qt_receipt", r])
            lease("after_receive")
            expected.append(["receipt", dict(recipient=r, indices=batch)])
    lease("final")
    expected.extend(f"remove-{i}" for i in range(len(f.topology.devices)))
    expected.extend(
        ["restored", dict(ordinal=i, baseline_matches=True, real_time=True)]
        for i in (1, 2)
    )
    expected.append("process-close")
    if trace and trace[-1] == "process-answer":
        expected.append("process-answer")
    if canonical(expected) != canonical(trace):
        return False
    return not grant.limit.dhcp or _leases(f, events, out, phases)
