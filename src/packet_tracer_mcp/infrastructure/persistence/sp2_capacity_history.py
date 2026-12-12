"""Resolve immutable SP-2 episode history by sealed path and digest."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

from ...application.use_cases.server_pt_campaign import SP2_CAMPAIGN
from ...shared.utils import resolve_within

E10_MANIFEST_SHA256 = "055fadc591055c6b89b2846eaa6d114bb5e866ce93104b2dee2876942b5f223a"
E11_MANIFEST_SHA256 = "0d77f8a9ab2d9ee376125a00d4fb4eb3f231fdff2a23648f8e2aae3a8b492f1e"
CAMPAIGN_PREFIX = f"data/commissioning/{SP2_CAMPAIGN.campaign_id}/"
_CURRENT_STATUS = CAMPAIGN_PREFIX + "current-status.json"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_ATTEMPT = re.compile(r"[0-9a-f]{32}")


def digest(raw: bytes) -> str:
    """Hash the original artifact bytes."""
    return hashlib.sha256(raw).hexdigest()


class SealedArchive:
    """Verify the fixed archive's complete inventory and read only sealed bytes."""

    def __init__(self, root: Path, manifest_sha256: str) -> None:
        """Check the reviewed manifest and every archive member."""
        self.root = root
        with resolve_within(root, "MANIFEST.sha256").open("rb") as file:
            manifest = file.read(1024 * 1024 + 1)
        if len(manifest) > 1024 * 1024 or digest(manifest) != manifest_sha256:
            raise ValueError("Parent manifest differs from the reviewed pin.")
        self.digests: dict[str, str] = {}
        for line in manifest.decode("utf-8").splitlines():
            expected, _, name = line.partition("  ")
            path = PurePosixPath(name)
            if (
                _DIGEST.fullmatch(expected) is None
                or not name
                or path.as_posix() != name
                or path.is_absolute()
                or ".." in path.parts
                or any(char in name for char in "\\:")
                or name in self.digests
            ):
                raise ValueError("Invalid parent manifest entry.")
            self.digests[name] = expected
        actual = {
            path.relative_to(root).as_posix()
            for path in root.rglob("*")
            if path.is_file()
        }
        if actual != {"MANIFEST.sha256", *self.digests}:
            raise ValueError("Parent archive inventory differs from the seal.")
        for name in self.digests:
            self.read(name)

    def read(self, name: str) -> bytes:
        """Return verified original bytes for a member of the manifest."""
        expected = self.digests[name]
        path = resolve_within(self.root, name)
        if path.relative_to(self.root).as_posix() != name:
            raise ValueError("Parent evidence path is redirected.")
        raw = path.read_bytes()
        if digest(raw) != expected:
            raise ValueError("Parent evidence differs from its seal.")
        return raw

    def mapping(self, name: str) -> dict[str, Any]:
        """Read one sealed JSON object."""
        data = json.loads(self.read(name))
        if not isinstance(data, dict):
            raise ValueError("Parent evidence is not a JSON object.")
        return data


def _indexed_entries(archive: SealedArchive) -> dict[str, tuple[str, int]]:
    index = archive.mapping("store/index.json")
    if index["campaign_id"] != SP2_CAMPAIGN.campaign_id:
        raise ValueError("Index belongs to another campaign.")
    entries = {}
    for item in index["files"]:
        name = item["path"]
        key = PurePosixPath(name)
        if (
            name in entries
            or not name.startswith((CAMPAIGN_PREFIX, "data/services/"))
            or key.as_posix() != name
            or ".." in key.parts
            or any(char in name for char in "\\:")
            or _DIGEST.fullmatch(item["sha256"]) is None
            or type(item["bytes"]) is not int
            or item["bytes"] < 0
        ):
            raise ValueError("Index has invalid or duplicate entries.")
        entries[name] = item["sha256"], item["bytes"]
    return entries


def _metadata(raw: bytes) -> tuple[str, int]:
    return digest(raw), len(raw)


class CampaignSnapshot:
    """Read a cumulative store, referencing sealed predecessor bytes in place."""

    def __init__(
        self,
        archive: SealedArchive,
        historical: tuple[SealedArchive, ...] = (),
        inherited: dict[str, tuple[str, int]] | None = None,
    ) -> None:
        """Bind the cumulative index to its local bytes and inherited references."""
        self.archive = archive
        self.entries = _indexed_entries(archive)
        self.history = historical
        self.inherited = inherited if inherited is not None else {}
        if any(
            self.entries.get(name) != expected
            for name, expected in self.inherited.items()
        ):
            raise ValueError("A historical index entry disappeared or changed.")
        expected_local = {
            "store/" + path.removeprefix(CAMPAIGN_PREFIX)
            for path in self.entries.keys() - self.inherited.keys()
            if path.startswith(CAMPAIGN_PREFIX)
        }
        local = {name for name in archive.digests if name.startswith("store/")}
        if local != {*expected_local, "store/index.json"}:
            raise ValueError("Store must contain exactly the newly sealed files.")
        for name in expected_local:
            self.read(name)

    def read(self, name: str) -> bytes:
        """Read store members at their original sealed location."""
        key = CAMPAIGN_PREFIX + name.removeprefix("store/")
        sources = self.history if key in self.inherited else (self.archive,)
        for archive in sources:
            if name in archive.digests:
                raw = archive.read(name)
                if _metadata(raw) == self.entries[key]:
                    return raw
        raise ValueError("Indexed store member does not match its sealed locator.")

    def mapping(self, name: str) -> dict[str, Any]:
        """Read a sealed store JSON object."""
        data = json.loads(self.read(name))
        if not isinstance(data, dict):
            raise ValueError("Store evidence is not a JSON object.")
        return data

    def source(self, attempt: str, kind: str, folder: str, cited: str) -> bytes:
        """Join a sealed current external record to its source ref and index."""
        path, raw = _external(self.archive, attempt, kind, folder)
        original = cited.replace("\\", "/")
        if (original != path and not original.endswith("/" + path)) or self.entries.get(
            path
        ) != _metadata(raw):
            raise ValueError("Record citation or index differs from the sealed source.")
        return raw

    def ledger(self) -> dict[str, dict[str, Any]]:
        """Read every prior and current ledger record by indexed name."""
        prefix = CAMPAIGN_PREFIX + "ledger/"
        ledger = {}
        for name in self.entries:
            if not name.startswith(prefix):
                continue
            path = PurePosixPath(name.removeprefix(prefix))
            if len(path.parts) != 1 or path.suffix != ".json" or path.stem in ledger:
                raise ValueError("Indexed ledger path is not a unique JSON record.")
            ledger[path.stem] = self.mapping(
                "store/" + name.removeprefix(CAMPAIGN_PREFIX)
            )
        return ledger


def _external(
    archive: SealedArchive, attempt: str, kind: str, folder: str
) -> tuple[str, bytes]:
    ref = archive.mapping(f"store/{attempt}/source-ref-{kind}.json")
    path = PurePosixPath(ref["path"])
    if (
        not path.is_relative_to("data/services")
        or ".." in path.parts
        or path.as_posix() != ref["path"]
        or any(char in ref["path"] for char in "\\:")
    ):
        raise ValueError("External source path is outside the sealed service stores.")
    raw = archive.read(f"{folder}/{path.name}")
    if _metadata(raw) != (ref["sha256"], ref["bytes"]):
        raise ValueError("External record differs from the sealed source reference.")
    return ref["path"], raw


def load_historical_index(
    e10_path: Path,
    e11_path: Path,
) -> tuple[tuple[SealedArchive, ...], dict[str, tuple[str, int]]]:
    """Combine the indexed E10 snapshot and the independently sealed E11 delta."""
    e10 = SealedArchive(e10_path, E10_MANIFEST_SHA256)
    e11 = SealedArchive(e11_path, E11_MANIFEST_SHA256)
    entries = dict(CampaignSnapshot(e10).entries)
    # The current status projection may legitimately advance at every episode.
    entries.pop(_CURRENT_STATUS, None)
    opening = e11.mapping("store/ledger/episode-0011-opening.json")
    attempts = opening["attempt_ids"]
    if (
        not isinstance(attempts, list)
        or len(attempts) != 1
        or _ATTEMPT.fullmatch(attempts[0]) is None
    ):
        raise ValueError("The E11 delta does not declare one attempt.")
    attempt = attempts[0]
    admission = f"store/ledger/episode-0011-{attempt}-qualification"
    closing = e11.mapping("store/ledger/episode-0011-closing.json")
    e11.mapping(admission + "-admission.json")
    result = e11.mapping(admission + "-result.json")
    if result["outcome"] != "stopped" or closing["qualification_exit"] != 1:
        raise ValueError("The E11 archive differs from the recorded failed attempt.")
    for name in e11.digests:
        if name.startswith("store/"):
            if not name.startswith(("store/ledger/episode-0011-", f"store/{attempt}/")):
                raise ValueError("E11 contains a foreign historical store entry.")
            key = CAMPAIGN_PREFIX + name.removeprefix("store/")
            if key in entries:
                raise ValueError("E11 replaces an earlier store record.")
            entries[key] = _metadata(e11.read(name))
    for kind, folder in (
        ("qualification-record", "record"),
        ("product-record", "product"),
    ):
        path, raw = _external(e11, attempt, kind, folder)
        if path in entries:
            raise ValueError("E11 replaces an earlier external record.")
        entries[path] = _metadata(raw)
    return (e10, e11), entries
