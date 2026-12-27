"""Bind one controller to a new session without recycling its request identities."""

import os
import stat
import time
from pathlib import Path

from ...application.ports.packet_tracer_agent import AgentError, AgentIdentity
from ...shared.utils import resolve_within, safe_name_component
from .protocol import ID, identity_for, read_object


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
