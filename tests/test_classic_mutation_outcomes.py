"""Submission evidence and power restoration in the classic MCP operations."""

import json
import shutil
import subprocess

import pytest
from test_classic_transport import _Channels


@pytest.fixture(params=["http", "file"])
def bound(request, monkeypatch):
    """Expose both transports and change the selection on any accidental second pick."""
    calls = _Channels(monkeypatch)
    calls.first = request.param
    return calls


@pytest.mark.parametrize("lost", [0, 1, None])
def test_vlan_stops_at_first_unconfirmed_submission(bound, lost):
    """A partial enqueue survives a later loss without claiming application."""
    original = bound.send

    def send(channel, script):
        bound.accept = len(bound.scripts) != lost
        return original(channel, script)

    bound.send = send
    result = json.loads(bound.call("pt_apply_vlan"))
    expected = 1 if lost == 0 else 2
    assert (
        bound.calls
        == [("inventory", bound.first)] + [("submit", bound.first)] * expected
    )
    assert bound.selections == 1
    assert result["sent"] is (lost is None)
    assert result["valid"] is True
    assert "Aplicado" not in result["summary"]
    if lost is None:
        assert "queued" in result["summary"].lower()
        return
    assert result["outcome_unknown"] is True
    assert result["queued_targets"] == ["SW1", "R1"][:lost]
    assert result["uncertain_target"] == ["SW1", "R1"][lost]
    assert "unknown" in result["summary"].lower()
    assert "do not retry" in result["summary"].lower()


@pytest.mark.parametrize("name", ["pt_apply_acl_object", "pt_remove_acl_object"])
@pytest.mark.parametrize(
    "receipt", [None, "", "private-detail", "null", "[]", '{"success":"false"}']
)
def test_unknown_acl_receipt_is_not_a_definite_negative(bound, name, receipt):
    """One submitted change can have taken effect even when no usable result returns."""
    bound.response = receipt
    answer = bound.call(name)
    assert "private-detail" not in answer
    result = json.loads(answer)
    assert result["sent"] is False
    assert result["outcome_unknown"] is True
    assert "may have" in result["summary"].lower()
    assert "do not retry" in result["summary"].lower()
    assert bound.calls.count(("submit", bound.first)) == 1
    assert bound.selections == 1


@pytest.mark.parametrize("name", ["pt_apply_acl_object", "pt_remove_acl_object"])
@pytest.mark.parametrize("error", ["router not found", "AclProcess not available"])
def test_acl_observed_precondition_refusal_stays_distinct(bound, name, error):
    """A missing router or process is reported before the generated mutation."""
    bound.response = json.dumps({"success": False, "error": error})
    result = json.loads(bound.call(name))
    assert result["sent"] is False
    assert error in result["summary"]
    assert not result.get("outcome_unknown")


@pytest.mark.parametrize(
    ("name", "receipt"),
    [
        ("pt_apply_acl_object", {"success": False, "error": "addAcl failed"}),
        ("pt_apply_acl_object", {"success": True, "added": "private-detail"}),
        ("pt_remove_acl_object", {"success": True, "removed": "private-detail"}),
    ],
)
def test_inconclusive_details_do_not_expose_private_text(bound, name, receipt):
    """Even a success flag cannot vouch for an ill-typed receipt."""
    bound.response = json.dumps(receipt)
    answer = bound.call(name)
    assert "private-detail" not in answer
    assert json.loads(answer)["outcome_unknown"] is True


@pytest.mark.parametrize(
    ("name", "receipt"),
    [
        ("pt_apply_acl_object", {"success": True, "added": 1, "cmdCount": 1}),
        ("pt_remove_acl_object", {"success": True, "removed": True}),
    ],
)
def test_acl_valid_response_retains_receipt_fields(bound, name, receipt):
    """A positive receipt still reports the original values."""
    bound.response = json.dumps(receipt)
    result = json.loads(bound.call(name))
    assert result["sent"] is True
    assert not result.get("outcome_unknown")
    if name == "pt_apply_acl_object":
        assert (result["added"], result["cmd_count"]) == (1, 1)
    else:
        assert result["removed"] is True


_NODE = r"""
const scenario = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const power = {R1:true, R2:true, R3:false};
const events = [];
function attempt(event) {
    events.push(event);
    if (scenario.faults.includes(event)) throw Error(event);
}
const devices = {};
for (const name of Object.keys(power)) {
    devices[name] = {
        getPower() { return power[name]; },
        setPower(value) {
            power[name] = value;
            attempt((value ? "on:" : "off:") + name);
        },
        skipBoot() { attempt("boot:" + name); },
        addModule(slot, type, model) {
            attempt("add:" + name + ":" + slot);
            return true;
        }
    };
}
const ipc = {network: () => ({getDevice: name => devices[name]})};
new Function("ipc", "allModuleTypes", scenario.script)(ipc, {"HWIC-2T":7});
console.log(JSON.stringify({events, power}));
"""


@pytest.mark.parametrize(
    ("faults", "insertions"),
    [
        ([], ["R1:0/0", "R1:0/1", "R2:0/0", "R3:0/0"]),
        (["off:R2"], []),
        (["add:R1:0/1"], ["R1:0/0", "R1:0/1"]),
        (["add:R1:0/0", "on:R1"], ["R1:0/0"]),
        (["add:R1:0/0", "boot:R1"], ["R1:0/0"]),
    ],
)
def test_module_batch_restores_power_after_exceptions(bound, faults, insertions):
    """Simulate exceptions after effects including an independent cleanup failure."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is unavailable")
    bound.inventory = json.dumps(
        {"devices": [{"name": name, "model": "2911"} for name in ("R1", "R2", "R3")]}
    )
    modules = [
        {"device": name, "slot": slot, "module": "HWIC-2T"}
        for name, slot in (("R1", "0/0"), ("R1", "0/1"), ("R2", "0/0"), ("R3", "0/0"))
    ]
    answer = json.loads(bound.call("pt_install_modules_batch", modules=modules))
    [script] = bound.scripts
    assert answer["sent"] is True
    assert "unverified" in answer["summary"]
    assert bound.selections == 1
    assert "try{" in script and "catch(" in script
    result = subprocess.run(
        [node, "-e", _NODE],
        input=json.dumps({"script": script, "faults": faults}),
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    observed = json.loads(result.stdout)
    assert observed["power"] == {"R1": True, "R2": True, "R3": False}
    events = observed["events"]
    assert [e for e in events if e.startswith("add:")] == [
        "add:" + x for x in insertions
    ]
    assert [e for e in events if e.startswith("off:")] == ["off:R1", "off:R2"]
    assert [e for e in events if e.startswith("on:")] == ["on:R1", "on:R2"]
    assert "boot:R2" in events
    assert "boot:R3" not in events
