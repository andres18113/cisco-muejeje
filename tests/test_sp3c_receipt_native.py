"""Verify the native A1 subprocess boundary without a process, network or host."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from test_sp3c_receipt_authority import case as case
from test_sp3c_receipt_authority import pair as pair
from test_sp3c_receipt_authority import setup_record as setup_record
from test_sp3c_receipt_authority import synthetic_process as synthetic_process
from test_sp3c_receipt_authority import trial as trial

from scripts.sp3_mail_operator import receipt_authority as auth
from scripts.sp3_mail_operator import receipt_native as native
from scripts.sp3_mail_operator.receipt_session import ReceiptSessionError

PRIVATE = "untrusted-private-detail"


@pytest.fixture
def process(trial, monkeypatch):
    """Connect the parent's binary in/out to the single native verifier."""
    calls = []
    monkeypatch.setenv("UNRELATED_SECRET", PRIVATE)
    monkeypatch.setattr(native, "_storage", lambda scope: trial.storage)
    monkeypatch.setattr(native, "_host", lambda: None)
    monkeypatch.setattr(native.status, "check_source", lambda sha: None)

    def run(command, **options):
        wire = options.pop("input")
        assert command[:4] == [
            "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
        ]
        assert "scripts.sp3_mail_operator.receipt_native" in command[-1]
        assert " -E -s -B " in command[-1]
        assert (
            options["stderr"] == subprocess.DEVNULL
            and options["stdout"] == subprocess.PIPE
        )
        assert options["cwd"] == "/mnt/c/Windows" and not options.get("shell", False)
        assert options["close_fds"] and set(options["env"]) <= {"WSL_INTEROP"}
        assert 0 < options["timeout"] <= 45
        order = trial.order
        assert all(
            value not in str(command)
            for value in (PRIVATE, order.seal, order.subject, order.pin)
        )
        assert all(
            value.encode() not in wire
            for value in (
                PRIVATE,
                order.approval.grant.message_ref,
                str(trial.directory),
                "mail-access.json",
                "token_sha256",
            )
        )
        assert not trial.file.exists()
        calls.append(wire)
        status, output = native._verify(wire)
        return SimpleNamespace(returncode=status, stdout=output)

    monkeypatch.setattr(
        native,
        "subprocess",
        SimpleNamespace(
            run=run,
            PIPE=subprocess.PIPE,
            DEVNULL=subprocess.DEVNULL,
            TimeoutExpired=subprocess.TimeoutExpired,
        ),
    )
    trial.parent = auth._Authority(
        trial.order, trial.directory, str(trial.directory), native._invoke
    )
    trial.process_calls = calls
    return trial


def test_fixed_reader_uses_the_supervisors_original_order(process):
    """Reconstruct only the sealed references from the real native fixture."""
    trial = process
    raw = trial.run()
    assert trial.parent.phase == "complete" and not trial.file.exists()
    calls = [json.loads(message) for message in trial.process_calls]
    assert len(calls) == len({row["nonce"] for row in calls}) == 3
    assert all(row["seal"] == trial.order.seal for row in calls)
    assert [row["head"] for row in calls] == [
        trial.history.heads[i].hex() for i in (2, 2, 0)
    ]
    assert (
        calls[-1]["observation"]
        == json.loads(raw)["client_receipt"]["provenance"]["observation_sha256"]
    )
    assert trial.case.backend.wire.events.count("send") == 1


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "grant",
        "seal",
        "campaign",
        "expiry",
        "rights",
        "root",
        "scope",
        "subject",
        "duplicate",
        "trailing",
        "oversize",
    ],
)
def test_no_unbound_order_can_reach_storage(process, monkeypatch, fault):
    """Reject schema drift, unapproved reconstruction, stale references and aliases."""
    trial = process
    message = native._request(trial.order, b"+" * 32, "")
    fields = json.loads(message)
    if fault == "extra":
        fields["path"] = PRIVATE
    if fault in ("grant", "campaign"):
        fields["approval"][fault] = "1" * 64
    if fault in ("seal", "root", "subject"):
        fields[fault] = "3" * 64
    if fault == "rights":
        fields["approval"]["read"] = 1
    if fault == "expiry":
        fields["approval"]["expires_at"] = 1
    if fault == "scope":
        fields["scope"] = "../another"
    raw = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    if fault == "duplicate":
        raw = b'{"head":"duplicate",' + raw[1:]
    if fault == "trailing":
        raw += message
    if fault == "oversize":
        raw += b"x" * 17000
    opened = []
    monkeypatch.setattr(auth, "read_native", lambda *a: opened.append(True))
    code, output = native._verify(raw)
    assert code != 0 and output == b"" and not opened


@pytest.mark.parametrize(
    "fault", ["stale", "extra", "timeout", "foreign", "garbage", "exit", "interrupted"]
)
def test_unconfirmed_child_exits_revoke_without_debug_output(
    process, monkeypatch, fault
):
    """Never accept an old, extra or partial answer even after a successful exit."""
    trial = process
    run = native.subprocess.run

    def changed(command, **kwargs):
        if fault == "timeout":
            raise subprocess.TimeoutExpired(PRIVATE, 1, output=PRIVATE.encode())
        if fault == "interrupted":
            raise OSError(PRIVATE)
        if fault == "stale":
            request = json.loads(kwargs["input"])
            request["nonce"] = "c" * 64
            kwargs["input"] = (
                json.dumps(request, sort_keys=True, separators=(",", ":")).encode()
                + b"\n"
            )
        result = run(command, **kwargs)
        assert result.returncode == 0
        if fault == "extra":
            result.stdout += result.stdout
        if fault == "foreign":
            result.stdout = result.stdout.replace(b"VERIFIED", b"UNKNOWN")
        if fault == "garbage":
            result.stdout = PRIVATE.encode()
        if fault == "exit":
            result.returncode = 99
        return result

    monkeypatch.setattr(native.subprocess, "run", changed)
    with pytest.raises(ReceiptSessionError):
        trial.run()
    assert not trial.file.exists() and trial.parent.phase == "blocked"
    assert trial.case.backend.wire.events.count("send") == 1 and not trial.case.events
    assert len(trial.process_calls) == int(fault not in ("timeout", "interrupted"))
    expected = {"timeout": "TIMEOUT", "exit": "PROCESS", "interrupted": "PROCESS"}
    assert trial.parent.failure == "A1_NATIVE_" + expected.get(fault, "ANSWER")


def test_default_supervisor_never_invokes_a_reader_without_os_admission(
    trial, monkeypatch
):
    """The built-in reader must remain behind the same supervisor admission."""
    monkeypatch.setattr(auth, "sys", SimpleNamespace(platform="unknown"))
    with pytest.raises(ValueError), auth.supervise(trial.order):
        pytest.fail("entered the supervisor without OS admission")
    assert not trial.calls and not trial.file.exists()


def test_only_native_checkout_can_select_storage(tmp_path, monkeypatch):
    """Derive a single private A1 directory and exclude redirected hosts."""
    base = tmp_path / "SP2-qualification"
    root = base / "SP3C-A1-82-private"
    root.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(native.status, "ROOT", base / "cisco-muejeje")
    assert native._storage("sp3c-a1-82") == root
    for alias in ("../sp3c-a1-82", "sp3c-a2-82", "SP3C-A1-82", "sp3c-a1-82/"):
        with pytest.raises(ValueError):
            native._storage(alias)
    monkeypatch.setattr(native.status, "ROOT", base / "other")
    with pytest.raises(ValueError):
        native._storage("sp3c-a1-82")


def test_host_admits_only_a_fixed_isolated_pipe(monkeypatch):
    """Ambient credentials, console use and non-isolated entry must be refused."""
    pipe = SimpleNamespace(isatty=lambda: False)
    flags = SimpleNamespace(ignore_environment=1, no_user_site=1)
    host = SimpleNamespace(
        platform="win32",
        argv=[native.__file__],
        flags=flags,
        dont_write_bytecode=True,
        pycache_prefix=None,
        stdin=pipe,
        stdout=pipe,
    )
    monkeypatch.setattr(native, "sys", host)
    monkeypatch.setattr(
        native, "os", SimpleNamespace(environ={"SystemRoot": "Windows"})
    )
    native._host()
    for attr, replacement in [
        ("platform", "linux"),
        ("argv", [native.__file__, "extra"]),
        ("stdin", SimpleNamespace(isatty=lambda: True)),
        ("stdout", SimpleNamespace(isatty=lambda: True)),
        ("dont_write_bytecode", False),
        ("pycache_prefix", PRIVATE),
        ("flags", SimpleNamespace(ignore_environment=0, no_user_site=1)),
        ("flags", SimpleNamespace(ignore_environment=1, no_user_site=0)),
    ]:
        with monkeypatch.context() as patch, pytest.raises(ValueError):
            patch.setattr(host, attr, replacement)
            native._host()
    for key in ("PT_MCP_BRIDGE_TOKEN", "PYTHONPATH", "UNRELATED_SECRET"):
        with monkeypatch.context() as patch, pytest.raises(ValueError):
            patch.setitem(native.os.environ, key, PRIVATE)
            native._host()


def test_unconfirmed_source_never_reopens_the_database(process, monkeypatch):
    """An unexpected OS or revision is a fixed stage, without private detail."""
    message = native._request(process.order, b"+" * 32, "")

    def refused(*_):
        raise RuntimeError(PRIVATE)

    monkeypatch.setattr(native.status, "check_source", refused)
    monkeypatch.setattr(native, "_storage", lambda *_: pytest.fail("opened storage"))
    assert native._verify(message) == (22, b"")


def test_empty_private_frame_returns_only_a_fixed_stage(monkeypatch):
    """Refuse empty stdin before source, identity or grant lookup."""
    from io import BytesIO

    output = BytesIO()
    monkeypatch.setattr(native, "_host", lambda: None)
    monkeypatch.setattr(
        native,
        "sys",
        SimpleNamespace(
            stdin=SimpleNamespace(buffer=BytesIO()),
            stdout=SimpleNamespace(buffer=output),
        ),
    )
    assert native._main() == 21 and not output.getvalue()


def test_child_finishing_after_the_permit_expires_returns_no_report(
    process, monkeypatch
):
    """Even an exact reply cannot cross the order's original deadline."""
    trial = process
    expires = trial.order.approval.expires_at
    message = native._request(trial.order, b"+" * 32, "")
    timestamps = iter((expires - 1, expires))
    monkeypatch.setattr(native, "time", SimpleNamespace(time=lambda: next(timestamps)))
    monkeypatch.setattr(auth, "read_native", lambda *_: PRIVATE)
    assert native._verify(message) == (25, b"")
