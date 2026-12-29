"""Replay native configuration observations without any transport or credentials."""

import hashlib
import json
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import ConfigureEmailClient

ROOT = Path(__file__).resolve().parents[1] / "docs/reference/server-pt/evidence/sp3a"
SHA = "eb41d580ea56b60ecde2e0345751eab2baf0f3ea"
TREE = "53d402d59b6b8d280f45e458eb71cdbe33c10bad"
SEALS = {
    "sp3a-a1-01": "58bfe4c49698302719f15c1c7a9f335157a4d328b2ef686f4a0411d80f733f60",
    "sp3a-a1-02": "b09c29df1774eafa4f3af21e75aaf582f92123c918f1ec72abb8ac9e968023a5",
    "sp3a-a2-02": "7bc40ed1c8407cdbf8a96e12e429651dad2f0ed60ac63ebb1c33d75af5e9d697",
    "sp3a-a3-02": "4e6bdbf128b0d97709556e009d1284ee60772caf3f3b1c7f0182fdf153572a88",
}


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _read(scope):
    raw = (ROOT / f"{scope}.json").read_bytes()
    assert _digest(raw) == SEALS[scope]
    bundle = json.loads(raw)
    members = {
        name: digest for digest, name in (line.split() for line in bundle["manifest"])
    }
    assert len(members) == len(bundle["manifest"])
    for phase, value in bundle["native"].items():
        encoded = json.dumps(value, sort_keys=True, indent=2).replace("\n", "\r\n")
        assert _digest(encoded.encode()) == members[f"{phase}.json"], phase
    return bundle["native"], bundle["product_projection"]


@pytest.mark.parametrize("scope", SEALS)
def test_sp3a_observed_configuration(scope):
    """Check exact PCs, actions, direct readings, restoration and evidence limits."""
    native, product = _read(scope)
    episode = int(scope[6])
    f = sp3a_fixture(episode, "9.0.1.0858", scope)
    count = len(f.clients)
    closing = native["closing"]
    for row in (native["opening"], closing):
        assert (row["source_sha"], row["source_tree"]) == (SHA, TREE)
        assert row["attempt_id"] == _digest(scope.upper().encode())[:32]
    assert native["baseline"] == dict(build="9.0.1.0858", safe=True, transport="http")
    assert product["handler"] == "pt_apply_enterprise_services"
    assert product["transport"] == "http" and product["refusal_code"] == "none"
    assert product["e5_effect_uncertain"] is False
    assert product["deployment_id"] == f.manifest.deployment_id
    assert product["template_sha256"] == _digest(f.intent_json.encode())
    assert product["service_semantic_hash"] == f.service_plan.semantic_hash
    assert {x["action_id"] for x in product["actions"]} == {
        a.id for a in f.service_plan.actions
    }
    assert len(product["actions"]) == 2 * count + 2
    for a in product["actions"]:
        assert a["attempted"] is True and a["dispatch"] == "accepted"
        assert a["result"] == "correlated" and a["postcondition"] == "satisfied"
    assert {x["expectation_id"] for x in product["checks"]} == {
        v.id for v in f.service_plan.verification_expectations
    }
    assert len(product["checks"]) == count + 2
    assert all(
        x["fresh_evidence"] is True
        and x["status"] == "verified"
        and x["observation"] == "observed"
        for x in product["checks"]
    )
    lab = native["lab-result"]
    assert lab["password_scripts"] == lab["account_scripts"] == count
    assert lab["forbidden_denied"] == 0
    assert lab["restored"] is closing["retired"] is True
    assert not closing["release_findings"] and not any(closing["exit_census"].values())
    assert 0 < closing["elapsed_seconds"] <= native["opening"]["max_seconds"]
    for i in (1, 2):
        assert native[f"restored-{i}"] == dict(realtime=True, baseline_matches=True)
    if scope.endswith("-01"):
        assert closing["outcome"] == "INCONCLUSIVE" and lab["observed"] is False
        assert native["lab-error"]["reason"] == "uncertain E6 action"
        assert product["actions"][0]["status"] == "reasserted"
        assert "observed-0" not in native
        return
    assert closing["outcome"] == "VERIFIED" and lab["observed"] is True
    assert native["durable"]["record_sha256"] == product["record_sha256"]
    assert len(native["routes"]["required"]) == (4 if episode == 3 else 0)
    assert all(
        pair in native["routes"]["verified"] for pair in native["routes"]["required"]
    )
    endpoints = {
        a.device_name: a
        for a in f.configuration_plan.actions
        if isinstance(a, SetEndpointStaticAddress)
    }
    addresses = {v["device"]: v for k, v in native.items() if k.startswith("address-")}
    assert addresses.keys() == endpoints.keys()
    for name, ep in endpoints.items():
        check = addresses[name]
        assert check["matched"] is True and check["interface"] == ep.interface
        assert (check["expected_ipv4"], check["expected_netmask"]) == (
            ep.ipv4,
            ep.netmask,
        )
    profiles = {
        a.host_device_name: a
        for a in f.service_plan.actions
        if isinstance(a, ConfigureEmailClient)
    }
    for i in (0, 1):
        obs = native[f"observed-{i}"]
        assert obs["host"] == f.mail_host and obs["expected_domain"] == f.domain
        assert obs["smtp"] is obs["pop"] is obs["domain"] is obs["all_empty"] is True
        gateways = native[f"gateways-{i}"]["readings"]
        assert {v["device"] for v in gateways} == endpoints.keys()
        assert all(
            v["gateway"] == endpoints[v["device"]].gateway and v["status"] == "VERIFIED"
            for v in gateways
        )
        assert {v["device"] for v in obs["order"]} == profiles.keys()
        for item, user, client in zip(
            obs["order"], obs["users"], obs["clients"], strict=True
        ):
            assert user is client is True
            a = profiles[item["device"]]
            assert item["user"] == a.username and item["display"] == a.display_name
            assert (
                item["mail"] == a.mail_id
                and item["ip"] == a.smtp_server == a.pop3_server
            )
