"""Bind one controller to a new session without recycling its request identities."""

import os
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


def discover(root: Path, build: str, *, mutation: bool) -> tuple[AgentIdentity, int]:
    """Require exactly one fresh agent. Older uncertain mutations quarantine writes."""
    live = []
    try:
        for folder in root.iterdir():
            if not ID.fullmatch(folder.name):
                continue
            session = checked(root, folder.name)
            if mutation and any(
                child.name.startswith("mutation-") and child.name.endswith(".pending")
                for child in session.iterdir()
            ):
                raise AgentError("PRIOR_MUTATION_UNRESOLVED")
            doc = read_object(checked(session, "engine.json"))
            heartbeat = doc.get("heartbeat_ms")
            if doc.get("state") == "stopped" or (
                type(heartbeat) is int and int(time.time() * 1000) - heartbeat > 10000
            ):
                continue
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
