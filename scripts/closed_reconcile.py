"""Read a sealed failed deployment. A consistent prefix never permits replay."""

import argparse
import hashlib
import json
import os
import re
import stat
from pathlib import Path

from packet_tracer_mcp.shared.utils import resolve_within, safe_name_component
from scripts.build_closed_agent import ROOT, _constant
from scripts.closed_audit import _number, _reject, _unique
from scripts.closed_iot import interrupted_iot
from scripts.closed_plan import compile_plan


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("Inconsistent sealed deployment")


def _read(file: Path, limit: int) -> bytes:
    info = file.lstat()
    _require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit
    )
    with file.open("rb") as stream:
        data = stream.read(info.st_size + 1)
    _require(len(data) == info.st_size)
    return data


def _inventory(root: Path, pin: str) -> dict[str, bytes]:
    """Check the complete file set and parse only the very bytes hashed."""
    _require(root.resolve(strict=True) == root)
    index = _read(root / "SHA256SUMS", 4_000_000)
    _require(hashlib.sha256(index).hexdigest() == pin)
    expected = {}
    for line in index.decode("ascii").splitlines():
        digest, key = line.split("  ", 1)
        _require(key not in expected)
        expected[key] = digest
    files = {}
    budget = 64_000_000
    for folder in root.iterdir():
        if folder.name == "SHA256SUMS":
            continue
        _require(folder.name in {"monitor", "records", "watch", "provenance"})
        _require(folder.resolve() == folder and folder.is_dir())
        for path in folder.iterdir():
            key = path.relative_to(root).as_posix()
            _require(key in expected and safe_name_component(path.name) == path.name)
            _require(resolve_within(root, folder.name, path.name) == path)
            limit = 4 * 1024**2 if key == "monitor/memory.csv" else 1_000_000
            data = _read(path, min(budget, limit))
            budget -= len(data)
            _require(hashlib.sha256(data).hexdigest() == expected.pop(key))
            if key != "monitor/memory.csv":
                files[key] = data
    _require(not expected)
    return files


def _object(data: bytes) -> dict:
    row = json.loads(
        data.decode("utf-8-sig"),
        object_pairs_hook=_unique,
        parse_constant=_reject,
        parse_float=_number,
    )
    _require(isinstance(row, dict))
    return row


def reconcile(folder: Path, trial: str, sha256: str) -> dict:
    """Classify an interrupted radio journal or raise OSError or ValueError."""
    _require(bool(re.fullmatch("[a-f0-9]{32}", trial)))
    files = _inventory(Path(os.path.abspath(folder)), sha256)
    plan = compile_plan(ROOT, "full")
    try:
        ticket = files["records/entry.json"]
        _require(ticket == files["monitor/issued.txt"] == files["records/permit.json"])
        entry = _object(ticket)
        _require(set(entry) == {"trial", "session", "role", "build", "issued"})
        _require(type(entry["issued"]) is int and 0 < entry["issued"] < 2**53)
        manifest = _object(files["provenance/manifest.json"])
        run = files["provenance/grant-panel.txt"].decode("utf-8-sig").splitlines()[0]
        session = files["monitor/session.txt"].decode("utf-8-sig").strip()
        source = files["monitor/source.sha256"].decode("utf-8-sig").strip()
        bound = _object(files["monitor/BOUND.json"])
        (final,) = [s for s in ("FAILED", "CLEAN") if f"monitor/{s}.json" in files]
        closed = _object(files[f"monitor/{final}.json"])
        _require(
            entry["trial"] == trial == manifest["trial"] and entry["role"] == "deploy"
        )
        _require(manifest["module"] == "org.ciscomuejeje.agent")
        _require(any(row["file"] == "deployment/iot.js" for row in manifest["inputs"]))
        _require(entry["build"] == manifest["build"] and entry["session"] == session)
        _require(source == manifest["source_sha256"] and manifest["profile"] == "full")
        _require(
            manifest["plan_sha256"]
            == hashlib.sha256(_constant("CM_PLAN", plan)).hexdigest()
        )
        _require(all(re.fullmatch("[a-f0-9]{32}", v) for v in (run, session)))
        _require(all(re.fullmatch("[a-f0-9]{64}", v) for v in (source, entry["build"])))
        _require(bound["status"] == "BOUND" and closed["status"] == final)
        _require(bound["custody"] is True and bound["jobMember"] is True)
        _require(closed["jobMember"] is True and type(closed["number"]) is int)
        _require(type(bound["number"]) is int and bound["number"] > 0)
        _require(bool(re.fullmatch("[1-9][0-9]*", bound["startTicks"])))
        _require(closed["run"] == run == bound["run"])
        _require(
            closed["number"] == bound["number"]
            and closed["startTicks"] == bound["startTicks"]
        )
        _require(type(closed["jobActive"]) is int and closed["jobActive"] == 0)
        _require(
            not {
                "records/result.json",
                "records/document.json",
                "records/topology.json",
                "records/before-save.json",
            }.intersection(files)
        )
        if final == "CLEAN" or "records/failure.json" in files:
            failure = _object(files["records/failure.json"])
            _require(
                failure["step"] == "apply"
                and bool(re.fullmatch("[A-Z][A-Z0-9_]{1,60}", failure["code"]))
            )
        events = {}
        for key, data in files.items():
            if key.startswith("records/iot-"):
                _require(key.endswith(".json"))
                events[Path(key).stem] = _object(data)
        return dict(
            trial=trial,
            run=run,
            session=session,
            build=entry["build"],
            sha256=sha256,
            **interrupted_iot(plan, events),
        )
    except (KeyError, TypeError, IndexError, RecursionError) as exc:
        raise ValueError("Incomplete or malformed evidence") from exc


def main(argv: list[str] | None = None) -> int:
    """Print a read-only classification. Return zero only for a consistent prefix."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--trial", required=True)
    parser.add_argument(
        "--sha256", required=True, help="independent SHA-256 pin of SHA256SUMS"
    )
    args = parser.parse_args(argv)
    try:
        result = reconcile(args.folder, args.trial, args.sha256)
    except (OSError, ValueError):
        print(json.dumps(dict(status="INVALID", verified=False, replay_allowed=False)))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
