"""Validate the parent archive without claiming a real E12 result."""

import hashlib
import json
from pathlib import Path
from shutil import copytree

import pytest

from packet_tracer_mcp.application.use_cases import sp2_capacity_successor as successor
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_MIXED_CLIENT_KINDS,
    SP2_MIXED_CLIENTS,
)
from packet_tracer_mcp.infrastructure.persistence.sp2_capacity_parent import (
    PARENT_ARCHIVE,
    capacity_parent_refusal,
)

_HISTORY = (
    Path(__file__).resolve().parents[1] / PARENT_ARCHIVE.with_name("e10") / "store"
)
_CAMPAIGN = "SERVER-PT-SP2-GENERALIZED-DHCP-RELAY-01"
_STAGE = "SP2-MIXED-PRODUCT"
_ATTEMPT = "a" * 32
_RUN = "test-mixed-run"
_IDENTITY = {"source_sha": "b" * 40, "source_tree": "c" * 40}
_BUILD = "9.0.1.0858"
_QUALIFICATION = f"data/services/qualification/sp2-mixed-product/{_RUN}.json"
_PRODUCT = (
    f"data/services/product-qualification/qualification_{_RUN}/{_RUN}-product.json"
)
_E12 = "store/ledger/episode-0012"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _bytes(document):
    return json.dumps(document, sort_keys=True).encode("utf-8")


@pytest.fixture
def parent(tmp_path, monkeypatch):
    """Retain real history in a temp copy and append explicitly synthetic E11/E12."""
    root = tmp_path / PARENT_ARCHIVE
    copytree(_HISTORY / "ledger", root / "store/ledger")
    parent_charter = json.loads(
        (_HISTORY / "ledger/episode-0010-opening.json").read_bytes()
    )["charter_sha256"]

    def write(name, document):
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(_bytes(document))

    for episode in (11, 12):
        base = f"store/ledger/episode-{episode:04d}"
        success = episode == 12
        attempt = _ATTEMPT if success else "d" * 32
        write(
            base + "-opening.json",
            {
                "kind": "episode_opening",
                "campaign_id": _CAMPAIGN,
                "charter_sha256": parent_charter,
                "execution_purpose": "experimental",
                "episode": episode,
                "attempt_ids": [attempt],
                "authorization_id": "SP2-test",
                "allocated_operations": 3_200,
                "allocated_seconds": 4_800,
                "opened_at_utc": f"2026-12-{episode}T14:01:00+00:00",
                **_IDENTITY,
            },
        )
        write(
            base + "-closing.json",
            {
                "kind": "episode_closing",
                "episode": episode,
                "closed_at_utc": f"2026-12-{episode}T14:11:00+00:00",
                "qualification_exit": 0 if success else 1,
                "cleanup_state": "verified_clean",
                "unsettled_phases": [],
                "retirement_exit": 0,
                **_IDENTITY,
            },
        )
        phase = f"{base}-{attempt}-qualification"
        write(
            phase + "-admission.json",
            {
                "kind": "phase_admission",
                "phase": "qualification",
                "episode": episode,
                "attempt_id": attempt,
                "draws_protected": False,
                "granted_operations": 3_200,
                "granted_seconds": 3_600,
                "admitted_at_utc": f"2026-12-{episode}T14:02:00+00:00",
                **_IDENTITY,
            },
        )
        write(
            phase + "-result.json",
            {
                "kind": "phase_result",
                "phase": "qualification",
                "episode": episode,
                "attempt_id": attempt,
                "used_operations": 600,
                "active_seconds": 240,
                "recorded_at_utc": f"2026-12-{episode}T14:06:00+00:00",
                "outcome": "completed" if success else "stopped",
            },
        )
    store = f"store/{_ATTEMPT}"
    prior = _HISTORY / "cc423f961af6c86f4917687541af4133"
    launch = json.loads((prior / "process-launch.json").read_bytes())
    lifecycle = {"process_incarnation": launch["process_incarnation"]}
    write(
        f"{store}/qualification-status.json",
        {
            "outcome": "completed",
            "ledger_result": "recorded",
            "campaign_id": _CAMPAIGN,
            "attempt_id": _ATTEMPT,
            "episode": 12,
            "stage": _STAGE,
            "run_id": _RUN,
            "restoration_proven": True,
            "operations_used": 600,
            "active_seconds": 240,
            "record_path": "/original/" + _QUALIFICATION,
        },
    )
    write(
        f"record/{_RUN}.json",
        {
            "run_id": _RUN,
            "stage": _STAGE,
            "execution_mode": "live",
            "created_at": "2026-12-12T14:02:00+00:00",
            "completed_at": "2026-12-12T14:06:00+00:00",
            "authorization": {
                "attempt_id": _ATTEMPT,
                "authorization_id": "SP2-test",
                "process_id": launch["pid"],
                "process_path": launch["process_path"],
                "profile_id": _STAGE,
                "profile_version": "2",
                "sha": _IDENTITY["source_sha"],
                "tree": _IDENTITY["source_tree"],
            },
            "source": {
                "executed_sha": _IDENTITY["source_sha"],
                "executed_tree": _IDENTITY["source_tree"],
                "clean": True,
            },
            "diagnostic_lifecycle": lifecycle,
            "diagnostic_lifecycle_postflight": lifecycle,
            "environment": {"observed_build": _BUILD},
            "transport": {"channel": "file"},
            "budget": {
                "max_operations": 3_200,
                "max_seconds": 3_600,
                "reserve_operations": 39,
                "reserve_seconds": 420,
                "planned_minimum_operations": 3002,
                "used_operations": 600,
            },
            "outcome": "completed",
            "restoration_proven": True,
            "measurements": [
                {
                    "experiment_id": "M-SP2-MIXED-PRODUCT",
                    "hypothesis": "Synthetic cohort evidence",
                    "required": True,
                    "status": "ran",
                    "conclusion": "supported_in_sample",
                    "facts": {
                        "product_record_path": "/original/" + _PRODUCT,
                        "product_summary": {"status": "verified"},
                        "entry_surface": "private_candidate",
                        "clients": {
                            name: {
                                "checks": {
                                    kind.value: "verified"
                                    for kind in SP2_MIXED_CLIENT_KINDS
                                }
                            }
                            for name in SP2_MIXED_CLIENTS
                        },
                    },
                },
                {
                    "experiment_id": "M-SP2-MIXED-FINAL",
                    "hypothesis": "Synthetic terminal census",
                    "required": True,
                    "status": "ran",
                    "conclusion": "supported_in_sample",
                    "facts": {"complete": True},
                },
            ],
        },
    )
    write(
        f"product/{_RUN}-product.json",
        {
            "run_id": _RUN + "-product",
            "created_at": "2026-12-12T14:04:00+00:00",
            "completed_at": "2026-12-12T14:05:00+00:00",
            "deployment_id": "qualification/" + _RUN,
            "packet_tracer_version": _BUILD,
            "transport": "file",
            "bound": True,
            "selected_clients": list(SP2_MIXED_CLIENTS),
            "status": "verified",
            "persisted_stage": "completed",
            "source_tree": {
                "sha": _IDENTITY["source_sha"],
                "tree": _IDENTITY["source_tree"],
                "dirty": False,
            },
            "clients": [
                {"client_device_id": name, "deployed_name": name}
                for name in SP2_MIXED_CLIENTS
            ],
        },
    )
    for name in ("process-launch", "process-exit"):
        document = json.loads((prior / (name + ".json")).read_bytes())
        write(
            f"{store}/{name}.json",
            document
            | _IDENTITY
            | {
                "observed_at_utc": "2026-12-12T14:09:00+00:00",
            },
        )
    write(
        f"{store}/retirement-claim-release-{'f' * 32}.json",
        {
            "attempt_id": _ATTEMPT,
            "campaign_id": _CAMPAIGN,
            "released": True,
            "release_findings": [],
            "retirement_result_before_release": 0,
        },
    )
    write(
        "lead/11-exit-census.json",
        {
            "attempt_id": _ATTEMPT,
            "episode": 12,
            "stage": _STAGE,
            "observed_at_utc": "2026-12-12T14:10:00+00:00",
            "process_error": "",
            "processes": [],
            "mailbox_files": [],
            "campaign_lock_present": False,
        },
    )
    path = root / (_E12 + "-closing.json")
    write(
        _E12 + "-closing.json",
        json.loads(path.read_bytes())
        | {
            "exit_census_sha256": _sha(
                (root / "lead/11-exit-census.json").read_bytes()
            ),
        },
    )

    def reseal():
        def indexed(path, file):
            raw = file.read_bytes()
            return {"path": path, "sha256": _sha(raw), "bytes": len(raw)}

        for kind, source, file in (
            ("qualification-record", _QUALIFICATION, root / f"record/{_RUN}.json"),
            ("product-record", _PRODUCT, root / f"product/{_RUN}-product.json"),
        ):
            write(f"{store}/source-ref-{kind}.json", indexed(source, file))
        write(
            f"{store}/qualification-archive-admission.json",
            {
                "phase": "qualification",
                "attempt_id": _ATTEMPT,
                "status_sha256": _sha(
                    (root / f"{store}/qualification-status.json").read_bytes()
                ),
            },
        )
        index = root / "store/index.json"
        write(
            "store/index.json",
            {
                "campaign_id": _CAMPAIGN,
                "files": [
                    indexed(
                        f"data/commissioning/{_CAMPAIGN}/{p.relative_to(root / 'store').as_posix()}",
                        p,
                    )
                    for p in sorted((root / "store").rglob("*"))
                    if p.is_file() and p != index
                ]
                + [
                    indexed(_QUALIFICATION, root / f"record/{_RUN}.json"),
                    indexed(_PRODUCT, root / f"product/{_RUN}-product.json"),
                ],
            },
        )
        manifest = root / "MANIFEST.sha256"
        manifest.write_text(
            "".join(
                f"{_sha(p.read_bytes())}  {p.relative_to(root).as_posix()}\n"
                for p in sorted(root.rglob("*"))
                if p.is_file() and p != manifest
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            successor, "PARENT_MANIFEST_SHA256", _sha(manifest.read_bytes())
        )

    reseal()
    return root, reseal


def test_parent_requires_reviewed_seal_and_keeps_historical_bytes(tmp_path, parent):
    """Verify a sealed offline control and reject any mutation of historical bytes."""
    root, _reseal = parent
    assert capacity_parent_refusal(tmp_path) == ""
    older = root / "store/ledger/episode-0010-closing.json"
    assert older.read_bytes() == (_HISTORY / "ledger" / older.name).read_bytes()
    older.write_bytes(older.read_bytes() + b"\n")
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


@pytest.mark.parametrize(
    ("file", "changes"),
    [
        (
            f"store/{_ATTEMPT}/qualification-status.json",
            {"stage": "SP2-CAPACITY-PRODUCT"},
        ),
        (f"store/{_ATTEMPT}/qualification-status.json", {"outcome": "stopped"}),
        (f"store/{_ATTEMPT}/process-exit.json", {"disposition": "refused"}),
        (f"store/{_ATTEMPT}/process-launch.json", {"pid": 1}),
        (_E12 + "-closing.json", {"unsettled_phases": ["qualification"]}),
        (f"record/{_RUN}.json", {"execution_mode": "offline_simulation"}),
        (f"record/{_RUN}.json", {"measurements": []}),
        (f"product/{_RUN}-product.json", {"status": "failed"}),
        ("lead/11-exit-census.json", {"campaign_lock_present": True}),
    ],
)
def test_valid_hashes_do_not_grant_wrong_or_unsuccessful_parent(
    tmp_path, parent, file, changes
):
    """Require correct evidence semantics even under a matching manifest digest."""
    root, reseal = parent
    path = root / file
    path.write_bytes(_bytes(json.loads(path.read_bytes()) | changes))
    reseal()
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_resealed_archive_cannot_omit_closed_history(tmp_path, parent):
    """Refuse a parent archive with a missing historical episode close."""
    root, reseal = parent
    (root / "store/ledger/episode-0011-closing.json").unlink()
    reseal()
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"
