"""Recheck the historical SP-4 product records and separate listener controls."""

import hashlib
import json
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli import service_qualification as cli
from packet_tracer_mcp.domain.enterprise.services.nslookup import assess_answer
from packet_tracer_mcp.infrastructure.execution.sp4_probe import Capture, window_refusal

ROOT = Path(__file__).resolve().parents[1] / "docs/reference/server-pt/evidence/sp4-web"
SHA = "a3e65140d769088911d509a7808249f8748f772d"
TREE = "6722aaa0b1b160c181a58b60aff17236519c6efb"
BUILD = "9.0.1.0858"
# Original archive manifest and separately pinned sanitized context.
PINS = {
    1: (
        "d0f81c4fb07186f871e049b5a22dadf1cac5aa7c00678c02990f14e3eb506279",
        "2509c4b9518e7a2a6f5e75db2febc3e9bae654701f10b3f4841ac718cb642509",
    ),
    2: (
        "3ab45243546a778a6cb433d2cdc4f54899690ecf0838509f839380b01dbcae55",
        "91107b211422c38e0e649c93cec52199260c8b4797d19a7a720059d1bed9cace",
    ),
}


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _records(index):
    manifest_pin, context_pin = PINS[index]
    raw = (ROOT / f"e{index}-context.json").read_bytes()
    assert _digest(raw) == context_pin
    q = json.loads(raw)
    assert _digest(("\n".join(q["manifest"]) + "\n").encode()) == manifest_pin
    product = (ROOT / f"e{index}-product.json").read_bytes()
    name = f"qualification_{q['run_id']}/{q['product_run_id']}.json"
    assert (
        f"{_digest(product)}  data/services/product-qualification/{name}"
        in q["manifest"]
    )
    return q, json.loads(product)


def _request(row, pc, scheme, target, marker=None):
    seen = row["observed"]
    assert seen["owner_read"] is True and seen["owner_device"] == pc
    assert seen["selected_url_is_input"] is True
    assert seen["selected_url"] == f"{scheme}://{target}/"
    assert seen["client_mode_type"] == "boolean"
    assert seen["client_mode"] == seen["scheme"] == scheme
    assert seen["go_result_type"] == "boolean" and seen["go_result"] is True
    assert seen["request_started"] is True and seen["released"] == "released"
    steps = row["trace"]
    assert len(steps) >= 2 and steps[0]["label"] == "start"
    assert all(
        t["performed"] is True
        and t["dispatch"] == "accepted"
        and t["result"] == "correlated"
        for t in steps
    )
    assert steps[0]["marker_present"] is False
    if marker is None:
        assert row["status"] == "unknown" and row["observation"] == "inconclusive"
        assert row["cause"] == "no_response_within_deadline"
        assert not any(t["marker_present"] for t in steps)
        return
    assert row["status"] == "verified" and row["fresh_evidence"] is True
    assert seen["marker"] == marker and seen["target"] == target
    assert steps[-1]["content_changed"] is True and steps[-1]["marker_present"] is True


def _lookup(item, seen):
    expected = item.expected
    pc = item.client_device_name
    command = "nslookup " + expected["hostname"]
    assert seen["command"] == command and seen["client"] == pc
    transcript = json.loads(seen["lookup_capture"])
    capture = Capture((pc, command), transcript["start"], tuple(transcript["polls"]))
    assert not window_refusal(capture)
    delta = capture.polls[-1]["output"][len(capture.before) :]
    answer = assess_answer("\n".join(delta.rstrip().splitlines()[1:-1]), expected)
    assert (
        answer.reason
        == seen["lookup_result"]
        == ("exact_answer" if expected.get("must_resolve", True) else "name_not_found")
    )
    assert seen["hostname"] == expected["hostname"]
    assert answer.address == seen["address"] == expected["address"]
    assert answer.server_address == seen["server_address"] == expected["server_address"]
    return capture


def _check_device_catalog(index, capabilities, original_digest):
    # The original resolver broke case-insensitive ties in set iteration order.
    # Only E1 had the two lower-case spellings first. Replay that exact order
    # on copies, without changing either catalog used for plan composition.
    current = cli.capability_snapshot_hash(capabilities)
    legacy = dict(capabilities)
    if index == 1:
        assert (
            current
            == "2938cf86472adc08122749e9cd169b6770ebf1c220317a5521ed614e9eec8222"
        )
        for model, pair in (
            ("PC-PT", ("PC", "pc")),
            ("Server-PT", ("Server", "server")),
        ):
            names = list(capabilities[model].aliases)
            i = names.index(pair[0])
            assert names[i : i + 2] == list(pair)
            names[i : i + 2] = reversed(pair)
            legacy[model] = capabilities[model].model_copy(update={"aliases": names})
    assert cli.capability_snapshot_hash(legacy) == original_digest


def _listeners(reading, http, https):
    assert reading["observed"] is True and reading["result"] == "correlated"
    flags = reading["payload"]["listeners"]
    assert flags["https_enabled"] is flags["https_process_enabled"] is https
    assert flags["http_enabled"] is http


@pytest.mark.parametrize("index,total,requests", [(1, 36, 16), (2, 23, 6)])
def test_registered_web_records(index, total, requests):
    """Rebuild both plans, bind the reloaded product and replay all client reads."""
    q, p = _records(index)
    f = q["facts"]
    assert q["source"]["executed_sha"] == SHA and q["source"]["executed_tree"] == TREE
    assert p["source_tree"] == dict(sha=SHA, tree=TREE, dirty=False)
    assert q["stage"] == f"SP4-E{index}" and q["attempt_id"] == cli.live.attempt_id_for(
        index
    )
    assert q["restoration_proven"] is True and q["dirty_state"] == "clean"
    assert not q["engine_residue"] and not q["coordination_residue"]
    assert p["transport"] == q["transport"]["channel"] == "file"
    assert p["packet_tracer_version"] == BUILD and p["status"] == "verified"
    assert (
        f["entry_surface"] == "registered_mcp_product" and f["record_matches"] is True
    )
    assert f["handler"] == "pt_apply_enterprise_services"
    fixture = cli.sp4_fixture(index, BUILD, q["run_id"])
    manifest = cli.DeploymentManifest.model_validate(f["deployment"])
    assert f["inputs"] == dict(
        intent_json=fixture.intent_json,
        deployment_id=p["deployment_id"],
        packet_tracer_version=BUILD,
        run_label=p["run_label"],
    )
    assert (
        manifest.deployment_id == p["deployment_id"] == fixture.manifest.deployment_id
    )
    assert cli.sp4_record_matches(
        cli.ServiceRunRecord.model_validate(p), manifest, fixture
    )
    _check_device_catalog(
        index, fixture.device_capabilities, f["device_catalog_sha256"]
    )
    assert f["service_catalog_sha256"] == p["capability_snapshot"]["catalog_hash"]
    assert p["operational_readiness"] and all(
        r["status"] == "admitted" for r in p["operational_readiness"]
    )
    routes = {
        (r["client_segment_id"], r["host_segment_id"])
        for r in p["operational_readiness"]
        if r.get("kind") == "routed_forwarding"
    }
    sites = ("hq",) if index == 1 else ("hq", "br1", "br2")
    assert routes == {(site + "-data", "hq-servers") for site in sites}
    assert p["dirty_state"] == "unknown"
    assert any("footprint_partial:dns_a_record_table" in r for r in p["limitations"])
    assert p["foundational_statuses"] and set(p["foundational_statuses"].values()) == {
        "verified"
    }
    for mode, host in fixture.web_hosts.items():
        _listeners(f["listeners"][host], mode != "https", mode != "http")

    checks = {v.id: v for v in fixture.service_plan.verification_expectations}
    rows = p["service_result"]["verification_results"]
    assert len(checks) == len(rows) == total
    verified = {}
    missing = {}
    captures = {}
    web = set()
    for row in rows:
        key = row["expectation_id"]
        item = checks[key]
        assert key not in verified and row["service_id"] == item.service_id
        assert row["status"] == "verified" and row["fresh_evidence"] is True
        spec = item.expected
        pc = item.client_device_name
        if item.kind.value == "nslookup":
            captures[key] = _lookup(item, row["observed"])
            if not spec.get("must_resolve", True):
                missing[pc] = spec["hostname"]
        if "scheme" in spec:
            target = spec.get("hostname") or spec["address"]
            marker = (
                spec["marker"] + " MCP4-" + p["nonces"]["web:" + item.host_device_id]
            )
            _request(row, pc, spec["scheme"], target, marker)
            web.add(key)
        verified[key] = row["observed"]
    # Stored rows are in plan order. The negative command's baseline contains
    # each complete preceding positive terminal window on that PC.
    for key, capture in captures.items():
        item = checks[key]
        if not item.expected.get("must_resolve", True):
            prior = [
                c
                for k, c in captures.items()
                if k != key and c.case[0] == capture.case[0]
            ]
            assert len(prior) == len(fixture.web_hosts)
            assert all(capture.before.startswith(c.polls[-1]["output"]) for c in prior)
    for key in web:
        item = checks[key]
        if "hostname" in item.expected:
            deps = [
                d.reference_id
                for d in item.verification_prerequisites
                if d.kind.value == "verification_verified"
            ]
            (dns,) = [d for d in deps if d in captures]
            (ip,) = [d for d in deps if d in web]
            assert (
                checks[dns].client_device_id
                == checks[ip].client_device_id
                == item.client_device_id
            )
            assert verified[dns]["hostname"] == verified[key]["target"]
            assert verified[dns]["address"] == verified[ip]["target"]
            assert verified[ip]["marker"] == verified[key]["marker"]
            assert verified[ip]["client_mode"] == verified[key]["client_mode"]
    assert len(web) == len(p["releases"]) == requests
    assert {r["resource"] for r in p["releases"] if r["outcome"] == "released"} == web
    assert set(missing) == set(fixture.clients)
    assert len(f["controls"]) == 3
    if index == 1:
        assert f["controls"][-1]["case"] == "HTTPS-07"
        sequence = q["control_order"]
        assert [item["seq"] for item in sequence] == list(range(256, 262))
        assert [item["purpose"] for item in sequence] == [
            "sp4:disable_https",
            "sp4:read_listeners",
            *(["sp4:HTTPS-07"] * 4),
        ]
        assert all(
            item["dispatch"] == "accepted" and item["result"] == "correlated"
            for item in sequence
        )
    for c in f["controls"]:
        positive = verified[c["positive_id"]]
        assert (
            positive["owner_device"] == c["pc"] and positive["client_mode"] == "https"
        )
        assert positive["marker"] == c["marker"]
        if c["case"] == "HTTPS-07":
            assert index == 1 and c["target"] == positive["target"]
            _listeners(
                f["disabled_listeners"][fixture.web_hosts["https"]], False, False
            )
        else:
            assert c["case"] == "HTTPS-06" and c["target"] == missing[c["pc"]]
        _request(c["result"], c["pc"], "https", c["target"])


def test_http_off_still_allows_https_in_private_control():
    """C03 reached both requests after the toggle. It did not prove rejection."""
    raw = (ROOT.parent / "sp3-controls/c03.json").read_bytes()
    assert (
        _digest(raw)
        == "1b5ded9c3d7e2ef9869788d60f0f0a80c977d7d95934024f53c1c671b7f07b2c"
    )
    bundle = json.loads(raw)
    manifest = bundle["manifest"]
    assert (
        _digest(("\n".join(manifest) + "\n").encode())
        == "8c565c0eb0e7ba2ec7a783db50dff1e60ae6bc8146c1acbfe37dfbff2a98d45d"
    )
    r = bundle["native"]
    for name, row in r.items():
        encoded = (
            json.dumps(row, sort_keys=True, indent=2).replace("\n", "\r\n").encode()
        )
        assert f"{_digest(encoded)}  native/{name}.json" in manifest
    assert r["opening"]["source_sha"] == "ec53fc15506d7313658d79ec61ba261e5c93e068"
    assert r["environment"]["channel"] == "file" and r["environment"]["build"] == BUILD
    assert r["finished"]["restored"] is True
    s = r["web-summary"]
    assert r["web-initial"]["http"] is r["web-initial"]["https"] is True
    for phase in ("web-http-off-state", "web-https-after-check", "web-http-off-check"):
        state = r[phase]
        assert state["http"] is False and state["https"] is state["ok"] is True
        assert state["addresses"][s["server"]] == s["address"]
    for case, label, mode, enabled in zip(
        s["cases"],
        ("web-http-before", "web-https-before", "web-https-after", "web-http-off"),
        ("http", "https", "https", "http"),
        (True, True, True, False),
        strict=True,
    ):
        assert case["label"] == label and case["enabled"] is enabled
        _request(
            case["result"],
            case["client"],
            mode,
            s["address"],
            s["marker"] if enabled else None,
        )


@pytest.mark.parametrize(
    "fault",
    [
        "owner_device",
        "client_mode",
        "released",
        "marker",
        "request_started",
        "selected_url",
        "content_changed",
        "marker_present",
        "stale",
        "dispatch",
    ],
)
def test_web_replay_rejects_single_faults(fault):
    """A true go() cannot make a mismatched or stale result conclusive."""
    _, p = _records(2)
    for row in p["service_result"]["verification_results"]:
        seen = row["observed"]
        if "client_mode" not in seen:
            continue
        expected = (seen["owner_device"], "https", seen["target"], seen["marker"])
        _request(row, *expected)
        if fault == "stale":
            row["trace"][0]["marker_present"] = True
        elif fault in ("content_changed", "marker_present", "dispatch"):
            row["trace"][-1][fault] = False
        else:
            seen[fault] = "http" if fault == "client_mode" else False
        with pytest.raises(AssertionError):
            _request(row, *expected)
