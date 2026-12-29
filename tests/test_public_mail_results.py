"""Check the published MCP responses without calling the product or the lab."""

import hashlib
import json
import re
from itertools import permutations
from pathlib import Path

import pytest

EVIDENCE = (
    Path(__file__).resolve().parents[1]
    / "docs/reference/server-pt/evidence/public-mail"
)
# Expected identities and pair coverage are independent of the product planner.
SCENARIOS = {
    "pair": (2, 1, 0),
    "dhcp3": (3, 1, 0),
    "vlan6": (6, 2, 1),
    "sites9": (9, 4, 3),
    "lan20": (20, 1, 0),
}


def _edges(n):
    if n <= 6:
        return set(permutations(range(n), 2))
    ring = {(i, (i + 1) % n) for i in range(n)}
    return ring | {(b, a) for a, b in ring} if n == 9 else ring


def _pc(n, i):
    if n == 9:
        site = ("HQ", "BR1", "BR2")[i // 3]
        return f"{site}-DEFAULT-PC-{(i % 3) + 1:02d}"
    group = "HQ-HQ-A-LAB" if n == 6 else "HQ-DEFAULT"
    return f"{group}-PC-{i + 1:02d}"


def test_published_status_bytes_and_spent_jobs():
    """All seven status rereads had distinct identities. Keep both stops visible."""
    jobs = set()
    records = {p.name for p in EVIDENCE.glob("*.json")}
    expected = {f"{p}.json" for p in SCENARIOS} | {
        "dhcp3-stopped.json",
        "vlan6-stopped.json",
    }
    assert records == expected
    lines = (EVIDENCE / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    assert len(lines) == len(records)
    for line in lines:
        checksum, name = line.split("  ")
        records.remove(name)
        raw = (EVIDENCE / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == checksum
        report = json.loads(raw)
        assert report["job"] not in jobs
        jobs.add(report["job"])
        if name.endswith("-stopped.json"):
            assert (
                report["status"] == "STOPPED"
                and report["reason"] == "qt_receipt_unconfirmed"
            )
            assert (
                report["outcome"]["restorations"] == 2
                and report["outcome"]["http_closed"] is True
            )
            assert report["cleanup"] == dict(
                claim_released=True,
                desktop_absent=True,
                helpers_absent=True,
                normal_exit=True,
            )
            assert "messages" not in report["outcome"]


@pytest.mark.parametrize("profile", SCENARIOS)
def test_public_mail_evidence(profile):
    """Reconstruct each expected message and compare both directed coverage and cleanup."""
    path = EVIDENCE / (profile + ".json")
    report = json.loads(path.read_bytes())
    count, access, routed = SCENARIOS[profile]
    expected = _edges(count)
    assert report["profile"] == profile and report["planned"] == len(expected)
    assert report["status"] == "VERIFIED" and report["reason"] == ""
    assert report["worker_exit"] == 0 and report["events"] > 0
    assert re.fullmatch("[0-9a-f]{32}", report["job"])
    for key in ("witness", "approval", "inventory", "source", "tree"):
        size = 40 if key in {"source", "tree"} else 64
        assert re.fullmatch("[0-9a-f]+", report[key]) and len(report[key]) == size
    assert report["cleanup"] == dict(
        claim_released=True, desktop_absent=True, helpers_absent=True, normal_exit=True
    )
    out = report["outcome"]
    assert out["restorations"] == 2 and out["http_closed"] is True
    assert out["missing"] == out["duplicates"] == 0
    assert out["configured"] == out["mailboxes"] == count
    # Initial/final, three snapshots around each send and four per receipt.
    assert out["reads"] >= 2 + 3 * len(expected) + 4 * count
    assert out["routes"] == dict(
        access_groups=access,
        routed_groups=routed,
        pings=count,
        clients=count,
        vlan_forwarding=True,
        bidirectional_paths=True,
        ip_reachability=True,
    )
    messages = out["messages"]
    assert len(messages) == len(expected)
    assert {(m["from"], m["to"]) for m in messages} == expected
    assert (messages[0]["from"], messages[0]["to"]) == (0, 1)
    first = "Connectivity Test." if count == 2 else "Connectivity Test"
    for index, m in enumerate(messages):
        number = f"{index + 1:06d}"
        body = f"SP3-{report['job']}-{number}".encode("ascii")
        assert m["index"] == index
        assert m["subject"] == (first if index == 0 else "SP3 Mail " + number)
        assert m["body_sha256"] == hashlib.sha256(body).hexdigest()
        assert m["sender_pc"] == _pc(count, m["from"])
        assert m["recipient_pc"] == _pc(count, m["to"])
        assert m["delivery"] == m["client_receipt"] == "VERIFIED"
    if profile == "dhcp3":
        _leases(out, report["job"])


def _leases(out, job):
    # Derive the expected /29 from the assigned SP-1 run ID independently
    # of both the implementation and the server and client observations.
    digest = hashlib.sha256(("exchange-" + job).encode("ascii")).digest()
    prefix = f"10.{64 + digest[0] % 64}.0."
    assert out["dhcp"] == "VERIFIED" and out["lease_samples"] == 21
    assert len(out["initial_leases"]) == len(out["leases"]) == 3
    assert {row["ipv4"] for row in out["leases"]} == {
        prefix + str(host) for host in (3, 4, 5)
    }
    for i, (before, after) in enumerate(
        zip(out["initial_leases"], out["leases"], strict=True)
    ):
        assert before["ipv4"] == after["ipv4"]
        for row in (before, after):
            assert row["client"] == _pc(3, i)
            assert row["mode"] is row["mac_matches"] is True
            assert row["server_lease"] > 0 and re.search("[1-9]", row["client_lease"])
            assert row["gateway"] == prefix + "1"
            assert row["server_ipv4"] == row["dns_server"] == prefix + "2"
            assert row["pool"] == "serverPool"
            assert row["netmask"] == "255.255.255.248"
