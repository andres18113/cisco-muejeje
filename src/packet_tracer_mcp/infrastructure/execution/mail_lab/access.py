"""Bind the Windows principal and the existing local bridge ACL."""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

from packet_tracer_mcp.infrastructure.execution.file_bridge import bridge_dir
from packet_tracer_mcp.shared.utils import resolve_within


def directory(path):
    """Inspect a non-redirected directory on Python 3.11 and newer."""
    if not path.is_absolute() or path.drive.startswith("\\\\"):
        raise ValueError("local root")
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or not info.st_ino
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or path.resolve(strict=True) != path
    ):
        raise ValueError("redirected root")
    return info.st_dev, info.st_ino


def cohort(facts, uid):
    """Validate the exact local SID set and return a stable ordering."""
    if (
        type(facts) is dict
        and facts == {"uid": facts.get("uid"), "group": "", "retired": [], "local": []}
        and type(facts["uid"]) is str
        and re.fullmatch(r"S-1-5-21-(?:[0-9]+-){3}[0-9]+", facts["uid"])
        and hashlib.sha256(
            b"SP3B6C-operator/" + facts["uid"].encode("ascii")
        ).hexdigest()
        == uid
    ):
        return facts.copy()
    if (
        type(facts) is not dict
        or set(facts) != {"uid", "group", "retired", "local"}
        or any(
            type(facts[k]) is not list or len(facts[k]) != 2
            for k in ("local", "retired")
        )
    ):
        raise ValueError("host group")
    local = [facts["uid"], facts["group"], *facts["local"]]
    all_ids = [*local, *facts["retired"]]
    if (
        not all(
            type(s) is str and re.fullmatch(r"S-1-5-21-(?:[0-9]+-){3}[0-9]+", s)
            for s in all_ids
        )
        or len(set(all_ids)) != 6
        or hashlib.sha256(
            b"SP3B6C-operator/" + facts["uid"].encode("ascii")
        ).hexdigest()
        != uid
    ):
        raise ValueError("host identity")
    machine = facts["uid"].rsplit("-", 1)[0]
    if any((sid.rsplit("-", 1)[0] == machine) != (sid in local) for sid in all_ids):
        raise ValueError("host scope")
    return dict(facts, local=sorted(facts["local"]), retired=sorted(facts["retired"]))


def mailbox():
    """Require the local user profile before consulting any mailbox metadata."""
    profile = os.environ.get("LOCALAPPDATA")
    if not profile:
        raise ValueError("no local profile")
    target = Path(profile) / "packet-tracer-mcp" / "bridge"
    if not target.is_absolute() or target != bridge_dir():
        raise ValueError("mailbox path")
    return target


def host(uid):
    """Confirm the governed local user and its same-machine sandbox cohort."""
    if sys.platform != "win32":
        raise OSError("host")
    target = mailbox()
    for path in (target.parent.parent, target.parent, target):
        directory(path)
    shell = resolve_within(
        Path(os.environ["SystemRoot"]),
        "System32",
        "WindowsPowerShell",
        "v1.0",
        "powershell.exe",
    )
    raw = subprocess.check_output(
        [
            str(shell),
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(Path(__file__).resolve().with_name("Cohort.ps1")),
        ],
        timeout=15,
    )
    return cohort(json.loads(raw), uid)


def policy(path, host_roles):
    """Only the same local access mask or a user-private equivalent."""
    import win32security as security

    render = security.ConvertSidToStringSid
    descriptor = security.GetFileSecurity(
        str(path),
        security.DACL_SECURITY_INFORMATION
        | security.OWNER_SECURITY_INFORMATION
        | security.GROUP_SECURITY_INFORMATION,
    )
    assigned = descriptor.GetSecurityDescriptorDacl()
    if not assigned:
        raise ValueError("no dacl")
    rules = []
    for i in range(assigned.GetAceCount()):
        entry = assigned.GetAce(i)
        if len(entry) != 3:
            raise ValueError("unsupported ACL entry")
        (kind, flags), access, sid = entry
        rules.append((kind, flags, access, render(sid)))
    if not eligible(
        render(descriptor.GetSecurityDescriptorOwner()),
        host_roles["uid"],
        rules,
        host_roles["group"],
        tuple(host_roles["retired"]),
        protected=bool(
            descriptor.GetSecurityDescriptorControl()[0] & security.SE_DACL_PROTECTED
        ),
    ):
        raise ValueError("directory access")
    return hashlib.sha256(bytes(descriptor)).hexdigest()


def check(uid, roots):
    """Pin the mailbox, account and deployment roots."""
    roles = host(uid)
    for root in roots:
        before = directory(root)
        if not policy(root, roles) or directory(root) != before:
            raise ValueError("unstable directory")
    return roles


CORE_IDS = ("S-1-5-18", "S-1-5-32-544")


def eligible(owner, uid, rows, group, orphans, *, protected=False):
    """Only local owner, administrators and system, or the measured sandbox cohort."""
    if owner != uid or type(rows) is not list or not uid or uid in CORE_IDS:
        return False
    if group:
        if len(orphans) != 2 or len({*CORE_IDS, uid, group, *orphans}) != 6:
            return False
    elif group != "" or orphans:
        return False
    basic = {*CORE_IDS, uid}
    rights = "S-1-3-4"
    private = {*CORE_IDS, rights}
    known = basic | {group, *orphans} if group else basic
    if rights in known:
        return False
    sids = set()
    for row in rows:
        if type(row) is not tuple or len(row) != 4:
            return False
        kind, flags, access, sid = row
        if not all(type(n) is int for n in row[:3]) or type(sid) is not str:
            return False
        if kind != 0 or sid in sids or sid not in known | {rights}:
            return False
        if sid in basic or sid == rights:
            if flags not in (3, 19) or access != 2032127:
                return False
        elif flags != 19 or access != 1245631:
            return False
        sids.add(sid)
    if rights in sids:
        return (
            protected is True and sids == private and all(row[1] == 3 for row in rows)
        )
    return sids == basic or sids == known


def principal():
    """Read the Windows process token SID. Preserve only a scoped digest."""
    import re

    output = subprocess.check_output(
        [
            str(Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"),
            "/user",
            "/fo",
            "csv",
            "/nh",
        ],
        timeout=5,
    )
    match = re.fullmatch(rb'"[^"]+","(S-1-[0-9-]+)"', output.strip())
    if match is None:
        raise ValueError("missing Windows principal")
    return hashlib.sha256(b"SP3B6C-operator/" + match[1]).hexdigest()
