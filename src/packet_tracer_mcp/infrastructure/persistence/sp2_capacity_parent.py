"""Read the sealed mixed E12 archive required by the SP-2 capacity successor."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from ...application.use_cases import sp2_capacity_successor as successor
from ...application.use_cases.server_pt_campaign import SP2_CAMPAIGN
from ...application.use_cases.server_pt_campaign_ledger import (
    SP2_ALLOWANCE,
    episode_name,
    ledger_record_findings,
    ledger_totals,
    phase_record_name,
    unsettled_phases,
)
from ...application.use_cases.server_pt_process_evidence import exit_evidence_findings
from ...domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
    ServiceStage,
)
from ...domain.enterprise.models.service_qualification import (
    SP2_MIXED_CLIENTS,
    QualificationRecord,
    QualificationStage,
    promotion_evidence_refusal,
    stage_definition,
)
from ...domain.enterprise.models.service_run_record import ServiceRunRecord
from ...shared.utils import resolve_within

PARENT_ARCHIVE = Path(
    "docs/reference/server-pt/evidence/sp2-generalized-dhcp-relay-01/e12"
)
_PARENT_STAGE = QualificationStage.SP2_MIXED_PRODUCT
_PARENT_NAME = episode_name(successor.PARENT_EPISODE)
_PARENT_PREFIX = f"data/commissioning/{SP2_CAMPAIGN.campaign_id}/"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_ATTEMPT = re.compile(r"[0-9a-f]{32}")


def capacity_parent_refusal(governed_root: Path) -> str:
    """Validate the reviewed pin and evidence before composing successor authority."""
    pin = successor.PARENT_MANIFEST_SHA256
    if not isinstance(pin, str) or _DIGEST.fullmatch(pin) is None:
        return "capacity_successor_parent_unpinned"
    try:
        _verify_parent(resolve_within(governed_root, PARENT_ARCHIVE.as_posix()), pin)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "capacity_successor_parent_unverified"
    return ""


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class _SealedArchive:
    """Verify the fixed archive's complete inventory and read only sealed bytes."""

    def __init__(self, root: Path, manifest_sha256: str) -> None:
        self.root = root
        with resolve_within(root, "MANIFEST.sha256").open("rb") as file:
            manifest = file.read(1024 * 1024 + 1)
        if len(manifest) > 1024 * 1024 or _sha(manifest) != manifest_sha256:
            raise ValueError("Parent manifest differs from the reviewed pin.")
        self.digests: dict[str, str] = {}
        for line in manifest.decode("utf-8").splitlines():
            digest, _, name = line.partition("  ")
            path = PurePosixPath(name)
            if (
                _DIGEST.fullmatch(digest) is None
                or not name
                or path.as_posix() != name
                or path.is_absolute()
                or ".." in path.parts
                or any(char in name for char in "\\:")
                or name in self.digests
            ):
                raise ValueError("Invalid parent manifest entry.")
            self.digests[name] = digest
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
        digest = self.digests[name]
        path = resolve_within(self.root, name)
        if path.relative_to(self.root).as_posix() != name:
            raise ValueError("Parent evidence path is redirected.")
        raw = path.read_bytes()
        if _sha(raw) != digest:
            raise ValueError("Parent evidence differs from its seal.")
        return raw

    def mapping(self, name: str) -> dict[str, Any]:
        """Read one sealed JSON object."""
        data = json.loads(self.read(name))
        if not isinstance(data, dict):
            raise ValueError("Parent evidence is not a JSON object.")
        return data

    def source(self, attempt: str, kind: str, folder: str, cited: str) -> bytes:
        """Join an archived original to the campaign's sealed source reference."""
        ref = self.mapping(f"store/{attempt}/source-ref-{kind}.json")
        path = PurePosixPath(ref["path"])
        original = cited.replace("\\", "/")
        if (
            not path.is_relative_to("data/services")
            or ".." in path.parts
            or not (
                original == path.as_posix() or original.endswith("/" + path.as_posix())
            )
        ):
            raise ValueError(
                "Parent record citation differs from the source reference."
            )
        raw = self.read(f"{folder}/{path.name}")
        expected = (_sha(raw), len(raw))
        indexed = [
            (item["sha256"], item["bytes"])
            for item in self.mapping("store/index.json")["files"]
            if item["path"] == ref["path"]
        ]
        if expected != (ref["sha256"], ref["bytes"]) or indexed != [expected]:
            raise ValueError("Parent record differs from the sealed source reference.")
        return raw


def _verify_parent(root: Path, pin: str) -> None:
    archive = _SealedArchive(root, pin)
    ledger = _parent_ledger(archive)
    opening = ledger[f"{_PARENT_NAME}-opening"]
    closing = ledger[f"{_PARENT_NAME}-closing"]
    attempts = opening["attempt_ids"]
    if not isinstance(attempts, list) or len(attempts) != 1:
        raise ValueError("Parent E12 must declare exactly one attempt.")
    attempt = attempts[0]
    identity = {key: opening[key] for key in ("source_sha", "source_tree")}
    if (
        not isinstance(attempt, str)
        or _ATTEMPT.fullmatch(attempt) is None
        or type(closing["qualification_exit"]) is not int
        or closing["qualification_exit"] != 0
        or closing["cleanup_state"] != "verified_clean"
        or closing["unsettled_phases"] != []
        or any(closing.get(key) != value for key, value in identity.items())
    ):
        raise ValueError("The parent E12 close is not a successful mixed attempt.")
    record = _verify_parent_product(archive, ledger, attempt, opening, identity)
    _verify_parent_retirement(archive, attempt, closing, identity, record)


def _parent_ledger(archive: _SealedArchive) -> dict[str, dict[str, Any]]:
    index = archive.mapping("store/index.json")
    if index["campaign_id"] != SP2_CAMPAIGN.campaign_id:
        raise ValueError("Parent index belongs to another campaign.")
    indexed = {}
    for entry in index["files"]:
        path = entry["path"]
        if path in indexed or not path.startswith((_PARENT_PREFIX, "data/services/")):
            raise ValueError("Parent index has foreign or duplicate entries.")
        indexed[path] = entry
    store_paths = {
        _PARENT_PREFIX + name.removeprefix("store/")
        for name in archive.digests
        if name.startswith("store/") and name != "store/index.json"
    }
    if store_paths != {path for path in indexed if path.startswith(_PARENT_PREFIX)}:
        raise ValueError("Parent store differs from the sealed campaign index.")
    for path in store_paths:
        entry = indexed[path]
        raw = archive.read("store/" + path.removeprefix(_PARENT_PREFIX))
        if (_sha(raw), len(raw)) != (entry["sha256"], entry["bytes"]):
            raise ValueError("Parent store bytes differ from the campaign index.")
    records = {
        PurePosixPath(name).stem: archive.mapping(name)
        for name in archive.digests
        if name.startswith("store/ledger/")
    }
    for name, record in records.items():
        if ledger_record_findings(name, record, records):
            raise ValueError("The parent contains invalid ledger records.")
    episodes = set(range(1, successor.PARENT_EPISODE + 1))
    for kind in ("episode_opening", "episode_closing"):
        if {
            row["episode"] for row in records.values() if row["kind"] == kind
        } != episodes:
            raise ValueError("The parent is missing its closed episode history.")
    for row in records.values():
        if row["kind"] == "episode_opening" and (
            row["campaign_id"] != SP2_CAMPAIGN.campaign_id
            or row["charter_sha256"] != SP2_CAMPAIGN.charter_sha256
            or row["execution_purpose"] != SP2_CAMPAIGN.purpose.value
        ):
            raise ValueError("The parent ledger belongs to another campaign authority.")
    closed = datetime.fromisoformat(records[f"{_PARENT_NAME}-closing"]["closed_at_utc"])
    totals = ledger_totals(records, SP2_ALLOWANCE, closed)
    if totals.open_episode is not None or unsettled_phases(
        records, successor.PARENT_EPISODE
    ):
        raise ValueError("The parent E12 ledger has unsettled authority.")
    return records


def _verify_parent_product(
    archive: _SealedArchive,
    ledger: dict[str, dict[str, Any]],
    attempt: str,
    opening: dict[str, Any],
    identity: dict[str, Any],
) -> QualificationRecord:
    phase = "qualification"
    stage = stage_definition(_PARENT_STAGE.value)
    if stage is None or stage.profile_version != "2":
        raise ValueError("The fixed parent mixed v2 profile is unavailable.")
    admission = ledger[
        phase_record_name(successor.PARENT_EPISODE, attempt, phase, "admission")
    ]
    result = ledger[
        phase_record_name(successor.PARENT_EPISODE, attempt, phase, "result")
    ]
    status_name = f"store/{attempt}/qualification-status.json"
    status = archive.mapping(status_name)
    seal = archive.mapping(f"store/{attempt}/qualification-archive-admission.json")
    if (
        seal
        != {
            "phase": phase,
            "attempt_id": attempt,
            "status_sha256": _sha(archive.read(status_name)),
        }
        or any(admission.get(key) != value for key, value in identity.items())
        or admission["draws_protected"] is not False
        or (admission["granted_operations"], admission["granted_seconds"])
        != (stage.budget.max_operations, stage.budget.max_seconds)
        or result["outcome"] != "completed"
        or status["outcome"] != "completed"
        or status["ledger_result"] != "recorded"
        or status["campaign_id"] != SP2_CAMPAIGN.campaign_id
        or (status["attempt_id"], status["episode"], status["stage"])
        != (attempt, successor.PARENT_EPISODE, _PARENT_STAGE.value)
        or status["restoration_proven"] is not True
        or not 0
        < result["used_operations"]
        == status["operations_used"]
        <= stage.budget.max_operations
        or not 0
        < result["active_seconds"]
        == status["active_seconds"]
        <= stage.budget.max_seconds
    ):
        raise ValueError(
            "Parent qualification did not settle with the granted authority."
        )
    record = QualificationRecord.model_validate_json(
        archive.source(attempt, "qualification-record", "record", status["record_path"])
    )
    if (
        record.authorization.get("attempt_id") != attempt
        or not record.authorization.get("authorization_id")
        or record.authorization["authorization_id"]
        != opening.get("authorization_id", record.authorization["authorization_id"])
        or record.source.executed_tree != identity["source_tree"]
        or record.run_id != status["run_id"]
        or record.budget.used_operations != result["used_operations"]
        or record.completed_at is None
        or record.persist_error
        or promotion_evidence_refusal(
            record,
            stage=_PARENT_STAGE,
            executed_sha=identity["source_sha"],
            build=successor.BUILD,
            channel="file",
        )
    ):
        raise ValueError(
            "Parent qualification lacks successful mixed v2 native evidence."
        )
    measurement = next(
        item
        for item in record.measurements
        if item.experiment_id == "M-SP2-MIXED-PRODUCT"
    )
    product = ServiceRunRecord.model_validate_json(
        archive.source(
            attempt,
            "product-record",
            "product",
            measurement.facts["product_record_path"],
        )
    )
    if (
        not product.bound
        or product.status is not ServiceRunStatus.VERIFIED
        or product.refusal_code is not ServiceEntryRefusal.NONE
        or product.persisted_stage is not ServiceStage.COMPLETED
        or product.persist_error
        or product.e5_effect_uncertain
        or product.completed_at is None
        or product.source_tree.dirty is not False
        or (product.source_tree.sha, product.source_tree.tree)
        != (identity["source_sha"], identity["source_tree"])
        or (product.packet_tracer_version, product.transport)
        != (successor.BUILD, "file")
        or product.deployment_id != "qualification/" + record.run_id
        or measurement.facts.get("entry_surface") != "private_candidate"
        or len(product.clients) != len(SP2_MIXED_CLIENTS)
        or {client.deployed_name for client in product.clients}
        != set(SP2_MIXED_CLIENTS)
        or {client.client_device_id for client in product.clients}
        != set(product.selected_clients)
    ):
        raise ValueError(
            "The sealed product is not the complete verified mixed cohort."
        )
    return record


def _verify_parent_retirement(
    archive: _SealedArchive,
    attempt: str,
    closing: dict[str, Any],
    identity: dict[str, Any],
    qualification: QualificationRecord,
) -> None:
    launch = archive.mapping(f"store/{attempt}/process-launch.json")
    exit_record = archive.mapping(f"store/{attempt}/process-exit.json")
    census_name = "lead/11-exit-census.json"
    census = archive.mapping(census_name)
    if (
        type(closing["retirement_exit"]) is not int
        or closing["retirement_exit"] != 0
        or exit_record["disposition"] not in {"exited", "exited_forced"}
        or exit_record["ownership_basis"] != "owned_qualification_restored"
        or launch["created_by_campaign"] is not True
        or launch["observed_product_version"] != successor.BUILD
        or (
            qualification.authorization.get("process_id"),
            qualification.authorization.get("process_path"),
        )
        != (launch["pid"], launch["process_path"])
        or qualification.diagnostic_lifecycle.get("process_incarnation")
        != launch["process_incarnation"]
        or qualification.diagnostic_lifecycle_postflight.get("process_incarnation")
        != launch["process_incarnation"]
        or exit_evidence_findings(
            launch,
            exit_record,
            process_count=exit_record["process_count"],
            allow_forced=SP2_CAMPAIGN.forced_retirement_authorized,
        )
        or any(
            row.get(key) != value
            for row in (launch, exit_record)
            for key, value in (
                identity | {"campaign_id": SP2_CAMPAIGN.campaign_id}
            ).items()
        )
        or closing["exit_census_sha256"] != _sha(archive.read(census_name))
        or (census["attempt_id"], census["episode"], census["stage"])
        != (attempt, successor.PARENT_EPISODE, _PARENT_STAGE.value)
        or census["process_error"] != ""
        or census["processes"] != []
        or census["mailbox_files"] != []
        or census["campaign_lock_present"] is not False
        or not datetime.fromisoformat(exit_record["observed_at_utc"])
        <= datetime.fromisoformat(census["observed_at_utc"])
        <= datetime.fromisoformat(closing["closed_at_utc"])
    ):
        raise ValueError("Parent owned retirement or final empty census is unverified.")
