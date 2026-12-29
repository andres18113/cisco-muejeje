"""Read the sealed mixed E12 archive required by the SP-2 capacity successor."""

from __future__ import annotations

import re
from pathlib import Path

from ...application.ports import sp2_capacity_campaign as campaigns
from ...application.ports.packet_tracer_windows import PT_WINDOW_SIGNATURES
from ...domain.enterprise.models.service_qualification import QualificationRecord
from ...domain.enterprise.models.service_run_record import ServiceRunRecord
from ...domain.enterprise.services.server_pt_campaign_ledger import LedgerTotals
from ...domain.enterprise.services.sp2_capacity_parent_evidence import (
    ParentAttempt,
    parent_product_facts,
    settled_parent_totals,
    successful_parent_attempt,
    verify_parent_product,
    verify_parent_retirement,
    verify_parent_settlement,
)
from ...shared.utils import resolve_within
from .sp2_capacity_history import (
    LOCAL_ARCHIVE,
    PUBLIC_HISTORY,
    CampaignSnapshot,
    SealedArchive,
    digest,
    load_historical_index,
)
from .sp2_capacity_product_evidence import verify_product_checks

PARENT_ARCHIVE = LOCAL_ARCHIVE / "e12"
_EXIT_CENSUS = "lead/11-exit-census.json"
_DIGEST = re.compile(r"[0-9a-f]{64}")


def capacity_parent_refusal(governed_root: Path) -> str:
    """Validate the reviewed pin and evidence before composing successor authority."""
    pin = campaigns.PARENT_MANIFEST_SHA256
    if not isinstance(pin, str) or _DIGEST.fullmatch(pin) is None:
        return "capacity_successor_parent_unpinned"
    try:
        root = governed_root.resolve()
        paths = (PUBLIC_HISTORY, LOCAL_ARCHIVE / "e11", PARENT_ARCHIVE)
        resolved = tuple(resolve_within(root, path.as_posix()) for path in paths)
        if tuple(path.relative_to(root) for path in resolved) != paths:
            raise ValueError("A fixed parent archive path is redirected.")
        verify_parent_capture(*resolved, pin)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "capacity_successor_parent_unverified"
    return ""


def verify_parent_capture(
    public_history: Path, e11: Path, e12: Path, manifest_sha256: str
) -> LedgerTotals:
    """Verify already-captured evidence in place and return its settled totals."""
    history, inherited = load_historical_index(
        resolve_within(public_history, "e10"), e11
    )
    archive = CampaignSnapshot(SealedArchive(e12, manifest_sha256), history, inherited)
    archive.verify_source_map(public_history)
    ledger = archive.ledger()
    required = campaigns.PARENT_REQUIREMENT
    totals = settled_parent_totals(ledger, required)
    parent = successful_parent_attempt(ledger, archive.archive.digests, required)
    qualification = _read_parent_product(archive, parent)
    _read_parent_retirement(archive, parent, qualification)
    return totals


def _read_parent_product(
    archive: CampaignSnapshot, parent: ParentAttempt
) -> QualificationRecord:
    """Follow the sealed references from the status to the verified product."""
    attempt = parent.attempt_id
    status_name = f"store/{attempt}/qualification-status.json"
    status = archive.mapping(status_name)
    seal = archive.mapping(f"store/{attempt}/qualification-archive-admission.json")
    verify_parent_settlement(parent, status, digest(archive.read(status_name)), seal)
    record = QualificationRecord.model_validate_json(
        archive.source(attempt, "qualification-record", "record", status["record_path"])
    )
    facts = parent_product_facts(parent, status, record)
    product = ServiceRunRecord.model_validate_json(
        archive.source(
            attempt, "product-record", "product", facts["product_record_path"]
        )
    )
    verify_parent_product(parent, record.run_id, facts, product)
    verify_product_checks(product, facts)
    return record


def _read_parent_retirement(
    archive: CampaignSnapshot,
    parent: ParentAttempt,
    qualification: QualificationRecord,
) -> None:
    """Read the owned launch, its exit and the final census the close cites."""
    store = f"store/{parent.attempt_id}"
    verify_parent_retirement(
        parent,
        qualification,
        launch=archive.mapping(f"{store}/process-launch.json"),
        exit_record=archive.mapping(f"{store}/process-exit.json"),
        census=archive.archive.mapping(_EXIT_CENSUS),
        census_sha256=digest(archive.archive.read(_EXIT_CENSUS)),
        signatures=PT_WINDOW_SIGNATURES,
    )
