"""Rehydrate the two sealed PoE-3B claims in an empty CP-SCALE repeat store.

The native qualification runner's projection is in tools/poe3a_pse_live.py.
Runtime files are machine-local. Admit a reconstruction only when it yields
the exact stable snapshot identity archived by the original producer.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PureWindowsPath
from typing import Any

from packet_tracer_mcp.application.use_cases.plan_cp_scale_poe_capacity import (
    cp_scale_poe_capacity_qualification_plan,
)
from packet_tracer_mcp.domain.enterprise.models.capabilities import (
    CapabilityStatus,
    EvidenceSource,
)
from packet_tracer_mcp.domain.enterprise.models.discovery import (
    BackendVersionProvenance,
    CapabilityProbeResult,
    CapabilitySnapshot,
    CapabilityVerificationMethod,
    CleanupStatus,
    EphemeralUntitledWorkspaceSafetyEvidence,
    ProbeContext,
    ProbeExecutionStatus,
    ProbeIsolationLevel,
    ProbeSession,
    ProbeSessionResult,
    semantic_fingerprint,
)
from packet_tracer_mcp.domain.enterprise.rules.live_session_safety import (
    validate_live_session_positive_admission,
)
from packet_tracer_mcp.domain.enterprise.services.poe_pse_multiport_claims import (
    decode_poe_pse_multi_port_delivery_scope,
)
from packet_tracer_mcp.infrastructure.persistence.capability_snapshot_store import (
    CapabilitySnapshotStore,
)
from packet_tracer_mcp.shared.utils import resolve_within

_BUILD = "9.0.1.0858"
_PROMOTION = "8aac43a2fd034d99963bebe2116cb610874ac8628d8d80e71ccd58c5cbc1a3ef"
_RECORDS = (
    (
        "3560-24PS",
        "poe3b-router0-a-3560-21-20260910T115410Z-c1f8b38d",
        "e3479c3605835c4cb9a46e940a27a98528cf475247cd02a646b151921e905b43",
        "0cf67146a9d171336697831bf164babcdeed419988389cd3ad26ad3638cf14d1",
    ),
    (
        "3650-24PS",
        "poe3b-router0-b-3650-11-poe3i-r2-20260912T163446Z-454b0dda",
        "4c73d5257206d17194df8eb3971ff4db1477857b95971ca535d701aab2039986",
        "db9dcff4aea13d0209a360056733eba52465c4308a80d9fb3a34fd82260c784c",
    ),
)


def _pinned(folder: Path, name: str, digest: str) -> dict[str, Any]:
    path = resolve_within(folder, name)
    if path != folder / name or path.stat().st_size > 300000:
        raise ValueError("Unexpected PoE-3B archive path or size.")
    payload = path.read_bytes()
    # Git can materialize these JSON blobs using uniform CRLF on Windows.
    # Permit only a complete conversion, then verify the original blob bytes.
    if b"\r\n" in payload and payload.count(b"\n") == payload.count(b"\r\n"):
        payload = payload.replace(b"\r\n", b"\n")
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError(f"Changed PoE-3B archive: {folder.name}/{name}")
    return json.loads(payload)


def _snapshot(
    root: Path, model: str, run: str, digest: str, stable: str
) -> CapabilitySnapshot:
    folder = resolve_within(
        root, "docs", "reference", "cp-scale", "canonical-live-evidence", run
    )
    data = _pinned(folder, "evidence.json", digest)
    if model == "3560-24PS":
        if (
            data.get("productive") is not True
            or data.get("integration_result") != "PERSISTED"
        ):
            raise ValueError("The 3560 qualification was not published.")
        receipt = data
    else:
        receipt = _pinned(folder, "promotion.json", _PROMOTION)
        if (
            receipt["evidence_sha256"] != digest
            or receipt["runtime_payload_sha256"]
            != data["runtime_candidate"]["payload_sha256"]
            or data["runtime_candidate"]["stable_hash"] != stable
        ):
            raise ValueError("The 3650 promotion receipt disagrees with its candidate.")
    native = PureWindowsPath(receipt["runtime_snapshot_path"])
    if native.name != f"{stable}.json" or native.parent.name != _BUILD:
        raise ValueError("Unrecognized archived runtime snapshot path.")
    plan = cp_scale_poe_capacity_qualification_plan(_BUILD).for_model(model)
    if (
        data["packet_tracer_build"] != _BUILD
        or data["experiment_id"] != run
        or data["problems"]
        or plan.model_dump(mode="json") != data["qualification_plan"]
    ):
        raise ValueError(
            "The archived PoE-3B qualification scope differs from the canonical plan."
        )
    safety = EphemeralUntitledWorkspaceSafetyEvidence.model_validate_json(
        json.dumps(data["live_session_safety"])
    )
    if not validate_live_session_positive_admission(safety).is_valid:
        raise ValueError("Archived PoE-3B safety evidence is inadmissible.")
    restoration = data["restoration"]
    mutations = [
        "temporary-device-attempt:" + name for name in restoration["attempted"]
    ]
    context = ProbeContext(
        probe_id="poe-pse-capacity-qualification",
        probe_version="3",
        backend_version=_BUILD,
        device_model=model,
        environment_fingerprint=semantic_fingerprint(data["baseline"]["environment"]),
        initial_inventory_hash=safety.initial_inventory_fingerprint,
        final_inventory_hash=safety.final_inventory_fingerprint,
        inventory_restored=restoration["inventory_restored"],
        isolation_level=ProbeIsolationLevel.FRESH_SESSION_REQUIRED,
        mutations=mutations,
        cleanup_status=CleanupStatus.CLEAN,
        result_status=CapabilityStatus.SUPPORTED,
        execution_status=ProbeExecutionStatus.VERIFIED,
        probe_fingerprint=semantic_fingerprint(data["qualification_plan"]),
        live_session_safety=safety,
    )
    result = CapabilityProbeResult(
        probe_id=context.probe_id,
        model=model,
        capability="supports_poe",
        status=context.result_status,
        execution_status=context.execution_status,
        evidence_source=EvidenceSource.CONTROLLED_PROBE,
        configured=True,
        verified=True,
        observed_value=plan.simultaneous_active_ports,
        packet_tracer_version=_BUILD,
        verification_method=CapabilityVerificationMethod.CLI_PLUS_READBACK,
        raw_summary="Governed simultaneous PSE AUTO/NEVER/AUTO qualification.",
        dimensions=data["pse_dimensions"],
        context=context,
    )
    scope = decode_poe_pse_multi_port_delivery_scope(
        result, expected_model=model, expected_packet_tracer_version=_BUILD
    )
    if scope is None or scope.experiment_id != run or scope.bindings != plan.bindings:
        raise ValueError("The archived PSE bindings cannot authorize this workload.")
    snapshot = CapabilitySnapshot(
        packet_tracer_version=_BUILD,
        backend_version_provenance=BackendVersionProvenance.DIRECTLY_OBSERVED,
        environment_fingerprint=context.environment_fingerprint,
        probe_fingerprints={context.probe_id: context.probe_fingerprint},
        initial_inventory_hash=context.initial_inventory_hash,
        final_inventory_hash=context.final_inventory_hash,
        inventory_restored=context.inventory_restored,
        session=ProbeSessionResult(
            session=ProbeSession(
                session_id=run,
                started_at=data["started_at_utc"],
                packet_tracer_version=_BUILD,
                created_devices=restoration["created"],
                mutations=mutations,
                cleanup_status=context.cleanup_status,
            ),
            results=[result],
            cleanup_deleted=restoration["deleted"],
            cleanup_failed=[],
        ),
    )
    if not snapshot.reusable or snapshot.stable_hash() != stable:
        raise ValueError(
            f"Historical runtime identity mismatch for {model}: {snapshot.stable_hash()}"
        )
    return snapshot


def restore_cp_scale_poe(
    governed_root: Path, store: CapabilitySnapshotStore, build: str
) -> tuple[str, ...]:
    """Seed only a new repeat store after validating both native snapshot IDs."""
    if build != _BUILD or store.base_dir.exists():
        raise ValueError("The repeat requires a fresh store and the qualified build.")
    snapshots = tuple(_snapshot(governed_root, *record) for record in _RECORDS)
    for snapshot in snapshots:
        store.save_runtime(snapshot)
    return tuple(s.stable_hash() for s in snapshots)
