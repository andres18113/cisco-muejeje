"""Challenge full-profile journal replay with live-driver synthetic receipts."""

import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from scripts.closed_iot import audit_iot
from scripts.closed_plan import compile_plan


@pytest.fixture(scope="module")
def journals():
    """Collect positive, unsupported, contradicted and timed-out traces."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the IoT receiver harness")
    root = Path(__file__).resolve().parents[1]
    plan = compile_plan(root, "full")
    result = subprocess.run(
        [node, "tests/closed_iot.js", "--journals"],
        cwd=root,
        input=json.dumps(plan),
        text=True,
        capture_output=True,
        check=True,
        timeout=60,
    )
    return plan, json.loads(result.stdout)


def replay(plan, records):
    """Mirror session checks including leftover evidence."""
    errors = []
    expected = set()

    def require(key):
        expected.add(key)
        if key not in records:
            errors.append(("missing", key))
        return records.get(key, {})

    def check(ok, key, category="invalid"):
        if not ok:
            errors.append((category, key))

    result = audit_iot(plan, require, check)
    if records.keys() - expected:
        errors.append(("unexpected", "session"))
    assert result["verified"] is False
    return result, errors


def test_replay(journals):
    """Complete radio and lease observations never imply global acceptance."""
    plan, logs = journals
    result, errors = replay(plan, logs[0])
    assert not errors
    assert result == {
        "code": "CORROBORATED",
        "reason": None,
        "aligned": 17,
        "stable": 95,
        "cuts": 3,
        "corroborated": 95,
        "verified": False,
    }
    assert replay(plan, logs[1]) == (result, [])
    for trace in logs[2:]:
        result, errors = replay(plan, trace)
        assert result["code"] == "PARTIAL"
        assert result["reason"] == trace["iot-end"]["reason"]
        assert errors == [("iot_partial", "iot-end")]


def test_damage(journals):
    """Reject forged assignments, lease subsets, timing or count overclaims."""
    plan, logs = journals
    for key, field, value in (
        ("iot-end", "code", "VERIFIED"),
        ("iot-end", "verified", 0),
        ("iot-end", "aligned", 16),
        ("iot-end", "seq", True),
        ("iot-intent-1", "station", "alien"),
        ("iot-ap-1", "entries", True),
        ("iot-request-1", "ap", "wrong"),
        ("iot-response-1", "first", 0),
        ("iot-response-1", "name", None),
        ("iot-response-0", "second", 99999999),
        ("iot-response-55", "seq", 1),
        ("iot-cut-2", "at", 1),
        ("iot-cut-3", "stable", 94),
        ("iot-query-0", "router", "Router3"),
        ("iot-leases-0", "result", {}),
    ):
        damaged = deepcopy(logs[0])
        damaged[key][field] = value
        result, errors = replay(plan, damaged)
        assert errors and result["code"] == "INVALID"
    for key in ("iot-intent-10", "iot-leases-0", "iot-response-94", "iot-end"):
        damaged = dict(logs[0])
        damaged.pop(key)
        result, errors = replay(plan, damaged)
        assert errors and result["code"] == "INVALID"
    for mutate in (
        lambda t: t["rows"].pop(),
        lambda t: t["rows"].reverse(),
        lambda t: t["rows"][0].update(lease="NONE"),
        lambda t: t.update(odd=True),
        lambda t: t.update(foreign=1),
        lambda t: t.update(code="PARTIAL"),
    ):
        damaged = deepcopy(logs[0])
        mutate(damaged["iot-leases-1"]["result"])
        result, errors = replay(plan, damaged)
        assert errors and result["code"] == "INVALID"


def test_partial_cannot_promote(journals):
    """Withhold every incomplete trace even when its last row claims success."""
    plan, logs = journals
    for trace in logs[2:]:
        forged = dict(trace, **{"iot-end": logs[0]["iot-end"]})
        result, errors = replay(plan, forged)
        assert errors and result["code"] == "INVALID"
        forged = deepcopy(trace)
        forged["iot-end"]["reason"] = "UNKNOWN_REASON"
        result, errors = replay(plan, forged)
        assert errors and result["code"] == "INVALID"


def test_timeout_evidence(journals):
    """A stalled response cannot use another site's query or promote a binding."""
    plan, logs = journals
    trace = logs[4]
    result, errors = replay(plan, trace)
    assert errors == [("iot_partial", "iot-end")]
    assert result["binding"] == "PRESENT"
    assert result["pending"]["index"] == 0
    assert result["stable"] == result["corroborated"] == 0
    for key, field, value in (
        ("iot-timeout-query", "router", "Router0"),
        ("iot-timeout-binding", "state", "MATCH"),
        ("iot-timeout-binding", "seq", -1),
        ("iot-end", "reason", "WRONG_AP"),
    ):
        changed = deepcopy(trace)
        changed[key][field] = value
        assert replay(plan, changed)[0]["code"] == "INVALID"
    for field, value in (("index", False), ("visible", "fake"), ("receiver", 1)):
        changed = deepcopy(trace)
        changed["iot-end"]["pending"][field] = value
        assert replay(plan, changed)[0]["code"] == "INVALID"
    changed = deepcopy(logs[0])
    del changed["iot-intent-147"]["schedule"]
    assert replay(plan, changed)[0]["code"] == "INVALID"


def test_activation_and_scan(journals):
    """Rotate setup only and retain redacted, internally consistent scan facts."""
    plan, logs = journals
    trace = deepcopy(logs[4])
    assert trace["iot-intent-1"]["activation"] == "ROTATE_8"
    sample = trace["iot-end"]["pending"]
    sample.update(visible="NO", scan=dict(count=2, aps=[2, 9]))
    assert replay(plan, trace)[0]["code"] == "PARTIAL"
    for count, ids in [
        (0, [2]),
        (2, [1]),
        (2, [2, 2]),
        (2, [9, 2]),
        (1, [18]),
        (True, []),
        (18, []),
        (1, [False]),
        (1, ["mac"]),
    ]:
        sample["scan"] = dict(count=count, aps=ids)
        assert replay(plan, trace)[0]["code"] == "INVALID"
    for field in ("scan", "activation"):
        changed = deepcopy(logs[4])
        del (
            changed["iot-intent-1"]
            if field == "activation"
            else changed["iot-end"]["pending"]
        )[field]
        assert replay(plan, changed)[0]["code"] == "INVALID"


def test_timeout_corroboration(journals):
    """One safe router snapshot is diagnostic evidence, never full verification."""
    plan, logs = journals
    result, errors = replay(plan, logs[-1])
    assert result["prefix"] == {"eligible": 8, "matches": 8}
    assert result["corroborated"] == result["cuts"] == 0
    assert errors == [("iot_partial", "iot-end")]
    for field, value in (("before", False), ("after", 1), ("state", "PRESENT")):
        damaged = deepcopy(logs[-1])
        damaged["iot-timeout-binding"][field] = value
        assert replay(plan, damaged)[0]["code"] == "INVALID"
    for index in (0, -1):
        damaged = deepcopy(logs[-1])
        table = damaged["iot-timeout-binding"]["table"]
        table["rows"][index]["lease"] = "OTHER" if index == 0 else "MATCH"
        table["total"] += index == -1
        assert replay(plan, damaged)[0]["code"] == "INVALID"
    damaged = deepcopy(logs[-1])
    next(row for row in damaged.values() if "surface" in row)["surface"]["wire"] = 4
    assert replay(plan, damaged)[0]["code"] == "INVALID"


def test_timeout_radio_controls(journals):
    """Only the two pinned earlier responses can serve as controls."""
    plan, logs = journals
    original = logs[-1]
    sample = original["iot-end"]["pending"]
    assert [c["index"] for c in sample["controls"]] == [5, 7]
    for key, value in (
        ("index", 7),
        ("name", "wrong station"),
        ("ap", "wrong AP"),
        ("sameAddress", 1),
        ("sameClientCloset", "yes"),
        ("sameClientCloset", True),
        ("sameApCloset", 0),
        ("radio", {**sample["radio"], "clientType": True}),
        ("radio", {**sample["radio"], "apBand": 256}),
        ("address", "LINK_LOCAL"),
        ("scan", {"count": 1, "aps": [6]}),
    ):
        trace = deepcopy(original)
        trace["iot-end"]["pending"]["controls"][0][key] = value
        assert replay(plan, trace)[0]["code"] == "INVALID"
    for controls in ([], sample["controls"][::-1], None):
        trace = deepcopy(original)
        trace["iot-end"]["pending"]["controls"] = controls
        assert replay(plan, trace)[0]["code"] == "INVALID"
    legacy = deepcopy(original)
    legacy["iot-intent-1"]["diagnostics"] = 1
    for field in ("controls", "radio"):
        del legacy["iot-end"]["pending"][field]
    assert replay(plan, legacy)[0]["code"] == "PARTIAL"
