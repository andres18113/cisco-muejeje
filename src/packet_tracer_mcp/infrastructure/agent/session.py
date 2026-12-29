"""Bind one controller to a new session without recycling its request identities."""

import hashlib
import json
import os
import stat
import time
from pathlib import Path

from ...application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
    AgentRequest,
    RequestKey,
)
from ...shared.utils import resolve_within, safe_name_component
from .ios import IOS_FIELDS
from .protocol import BUILD, ID, arguments, identity_for, read_object, receipt


def checked(base: Path, *parts: str) -> Path:
    """Refuse substituted directories and external or malformed components."""
    if any(safe_name_component(part) != part for part in parts):
        raise AgentError("INVALID_PATH")
    try:
        path = resolve_within(base, *parts)
        if path != base.joinpath(*parts):
            raise AgentError("SUBSTITUTED_PATH")
        return path
    except (ValueError, OSError, RuntimeError) as exc:
        raise AgentError("INVALID_PATH") from exc


def mailbox_root(root: Path | None) -> Path:
    """Resolve the configured mailbox without creating agent-owned directories."""
    if root is None:
        local = os.environ.get("LOCALAPPDATA")
        if not local or not Path(local).is_absolute():
            raise AgentError("LOCALAPPDATA_UNAVAILABLE")
        root = checked(Path(local).resolve(), "packet-tracer-mcp", "agent", "v1")
    return root.resolve()


def _require_plain(metadata: os.stat_result, mode: int) -> None:
    """Refuse junctions and symbolic links before scanning or reading an entry."""
    if stat.S_IFMT(metadata.st_mode) != mode or (
        getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise AgentError("INVALID_PATH")


def _session_document(folder: os.DirEntry[str], mutation: bool) -> dict:
    """Only inspect direct entries. A stale engine can still block a mutation."""
    _require_plain(folder.stat(follow_symlinks=False), stat.S_IFDIR)
    engine = None
    with os.scandir(folder.path) as entries:
        for entry in entries:
            name = entry.name
            if (
                mutation
                and name.lower().startswith("mutation-")
                and name.lower().endswith(".pending")
                and not _discard_confirmed(Path(folder.path), name)
            ):
                raise AgentError("PRIOR_MUTATION_UNRESOLVED")
            if name == "engine.json":
                engine = entry
                if not mutation:
                    break
    if engine is None:
        raise AgentError("SESSION_UNREADABLE")
    _require_plain(engine.stat(follow_symlinks=False), stat.S_IFREG)
    return read_object(Path(engine.path))


def discover(root: Path, build: str, *, mutation: bool) -> tuple[AgentIdentity, int]:
    """Require exactly one fresh agent. Older uncertain mutations quarantine writes."""
    try:
        return _scan(root, build, mutation)
    except AgentError as exc:
        if exc.code not in ("SESSION_UNREADABLE", "MALFORMED_DOCUMENT"):
            raise
    # Cisco updates engine.json in place. Reinspect all sessions before
    # publication. Never repeat a submitted request or a mutation.
    time.sleep(0.02)
    return _scan(root, build, mutation)


def _scan(root: Path, build: str, mutation: bool) -> tuple[AgentIdentity, int]:
    live = []
    try:
        with os.scandir(checked(root)) as folders:
            for folder in folders:
                if not ID.fullmatch(folder.name):
                    continue
                doc = _session_document(folder, mutation)
                heartbeat = doc.get("heartbeat_ms")
                if doc.get("state") == "stopped" or (
                    type(heartbeat) is int
                    and int(time.time() * 1000) - heartbeat > 10000
                ):
                    continue
                checked(root, folder.name, "engine.json")
                identity = identity_for(doc, folder.name, build)
                live.append((identity, doc["last_seq"]))
    except OSError as exc:
        raise AgentError("SESSION_UNREADABLE") from exc
    if not live:
        raise AgentError("NO_LIVE_SESSION")
    if len(live) != 1:
        raise AgentError("MULTIPLE_SESSIONS")
    return live[0]


def persist(path: Path, body: str) -> None:
    """Create a host-owned record once and flush it before publication."""
    with path.open("xb") as stream:
        stream.write(body.encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())


def _discard_evidence(folder: Path, op: str, observation: str, pin: str) -> dict:
    """Bind one terminal IOS failure to a later observation in a stopped lab."""

    def require(valid: object) -> None:
        if not valid:
            raise AgentError("DISPOSAL_UNPROVEN")

    require(
        all(
            isinstance(v, str) and ID.fullmatch(v)
            for v in (folder.name, op, observation)
        )
    )
    require(isinstance(pin, str) and BUILD.fullmatch(pin))
    engine = read_object(checked(folder, "engine.json"))
    require(engine.get("state") == "stopped" and engine.get("version") == "1.1.0")
    require(
        engine.get("module") == "org.ciscomuejeje.agent"
        and engine.get("session") == folder.name
    )
    require(engine.get("pt") == "9.0.1.0858" and BUILD.fullmatch(engine["build"]))
    require(type(engine["last_seq"]) is int and 3 <= engine["last_seq"] <= 10000)
    require(
        not any(checked(folder, "in").iterdir())
        and not any(checked(folder, "mark").iterdir())
    )
    identity = AgentIdentity(
        engine["build"],
        engine["pt"],
        folder.name,
        frozenset(engine["capabilities"]),
        engine["module"],
        engine["version"],
    )
    journal = checked(folder, f"mutation-{op}.pending")
    request = read_object(journal)
    name = request["name"]
    require(
        name in IOS_FIELDS
        and name in identity.capabilities
        and request["install"] == pin
    )
    args = arguments(AgentRequest(name, request["args"]))
    target = args["name"]
    require(isinstance(target, str) and target.startswith("CM-LAB-"))
    failure = read_object(checked(folder, "out", f"{op}.json"))
    require(type(request["seq"]) is int and request["seq"] >= 2)
    key = RequestKey(folder.name, request["seq"], op)
    require(request["session"] == folder.name and request["op"] == op)
    raw = journal.read_text(encoding="utf-8")
    require(receipt(failure, key, name, raw, identity).outcome == "UNKNOWN")
    seen = read_object(checked(folder, "out", f"{observation}.json"))
    require(type(seen["seq"]) is int and key.seq < seen["seq"] <= engine["last_seq"])
    read_key = RequestKey(folder.name, seen["seq"], observation)
    body = json.loads(seen["request"])
    require(
        body
        == dict(
            v=1,
            session=folder.name,
            op=observation,
            seq=seen["seq"],
            name="lab.observe",
            args={},
            deadline_ms=body["deadline_ms"],
        )
    )
    result = receipt(seen, read_key, "lab.observe", seen["request"], identity)
    value = result.value
    require(result.outcome == "COMPLETED" and isinstance(value, dict))
    require(value["state"] == "OWNED" and value["code"] == "OK")
    names = [row["name"] for row in value["devices"]]
    require(names.count(target) == 1 and all(n.startswith("CM-LAB-") for n in names))
    evidence = json.dumps([engine, raw, failure, seen], sort_keys=True, allow_nan=False)
    return {
        "session": folder.name,
        "op": op,
        "observation": observation,
        "install": pin,
        "outcome": "UNKNOWN",
        "disposition": "DISCARDED_UNSAVED_LAB",
        "sha256": hashlib.sha256(evidence.encode()).hexdigest(),
    }


def record_discard(
    root: Path, session: str, op: str, observation: str, pin: str, *, discarded: bool
) -> None:
    """Record the operator's independent confirmation. Never mutate historical records."""
    if discarded is not True:
        raise AgentError("DISPOSAL_UNPROVEN")
    folder = checked(mailbox_root(root), session)
    try:
        evidence = _discard_evidence(folder, op, observation, pin)
        persist(checked(folder, f"discard-{op}.json"), json.dumps(evidence))
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        RecursionError,
    ) as exc:
        raise AgentError("DISPOSAL_UNPROVEN") from exc


def _discard_confirmed(folder: Path, name: str) -> bool:
    """Recheck the sidecar and original evidence. Any disagreement keeps quarantine."""
    op = name.removeprefix("mutation-").removesuffix(".pending")
    if name != f"mutation-{op}.pending" or not ID.fullmatch(op):
        return False
    try:
        saved = read_object(checked(folder, f"discard-{op}.json"))
        return saved == _discard_evidence(
            folder, op, saved["observation"], saved["install"]
        )
    except (
        AgentError,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        RecursionError,
    ):
        return False
