"""Bind the public job to its checked-out Windows worker and private bridge."""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from packet_tracer_mcp.adapters.service_session import observe_source_tree
from packet_tracer_mcp.application.use_cases.mail_flow import Approval, digest, require
from packet_tracer_mcp.infrastructure.execution.bridge_token import token_path
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import DEFAULT_PORT
from packet_tracer_mcp.infrastructure.execution.mail_lab import access, graph
from packet_tracer_mcp.infrastructure.execution.mail_lab.pulse import Pulse

from .lifecycle import EXE, census, qt_count, quiet

ROOT = Path(__file__).resolve().parents[5]


def configure(git: str) -> None:
    """Use only the native checkout's isolated interpreter and reviewed Git directory."""
    require(
        sys.platform == "win32" and sys.flags.isolated and sys.dont_write_bytecode,
        "native_interpreter",
    )
    require(
        Path.cwd().resolve() == ROOT and not os.getenv("PT_MCP_BRIDGE_TOKEN"),
        "native_environment",
    )
    if git:
        path = Path(git)
        require(
            path.is_absolute() and (path / "git.exe").is_file() and ";" not in git,
            "native_git",
        )
        if os.environ["PATH"].split(";")[0] != git:
            os.environ["PATH"] = git + ";" + os.environ["PATH"]
    # Multiple inherited editions register conflicting TypeData in Windows PowerShell.
    # Use the matching inbox cmdlets for this process tree only.
    os.environ["PSModulePath"] = str(
        Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/Modules"
    )
    os.environ["PT_MCP_GOVERNED_ROOT"] = str(ROOT)
    require(
        ImportIsolationPreflight(ROOT).ensure_isolated().isolated, "native_identity"
    )


def _files() -> str:
    paths = (
        subprocess.check_output(
            [
                "git",
                "ls-files",
                "-z",
                "--",
                "src",
                "scripts/sp3",
                "pyproject.toml",
                "uv.lock",
                "docs/engineering/change-briefs/sp3-public-flow.md",
            ],
            cwd=ROOT,
            timeout=10,
        )
        .decode("utf-8")
        .split("\0")
    )
    names = {v for v in paths if v}
    files = {
        p.relative_to(ROOT).as_posix()
        for d in ("src", "scripts/sp3")
        for p in (ROOT / d).rglob("*")
        if p.suffix.lower() in {".py", ".pyd", ".ps1", ".cs", ".dll", ".exe"}
    }
    require(files and files <= names, "untracked_native_sources")
    h = hashlib.sha256()
    for name in sorted(names):
        p = ROOT / name
        require(p.resolve(strict=True) == p and p.is_file(), "native_source_path")
        h.update(name.encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def fingerprint() -> dict:
    """Identify native sources, installed PT image, profile and Python without exporting secrets."""
    require(ImportIsolationPreflight(ROOT).ensure_isolated().isolated, "native_imports")
    current = observe_source_tree(ROOT)
    require(
        current.dirty is False and current.sha and current.tree, "dirty_native_source"
    )
    require(EXE.is_file() and EXE.resolve(strict=True) == EXE, "packet_tracer_image")
    with EXE.open("rb") as image:
        binary = hashlib.file_digest(image, "sha256").hexdigest()
    profile = access.principal()
    inventory = digest(
        [
            current.sha,
            current.tree,
            _files(),
            str(ROOT),
            str(EXE),
            binary,
            sys.version,
            sys.executable,
            profile,
            os.environ["COMPUTERNAME"],
            access.directory(access.mailbox()),
            access.policy(access.mailbox(), access.host(profile)),
            hashlib.sha256(graph.persisted(token_path()).encode("ascii")).hexdigest(),
        ]
    )
    return dict(source=current.sha, tree=current.tree, inventory=inventory)


def validate(grant: Approval) -> None:
    """Do not silently substitute an interpreter, package, host, image or approval."""
    require(
        fingerprint()
        == dict(source=grant.source, tree=grant.tree, inventory=grant.inventory),
        "native_inventory_changed",
    )
    require(
        time.time() < grant.expires <= time.time() + grant.limit.seconds + 125,
        "approval_expired",
    )


def preflight(*, locked=False) -> Pulse:
    """Prove host quiescence before taking ownership or starting the owned process."""
    # Never serve a probe. An occupied listener or command port fails before launch.
    for port in (DEFAULT_PORT, 44961):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", port))
    pulse = Pulse(ROOT, access.principal())
    state = census()
    require(
        quiet(state) and state["campaign_lock_present"] is locked and qt_count() == 0,
        "host_occupied",
    )
    require(pulse.idle() and graph.persisted(token_path()), "bridge_unavailable")
    return pulse
