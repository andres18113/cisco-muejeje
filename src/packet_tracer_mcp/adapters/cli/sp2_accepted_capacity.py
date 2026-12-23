"""Verify the sealed private capacity run that supports the public 54-client grant."""

from __future__ import annotations

from collections.abc import Mapping
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any

from ...application.use_cases import sp2_capacity_successor as successor
from ...application.use_cases.server_pt_campaign import SP2_CAPACITY_ENTRY_CAMPAIGN
from ...application.use_cases.server_pt_process_evidence import (
    empty_retirement_mailbox,
    exit_evidence_findings,
)
from ...domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
    ServiceStage,
)
from ...domain.enterprise.models.service_qualification import (
    SP2_CAPACITY_CLIENTS,
    SP2_MIXED_SERVER,
    QualificationRecord,
    QualificationStage,
    promotion_evidence_refusal,
    stage_definition,
)
from ...domain.enterprise.models.service_run_record import ServiceRunRecord
from ...domain.enterprise.services.dhcp_cohort_policy import (
    DhcpCohortScope,
    DhcpPoolScope,
)
from ...domain.enterprise.services.dhcp_lease_evidence import normalized_mac
from ...infrastructure.catalog.dhcp_cohort_grants import server_pt_dhcp_cohort_grants
from ...infrastructure.execution.dhcp_lease_reader import (
    LeaseReaderContext,
    decode_scan,
)
from ...infrastructure.persistence.sp2_capacity_history import (
    LOCAL_ARCHIVE,
    SealedArchive,
    digest,
)
from ...infrastructure.persistence.sp2_capacity_product_evidence import (
    verify_product_checks,
)
from ...infrastructure.persistence.sp2_capacity_stopped_parent import _require, _utc
from ...shared.utils import resolve_within

ACCEPTED_ARCHIVE = LOCAL_ARCHIVE / "e18"
_CAMPAIGN = SP2_CAPACITY_ENTRY_CAMPAIGN.campaign_id
_STAGE = QualificationStage.SP2_CAPACITY_PRODUCT
_POOLS = {"HQ": "serverPool", "BR1": "BR1_DATA", "BR2": "BR2_DATA"}


def accepted_capacity_refusal(governed_root: Path, manifest_sha256: str) -> str:
    """Return an empty string only for the pinned, complete and clean capacity run."""
    try:
        root = governed_root.resolve(strict=True)
        path = resolve_within(root, ACCEPTED_ARCHIVE.as_posix())
        if path != root / ACCEPTED_ARCHIVE:
            raise ValueError("The fixed capacity archive is redirected.")
        _verify_accepted(SealedArchive(path, manifest_sha256))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return "sp2_public_capacity_parent_unverified"
    return ""


def _verify_accepted(archive: SealedArchive) -> None:
    store = f"data/commissioning/{_CAMPAIGN}"
    ledger = f"{store}/ledger/episode-0001"
    stage = stage_definition(_STAGE.value)
    if stage is None:
        raise ValueError("The capacity stage is unavailable.")
    opening = archive.mapping(f"{ledger}-opening.json")
    (attempt,) = opening["attempt_ids"]
    source = {key: opening[key] for key in ("source_sha", "source_tree")}
    _require(
        opening,
        kind="episode_opening",
        campaign_id=_CAMPAIGN,
        charter_sha256=SP2_CAPACITY_ENTRY_CAMPAIGN.charter_sha256,
        episode=1,
        profile_id=_STAGE.value,
        profile_version=stage.profile_version,
        build=successor.BUILD,
        channel="file",
    )
    admission = archive.mapping(f"{ledger}-{attempt}-qualification-admission.json")
    _require(
        admission,
        **source,
        kind="phase_admission",
        phase="qualification",
        episode=1,
        attempt_id=attempt,
        granted_operations=stage.budget.max_operations,
        granted_seconds=float(stage.budget.max_seconds),
        draws_protected=False,
    )
    result = archive.mapping(f"{ledger}-{attempt}-qualification-result.json")
    _require(
        result,
        attempt_id=attempt,
        episode=1,
        phase="qualification",
        outcome="completed",
    )
    status_name = f"{store}/{attempt}/qualification-status.json"
    status = archive.mapping(status_name)
    _require(
        status,
        attempt_id=attempt,
        campaign_id=_CAMPAIGN,
        stage=_STAGE.value,
        outcome="completed",
        ledger_result="recorded",
        restoration_proven=True,
        operations_used=result["used_operations"],
    )
    _require(
        archive.mapping(f"{store}/{attempt}/qualification-archive-admission.json"),
        attempt_id=attempt,
        phase="qualification",
        status_sha256=digest(archive.read(status_name)),
    )
    if not 0 < result["used_operations"] <= stage.budget.max_operations or not (
        0 < result["active_seconds"] <= stage.budget.max_seconds
    ):
        raise ValueError("The capacity run exceeded its grant.")
    record = QualificationRecord.model_validate_json(
        _source(archive, store, attempt, "qualification-record")
    )
    _require(
        dict(record.authorization),
        attempt_id=attempt,
        stage=_STAGE.value,
        channel="file",
        build=successor.BUILD,
        max_operations=stage.budget.max_operations,
        max_seconds=stage.budget.max_seconds,
    )
    if (
        (record.budget.max_operations, record.budget.max_seconds)
        != (stage.budget.max_operations, stage.budget.max_seconds)
        or record.source.executed_tree != source["source_tree"]
        or record.run_id != status["run_id"]
        or record.budget.used_operations != result["used_operations"]
        or record.completed_at is None
        or record.persist_error
        or promotion_evidence_refusal(
            record,
            stage=_STAGE,
            executed_sha=source["source_sha"],
            build=successor.BUILD,
            channel="file",
        )
    ):
        raise ValueError("The capacity qualification is not successful native proof.")
    facts = {item.experiment_id: item.facts for item in record.measurements}
    _verify_product(
        ServiceRunRecord.model_validate_json(
            _source(archive, store, attempt, "product-record")
        ),
        facts["M-SP2-CAPACITY-PRODUCT"],
        source,
        record.run_id,
    )
    final = facts["M-SP2-CAPACITY-FINAL"]
    scope = _capacity_scope()
    _verify_final_tables(
        final,
        scope,
        LeaseReaderContext(
            source["source_sha"], source["source_tree"], successor.BUILD, "file"
        ),
    )
    _verify_leases(facts["M-SP2-CAPACITY-PRODUCT"], final, scope)
    _verify_retirement(archive, store, attempt, source, record)


def _source(archive: SealedArchive, store: str, attempt: str, name: str) -> bytes:
    """Read one original through the reference the campaign recorded for it."""
    reference = archive.mapping(f"{store}/{attempt}/source-ref-{name}.json")
    raw = archive.read(reference["path"])
    if (len(raw), digest(raw)) != (reference["bytes"], reference["sha256"]):
        raise ValueError("A capacity original differs from its recorded reference.")
    return raw


def _verify_product(
    product: ServiceRunRecord,
    facts: Mapping[str, Any],
    source: Mapping[str, str],
    run_id: str,
) -> None:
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
        != (source["source_sha"], source["source_tree"])
        or (product.packet_tracer_version, product.transport)
        != (successor.BUILD, "file")
        or product.deployment_id != "qualification/" + run_id
        or facts.get("entry_surface") != "private_candidate"
        or len(product.clients) != len(SP2_CAPACITY_CLIENTS)
        or {client.deployed_name for client in product.clients}
        != set(SP2_CAPACITY_CLIENTS)
        or {client.client_device_id for client in product.clients}
        != set(product.selected_clients)
    ):
        raise ValueError("The sealed product is not the verified capacity cohort.")
    verify_product_checks(product, facts, capacity=True)


def _capacity_scope() -> DhcpCohortScope:
    """Return the reviewed server and pool policies of the 54-client grant."""
    [scope] = [
        grant.scope
        for grant in server_pt_dhcp_cohort_grants()
        if sum(pool.max_users for pool in grant.scope.pools)
        == len(SP2_CAPACITY_CLIENTS)
    ]
    return scope


def _verify_final_tables(
    final: Mapping[str, Any],
    scope: DhcpCohortScope,
    context: LeaseReaderContext,
) -> None:
    """Require the exact planned pools and one whole raw table for each.

    The derived rows count only when the indexed native entries give the same
    rows and the same confirmed end.
    """
    server, scans = final["server"], final["scans"]
    pools = {pool.name: pool for pool in scope.pools}
    listed = {
        item["name"]: tuple(
            item[key]
            for key in (
                "network",
                "mask",
                "gateway",
                "dns",
                "start",
                "end",
                "max",
            )
        )
        for item in server["pools"]
    }
    planned = {
        name: (
            pool.network,
            pool.netmask,
            pool.gateway,
            pool.dns_server,
            pool.lease_start,
            pool.lease_end,
            pool.max_users,
        )
        for name, pool in pools.items()
    }
    if (
        final["complete"] is not True
        or final["server_read"] != "observed"
        or (server["device"], server["interface"])
        != (SP2_MIXED_SERVER, scope.server_interface)
        or not all(server[key] is True for key in ("found", "process_found", "enabled"))
        or server["error"] != ""
        or server["truncated"] is not False
        or not server["pool_count"] == len(server["pools"]) == len(pools)
        or listed != planned
        or scans.keys() != pools.keys()
    ):
        raise ValueError("The final server inventory is not the planned one.")
    for name, scan in scans.items():
        window = pools[name].max_users + 2
        ports = {port for _model, port, _count in pools[name].client_ports}
        decoded = decode_scan(
            {"entries": scan["entries"], "window": window, "scan_error": ""}, context
        )
        if (
            scan["pool"] != name
            or scan["observed"] is not True
            or scan["cause"] != ""
            or scan["termination"] != "throw"
            or (scan["capacity"], scan["window"]) != (window - 2, window)
            or scan["reader_provenance"] != context.as_facts()
            or decoded["scan_error"]
            or decoded["termination"] != "end_throw"
            or not {row["port"] for row in decoded["rows"]} <= ports
            or scan["end_observation"]
            != {
                key: decoded[key]
                for key in ("first_end_index", "confirming_index", "scan_error")
            }
            or [
                (row["index"], row["ip"], row["mac"], row["lease_time"], row["port"])
                for row in scan["rows"]
            ]
            != [
                (
                    index,
                    row["ipAddress"],
                    row["macAddress"],
                    row["leaseTime"],
                    row["port"],
                )
                for index, row in zip(
                    decoded["row_indices"], decoded["rows"], strict=True
                )
            ]
        ):
            raise ValueError("A final lease table is not one whole native scan.")


def _in_pool(value: str, pool: DhcpPoolScope) -> bool:
    address = IPv4Address(value)
    return IPv4Address(pool.lease_start) <= address <= IPv4Address(
        pool.lease_end
    ) and not any(
        IPv4Address(first) <= address <= IPv4Address(last)
        for first, last in pool.excluded_ranges
    )


def _verify_leases(
    product: Mapping[str, Any],
    final: Mapping[str, Any],
    scope: DhcpCohortScope,
) -> None:
    """Match every client to its verified lease, one server row and an earlier read."""
    readings = final["client_readings"]
    if set(readings) != set(SP2_CAPACITY_CLIENTS):
        raise ValueError("The final census does not cover the capacity cohort.")
    pools = {pool.name: pool for pool in scope.pools}
    observed = {}
    for name, row in readings.items():
        pool = pools[_POOLS[name.partition("-")[0]]]
        if (
            row["client"] != name
            or row["observed"] is not True
            or row["mode"] is not True
            or row["cause"] != ""
            or row["netmask"] != pool.netmask
        ):
            raise ValueError("A final client reading is not an observed DHCP lease.")
        observed[name] = (
            pool.name,
            row["ipv4"],
            normalized_mac(row["mac"]),
        )
    verified = {}
    for name in observed:
        lease = product["clients"][name]["lease"]
        verified[name] = (
            lease["effective_pool_name"],
            lease["client_ipv4"],
            normalized_mac(lease["client_mac"]),
        )
    if observed != verified or not all(
        _in_pool(ip, pools[name]) for name, ip, _ in observed.values()
    ):
        raise ValueError("A final lease differs from the verified or planned one.")
    rows = [
        (pool, row["ip"], normalized_mac(row["mac"]))
        for pool, scan in final["scans"].items()
        for row in scan["rows"]
    ]
    if (
        len(rows) != len(observed)
        or set(rows) != set(observed.values())
        or len({ip for _, ip, _ in rows}) != len(rows)
        or len({mac for _, _, mac in rows}) != len(rows)
    ):
        raise ValueError("Client leases differ from the server's own pool tables.")
    earlier = product["recovery_censuses"][-1]["reads"]["clients"]["payload"]["clients"]
    if {
        row["device"]: (row["ipv4"], normalized_mac(row["mac"])) for row in earlier
    } != {name: (ip, mac) for name, (_, ip, mac) in observed.items()}:
        raise ValueError("A lease changed between its last two observations.")


def _verify_retirement(
    archive: SealedArchive,
    store: str,
    attempt: str,
    source: Mapping[str, str],
    record: QualificationRecord,
) -> None:
    launch = archive.mapping(f"{store}/{attempt}/process-launch.json")
    exit_path = f"{store}/{attempt}/process-exit.json"
    exit_record = archive.mapping(exit_path)
    _require(
        launch,
        **source,
        campaign_id=_CAMPAIGN,
        created_by_campaign=True,
        observed_product_version=successor.BUILD,
    )
    _require(exit_record, **source, campaign_id=_CAMPAIGN, disposition="exited")
    census_path = f"data/services/sp2-governed/{attempt}/exit-census.json"
    census = archive.mapping(census_path)
    _require(
        census,
        attempt_id=attempt,
        source_sha=source["source_sha"],
        campaign_lock_present=False,
        error="",
        pending=[],
        processes=[],
    )
    closing = archive.mapping(f"{store}/ledger/episode-0001-closing.json")
    _require(
        closing,
        **source,
        kind="episode_closing",
        episode=1,
        exit_disposition="exited",
        attempt_id=attempt,
        outcome="completed",
        qualification_outcome="completed",
        qualification_exit=0,
        cleanup_state="verified_clean",
        retirement_exit=0,
        unsettled_phases=[],
        process_exit_path=exit_path,
        process_exit_sha256=digest(archive.read(exit_path)),
        exit_census_path=census_path,
        exit_census_sha256=digest(archive.read(census_path)),
    )
    if not all(
        empty_retirement_mailbox(reading)
        for reading in (exit_record["mailbox_after_exit"], closing["mailbox_at_close"])
    ):
        raise ValueError("The capacity run closed with undelivered mailbox work.")
    if (
        record.authorization.get("process_id"),
        record.authorization.get("process_path"),
    ) != (launch["pid"], launch["process_path"]) or exit_evidence_findings(
        launch,
        exit_record,
        process_count=exit_record["process_count"],
        allow_forced=False,
    ):
        raise ValueError("The capacity run did not retire its own process normally.")
    times = [
        record.completed_at,
        _utc(exit_record["observed_at_utc"]),
        _utc(census["observed_at_utc"]),
        _utc(closing["closed_at_utc"]),
    ]
    if times != sorted(times):
        raise ValueError("The capacity closing observations are out of order.")
