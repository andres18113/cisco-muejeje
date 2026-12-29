"""Exercise one public batch with a synthetic Qt pipe and independent IPC."""

import io
import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_sp3_private_diagnostics import _row

from packet_tracer_mcp.adapters.cli.mail_lab import delivery
from packet_tracer_mcp.application.use_cases.mail_flow import Refused
from packet_tracer_mcp.infrastructure.execution.mail_lab import qt
from packet_tracer_mcp.infrastructure.execution.mail_lab.qt import (
    binding,
    pipe,
    private_contract,
    proof,
    receipt,
    tab_contract,
)

DEVICES = {
    "HQ-DEFAULT-ACCESS-SW-01": "IE-2000",
    "HQ-DEFAULT-PC-01": "PC-PT",
    "HQ-DEFAULT-PC-02": "PC-PT",
    "HQ-DEFAULT-SERVER-01": "Server-PT",
}
RECIPIENT = "HQ-DEFAULT-PC-02"
ONE = ("user01@mail.example", "Connectivity Test.")
TWO = ("user02@mail.example", "SP3 Mail 000002")
SCHEDULE = [
    "dialog.before",
    "reserve.open",
    "dialog.dialog",
    "dialog.save",
    "capture.save",
    "reserve.save",
    "dialog.baseline",
    "capture.baseline",
    "reserve.receive",
    "dialog.fetched",
    "capture.fetched",
    "dialog.released",
    "capture.closed",
]


def test_canonical_driver_loads_from_an_isolated_process(tmp_path):
    """Use the editable package outside the checkout without importing scripts."""
    check = """
import sys
from pathlib import Path

before = tuple(sys.path)
from packet_tracer_mcp.adapters.cli.mail_lab.delivery import native_receipt

driver = native_receipt()
assert driver.__name__ == "packet_tracer_mcp.infrastructure.execution.mail_lab.qt.receipt"
assert driver.ROOT == Path(sys.argv[1])
assert not any(name.startswith("scripts.sp3") for name in sys.modules)
assert tuple(sys.path) == before
"""
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            check,
            str(Path(__file__).resolve().parents[1]),
        ],
        cwd=tmp_path,
        timeout=30,
        check=True,
    )


@pytest.mark.parametrize(
    "module", [qt, binding, pipe, private_contract, proof, receipt, tab_contract]
)
def test_foreign_driver_origin_is_refused(monkeypatch, module):
    """Every module in the Qt launch and proof path belongs to the approved tree."""
    monkeypatch.setattr(module, "__file__", __file__)
    with pytest.raises(Refused, match="qt_origin"):
        delivery.native_receipt()


def test_a_foreign_script_or_wheel_cannot_supply_the_checkout(monkeypatch, tmp_path):
    """Refuse alternate native helpers and installations outside the source tree."""
    with monkeypatch.context() as patch:
        patch.setattr(binding, "RECEIPT_SCRIPT", Path(__file__))
        with pytest.raises(Refused, match="qt_origin"):
            delivery.native_receipt()
    monkeypatch.setattr(delivery, "ROOT", tmp_path)
    with pytest.raises(Refused, match="qt_origin"):
        delivery.native_receipt()


class _Sink(io.BytesIO):
    def __init__(self):
        super().__init__()
        self.sent = []

    def write(self, data):
        self.sent.append(data.strip())
        return super().write(data)


class _Peer:
    def __init__(self, batch, target, fault, code):
        result = _row("A1")
        result["Diagnostic"].update(
            Profile=batch.profile(target),
            Rows=batch.devices,
            Matched=batch.devices,
            Shapes=[batch.devices, 7],
        )
        result["Window"] = dict(
            Row=2,
            Clipped=0,
            Reveal="none",
            Visible=True,
            WaitMs=825,
            Selected=-1,
            Steps=0,
            Changed=0,
            First=-1,
            Last=-1,
        )
        result["Tab"]["Mail"].update(Rows=batch.messages)
        lines = [
            "authorize:" + batch.profile(target),
            "observe",
            "save",
            "baseline",
            "fetched",
        ]
        fault(result, lines)
        self.stdin = _Sink()
        self.stdout = io.BytesIO(
            ("\n".join([*lines, json.dumps(result), ""])).encode("ascii")
        )
        self.code = code

    def wait(self, timeout):
        return self.code

    def poll(self):
        return self.code


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """Run the actual framing and decoder without launching PowerShell."""
    state = SimpleNamespace(
        calls=[],
        keys=[],
        capture=True,
        reserve=True,
        deny="",
        invalidate="",
        code=0,
        peer=None,
        fault=lambda result, lines: None,
        isolated=True,
        stale=False,
    )

    def start(batch, target):
        assert target == state.target
        state.peer = _Peer(batch, target, state.fault, state.code)
        return state.peer

    def exchange(label, js):
        assert "\n" not in js and "//" not in js
        params, _ = json.JSONDecoder().raw_decode(js.removeprefix("var c="))
        assert params["target"] == RECIPIENT and params["pid"] == state.target.pid
        assert params["names"] == ["HQ-DEFAULT-PC-01", RECIPIENT]
        state.calls.append("dialog." + label)
        state.keys.append(params["key"])
        dialog = "absent" if label in ("before", "released") else "recipient"
        if label == "dialog" and getattr(state, "absent", False):
            dialog = "absent"
        return {
            "key": state.keys[0] if state.stale else params["key"],
            "pid": params["pid"],
            "accessible": False,
            "logical": True,
            "state": "other" if state.invalidate == label else dialog,
        }

    def answer(kind, label):
        step = kind + "." + label
        state.calls.append(step)
        return False if step == state.deny else getattr(state, kind)

    monkeypatch.setattr(binding.Batch, "start", start)
    monkeypatch.setattr(
        receipt,
        "ImportIsolationPreflight",
        lambda root: SimpleNamespace(
            ensure_isolated=lambda: SimpleNamespace(isolated=state.isolated)
        ),
    )
    state.target = receipt.NativeTarget(12, 34, 56, 78, tmp_path / "CANCEL")
    state.kwargs = dict(
        devices=DEVICES,
        recipient=RECIPIENT,
        expected=[ONE, TWO, ONE],
        exchange=exchange,
        reserve=lambda phase: answer("reserve", phase),
        capture=lambda phase: answer("capture", phase),
        deadline=time.monotonic() + 30,
        cancelled=lambda: False,
    )
    state.run = lambda: receipt.receive(state.target, **state.kwargs)
    return state


@pytest.mark.parametrize("count", [1, 2, 5, 8, 19, 32])
def test_one_save_and_receive_for_a_whole_batch(rig, count):
    """Use all table rows, repeated senders and a new post-close challenge."""
    rig.kwargs["expected"] = ([ONE, TWO] * 16)[:count]
    result = rig.run()
    assert result.verified and result.restored and result.reason == "none"
    assert result.observations["rows"] == count
    assert result.observations["reads"] == 4
    assert result.observations["window"]["WaitMs"] == 825
    assert rig.calls == SCHEDULE
    assert len(set(rig.keys)) == 6
    assert rig.peer.stdin.sent == [b"allow", b"recipient", b"allow", b"allow", b"allow"]
    assert result.protocol["exited"] and result.protocol["complete"]
    assert not rig.target.cancel.exists()
    assert "user01" not in repr(result)


@pytest.mark.parametrize("step", [s for s in SCHEDULE if not s.startswith("dialog.")])
def test_each_denial_stops_new_effects(rig, step):
    """A negative permission or bad IPC reading cannot release another effect."""
    rig.deny = step
    result = rig.run()
    assert not result.verified
    cleanup = ["dialog.released"] if step == "capture.fetched" else []
    assert rig.calls == SCHEDULE[: SCHEDULE.index(step) + 1] + cleanup
    if step != "capture.closed":
        assert rig.peer.stdin.sent[-1] == b"stop"


@pytest.mark.parametrize(
    "phase", ["before", "dialog", "save", "baseline", "fetched", "released"]
)
def test_another_dialog_is_never_permission(rig, phase):
    """Keep focus and absence checks distinct at every action boundary."""
    rig.invalidate = phase
    result = rig.run()
    assert not result.verified
    cleanup = ["dialog.released"] if phase == "fetched" else []
    assert rig.calls == SCHEDULE[: SCHEDULE.index("dialog." + phase) + 1] + cleanup
    if phase == "released":
        assert not result.restored


@pytest.mark.parametrize(
    "fault", ["stale", "isolation", "cancel", "deadline", "boolean"]
)
def test_preconditions_and_freshness(rig, fault):
    """Guard the current process, explicit permissions and challenge freshness."""
    if fault == "stale":
        rig.stale = True
    if fault == "isolation":
        rig.isolated = False
    if fault == "cancel":
        rig.target.cancel.touch()
    if fault == "deadline":
        rig.kwargs["deadline"] = time.monotonic() - 1
    if fault == "boolean":
        rig.reserve = 1
    result = rig.run()
    assert not result.verified and "reserve.save" not in rig.calls
    if fault in ("isolation", "cancel", "deadline"):
        assert rig.peer is None and not rig.calls


@pytest.mark.parametrize(
    "fault", ["recipient", "count", "row", "exit", "release", "hidden"]
)
def test_ui_proof_is_independent_of_callback_success(rig, fault):
    """Reject wrong role, missing messages, UI drift and uncertain cleanup."""

    def amend(result, lines):
        if fault == "recipient":
            result["Diagnostic"]["Profile"] = "B" + "0" * 64
        if fault == "count":
            result["Diagnostic"].update(Rows=5, Matched=5, Shapes=[5, 7])
        if fault == "row":
            result["Tab"]["Mail"]["Rows"] = 1
        if fault == "release":
            result["Released"] = False
        if fault == "hidden":
            result["Tab"]["Mail"]["Subject"] = False

    rig.fault = amend
    rig.code = int(fault == "exit")
    result = rig.run()
    assert not result.verified
    if fault in ("recipient", "count", "release", "exit"):
        assert not result.restored


@pytest.mark.parametrize(
    "fault", ["challenge", "again", "omitted", "lost", "exception"]
)
def test_faults_after_a_possible_effect_never_trigger_replay(rig, fault):
    """Revoke the helper on protocol drift and return only bounded details."""

    def amend(result, lines):
        if fault == "challenge":
            lines[0] = "authorize:B" + "0" * 64
        if fault == "again":
            lines[3] = "save"
        if fault == "omitted":
            del lines[2]
        if fault == "lost":
            del lines[4:]

    def capture(phase):
        rig.calls.append("capture." + phase)
        if phase == "fetched":
            raise OSError("synthetic-private-value")
        return True

    rig.fault = amend
    if fault == "exception":
        rig.kwargs["capture"] = capture
    result = rig.run()
    assert not result.verified and "synthetic-private-value" not in repr(result)
    assert rig.calls.count("reserve.save") <= 1
    assert rig.calls.count("reserve.receive") == int(fault in ("lost", "exception"))
    assert "capture.closed" not in rig.calls
    if fault == "challenge":
        assert not rig.calls
    if fault != "lost":
        assert result.protocol["revoked"] and rig.target.cancel.exists()


@pytest.mark.parametrize(
    "changed",
    [
        None,
        {"Row": -1},
        {"Row": len(DEVICES)},
        {"Clipped": True},
        {"Clipped": -1},
        {"Visible": False},
        {"Visible": 1},
        {"WaitMs": -1},
        {"WaitMs": 3001},
        {"WaitMs": False},
        {"Selected": 2},
        {"Reveal": "scroll"},
        {"Reveal": "untrusted"},
        {"Steps": True},
        {"Steps": -1},
        {"Steps": 1, "Changed": 1, "Clipped": 1},
        {"Steps": 33, "Changed": 33, "First": 0, "Last": 1, "Clipped": 1},
        {"Steps": 1, "Changed": 0, "First": 0, "Last": 1, "Clipped": 1},
        {"Steps": 1, "Changed": 2, "First": 0, "Last": 1, "Clipped": 1},
        {"Steps": 1, "Changed": 1, "First": 0, "Last": 1},
        {"First": 1, "Last": 0},
        {"First": 0, "Last": len(DEVICES)},
        {"Last": 0},
        {"Changed": False},
        {"Text": "untrusted"},
    ],
)
def test_discard_invalid_or_unbounded_window_evidence(rig, changed):
    """A returned click requires proof of visibility on the approved row."""

    def amend(result, lines):
        if changed is None:
            del result["Window"]
        else:
            result["Window"].update(changed)

    rig.fault = amend
    result = rig.run()
    assert not result.verified and not result.restored
    assert "window" not in result.observations
    assert "untrusted" not in repr(result)


@pytest.mark.parametrize("method", ["scroll", "maximize"])
def test_visibility_adjustment_within_one_open_reservation(rig, method):
    """A clipped row can be exposed once before the click."""

    def amend(result, lines):
        result["Window"].update(Clipped=1, Reveal=method, WaitMs=3000)

    rig.fault = amend
    result = rig.run()
    assert result.verified and result.observations["window"]["Reveal"] == method
    assert rig.calls == SCHEDULE


@pytest.mark.parametrize("method", ["none", "maximize"])
def test_a_measured_scroll_never_adds_a_recipient_or_mail_action(rig, method):
    """Accept the exposed row only after every requested step has advanced."""

    def amend(result, lines):
        result["Window"].update(
            Clipped=1, Reveal=method, Steps=1, Changed=1, First=0, Last=1
        )

    rig.fault = amend
    result = rig.run()
    assert result.verified and result.observations["window"]["Changed"] == 1
    assert rig.calls == SCHEDULE


def test_unmoved_table_stops_before_recipient_click_and_reports_release(rig):
    """Do not retry an uncertain movement or issue any further reservation."""

    def amend(result, lines):
        del lines[1:]
        result.update(
            Attempted=False,
            Returned=False,
            Shown=False,
            Confirmed=False,
            CloseReturned=False,
            Released=False,
            Tab=None,
        )
        result["Diagnostic"].update(
            Phase="cell", Cause="bounds", ObserveAttempted=False, ObserveReturned=False
        )
        result["Click"].update(
            Stage="not_requested", Bound=False, Down=False, Up=False, CaptureFree=False
        )
        result["Window"].update(
            Clipped=1, Visible=False, Steps=1, Changed=0, First=0, Last=1, WaitMs=-1
        )

    rig.fault = amend
    result = rig.run()
    assert not result.verified and result.restored
    assert result.observations["window"]["Steps"] == 1
    assert result.observations["window"]["Changed"] == 0
    assert rig.calls == ["dialog.before", "reserve.open", "dialog.released"]


def test_absent_after_click_preserves_the_reading_and_releases_without_retry(rig):
    """Model the stopped third recipient in the original public DHCP run."""

    def amend(result, lines):
        del lines[2:]
        result.update(Shown=False, Confirmed=False, CloseReturned=False, Tab=None)
        result["Diagnostic"].update(Phase="observe", Cause="unconfirmed")
        result["Window"].update(WaitMs=3000, Selected=1)

    rig.absent = True
    rig.fault = amend
    result = rig.run()
    assert not result.verified and result.restored
    assert result.observations["window"]["Selected"] == 1
    assert result.observations["dialog"] == "absent"
    assert rig.calls == [
        "dialog.before",
        "reserve.open",
        "dialog.dialog",
        "dialog.released",
    ]
    assert rig.peer.stdin.sent == [b"allow", b"absent"]


def test_private_roles_do_not_accept_a_public_challenge(tmp_path):
    """Keep the private proof, decoder and worker limited to their original roles."""
    target = receipt.NativeTarget(1, 2, 3, 4, tmp_path / "CANCEL")
    batch = binding.bind(DEVICES, RECIPIENT, [ONE, TWO])
    with pytest.raises(ValueError):
        private_contract.decode_configured(
            b"{}", "recipient", profile=batch.profile(target)
        )
    with pytest.raises(ValueError):
        private_contract.decode_batch(b"{}", "recipient", profile="A1", devices=4)
    denied = Mock(side_effect=AssertionError("unexpected callback"))
    with pytest.raises(ValueError):
        pipe.exchange(
            batch.profile(target),
            False,
            denied,
            denied,
            denied,
            denied,
            denied,
            pipe.Trace(),
        )
    denied.assert_not_called()
    row = _row("A1")["Tab"]["Mail"] | {"Rows": 2}
    assert proof.rows_match(row, 2)
    assert not proof.rows_match(row, True)
    assert not proof.matches(
        row,
        {
            "save": (True, "empty"),
            "baseline": (True, "empty"),
            "fetched": (False, "exact"),
        },
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"expected": []},
        {"expected": [ONE] * 33},
        {"expected": [(ONE[0], "Connectivity Test.\n")]},
        {"expected": [(ONE[0], "SP3 Mail 000001;other")]},
        {"expected": [("user01@mail.example|more", ONE[1])]},
        {"recipient": "HQ-DEFAULT-SERVER-01"},
        {"devices": DEVICES | {"OTHER": "Server-PT"}},
        {"devices": DEVICES | {"X=Y": "PC-PT"}},
        {"devices": DEVICES | {"OTHER": "Unknown"}},
        {"devices": DEVICES | {f"PC{i}": "PC-PT" for i in range(29)}},
    ],
)
def test_forbid_ambiguous_or_unbounded_bindings(rig, changes):
    """Stop before contact when native input falls outside the batch contract."""
    rig.kwargs.update(changes)
    assert rig.run().reason == "binding"
    assert rig.peer is None and not rig.calls


@pytest.mark.parametrize("fault", ["pid", "handle", "path"])
def test_reject_ambiguous_native_targets(rig, fault):
    """Never coerce a boolean, reuse a handle or accept arbitrary stop paths."""
    if fault == "pid":
        rig.target = replace(rig.target, pid=True)
    elif fault == "handle":
        rig.target = replace(rig.target, log=rig.target.document)
    else:
        rig.target = replace(rig.target, cancel=rig.target.cancel.with_name("OTHER"))
    assert rig.run().reason == "binding"
    assert rig.peer is None and not rig.calls


def test_fixed_launch_does_not_inherit_private_material(monkeypatch, tmp_path):
    """Keep credentials, bodies and user-selectable commands out of the worker."""
    monkeypatch.setenv("SP3_DESK", "SP3D" + "a" * 32)
    monkeypatch.setenv("PT_MCP_BRIDGE_TOKEN", "synthetic-private-value")
    spawn = Mock()
    monkeypatch.setattr(binding.subprocess, "Popen", spawn)
    target = receipt.NativeTarget(1, 2, 3, 4, tmp_path / "CANCEL")
    batch = binding.bind(DEVICES, RECIPIENT, [ONE])
    assert batch.start(target) is spawn.return_value
    spawn.assert_called_once()
    (args,), options = spawn.call_args
    assert args[0] == str(pipe._SHELL)
    assert args[1:5] == ["-NoProfile", "-NonInteractive", "-Mta", "-File"]
    assert (
        Path(args[5])
        == Path(__file__).resolve().parents[1] / "scripts/sp3/public_qt/Receipt.ps1"
    )
    assert options["env"]["SP3_BATCH"] == batch.payload
    assert "PT_MCP_BRIDGE_TOKEN" not in options["env"]
    assert "user01" not in repr(args)
    assert options["stderr"] == subprocess.DEVNULL
    assert binding.bind(DEVICES, RECIPIENT, [ONE]).profile(target) != batch.profile(
        target
    )
    assert batch.profile(replace(target, ticks=5)) != batch.profile(target)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows UI Automation assemblies")
def test_csharp_batch_controls_without_any_desktop(monkeypatch, tmp_path):
    """Compile the same C# and check count, pairing, stability and binding."""
    check = Path(__file__).parent / "fixtures/sp3/PublicReceiptCheck.ps1"
    result = subprocess.run(
        [
            str(pipe._SHELL),
            "-NoProfile",
            "-NonInteractive",
            "-Mta",
            "-File",
            str(check),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=40,
        check=True,
    )
    monkeypatch.setattr(binding.secrets, "token_hex", lambda size: "a" * (size * 2))
    devices = {"P1": "PC-PT", "P2": "PC-PT", "S": "Server-PT"}
    rows = [
        (email.replace("mail.example", "example.test"), subject)
        for email, subject in (ONE, TWO, ONE)
    ]
    target = receipt.NativeTarget(1, 2, 3, 4, tmp_path / "CANCEL")
    assert (
        result.stdout.strip()
        == binding.bind(devices, "P2", rows).profile(target).encode()
    )
