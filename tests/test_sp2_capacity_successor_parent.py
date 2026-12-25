"""Validate the parent archive without claiming a real E12 result."""

import hashlib
import json
from pathlib import Path
from shutil import copyfile, copytree

import pytest

from packet_tracer_mcp.application.use_cases import sp2_capacity_successor as successor
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_CAPACITY_CLIENTS,
    SP2_MIXED_CLIENT_KINDS,
    SP2_MIXED_CLIENTS,
    sp2_mixed_run_parameters,
)
from packet_tracer_mcp.infrastructure.persistence import sp2_capacity_history as history
from packet_tracer_mcp.infrastructure.persistence.sp2_capacity_parent import (
    PARENT_ARCHIVE,
    capacity_parent_refusal,
)

_HISTORY = (
    Path(__file__).resolve().parents[1] / history.PUBLIC_HISTORY / "e10" / "store"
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


def _indexed(path, file):
    raw = file.read_bytes()
    return {"path": path, "sha256": _sha(raw), "bytes": len(raw)}


def _seal(root):
    manifest = root / "MANIFEST.sha256"
    manifest.write_text(
        "".join(
            f"{_sha(p.read_bytes())}  {p.relative_to(root).as_posix()}\n"
            for p in sorted(root.rglob("*"))
            if p.is_file() and p != manifest
        ),
        encoding="utf-8",
    )
    return _sha(manifest.read_bytes())


def _checks_fixture(*, capacity=False):
    """Build a compact record with the actual cohort grouping and repeated DNS check."""
    dhcp_checks = ("dhcp_lease", "client_gateway", "client_dns_server")
    dns_checks = ("client_dns_server", "dns_resolution", "dns_negative_control")
    http_checks = ("http_fetch", "http_by_hostname")
    pools = {
        "HQ": ("hq-data", "serverPool"),
        "BR1": ("br1-data", "BR1_DATA"),
        "BR2": ("br2-data", "BR2_DATA"),
    }
    authorities = {}
    services = {}
    verification = []
    clients = []
    facts = {}
    server_states = {}
    parameters = sp2_mixed_run_parameters(_RUN, capacity=capacity)
    cohort = SP2_CAPACITY_CLIENTS if capacity else SP2_MIXED_CLIENTS
    resolver = "10.80.1.10"
    gateways = {"HQ": "10.80.1.1", "BR1": "10.80.16.1", "BR2": "10.80.33.65"}
    for site, (segment, pool) in pools.items():
        sid = f"dhcp/{site}"
        eid = f"{sid}/server"
        authorities[sid] = {
            "service_id": sid,
            "segment_id": segment,
            "interface": "FastEthernet0",
            "server_device_id": "server",
            "pool_name": pool,
            "effective_pool_name": pool,
            "client_device_ids": [],
            "expectation_ids": [eid],
        }
        verification.append(
            {
                "expectation_id": eid,
                "service_id": sid,
                "status": "verified",
                "evidence_kind": "direct_state",
                "evidence_method": "dhcp_server_configuration_readback",
                "fresh_evidence": True,
                "observation": "observed",
                "claim_level": "stored_dhcp_configuration",
                "observed": {
                    "interface": "FastEthernet0",
                    "effective_pool_name": pool,
                    "pool_name": pool,
                    "requested_pool_name": pool,
                    "observed_enabled": True,
                    "expected_enabled": True,
                    "physical_pool_count": 3,
                },
            }
        )
        server_states[eid] = "verified"
    for index, name in enumerate(cohort, start=1):
        site = name.split("-")[0]
        segment, pool = pools[site]
        attribution = {
            "client_mac": f"0000.0000.{index:04x}",
            "client_ipv4": f"10.0.1.{index}",
            "client_netmask": "255.255.255.0",
            "effective_pool_name": pool,
        }
        claims = {"claim_level": "attributed_to_effective_server_pool", "cause": ""}
        facts[name] = {
            "segment": segment,
            "intended_pool": pool,
            "lease": attribution | claims,
            "checks": {kind.value: "verified" for kind in SP2_MIXED_CLIENT_KINDS},
        }
        groups = {}
        for sid, kind, required in (
            (f"dhcp/{site}", "dhcp", dhcp_checks),
            ("dns", "dns", dns_checks),
            ("web", "http", http_checks),
        ):
            services.setdefault(
                sid,
                {
                    "service_id": sid,
                    "service_type": kind,
                    "usability_status": "verified",
                    "selected_clients": [],
                },
            )["selected_clients"].append(name)
            group = groups[sid] = {
                "service_id": sid,
                "service_type": kind,
                "status": "verified",
                "checks": [],
            }
            if kind == "dhcp":
                authorities[sid]["client_device_ids"].append(name)
            for check in required:
                eid = f"{sid}/{name}/{check}"
                row = {
                    "expectation_id": eid,
                    "status": "verified",
                    "observation": "observed",
                    "fresh_evidence": True,
                    "claim_level": "independent_client_observation",
                }
                trace = []
                if check == "dhcp_lease":
                    row.update(claims)
                    method = "native_dhcp_group_state"
                    observed = attribution | {
                        "stable_samples": 2,
                        "samples": 2,
                        "client_readings_json": json.dumps(
                            [
                                {
                                    "sample": sample,
                                    "join": "exact",
                                    "reading": "assigned",
                                    "mode": True,
                                    "ipv4": attribution["client_ipv4"],
                                    "mac": attribution["client_mac"],
                                }
                                for sample in (1, 2)
                            ]
                        ),
                    }
                elif check == "client_gateway":
                    method = "typed_client_getter:HostIpProcess.getDefaultGateway"
                    row["claim_level"] = "client_configuration_readback"
                    observed = {"gateway": gateways[site]}
                elif check == "client_dns_server":
                    method = "typed_client_getter:DnsClient.getServerIp"
                    row["claim_level"] = "client_configuration_readback"
                    observed = {"server_address": resolver}
                elif check == "dns_resolution":
                    method = "typed_pc_ping_hostname_fresh_output"
                    observed = {"address": resolver, "hostname": parameters.hostname}
                elif check == "dns_negative_control":
                    method = "typed_pc_ping_hostname_negative_control"
                    observed = {
                        "hostname": f"missing-{_sha(sid.encode())[:8]}.example.local",
                        "resolved": False,
                    }
                else:
                    method = "http_client_fresh_content"
                    target = resolver if check == "http_fetch" else parameters.hostname
                    observed = {
                        "target": target,
                        "selected_url": f"http://{target}/",
                        "selected_path": "/",
                        "selected_url_is_input": True,
                        "scheme": "http",
                        "owner_device": name,
                        "owner_read": True,
                        "client_mode_type": "boolean",
                        "client_mode": "http",
                        "go_result_type": "boolean",
                        "go_result": True,
                        "request_started": True,
                        "marker": parameters.marker,
                        "released": "released",
                    }
                    trace = [
                        {
                            "index": 0,
                            "label": "start",
                            "dispatch": "accepted",
                            "result": "correlated",
                            "outcome": "request_started",
                        },
                        {
                            "index": 1,
                            "label": "inspect",
                            "dispatch": "accepted",
                            "result": "correlated",
                            "outcome": "content_read",
                            "content_length": len(parameters.marker),
                            "content_changed": True,
                            "marker_present": True,
                        },
                    ]
                group["checks"].append(row | {"kind": check})
                verification.append(
                    row
                    | {
                        "service_id": sid,
                        "evidence_kind": "composed_behavioral"
                        if check == "http_by_hostname"
                        else "behavioral",
                        "evidence_method": method,
                        "observed": observed,
                        "trace": trace,
                    }
                )
                if kind == "dhcp":
                    authorities[sid]["expectation_ids"].append(eid)
        clients.append(
            {"client_device_id": name, "deployed_name": name, "results": groups}
        )
    return {
        "clients": clients,
        "services": list(services.values()),
        "dhcp_authorities": list(authorities.values()),
        "service_result": {
            "service_plan_id": "fixture",
            "service_semantic_hash": "fixture",
            "source_topology_hash": "fixture",
            "source_configuration_hash": "fixture",
            "status": "verified",
            "verification_results": verification,
        },
    }, {"clients": facts, "server_states": server_states}


@pytest.fixture
def parent(tmp_path, monkeypatch):
    """Retain real history in a temp copy and append explicitly synthetic E11/E12."""
    root = tmp_path / PARENT_ARCHIVE
    public_history = tmp_path / history.PUBLIC_HISTORY
    e10 = public_history / "e10"
    e11 = root.with_name("e11")
    copytree(_HISTORY.parent, e10)
    product_evidence, measurement_facts = _checks_fixture()
    parent_charter = json.loads(
        (_HISTORY / "ledger/episode-0010-opening.json").read_bytes()
    )["charter_sha256"]

    def write(name, document, directory=root):
        file = directory / name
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
    (e11 / "store/ledger").mkdir(parents=True)
    for file in (root / "store/ledger").glob("episode-0011-*.json"):
        file.rename(e11 / "store/ledger" / file.name)
    prior_index = json.loads((e10 / "store/index.json").read_bytes())["files"]
    e11_attempt = "d" * 32
    prefix = f"data/commissioning/{_CAMPAIGN}/"
    inherited = [
        item for item in prior_index if item["path"] != prefix + "current-status.json"
    ]
    locations = {}
    for item in inherited:
        path = item["path"]
        if path.startswith(prefix):
            locations[path] = e10 / "store" / path.removeprefix(prefix)
            continue
        folder = (
            "record" if path.startswith("data/services/qualification/") else "product"
        )
        name = Path(path).name
        (original,) = _HISTORY.parent.parent.glob(f"e*/{folder}/{name}")
        archived = public_history / original.relative_to(_HISTORY.parent.parent)
        archived.parent.mkdir(parents=True, exist_ok=True)
        if not archived.exists():
            copyfile(original, archived)
        locations[path] = archived
    for kind, folder, source in (
        ("qualification-record", "record", "qualification"),
        ("product-record", "product", "product-qualification"),
    ):
        path = f"data/services/{source}/fixture/synthetic-e11-{kind}.json"
        name = f"{folder}/{Path(path).name}"
        write(name, {"outcome": "stopped", "fixture": True}, e11)
        ref = _indexed(path, e11 / name)
        write(f"store/{e11_attempt}/source-ref-{kind}.json", ref, e11)
        inherited.append(ref)
        locations[path] = e11 / name
    for path in (e11 / "store").rglob("*.json"):
        logical = prefix + path.relative_to(e11 / "store").as_posix()
        inherited.append(_indexed(logical, path))
        locations[logical] = path
    monkeypatch.setattr(history, "E11_MANIFEST_SHA256", _seal(e11))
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
                        **measurement_facts,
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
            **product_evidence,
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
    write("store/current-status.json", {"fixture": True})

    def reseal(omit_history="", change_history=""):
        local = {
            _QUALIFICATION: root / f"record/{_RUN}.json",
            _PRODUCT: root / f"product/{_RUN}-product.json",
        }
        for kind, (source, file) in zip(
            ("qualification-record", "product-record"), local.items(), strict=True
        ):
            write(f"{store}/source-ref-{kind}.json", _indexed(source, file))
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
        local.update(
            {
                prefix + file.relative_to(root / "store").as_posix(): file
                for file in (root / "store").rglob("*")
                if file.is_file() and file != index
            }
        )
        files = [_indexed(name, file) for name, file in local.items()] + [
            item | {"sha256": "0" * 64}
            if change_history and change_history in item["path"]
            else item
            for item in inherited
            if not omit_history or omit_history not in item["path"]
        ]
        write("store/index.json", {"campaign_id": _CAMPAIGN, "files": files})
        paths = local | locations
        write(
            "index-source-map.json",
            {
                item["path"]: {
                    "archive_path": paths[item["path"]]
                    .relative_to(tmp_path)
                    .as_posix(),
                    "sha256": item["sha256"],
                    "bytes": item["bytes"],
                }
                for item in files
            },
        )
        monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _seal(root))

    reseal()
    return root, reseal


def test_parent_requires_reviewed_seal_and_keeps_historical_bytes(tmp_path, parent):
    """Verify a sealed offline control and reject any mutation of historical bytes."""
    root, _reseal = parent
    assert capacity_parent_refusal(tmp_path) == ""
    assert not (root / "store/ledger/episode-0010-closing.json").exists()
    older = (
        tmp_path / history.PUBLIC_HISTORY / "e10/store/ledger/episode-0010-closing.json"
    )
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
    _root, reseal = parent
    reseal(omit_history="episode-0011-closing.json")
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_resealed_snapshot_cannot_drop_a_historical_result(tmp_path, parent):
    """A fresh E12 seal cannot make the E10 charge disappear."""
    _root, reseal = parent
    old = next(
        (tmp_path / history.PUBLIC_HISTORY / "e10/store/ledger").glob(
            "episode-0010-*-qualification-result.json"
        )
    )
    reseal(omit_history=old.name)
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_positive_summary_needs_durable_checks(tmp_path, parent):
    """A verified aggregate and matching client names cannot substitute for checks."""
    root, reseal = parent
    file = root / f"product/{_RUN}-product.json"
    product = json.loads(file.read_bytes())
    product["clients"][0]["results"] = {}
    file.write_bytes(_bytes(product))
    reseal()
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


@pytest.mark.parametrize(
    ("kind", "change"),
    [
        ("http_fetch", "foreign_owner"),
        ("http_by_hostname", "missing_marker"),
        ("dns_resolution", "wrong_address"),
        ("dhcp_lease", "zero_samples"),
    ],
)
def test_parent_rejects_contradictory_durable_observations(
    tmp_path, parent, kind, change
):
    """Alter the observed value while retaining the successful check and summary."""
    root, reseal = parent
    file = root / f"product/{_RUN}-product.json"
    product = json.loads(file.read_bytes())
    client = product["clients"][0]
    identifier = next(
        check["expectation_id"]
        for group in client["results"].values()
        for check in group["checks"]
        if check["kind"] == kind
    )
    row = next(
        row
        for row in product["service_result"]["verification_results"]
        if row["expectation_id"] == identifier
    )
    if change == "foreign_owner":
        row["observed"]["owner_device"] = product["clients"][1]["deployed_name"]
    elif change == "missing_marker":
        for step in row["trace"]:
            step["marker_present"] = False
    elif change == "wrong_address":
        row["observed"]["address"] = "192.0.2.1"
    else:
        row["observed"]["stable_samples"] = 0
    file.write_bytes(_bytes(product))
    reseal()
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_resealed_snapshot_cannot_change_or_copy_inherited_member(tmp_path, parent):
    """Inherited content has one sealed location and its original digest."""
    root, reseal = parent
    name = "episode-0010-closing.json"
    reseal(change_history=name)
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"
    inherited = tmp_path / history.PUBLIC_HISTORY / "e10/store/ledger" / name
    (root / "store/ledger" / name).write_bytes(inherited.read_bytes())
    reseal()
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_e11_archive_is_required_and_keeps_its_failed_result(tmp_path, parent):
    """The seal does not turn later observed absence into admitted retirement."""
    root, reseal = parent
    e11 = root.with_name("e11")
    result = next((e11 / "store/ledger").glob("*qualification-result.json"))
    assert json.loads(result.read_bytes())["outcome"] == "stopped"
    assert not list((e11 / "store").glob("*/process-exit.json"))
    reseal(omit_history=result.name)
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"
    reseal()
    e11.rename(root.with_name("missing-e11"))
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


@pytest.mark.parametrize(
    "change", ("lease_mac", "server_state", "required_check", "authority")
)
def test_qualification_cannot_cover_a_contradictory_durable_row(
    tmp_path, parent, change
):
    """Even a newly sealed product must corroborate every required fact."""
    root, reseal = parent
    file = root / f"product/{_RUN}-product.json"
    product = json.loads(file.read_bytes())
    rows = product["service_result"]["verification_results"]
    if change == "lease_mac":
        row = next(
            row
            for row in rows
            if row.get("claim_level") == "attributed_to_effective_server_pool"
        )
        row["observed"]["client_mac"] = "0000.0000.00ff"
    elif change == "server_state":
        rows[0]["status"] = "failed"
    elif change == "required_check":
        product["clients"][0]["results"]["dns"]["checks"][0]["required"] = False
    else:
        product["dhcp_authorities"][0]["effective_pool_name"] = "FOREIGN_POOL"
    file.write_bytes(_bytes(product))
    reseal()
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_resealed_index_refuses_escaping_locator(tmp_path, parent, monkeypatch):
    """An inherited digest does not authorize a traversal path."""
    root, _reseal = parent
    index = root / "store/index.json"
    rows = json.loads(index.read_bytes())
    original = next(
        item
        for item in rows["files"]
        if item["path"].endswith("episode-0010-closing.json")
    )
    rows["files"].append(
        original | {"path": original["path"].replace("/ledger/", "/ledger/../")}
    )
    index.write_bytes(_bytes(rows))
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _seal(root))
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_e12_cannot_add_a_retirement_record_to_the_e11_attempt(tmp_path, parent):
    """A previous retirement refusal stays in its original episode."""
    root, reseal = parent
    prior = next(
        (root.with_name("e11") / "store").glob("*/source-ref-product-record.json")
    )
    false_exit = root / "store" / prior.parent.name / "process-exit.json"
    false_exit.parent.mkdir()
    false_exit.write_bytes(_bytes({"disposition": "exited"}))
    reseal()
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_capture_requires_the_indexed_status_projection(tmp_path, parent, monkeypatch):
    """Every indexed byte is archived, including the frozen status projection."""
    root, _reseal = parent
    (root / "store/current-status.json").unlink()
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _seal(root))
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_native_minimal_census_is_bound_by_the_close_and_the_owned_exit(
    tmp_path, parent
):
    """A minimal census needs its hash link and separate owned exit evidence."""
    root, reseal = parent
    census = root / "lead/11-exit-census.json"
    closing = root / (_E12 + "-closing.json")
    census.write_bytes(
        _bytes(
            {
                "campaign_lock_present": False,
                "error": "",
                "pending": [],
                "processes": [],
            }
        )
    )
    close = json.loads(closing.read_bytes()) | {
        "attempt_id": _ATTEMPT,
        "stage": _STAGE,
        "exit_disposition": "exited",
        "exit_census_sha256": _sha(census.read_bytes()),
    }
    closing.write_bytes(_bytes(close))
    reseal()
    assert capacity_parent_refusal(tmp_path) == ""

    closing.write_bytes(_bytes(close | {"attempt_id": "d" * 32}))
    reseal()
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


@pytest.mark.parametrize("change", ("omit", "redirect", "mismatch"))
def test_resealed_source_map_must_resolve_every_index_member(
    tmp_path, parent, monkeypatch, change
):
    """A fresh seal must still cover the native index and its exact contained paths."""
    root, _reseal = parent
    map_path = root / "index-source-map.json"
    source_map = json.loads(map_path.read_bytes())
    row = next(iter(source_map))
    if change == "omit":
        del source_map[row]
    elif change == "redirect":
        source_map[row]["archive_path"] = "../foreign.json"
    else:
        source_map[row]["bytes"] += 1
    map_path.write_bytes(_bytes(source_map))
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _seal(root))
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"


def test_parent_requires_the_published_external_bytes(tmp_path, parent):
    """An E1 qualification is bound to its existing file by the cumulative index."""
    (artifact,) = (tmp_path / history.PUBLIC_HISTORY / "e1/record").glob("*.json")
    artifact.write_bytes(artifact.read_bytes() + b"\n")
    assert capacity_parent_refusal(tmp_path) == "capacity_successor_parent_unverified"
