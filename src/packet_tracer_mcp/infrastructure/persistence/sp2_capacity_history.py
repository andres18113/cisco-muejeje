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
PUBLIC_HISTORY = Path("docs/reference/server-pt/evidence/sp2-generalized-dhcp-relay-01")
LOCAL_ARCHIVE = Path("data/services/sp2-evidence-archive")
CAMPAIGN_PREFIX = f"data/commissioning/{SP2_CAMPAIGN.campaign_id}/"
_CURRENT_STATUS = CAMPAIGN_PREFIX + "current-status.json"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_ATTEMPT = re.compile(r"[0-9a-f]{32}")
_PUBLIC_EPISODE = re.compile(r"e(?:[1-9]|10)")


def digest(raw: bytes) -> str:
    """Hash the original artifact bytes."""
    return hashlib.sha256(raw).hexdigest()


class SealedArchive:
    """Verify the fixed archive's complete inventory and read only sealed bytes."""

    def __init__(self, root: Path, manifest_sha256: str) -> None:
        """Check the reviewed manifest and every archive member."""
        self.root = root.resolve()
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
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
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


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Source map contains duplicate fields.")
    return fields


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

    def verify_source_map(self, public_root: Path) -> None:
        """Resolve every native index member at its original archive path."""
        sources = json.loads(
            self.archive.read("index-source-map.json"), object_pairs_hook=_unique_fields
        )
        if (
            not isinstance(sources, dict)
            or sources.keys() != self.entries.keys()
            or _CURRENT_STATUS not in sources
        ):
            raise ValueError("Source map does not cover the entire native index.")
        for logical_path, row in sources.items():
            expected = self.entries[logical_path]
            if (
                not isinstance(row, dict)
                or row.keys() != {"archive_path", "sha256", "bytes"}
                or type(row["bytes"]) is not int
                or (row["sha256"], row["bytes"]) != expected
            ):
                raise ValueError("Source map disagrees with native index metadata.")
            locator = PurePosixPath(row["archive_path"])
            if (
                locator.as_posix() != row["archive_path"]
                or ".." in locator.parts
                or any(char in row["archive_path"] for char in "\\:")
            ):
                raise ValueError("Source map path is invalid.")
            if (
                _metadata(self._source_map_bytes(public_root, logical_path, locator))
                != expected
            ):
                raise ValueError("Source map bytes disagree with the native index.")

    def _source_map_bytes(
        self, public_root: Path, logical_path: str, locator: PurePosixPath
    ) -> bytes:
        if locator.is_relative_to(PUBLIC_HISTORY.as_posix()):
            relative = locator.relative_to(PUBLIC_HISTORY.as_posix())
            episode = relative.parts[0] if relative.parts else ""
            if _PUBLIC_EPISODE.fullmatch(episode) is None:
                raise ValueError("Source map refers outside public E1 through E10.")
        elif locator.is_relative_to(LOCAL_ARCHIVE.as_posix()):
            relative = locator.relative_to(LOCAL_ARCHIVE.as_posix())
            episode = relative.parts[0] if relative.parts else ""
            if episode not in {"e11", "e12"}:
                raise ValueError("Source map refers outside local E11/E12 evidence.")
        else:
            raise ValueError("Source map path is outside the fixed archive roots.")

        member = relative.relative_to(episode).as_posix()
        inherited = logical_path in self.inherited
        if logical_path.startswith(CAMPAIGN_PREFIX):
            name = "store/" + logical_path.removeprefix(CAMPAIGN_PREFIX)
            expected_episode = "e12"
            if inherited:
                expected_episode = "e10" if name in self.history[0].digests else "e11"
            if (episode, member) != (expected_episode, name):
                raise ValueError("Source map redirects an indexed store member.")
            return self.read(name)

        source = PurePosixPath(logical_path)
        service_folders = {
            "data/services/qualification": "record",
            "data/services/product-qualification": "product",
        }
        folder = service_folders[source.parent.parent.as_posix()]
        if member != f"{folder}/{source.name}" or inherited == (episode == "e12"):
            raise ValueError("Source map redirects an indexed external record.")
        if episode in {"e10", "e11", "e12"}:
            archive = {
                "e10": self.history[0],
                "e11": self.history[1],
                "e12": self.archive,
            }
            return archive[episode].read(member)
        path = resolve_within(public_root, relative.as_posix())
        if path.relative_to(public_root).as_posix() != relative.as_posix():
            raise ValueError("Source map redirects a published artifact.")
        return path.read_bytes()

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
