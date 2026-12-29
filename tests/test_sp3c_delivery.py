"""Replay the public, sanitized summaries. No Packet Tracer access."""

import hashlib
import json
import re
from pathlib import Path

import pytest

_BASE = Path(__file__).resolve().parents[1] / "docs/reference/server-pt/evidence/sp3c"
# Pin the original projections, including the reviewed sources and private file digests.
_SEALS = {
    "a1-40": "6f04ea05a107cead9e5d0c762763eed4866b0fa8ae29b1ffa886c3ac2a2501ab",
    "a1-48": "e5d1a29e4f75f4dfe0cf898752b550ee4115fcad537380cfe077c631697c8c7c",
    "a2-36": "50a107a2a39212a25a18ae7b56b3d32bbf3762fa7b26c65bdd2b85d2cf3729f4",
    "a3-50": "08b473ece7a483d451012ce15a3dc0f50442d6c291f3abda9028c0346f4bd2ed",
}
_A1 = ("HQ-DEFAULT-PC-01", "HQ-DEFAULT-PC-02")
_TARGETS = {
    "A1": (2, 4, [_A1, _A1[::-1]]),
    "A2": (6, 9, [("HQ-HQ-A-LAB-PC-04", "HQ-HQ-A-LAB-PC-01")]),
    "A3": (9, 16, [("HQ-DEFAULT-PC-01", "BR1-DEFAULT-PC-01")]),
}


def _read(name):
    raw = (_BASE / f"{name}.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == _SEALS[name]
    return json.loads(raw)


@pytest.mark.parametrize("name", _SEALS)
def test_delivery_and_recipient_observations(name):
    """Match both endpoints and distinguish the stored PC verdict from delivery."""
    data = _read(name)
    assert data["campaign"] == "SP3C-" + name.upper()
    profile = name.split("-")[0].upper()
    accounts, rows, pairs = _TARGETS[profile]
    setup = data["configuration"]
    assert setup["accounts"] == accounts and setup["devices"] == rows
    assert setup["mode"] == "state_only"
    assert setup["public_result"] == "PARTIAL" and setup["readback"] == "VERIFIED"
    ops = data["operations"]
    assert [(op["sender_pc"], op["recipient_pc"]) for op in ops] == pairs
    assert data["witness"]["distinct_heads"] == 1 + 4 * len(pairs)
    for op in ops:
        assert op["matched_rows"] == rows
        assert op["mode"] == "dispatch_and_observe"
        assert op["dispatch"] == op["server_copy"] == op["delivery"] == "VERIFIED"
        assert op["authentication"] == "UNKNOWN"
        assert op["initial_client_receipt"] == "UNOBSERVABLE"
        samples = op["server_recipient_at_dispatch"]
        assert samples[0] == 0 and samples[-2:] == [1, 1]
        proof = op["private_retrieval"]
        assert proof["server_recipient_counts"] == [1, 1, 0, 0]
        assert proof["client_states"] == ["empty"] * 4 + ["exact"] * 2
        assert op["client_receipt"] == "VERIFIED"
        assert op["request_sha256"] != op["status_sha256"]
    if profile == "A1":
        assert data["first_unchanged"] is True
        assert data["distinct_readings"] == 20
        for op in ops:
            assert op["dialog"] == op["scoped_email_button"] == "VERIFIED"
        assert {"prior-status", "forward-proof", "reply-proof", "paired"} <= data[
            "private_record_sha256"
        ].keys()
    else:
        assert {"pc-proof", "lookup-after", "status-after"} <= data[
            "private_record_sha256"
        ].keys()
        network = data["network"]
        if profile == "A3":
            ports = data["forwarding"]
            assert ports["br1_ports"] == ports["br2_ports"] == ["FWD"] * 4
            assert ports["br2_extended"] and ports["br2_clock_readings"] > 0
            assert ports["access_groups"] == 4 and ports["routed_groups"] == 3
            if ports["extended"]:
                assert ports["converged_in_extension"] and ports["clock_readings"] > 0
        assert 0 <= network["age_seconds"] <= 60
        for axis in ("ip_reachability", "vlan_forwarding", "bidirectional_paths"):
            assert network[axis] is True
    cleanup = data["cleanup"]
    assert cleanup["devices_removed"] == rows and cleanup["restoration_samples"] == 2
    assert cleanup["drained"] and cleanup["bridge_closed"] and cleanup["desktop_absent"]
    assert cleanup["web_helpers"] == cleanup["native_exit_code"] == 0
    assert cleanup["released"] and not cleanup["lock_present"]
    assert cleanup["outcome"] == "VERIFIED"


def test_separate_operations_and_dhcp_observations():
    """Bind the same leased PC to distinct receive and send operations."""
    summaries = [_read(name) for name in _SEALS]
    assert len({s["configuration"]["run_id"] for s in summaries}) == len(summaries)
    ops = [op for s in summaries for op in s["operations"]]
    assert len(ops) == len({op["operation_id"] for op in ops}) == 6
    proofs = {op["private_retrieval"]["observation_sha256"] for op in ops}
    assert len(proofs) == len(ops) and all(
        re.fullmatch("[0-9a-f]{64}", v) for v in proofs
    )
    (leased,) = [s for s in summaries if "dhcp" in s]
    dhcp = leased["dhcp"]
    assert dhcp["lost_static_before_enable"] and dhcp["mode"] and dhcp["positive_lease"]
    assert dhcp["client"] == _A1[1] and dhcp["port"] == "FastEthernet0"
    assert dhcp["matching_client_and_server_samples"] == 5 and dhcp["matched_mac"]
    assert dhcp["address_transition"] == [dhcp["ipv4"], "0.0.0.0", dhcp["ipv4"]]
    assert dhcp["operation_roles"] == ["recipient", "sender"]
    for idx, (direction, end) in enumerate(
        (("forward", "recipient_pc"), ("reply", "sender_pc"))
    ):
        assert leased["operations"][idx][end] == dhcp["client"]
        for mark in ("before", "after"):
            assert f"dhcp-{direction}-{mark}" in leased["private_record_sha256"]
