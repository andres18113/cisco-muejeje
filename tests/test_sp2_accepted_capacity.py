"""Validate the sealed capacity verifier with an explicitly synthetic archive."""

import json
from pathlib import Path

import pytest
from test_sp2_capacity_successor_parent import (
    _BUILD,
    _HISTORY,
    _IDENTITY,
    _RUN,
    _bytes,
    _checks_fixture,
    _indexed,
    _seal,
    _sha,
)

from packet_tracer_mcp.adapters.cli.sp2_accepted_capacity import (
    ACCEPTED_ARCHIVE,
    accepted_capacity_refusal,
)
from packet_tracer_mcp.application.use_cases.server_pt_campaign import (
    SP2_CAPACITY_ENTRY_CAMPAIGN,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_CAPACITY_CLIENTS,
    stage_definition,
)
from packet_tracer_mcp.infrastructure.catalog.dhcp_cohort_grants import (
    server_pt_dhcp_cohort_grants,
)

UNVERIFIED = "sp2_public_capacity_parent_unverified"
CAMPAIGN = SP2_CAPACITY_ENTRY_CAMPAIGN.campaign_id
STAGE = "SP2-CAPACITY-PRODUCT"
ATTEMPT = "a" * 32
STORE = f"data/commissioning/{CAMPAIGN}"
LEDGER = f"{STORE}/ledger/episode-0001"
OPENING = f"{LEDGER}-opening.json"
RESULT = f"{LEDGER}-{ATTEMPT}-qualification-result.json"
CLOSING = f"{LEDGER}-closing.json"
STATUS = f"{STORE}/{ATTEMPT}/qualification-status.json"
EXIT = f"{STORE}/{ATTEMPT}/process-exit.json"
CENSUS = f"data/services/sp2-governed/{ATTEMPT}/exit-census.json"
RECORD = f"data/services/qualification/sp2-capacity-product/{_RUN}.json"
PRODUCT = (
    f"data/services/product-qualification/qualification_{_RUN}/{_RUN}-product.json"
)


def _documents():
    """Describe one completed run, its cleanup and all 54 clients."""
    stage = stage_definition(STAGE)
    product, facts = _checks_fixture(capacity=True)
    leases = {name: facts["clients"][name]["lease"] for name in SP2_CAPACITY_CLIENTS}
    scans = {}
    for lease in leases.values():
        scans.setdefault(lease["effective_pool_name"], {"rows": []})["rows"].append(
            {"ip": lease["client_ipv4"], "mac": lease["client_mac"]}
        )
    census = [
        {"device": name, "ipv4": row["client_ipv4"], "mac": row["client_mac"]}
        for name, row in leases.items()
    ]
    prior = _HISTORY / "cc423f961af6c86f4917687541af4133"
    launch, left = (
        json.loads((prior / f"process-{name}.json").read_bytes())
        | _IDENTITY
        | {"campaign_id": CAMPAIGN}
        for name in ("launch", "exit")
    )
    measured = {"required": True, "status": "ran", "conclusion": "supported_in_sample"}
    return {
        OPENING: {
            "kind": "episode_opening",
            "campaign_id": CAMPAIGN,
            "charter_sha256": SP2_CAPACITY_ENTRY_CAMPAIGN.charter_sha256,
            "episode": 1,
            "attempt_ids": [ATTEMPT],
            "profile_id": STAGE,
            "profile_version": stage.profile_version,
            "build": _BUILD,
            "channel": "file",
            **_IDENTITY,
        },
        f"{LEDGER}-{ATTEMPT}-qualification-admission.json": {
            "granted_operations": stage.budget.max_operations,
            "draws_protected": False,
            **_IDENTITY,
        },
        RESULT: {
            "attempt_id": ATTEMPT,
            "phase": "qualification",
            "outcome": "completed",
            "used_operations": 2221,
            "active_seconds": 4333.7,
        },
        STATUS: {
            "attempt_id": ATTEMPT,
            "campaign_id": CAMPAIGN,
            "stage": STAGE,
            "run_id": _RUN,
            "outcome": "completed",
            "ledger_result": "recorded",
            "restoration_proven": True,
            "operations_used": 2221,
        },
        RECORD: {
            "run_id": _RUN,
            "stage": STAGE,
            "execution_mode": "live",
            "created_at": "2026-12-12T14:02:00+00:00",
            "completed_at": "2026-12-12T14:06:00+00:00",
            "authorization": {
                "attempt_id": ATTEMPT,
                "process_id": launch["pid"],
                "process_path": launch["process_path"],
                "profile_id": STAGE,
                "profile_version": stage.profile_version,
                "sha": _IDENTITY["source_sha"],
                "tree": _IDENTITY["source_tree"],
            },
            "source": {
                "executed_sha": _IDENTITY["source_sha"],
                "executed_tree": _IDENTITY["source_tree"],
                "clean": True,
            },
            "environment": {"observed_build": _BUILD},
            "transport": {"channel": "file"},
            "budget": {
                "max_operations": stage.budget.max_operations,
                "max_seconds": stage.budget.max_seconds,
                "reserve_operations": stage.reserve_operations,
                "reserve_seconds": stage.budget.reserve_seconds,
                "planned_minimum_operations": 3002,
                "used_operations": 2221,
            },
            "outcome": "completed",
            "restoration_proven": True,
            "measurements": [
                measured
                | {
                    "experiment_id": "M-SP2-CAPACITY-PRODUCT",
                    "hypothesis": "Synthetic cohort evidence",
                    "facts": {
                        "product_record_path": "/original/" + PRODUCT,
                        "product_summary": {"status": "verified"},
                        "entry_surface": "private_candidate",
                        "recovery_censuses": [
                            {"reads": {"clients": {"payload": {"clients": census}}}}
                        ],
                        **facts,
                    },
                },
                measured
                | {
                    "experiment_id": "M-SP2-CAPACITY-FINAL",
                    "hypothesis": "Synthetic terminal census",
                    "facts": {
                        "complete": True,
                        "client_readings": {
                            row["device"]: row | {"observed": True, "mode": True}
                            for row in census
                        },
                        "scans": scans,
                    },
                },
            ],
        },
        PRODUCT: {
            "run_id": _RUN + "-product",
            "created_at": "2026-12-12T14:04:00+00:00",
            "completed_at": "2026-12-12T14:05:00+00:00",
            "deployment_id": "qualification/" + _RUN,
            "packet_tracer_version": _BUILD,
            "transport": "file",
            "bound": True,
            "selected_clients": list(SP2_CAPACITY_CLIENTS),
            "status": "verified",
            "persisted_stage": "completed",
            "source_tree": {
                "sha": _IDENTITY["source_sha"],
                "tree": _IDENTITY["source_tree"],
                "dirty": False,
            },
            **product,
        },
        f"{STORE}/{ATTEMPT}/process-launch.json": launch,
        EXIT: left | {"observed_at_utc": "2026-12-12T14:09:00+00:00"},
        CENSUS: {
            "attempt_id": ATTEMPT,
            "source_sha": _IDENTITY["source_sha"],
            "campaign_lock_present": False,
            "error": "",
            "pending": [],
            "processes": [],
            "observed_at_utc": "2026-12-12T14:10:00+00:00",
        },
        CLOSING: {
            "kind": "episode_closing",
            "attempt_id": ATTEMPT,
            "outcome": "completed",
            "qualification_outcome": "completed",
            "qualification_exit": 0,
            "cleanup_state": "verified_clean",
            "retirement_exit": 0,
            "unsettled_phases": [],
            "exit_census_path": CENSUS,
            "closed_at_utc": "2026-12-12T14:11:00+00:00",
            **_IDENTITY,
        },
    }


def _write(root: Path, documents) -> str:
    """Write a self-consistent archive, so only the stated change can refuse."""
    archive = root / ACCEPTED_ARCHIVE

    def write(name, document):
        path = archive / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_bytes(document))
        return path

    documents[CLOSING].setdefault("exit_census_sha256", _sha(_bytes(documents[CENSUS])))
    for name, document in documents.items():
        write(name, document)
    for kind, name in (("qualification-record", RECORD), ("product-record", PRODUCT)):
        write(
            f"{STORE}/{ATTEMPT}/source-ref-{kind}.json", _indexed(name, archive / name)
        )
    write(
        f"{STORE}/{ATTEMPT}/qualification-archive-admission.json",
        {
            "attempt_id": ATTEMPT,
            "phase": "qualification",
            "status_sha256": _sha(_bytes(documents[STATUS])),
        },
    )
    return _seal(archive)


def test_a_complete_clean_capacity_run_is_accepted(tmp_path):
    """The positive control covers all 54 clients and the owned cleanup."""
    pin = _write(tmp_path, _documents())
    assert accepted_capacity_refusal(tmp_path, pin) == ""
    assert accepted_capacity_refusal(tmp_path, "0" * 64) == UNVERIFIED
    (tmp_path / ACCEPTED_ARCHIVE / "extra.json").write_bytes(b"{}")
    assert accepted_capacity_refusal(tmp_path, pin) == UNVERIFIED


@pytest.mark.parametrize(
    ("name", "change"),
    [
        (OPENING, {"campaign_id": "SERVER-PT-SP2-CAPACITY-RECOVERY-04"}),
        (OPENING, {"charter_sha256": "0" * 64}),
        (OPENING, {"build": "9.0.0.0810"}),
        (RESULT, {"outcome": "stopped"}),
        (RESULT, {"used_operations": 2222}),
        (RESULT, {"active_seconds": 10_801}),
        (STATUS, {"restoration_proven": False}),
        (RECORD, {"execution_mode": "offline_simulation"}),
        (RECORD, {"restoration_proven": False}),
        (PRODUCT, {"status": "partial"}),
        (PRODUCT, {"e5_effect_uncertain": True}),
        (EXIT, {"disposition": "still_running"}),
        (EXIT, {"observed_at_utc": "2026-12-12T14:01:00+00:00"}),
        (CENSUS, {"processes": [{"pid": 1}]}),
        (CLOSING, {"cleanup_state": "unverified"}),
        (CLOSING, {"retirement_exit": 1}),
        (CLOSING, {"exit_census_sha256": "0" * 64}),
    ],
)
def test_a_resealed_contradiction_refuses(tmp_path, name, change):
    """Matching hashes do not turn an unsuccessful or foreign run into proof."""
    documents = _documents()
    documents[name] |= change
    assert accepted_capacity_refusal(tmp_path, _write(tmp_path, documents)) == (
        UNVERIFIED
    )


def _final(documents):
    return documents[RECORD]["measurements"][1]["facts"]


def _drop_row(documents):
    _final(documents)["scans"]["BR2_DATA"]["rows"].pop()


def _wrong_pool(documents):
    scans = _final(documents)["scans"]
    scans["BR2_DATA"]["rows"].append(scans["BR1_DATA"]["rows"].pop())


def _duplicate_address(documents):
    first, second = SP2_CAPACITY_CLIENTS[:2]
    readings = _final(documents)["client_readings"]
    old, new = readings[second]["ipv4"], readings[first]["ipv4"]
    readings[second]["ipv4"] = new
    for row in _final(documents)["scans"]["serverPool"]["rows"]:
        if row["ip"] == old:
            row["ip"] = new


def _changed_lease(documents):
    facts = documents[RECORD]["measurements"][0]["facts"]
    clients = facts["recovery_censuses"][-1]["reads"]["clients"]["payload"]["clients"]
    clients[0]["ipv4"] = "10.0.1.200"


def _missing_client(documents):
    _final(documents)["client_readings"].pop(SP2_CAPACITY_CLIENTS[-1])


def _unsupported(documents):
    documents[RECORD]["measurements"][1]["conclusion"] = "contradicted_in_sample"


@pytest.mark.parametrize(
    "mutate",
    [
        _drop_row,
        _wrong_pool,
        _duplicate_address,
        _changed_lease,
        _missing_client,
        _unsupported,
    ],
)
def test_contradictory_lease_evidence_refuses(tmp_path, mutate):
    """Every client needs its own address, its own pool row and a stable lease."""
    documents = _documents()
    mutate(documents)
    assert accepted_capacity_refusal(tmp_path, _write(tmp_path, documents)) == (
        UNVERIFIED
    )


def test_the_default_grants_are_distinct_measured_policies():
    """The two shipped grants cite different runs, seals and demands."""
    mixed, capacity = server_pt_dhcp_cohort_grants()
    assert mixed.sealed_evidence_sha256 != capacity.sealed_evidence_sha256
    assert mixed.run_id != capacity.run_id
    assert [
        sum(pool.max_users for pool in g.scope.pools) for g in (mixed, capacity)
    ] == [
        11,
        54,
    ]
