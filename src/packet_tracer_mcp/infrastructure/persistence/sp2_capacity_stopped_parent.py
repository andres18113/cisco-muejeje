"""Read the sealed stopped capacity attempts, E13 to E17, from fixed archives."""

from __future__ import annotations

import os
import re
import stat
from collections import defaultdict
from pathlib import Path, PurePosixPath

from ...application.ports import sp2_capacity_campaign as campaigns
from ...domain.enterprise.services.sp2_capacity_stopped_evidence import (
    evidence_digest,
    evidence_object,
    require_fields,
    utc_time,
    verify_restored_stop,
    verify_stopped_attempt,
)
from ...shared.utils import resolve_within, safe_name_component

_ARCHIVE = Path("data/services/sp2-evidence-archive/e13")
_MANIFEST = "manifest.json"
_MEMBER_COUNT = 45
_MANIFEST_LIMIT = 16 * 1024
_MEMBER_LIMIT = 256 * 1024
_SHA256 = re.compile(r"[0-9a-f]{64}")
_RESTORED_MANIFEST = "MANIFEST.sha256"
_RESTORED_MEMBER_LIMIT = 4 * 1024 * 1024
# The accepted-capacity reader imports these checks by their earlier names.
_require = require_fields
_utc = utc_time
#: Each campaign that follows a restored stop: its archive and the stopped
#: campaign whose ledger that archive must hold.
_RESTORED_STOPS = {
    campaigns.CONTINUITY_CAMPAIGN_ID: (
        Path("data/services/sp2-evidence-archive/e14-stopped"),
        campaigns.RECOVERY_CAMPAIGN_ID,
    ),
    campaigns.ENABLE_CAMPAIGN_ID: (
        Path("data/services/sp2-evidence-archive/e15-stopped"),
        campaigns.CONTINUITY_CAMPAIGN_ID,
    ),
    campaigns.CONSOLE_CAMPAIGN_ID: (
        Path("data/services/sp2-evidence-archive/e16-stopped"),
        campaigns.ENABLE_CAMPAIGN_ID,
    ),
    campaigns.ENTRY_CAMPAIGN_ID: (
        Path("data/services/sp2-evidence-archive/e17-stopped"),
        campaigns.CONSOLE_CAMPAIGN_ID,
    ),
}


def capacity_predecessor_refusal(governed_root: Path, campaign_id: str) -> str:
    """Verify the stopped attempt a capacity campaign declares as predecessor."""
    pin = campaigns.stopped_parent_pin(campaign_id)
    if pin is None:
        return ""
    if campaign_id in _RESTORED_STOPS:
        return restored_stopped_parent_refusal(governed_root, pin, campaign_id)
    return stopped_capacity_parent_refusal(governed_root, pin)


def restored_stopped_parent_refusal(
    governed_root: Path,
    expected_manifest_sha256: str,
    campaign_id: str = campaigns.CONTINUITY_CAMPAIGN_ID,
) -> str:
    """Return an empty string only for the sealed, cleanly closed predecessor."""
    if not isinstance(expected_manifest_sha256, str) or not _SHA256.fullmatch(
        expected_manifest_sha256
    ):
        return "capacity_restored_parent_unpinned"
    try:
        root = governed_root.resolve(strict=True)
        fixed_archive, stopped_campaign = _RESTORED_STOPS[campaign_id]
        archive = resolve_within(root, *fixed_archive.parts)
        if archive != root / fixed_archive:
            raise ValueError("The fixed stopped archive is redirected.")
        manifest = _read_regular(archive / _RESTORED_MANIFEST, _MANIFEST_LIMIT)
        if evidence_digest(manifest) != expected_manifest_sha256:
            raise ValueError("The stopped manifest differs from its reviewed digest.")
        verify_restored_stop(_read_seal(archive, manifest), stopped_campaign)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return "capacity_restored_parent_unverified"
    return ""


def _read_seal(archive: Path, manifest: bytes) -> dict[str, bytes]:
    """Read exactly the files a `sha256sum` manifest lists, and no others."""
    members: dict[str, bytes] = {}
    for line in manifest.decode("utf-8").splitlines():
        digest, separator, name = line.partition("  ")
        parts = PurePosixPath(name).parts
        if (
            not separator
            or not _SHA256.fullmatch(digest)
            or not parts
            or PurePosixPath(name).as_posix() != name
            or name in members
        ):
            raise ValueError("Invalid stopped manifest row.")
        path = resolve_within(archive, *parts)
        raw = _read_regular(archive.joinpath(*parts), _RESTORED_MEMBER_LIMIT)
        if path != archive.joinpath(*parts) or evidence_digest(raw) != digest:
            raise ValueError("A stopped member differs from its manifest.")
        members[name] = raw
    present = {
        path.relative_to(archive).as_posix()
        for path in archive.rglob("*")
        if path.is_symlink() or not path.is_dir()
    }
    if present != {*members, _RESTORED_MANIFEST}:
        raise ValueError("The stopped archive holds files outside its manifest.")
    return members


def stopped_capacity_parent_refusal(
    governed_root: Path, expected_manifest_sha256: str
) -> str:
    """Return an empty string only for a verified stopped E13 capture."""
    if not isinstance(expected_manifest_sha256, str) or not _SHA256.fullmatch(
        expected_manifest_sha256
    ):
        return "capacity_stopped_parent_unpinned"
    try:
        root = governed_root.resolve(strict=True)
        archive = resolve_within(root, *_ARCHIVE.parts)
        if archive != root / _ARCHIVE:
            raise ValueError("The fixed E13 archive is redirected.")
        manifest_raw = _read_regular(archive / _MANIFEST, _MANIFEST_LIMIT)
        if evidence_digest(manifest_raw) != expected_manifest_sha256:
            raise ValueError("E13 manifest differs from its reviewed digest.")
        manifest = evidence_object(manifest_raw)
        members = _read_members(archive, manifest["files"])
        verify_stopped_attempt(manifest, members, campaigns.SUCCESSOR_CAMPAIGN_ID)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return "capacity_stopped_parent_unverified"
    return ""


def _read_regular(path: Path, limit: int) -> bytes:
    metadata = path.lstat()
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_size > limit
        or path.resolve(strict=True) != path
    ):
        raise ValueError("E13 member is redirected, nonregular or oversized.")
    with path.open("rb") as file:
        raw = file.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("E13 member exceeds its read limit.")
    return raw


def _read_members(archive: Path, catalog: object) -> dict[str, bytes]:
    if not isinstance(catalog, dict) or len(catalog) != _MEMBER_COUNT:
        raise ValueError("Incorrect E13 manifest inventory size.")
    directories: dict[PurePosixPath, set[str]] = defaultdict(set)
    directories[PurePosixPath(".")].add(_MANIFEST)
    for name, digest in catalog.items():
        path = PurePosixPath(name)
        if (
            path.as_posix() != name
            or not 1 <= len(path.parts) <= 3
            or any(safe_name_component(part, "") != part for part in path.parts)
            or name == _MANIFEST
            or not isinstance(digest, str)
            or not _SHA256.fullmatch(digest)
        ):
            raise ValueError("Invalid E13 manifest member.")
        for child in (path, *path.parents[:-1]):
            directories[child.parent].add(child.name)
    if any(path.as_posix() in catalog for path in directories):
        raise ValueError("E13 member is also a catalog directory.")
    if directories[PurePosixPath(".")] != {
        _MANIFEST,
        "commissioning",
        "launcher",
        "operator-exit-census.json",
        "qualification.json",
        "wmi-native-probe.log",
    }:
        raise ValueError("E13 manifest differs from the capture layout.")
    for relative, children in directories.items():
        directory = archive.joinpath(*relative.parts)
        if directory.resolve(strict=True) != directory:
            raise ValueError("An E13 catalog directory is redirected.")
        with os.scandir(directory) as entries:
            remaining = children.copy()
            for entry in entries:
                if entry.name not in remaining:
                    raise ValueError("An E13 archive entry is outside the manifest.")
                remaining.remove(entry.name)
            if remaining:
                raise ValueError("An E13 manifest member is missing.")

    members = {}
    for name, digest in catalog.items():
        path = PurePosixPath(name)
        resolved = resolve_within(archive, *path.parts)
        if resolved != archive.joinpath(*path.parts):
            raise ValueError("An E13 catalog member is redirected.")
        raw = _read_regular(resolved, _MEMBER_LIMIT)
        if evidence_digest(raw) != digest:
            raise ValueError("E13 member differs from its manifest digest.")
        members[name] = raw
    return members
