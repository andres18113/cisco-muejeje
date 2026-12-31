"""Reconcile interrupted, sealed radio prefixes without resuming the lab."""

import hashlib
import json
from pathlib import Path

import pytest

from scripts.build_closed_agent import ROOT, render
from scripts.closed_iot import _assignment, audit_iot, interrupted_iot
from scripts.closed_plan import compile_plan
from scripts.closed_reconcile import main, reconcile

TRIAL, SESSION, RUN = "a" * 32, "b" * 32, "c" * 32


@pytest.fixture(scope="module")
def plan():
    """Compile the canonical plan once."""
    return compile_plan(ROOT, "full")


def journal(plan):
    """Construct the allowlist and one station journal with ordered receipts."""
    aps, clients, _ = _assignment(plan)
    events = {}

    def add(key, **row):
        events["iot-" + key] = dict(row, seq=len(events) + 1)

    n = 0
    for ap, group in aps.items():
        for i, method in enumerate(
            ["entry"] * len(group) + ["allow", "enable", "label"]
        ):
            n += 1
            station = group[i] if method == "entry" else None
            add(f"intent-{n}", name=ap, method=method, station=station)
            add(
                f"ap-{n}",
                name=ap,
                method=method,
                entries=min(i + 1, len(group)),
                aligned=method == "label",
            )
    name, ap = next(iter(clients.items()))
    add(f"intent-{n + 1}", name=name, method="discovery", station=None)
    add("request-0", name=name, ap=ap, at=123)
    add("response-0", name=name, ap=ap, first=200, second=700)
    return events


def test_interruptions(plan):
    """Distinguish acknowledgments from unsatisfied intents and station requests."""
    events = journal(plan)
    for i, state in [
        (1, "EFFECT_UNKNOWN"),
        (2, "PREFIX_ONLY"),
        (-2, "EFFECT_UNKNOWN"),
        (-1, "RESPONSE_UNKNOWN"),
        (len(events), "PREFIX_ONLY"),
    ]:
        prefix = dict(list(events.items())[:i])
        report = interrupted_iot(plan, prefix)
        assert report["status"] == state
        assert report["verified"] is False and report["replay_allowed"] is False
        assert report["events"] == len(prefix)


@pytest.mark.parametrize(
    "key, field, value",
    [
        ("iot-intent-1", "seq", True),
        ("iot-intent-1", "station", "foreign"),
        ("iot-ap-1", "entries", 0),
        ("iot-request-0", "ap", "wrong"),
        ("iot-response-0", "second", 699),
    ],
)
def test_invalid_events(plan, key, field, value):
    """Apply the production journal reader to each prefix."""
    events = journal(plan)
    events[key][field] = value
    with pytest.raises(ValueError):
        interrupted_iot(plan, events)


def seal(root: Path) -> str:
    """Pin individual copies and their listing."""
    files = sorted(p for p in root.glob("*/*") if p.is_file())
    data = "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root).as_posix()}\n"
        for p in files
    ).encode()
    (root / "SHA256SUMS").write_bytes(data)
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(scope="module")
def manifest():
    """Bind the radio journal fixture to the current full plan."""
    return json.loads(render("full", TRIAL, integrated=True)["manifest.json"])


@pytest.fixture
def copy(tmp_path, plan, manifest):
    """Build a synthetic stopped process and a single pending intent."""
    root = tmp_path / TRIAL
    owner = dict(run=RUN, number=23, startTicks="123", jobMember=True, custody=True)
    items = {
        "provenance/manifest.json": manifest,
        "provenance/grant-panel.txt": RUN + "\n",
        "monitor/session.txt": SESSION,
        "monitor/source.sha256": manifest["source_sha256"],
        "monitor/BOUND.json": dict(owner, status="BOUND"),
        "monitor/FAILED.json": dict(owner, status="FAILED", jobActive=0),
        "records/entry.json": dict(
            role="deploy",
            trial=TRIAL,
            build=manifest["build"],
            session=SESSION,
            issued=123,
        ),
        "records/iot-intent-1.json": journal(plan)["iot-intent-1"],
    }
    items["monitor/issued.txt"] = items["records/permit.json"] = items[
        "records/entry.json"
    ]
    for k, value in items.items():
        p = root / k
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text(
            value if isinstance(value, str) else json.dumps(value), encoding="utf-8"
        )
    return root


def test_crash_and_drain(copy, capsys):
    """Accept a clean process exit only with an independent failure record."""
    digest = seal(copy)
    assert main([str(copy), "--trial", TRIAL, "--sha256", digest]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "EFFECT_UNKNOWN" and report["session"] == SESSION
    assert seal(copy) == digest
    failed = copy / "monitor/FAILED.json"
    closed = json.loads(failed.read_bytes())
    failed.unlink()
    (copy / "monitor/CLEAN.json").write_text(json.dumps(dict(closed, status="CLEAN")))
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, seal(copy))
    (copy / "records/failure.json").write_text(
        json.dumps(dict(step="apply", code="MEMORY_DRAIN", seq=50, position=1))
    )
    assert reconcile(copy, TRIAL, seal(copy))["status"] == "EFFECT_UNKNOWN"


def test_reject_evidence_drift(copy):
    """Detect mismatched pins, unexpected records and incomplete chronology."""
    digest = seal(copy)
    with pytest.raises(ValueError):
        reconcile(copy, SESSION, digest)
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, "f" * 64)
    (copy / "records/iot-response-0.json").write_text("{}")
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, digest)
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, seal(copy))


@pytest.mark.parametrize(
    "name, field, value",
    [
        ("monitor/issued.txt", "issued", 124),
        ("records/permit.json", "trial", RUN),
        ("monitor/FAILED.json", "jobActive", False),
        ("monitor/FAILED.json", "run", SESSION),
        ("records/entry.json", "build", "1" * 64),
        ("records/entry.json", "session", RUN),
        ("provenance/manifest.json", "plan_sha256", "0" * 64),
    ],
)
def test_reject_foreign_owner(copy, name, field, value):
    """Reject inconsistent identities even with an updated digest."""
    p = copy / name
    p.write_text(json.dumps(dict(json.loads(p.read_bytes()), **{field: value})))
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, seal(copy))


def test_reject_duplicate_fields_and_pins(copy):
    """Never let a repeated key hide a contradictory receipt or inventory row."""
    entry = copy / "records/entry.json"
    entry.write_bytes(b'{"role":"foreign",' + entry.read_bytes()[1:])
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, seal(copy))
    entry.write_bytes(entry.read_bytes().replace(b'"role":"foreign",', b""))
    seal(copy)
    listing = copy / "SHA256SUMS"
    rows = listing.read_bytes()
    repeated = rows + rows.splitlines(keepends=True)[0]
    listing.write_bytes(repeated)
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, hashlib.sha256(repeated).hexdigest())


def test_ambiguity_returns_no_rights(copy, capsys):
    """Even a perfectly resealed journal cannot select between two dispositions."""
    (copy / "monitor/CLEAN.json").write_text("{}")
    args = [str(copy), "--trial", TRIAL, "--sha256", seal(copy)]
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "INVALID",
        "verified": False,
        "replay_allowed": False,
    }


@pytest.mark.parametrize("end", [None, {"seq": False}, {"code": "CORROBORATED"}])
def test_acceptance_still_needs_a_valid_end(plan, end):
    """Keep the stopped-prefix path unreachable from the acceptance reader."""
    errors = []

    def check(ok, key):
        errors.append((ok, key))

    result = audit_iot(plan, lambda key: end, check)
    assert result == {"code": "INVALID", "verified": False}
    assert errors == [(False, "iot-end")]


def test_bounded_external_profile(copy):
    """Hash the private monitor trace independently of radio chronology."""
    profile = copy / "monitor/memory.csv"
    profile.write_bytes(b" " * (4 * 1024**2))
    assert reconcile(copy, TRIAL, seal(copy))["status"] == "EFFECT_UNKNOWN"
    with profile.open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, seal(copy))


@pytest.mark.parametrize("name", ["monitor/issued.txt", "records/permit.json"])
def test_no_missing_ticket_copy(copy, name):
    """Every independently captured copy of the permit must be present."""
    (copy / name).unlink()
    with pytest.raises(ValueError):
        reconcile(copy, TRIAL, seal(copy))
