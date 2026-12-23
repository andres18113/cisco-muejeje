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
ADMISSION = f"{LEDGER}-{ATTEMPT}-qualification-admission.json"
CENSUS = f"data/services/sp2-governed/{ATTEMPT}/exit-census.json"
RECORD = f"data/services/qualification/sp2-capacity-product/{_RUN}.json"
PRODUCT = (
    f"data/services/product-qualification/qualification_{_RUN}/{_RUN}-product.json"
)


#: Name, network, mask, gateway, first and last address, and size of each pool.
_POLICIES = {
    "serverPool": ("10.80.1.0", "192", "10.80.1.1", "10.80.1.16", "10.80.1.51", 36),
    "BR2_DATA": ("10.80.33.64", "224", "10.80.33.65", "10.80.33.75", "10.80.33.79", 5),
    "BR1_DATA": ("10.80.16.0", "224", "10.80.16.1", "10.80.16.2", "10.80.16.14", 13),
}


def _readdressed(document, old, new):
    """Replace one address wherever it appears, also in embedded JSON text."""
    text = json.dumps(document)
    for quote in ('"', '\\"'):
        text = text.replace(f"{quote}{old}{quote}", f"{quote}{new}{quote}")
    return json.loads(text)


def _addressed_checks():
    """Give every synthetic client the next address of its planned pool."""
    checks = list(_checks_fixture(capacity=True))
    taken = dict.fromkeys(_POLICIES, 0)
    for name in SP2_CAPACITY_CLIENTS:
        lease = checks[1]["clients"][name]["lease"]
        pool = lease["effective_pool_name"]
        prefix, _, first = _POLICIES[pool][3].rpartition(".")
        checks = _readdressed(
            checks, lease["client_ipv4"], f"{prefix}.{int(first) + taken[pool]}"
        )
        taken[pool] += 1
        for row in (
            checks[1]["clients"][name]["lease"],
            *(
                item["observed"]
                for item in checks[0]["service_result"]["verification_results"]
                if item["observed"].get("client_mac") == lease["client_mac"]
            ),
        ):
            row["client_netmask"] = f"255.255.255.{_POLICIES[pool][1]}"
    return checks


def _scan(pool, leases):
    """Build one complete native table: its rows and two reads past the end."""
    size = _POLICIES[pool][-1]
    assert len(leases) == size
    entries = [
        {
            "index": index,
            "return_kind": "object",
            "error": "",
            "row": {
                "ipAddress": ip,
                "ipAddress_type": "string",
                "macAddress": mac,
                "macAddress_type": "string",
                "leaseTime": 86400000,
                "leaseTime_type": "number",
                "port": "FastEthernet0",
                "port_type": "string",
            },
        }
        for index, (ip, mac) in enumerate(leases)
    ] + [
        {
            "index": index,
            "return_kind": "throw",
            "error": "invalid vector subscript",
            "row": None,
            "end_semantics": "observed_native_index_end",
        }
        for index in (size, size + 1)
    ]
    return {
        "pool": pool,
        "observed": True,
        "cause": "",
        "capacity": size,
        "window": size + 2,
        "termination": "throw",
        "rows": [
            {
                "index": index,
                "ip": ip,
                "mac": mac,
                "lease_time": 86400000.0,
                "port": "FastEthernet0",
            }
            for index, (ip, mac) in enumerate(leases)
        ],
        "entries": entries,
        "reader_provenance": {
            "backend": "packet_tracer",
            **_IDENTITY,
            "build": _BUILD,
            "channel": "file",
            "reader_contract": "getLeaseAt-index-and-fields-v2",
            "convention": "repeated_exact_index_exception_observed_prefix",
            "limitation": "not_universal_absence_exhaustion_or_renewal",
        },
        "end_observation": {
            "first_end_index": size,
            "confirming_index": size + 1,
            "scan_error": "",
        },
    }


def _server():
    return {
        "device": "HQ-DEFAULT-DNS-01",
        "found": True,
        "process_found": True,
        "interface": "FastEthernet0",
        "enabled": True,
        "enabled_type": "boolean",
        "pool_count": 3,
        "pools": [
            {
                "name": name,
                "network": network,
                "mask": f"255.255.255.{mask}",
                "gateway": gateway,
                "dns": "10.80.1.10",
                "start": start,
                "end": end,
                "max": size,
            }
            for name, (network, mask, gateway, start, end, size) in _POLICIES.items()
        ],
        "truncated": False,
        "error": "",
    }


def _documents():
    """Describe one completed run, its cleanup and all 54 clients."""
    stage = stage_definition(STAGE)
    product, facts = _addressed_checks()
    leases = {name: facts["clients"][name]["lease"] for name in SP2_CAPACITY_CLIENTS}
    scans = {
        pool: _scan(
            pool,
            [
                (lease["client_ipv4"], lease["client_mac"])
                for lease in leases.values()
                if lease["effective_pool_name"] == pool
            ],
        )
        for pool in _POLICIES
    }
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
        ADMISSION: {
            "kind": "phase_admission",
            "phase": "qualification",
            "episode": 1,
            "attempt_id": ATTEMPT,
            "granted_operations": stage.budget.max_operations,
            "granted_seconds": float(stage.budget.max_seconds),
            "draws_protected": False,
            **_IDENTITY,
        },
        RESULT: {
            "attempt_id": ATTEMPT,
            "phase": "qualification",
            "episode": 1,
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
                "stage": STAGE,
                "channel": "file",
                "build": _BUILD,
                "max_operations": stage.budget.max_operations,
                "max_seconds": stage.budget.max_seconds,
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
                            name: {
                                "client": name,
                                "observed": True,
                                "mode": True,
                                "ipv4": lease["client_ipv4"],
                                "mac": lease["client_mac"],
                                "netmask": lease["client_netmask"],
                                "cause": "",
                            }
                            for name, lease in leases.items()
                        },
                        "scans": scans,
                        "server_read": "observed",
                        "server": _server(),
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
            "episode": 1,
            "exit_disposition": "exited",
            "attempt_id": ATTEMPT,
            "outcome": "completed",
            "qualification_outcome": "completed",
            "qualification_exit": 0,
            "cleanup_state": "verified_clean",
            "retirement_exit": 0,
            "unsettled_phases": [],
            "mailbox_at_close": {"error": "", "pending_count": 0},
            "process_exit_path": EXIT,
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
    documents[CLOSING].setdefault("process_exit_sha256", _sha(_bytes(documents[EXIT])))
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
        (ADMISSION, {"granted_seconds": 1.0}),
        (ADMISSION, {"granted_seconds": 10_801.0}),
        (ADMISSION, {"attempt_id": "b" * 32}),
        (ADMISSION, {"phase": "retirement"}),
        (ADMISSION, {"episode": 2}),
        (RESULT, {"outcome": "stopped"}),
        (RESULT, {"used_operations": 2222}),
        (RESULT, {"active_seconds": 10_801}),
        (STATUS, {"restoration_proven": False}),
        (RECORD, {"execution_mode": "offline_simulation"}),
        (RECORD, {"restoration_proven": False}),
        (PRODUCT, {"status": "partial"}),
        (PRODUCT, {"e5_effect_uncertain": True}),
        (EXIT, {"disposition": "still_running"}),
        (EXIT, {"mailbox_after_exit": {"error": "", "pending_count": 1}}),
        (EXIT, {"observed_at_utc": "2026-12-12T14:01:00+00:00"}),
        (CENSUS, {"processes": [{"pid": 1}]}),
        (CLOSING, {"cleanup_state": "unverified"}),
        (CLOSING, {"retirement_exit": 1}),
        (CLOSING, {"episode": 2}),
        (CLOSING, {"exit_disposition": "forced"}),
        (RESULT, {"episode": 2}),
        (CLOSING, {"exit_census_sha256": "0" * 64}),
        (CLOSING, {"process_exit_sha256": "0" * 64}),
        (CLOSING, {"mailbox_at_close": {"error": "", "pending_count": 1}}),
        (CLOSING, {"mailbox_at_close": {"error": "unread", "pending_count": 0}}),
        (CLOSING, {"mailbox_at_close": {}}),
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


def _foreign_final_address(documents):
    """Change every final reading together; only the product keeps the lease."""
    old, new = "10.80.1.16", "192.0.2.123"
    facts = documents[RECORD]["measurements"][0]["facts"]
    facts["recovery_censuses"] = _readdressed(facts["recovery_censuses"], old, new)
    final = documents[RECORD]["measurements"][1]
    final["facts"] = _readdressed(final["facts"], old, new)


def _unplanned_lease_everywhere(documents):
    """Every reading agrees on an address that the pool may not lease."""
    for name in (RECORD, PRODUCT):
        documents[name] = _readdressed(documents[name], "10.80.1.17", "10.80.1.60")


def _first_reading(documents, **changes):
    _final(documents)["client_readings"]["HQ-DEFAULT-PC-01"] |= changes


def _wrong_netmask(documents):
    _first_reading(documents, netmask="255.0.0.0")


def _foreign_reading(documents):
    _first_reading(documents, client="BR2-DEFAULT-PC-05")


def _failed_reading(documents):
    _first_reading(documents, cause="unread")


def _foreign_server(documents):
    _final(documents)["server"]["device"] = "FOREIGN"


def _foreign_server_port(documents):
    _final(documents)["server"]["interface"] = "FastEthernet1"


def _failed_termination(documents):
    _final(documents)["scans"]["BR1_DATA"]["termination"] = "error"


def _foreign_client_port(documents):
    scan = _final(documents)["scans"]["BR1_DATA"]
    scan["rows"][0]["port"] = scan["entries"][0]["row"]["port"] = "FastEthernet9"


def _record_field(section, **changes):
    def change(documents):
        documents[RECORD][section] |= changes

    return change


def _missing_server_pool(documents):
    _final(documents)["server"]["pools"].pop()


def _changed_server_pool(documents):
    _final(documents)["server"]["pools"][0]["end"] = "10.80.1.60"


def _disabled_server(documents):
    _final(documents)["server"]["enabled"] = False


def _foreign_empty_scan(documents):
    scans = _final(documents)["scans"]
    scans["OTHER"] = scans["BR2_DATA"] | {"pool": "OTHER", "rows": [], "entries": []}


def _unobserved_scan(documents):
    _final(documents)["scans"]["BR1_DATA"] |= {"observed": False, "entries": []}


def _scan_without_entries(documents):
    _final(documents)["scans"]["BR1_DATA"]["entries"] = []


def _scan_without_end(documents):
    _final(documents)["scans"]["BR1_DATA"]["entries"][-1]["error"] = "timeout"


def _scan_from_another_source(documents):
    scan = _final(documents)["scans"]["BR1_DATA"]
    scan["reader_provenance"]["source_sha"] = "0" * 40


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
        _foreign_final_address,
        _unplanned_lease_everywhere,
        _wrong_netmask,
        _foreign_reading,
        _failed_reading,
        _foreign_server,
        _foreign_server_port,
        _failed_termination,
        _foreign_client_port,
        _record_field("authorization", max_seconds=1),
        _record_field("authorization", max_operations=1),
        _record_field("authorization", channel="http"),
        _record_field("budget", max_operations=1),
        _record_field("budget", max_seconds=1),
        _missing_server_pool,
        _changed_server_pool,
        _disabled_server,
        _foreign_empty_scan,
        _unobserved_scan,
        _scan_without_entries,
        _scan_without_end,
        _scan_from_another_source,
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
