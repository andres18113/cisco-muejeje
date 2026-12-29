"""Check the published MCP responses without calling the product or the lab."""

import hashlib
import json
import re
from datetime import datetime
from itertools import permutations
from pathlib import Path

import pytest

EVIDENCE = (
    Path(__file__).resolve().parents[1]
    / "docs/reference/server-pt/evidence/public-mail"
)
CONFIRMATION = EVIDENCE / "confirmation"
HELD_JOB = "9fa0f3a20bcb89f787fc7e0664c0ab99"
RETIREMENT = f"retirement/{HELD_JOB}.json"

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
    """Every SDK reread has a unique job, witness and approval. Keep all stops."""
    jobs, witnesses, approvals = set(), set(), set()
    expected = {f"{p}.json" for p in SCENARIOS}
    identities = set()
    for folder in (EVIDENCE, CONFIRMATION):
        records = {p.name for p in folder.glob("*.json")}
        stops = (
            {"dhcp3-stopped.json", "vlan6-stopped.json"}
            if folder == EVIDENCE
            else {"lan20-stopped.json"}
        )
        assert records == expected | stops
        if folder == CONFIRMATION:
            records.add(RETIREMENT)
        lines = (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines()
        assert len(lines) == len(records)
        for line in lines:
            checksum, name = line.split("  ")
            records.remove(name)
            raw = (folder / name).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == checksum
            report = json.loads(raw)
            if name == RETIREMENT:
                continue
            canonical = json.dumps(
                report, sort_keys=True, allow_nan=False, separators=(",", ":")
            )
            assert raw == (canonical + "\n").encode("ascii")
            for key, seen in (
                ("job", jobs),
                ("approval", approvals),
                ("witness", witnesses),
            ):
                assert report[key] not in seen
                seen.add(report[key])
            if folder == CONFIRMATION:
                identities.add((report["source"], report["tree"], report["inventory"]))
            if name in stops:
                assert report["profile"] == name.removesuffix("-stopped.json")
                _stopped(report)
    assert identities == {
        (
            "5737cd6d72b81afdd088aa04fd548a629ed0b986",
            "554d56544db13e8d4775a092f77ac690d3ff4a7b",
            "9e77549bbb5eb2f85f224f03c6c807d27be1709674d5d262a1bdaf3cb4e327ad",
        )
    }


def _stopped(report):
    assert report["status"] == "STOPPED"
    if report["profile"] == "lan20":
        assert report["job"] == HELD_JOB
        assert (
            report["witness"]
            == "699dad3aa424aab50f2a53e9f86d7049891d5a5b158bb7d98faab220562e3290"
        )
        assert report["reason"] == "RuntimeError" and report["worker_exit"] == 1
        assert report["events"] == 9 and report["planned"] == 20
        assert report["outcome"] == report["cleanup"] == {}
        return
    assert report["reason"] == "qt_receipt_unconfirmed"
    assert report["outcome"]["restorations"] == 2
    assert report["outcome"]["http_closed"] is True
    assert report["cleanup"] == dict(
        claim_released=True, desktop_absent=True, helpers_absent=True, normal_exit=True
    )
    assert "messages" not in report["outcome"]


def test_separate_retirement_of_stopped_lan20():
    """The operator's later release is independent of the unmodified stopped result."""
    stopped = (CONFIRMATION / "lan20-stopped.json").read_bytes()
    record = json.loads((CONFIRMATION / RETIREMENT).read_bytes())
    assert record["job"] == HELD_JOB == json.loads(stopped)["job"]
    assert record["status_sha256"] == hashlib.sha256(stopped).hexdigest()
    assert (
        record["reviewed_kit_sha256"]
        == "5647429af3ae7b88a5484d187024f190de15ab0e56c2bd9459ad9be87a370fa9"
    )
    observations = record["observations"]
    assert [(row["event"], row["data"]) for row in observations] == [
        ("empty-first", dict(managed=0, real=True)),
        ("empty-second", dict(real=True, unchanged=True)),
        ("drained", dict(calls=4)),
        ("exited", dict(bridge_closed=True, helpers=0, process_code=0, readings=2)),
        (
            "released",
            dict(claim_released=True, desktop_absent=True, markers_retained=True),
        ),
    ]
    times = [datetime.fromisoformat(row["at"]) for row in observations]
    assert times == sorted(set(times))
    for row in observations:
        assert re.fullmatch("[a-f0-9]{64}", row["record_sha256"])


@pytest.mark.parametrize(
    "folder", (EVIDENCE, CONFIRMATION), ids=["initial", "confirmation"]
)
@pytest.mark.parametrize("profile", SCENARIOS)
def test_public_mail_evidence(profile, folder):
    """Reconstruct every message and compare directed coverage, addresses and cleanup."""
    path = folder / (profile + ".json")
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
