"""Check the durable DHCP policy and indexed lease evidence for SP-2."""

import hashlib
import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from ipaddress import IPv4Address

from ...domain.enterprise.models.service_plan import ConfigureServerDhcpPool
from ...domain.enterprise.models.service_runtime import ServiceVerificationResult
from ...domain.enterprise.services.dhcp_lease_evidence import normalized_mac
from ...infrastructure.execution.dhcp_lease_reader import (
    LeaseReaderContext,
    decode_scan,
)

_NATIVE_POOL = "serverPool"
_FIRST = "samples[0].lease_snapshot"


@dataclass(frozen=True)
class LeaseSubject:
    """Verified lease summary joined to the plan's deployed client and port."""

    row: ServiceVerificationResult
    device_name: str
    port: str
    ipv4: str
    mac: str


def lease_identity(
    row: ServiceVerificationResult, pool: ConfigureServerDhcpPool
) -> tuple[str, str] | None:
    """Require a usable IP and MAC attributed to the intended physical pool."""
    observed = row.observed
    mac = normalized_mac(str(observed.get("client_mac") or ""))
    if (
        row.evidence_method != "native_dhcp_group_state"
        or row.claim_level != "attributed_to_effective_server_pool"
        or observed.get("effective_pool_name") != pool.effective_pool_name
        or observed.get("requested_pool_name") != pool.pool_name
        or observed.get("client_netmask") != pool.netmask
        or not mac
    ):
        return None
    address = str(observed.get("client_ipv4"))
    return (address, mac) if _is_grantable(address, pool) else None


def _is_grantable(value: str, pool: ConfigureServerDhcpPool) -> bool:
    """Whether the pool may lease this address under its planned policy."""
    try:
        address = IPv4Address(value)
    except ValueError:
        return False
    return IPv4Address(pool.lease_start) <= address <= IPv4Address(
        pool.lease_end
    ) and not any(
        IPv4Address(item.start) <= address <= IPv4Address(item.end)
        for item in pool.excluded_ranges
    )


def authority_matches(
    row: ServiceVerificationResult,
    pool: ConfigureServerDhcpPool,
    pools: Mapping[str, ConfigureServerDhcpPool],
) -> bool:
    """Validate the observed pool identity and the policy the runtime retained."""
    values = row.observed
    exclusions = _host_exclusions(pools)
    if (
        row.evidence_method != "dhcp_server_configuration_readback"
        or row.claim_level != "stored_dhcp_configuration"
        or values.get("pool_name") != pool.effective_pool_name
        or values.get("effective_pool_name") != pool.effective_pool_name
        or values.get("requested_pool_name") != pool.pool_name
        or values.get("interface") != pool.interface
        or values.get("expected_enabled") is not True
        or values.get("observed_enabled") is not True
        or values.get("physical_pool_count") != len(pools)
        or values.get("excluded_range_count") != len(exclusions)
    ):
        return False
    try:
        return _policy_matches(values.get("native_policy_json"), pool, pools)
    except ValueError:
        return False


def lease_group_matches(
    leases: Mapping[str, Sequence[LeaseSubject]],
    pool: ConfigureServerDhcpPool,
    pools: Mapping[str, ConfigureServerDhcpPool],
    context: LeaseReaderContext,
) -> bool:
    """Resolve each shared scan once and rejoin each stable client to its rows.

    `leases` names every verified client by its pool, because each frame also
    holds the tables of the other pools.
    """
    subjects = leases[pool.effective_pool_name]
    leaders = [
        item.row for item in subjects if item.row.observed.get("group_trace_json")
    ]
    if len(leaders) != 1:
        return False
    [leader] = leaders
    expected_clients = {item.row.expectation_id for item in subjects}
    try:
        frames = _array(_decode_json(leader.observed.get("group_trace_json")))
        readings = [
            _stable_sample_count(item, leader.expectation_id, len(frames))
            for item in subjects
        ]
        first = _object(_object(frames[0]).get("lease_snapshot"))
        for i, value in enumerate(frames):
            frame = _object(value)
            snapshot = _object(frame.get("lease_snapshot"))
            if not _policy_matches(frame.get("server_policy_json"), pool, pools):
                return False
            tables = _frame_leases(snapshot, first if i else None, pool, pools, context)
            _require_planned_rows(
                tables, leases, pools, stable=i >= len(frames) - max(readings)
            )
            rows = tables[pool.effective_pool_name]
            clients = _array(snapshot.get("clients"))
            by_id = {
                _object(client).get("expectation_id"): client for client in clients
            }
            if len(by_id) != len(clients) or by_id.keys() != expected_clients:
                return False
            for subject, stable in zip(subjects, readings, strict=True):
                if i < len(frames) - stable:
                    continue
                client = _object(by_id[subject.row.expectation_id])
                if (
                    client.get("device_name") != subject.device_name
                    or client.get("interface") != subject.port
                    or client.get("ipv4") != subject.ipv4
                    or client.get("netmask") != pool.netmask
                    or client.get("error") != ""
                    or client.get("mode_type") != "boolean"
                    or normalized_mac(str(client.get("mac"))) != subject.mac
                    or not all(
                        client.get(key) is True
                        for key in ("found", "port_found", "mode")
                    )
                    or rows.get(subject.ipv4) != (subject.mac, subject.port)
                ):
                    return False
    except (ValueError, TypeError, IndexError, KeyError):
        return False
    return True


def _stable_sample_count(subject: LeaseSubject, leader: str, frame_count: int) -> int:
    values = subject.row.observed
    stable, samples = values.get("stable_samples"), values.get("samples")
    readings = _array(_decode_json(values.get("client_readings_json")))
    if (
        type(stable) is not int
        or type(samples) is not int
        or samples != frame_count
        or not 2 <= stable <= samples
        or len(readings) < stable
        or len(readings) > samples
        or values.get("group_trace_ref") != leader
        or any(
            values.get(key) for key in ("local_failure_cause", "global_failure_detail")
        )
        or any(
            values.get(key) != 0
            for key in ("local_failure_sample", "global_failure_sample")
        )
    ):
        raise ValueError("The stable lease samples do not match the group scan.")
    tail = readings[-stable:]
    for index, value in enumerate(tail, start=samples - stable + 1):
        reading = _object(value)
        if (
            type(reading.get("sample")) is not int
            or reading["sample"] != index
            or reading.get("mode") is not True
            or reading.get("reading") != "assigned"
            or reading.get("join") != "exact"
            or reading.get("ipv4") != subject.ipv4
            or normalized_mac(str(reading.get("mac"))) != subject.mac
        ):
            raise ValueError("The stable lease summary contradicts its client.")
    return stable


def _frame_leases(
    snapshot: dict,
    first: dict | None,
    pool: ConfigureServerDhcpPool,
    pools: Mapping[str, ConfigureServerDhcpPool],
    context: LeaseReaderContext,
) -> dict[str, dict[str, tuple[str, str]]]:
    """Decode the table of every pool in one frame, by pool and address."""
    pool_name = pool.effective_pool_name
    if (
        not context.admitted
        or snapshot.get("pool_name") != pool_name
        or not _lists_exactly(snapshot.get("inventory"), pools)
        or snapshot.get("inventory_error") != ""
        or snapshot.get("error") != ""
        or not all(
            snapshot.get(key) is True
            for key in ("server_found", "process_found", "pool_found")
        )
        or not _reader_matches(snapshot, first, context)
    ):
        raise ValueError("The lease trace does not identify the granted pool set.")
    tables = {pool_name: _scan_rows(snapshot, first, _FIRST, pool, context)}
    others = [_object(item) for item in _array(snapshot.get("competing"))]
    names = [item.get("pool_name") for item in others]
    if not _lists_exactly(names, pools.keys() - {pool_name}):
        raise ValueError("The lease trace is missing a competing physical pool.")
    references = {
        item["pool_name"]: (i, item)
        for i, item in enumerate(_array(first.get("competing")) if first else [])
    }
    for name, scan in zip(names, others, strict=True):
        index, reference = references.get(name, (-1, None))
        if (
            scan.get("found") is not True
            or scan.get("capacity") != pools[name].max_users
            or (
                "reader_provenance" in scan
                and scan["reader_provenance"] != context.as_facts()
            )
        ):
            raise ValueError("A competing lease scan has different provenance.")
        tables[name] = _scan_rows(
            scan, reference, f"{_FIRST}.competing[{index}]", pools[name], context
        )
    return tables


def _require_planned_rows(
    tables: Mapping[str, Mapping[str, tuple[str, str]]],
    leases: Mapping[str, Sequence[LeaseSubject]],
    pools: Mapping[str, ConfigureServerDhcpPool],
    *,
    stable: bool,
) -> None:
    """Refuse a lease row that is repeated, misplaced or held by no planned client.

    A client may still change its address before the stable samples. Within them
    each row must be the lease that client was verified with.
    """
    addresses, macs = set(), set()
    for name, rows in tables.items():
        owners = {(item.mac, item.port): item.ipv4 for item in leases[name]}
        for address, owner in rows.items():
            if (
                owner not in owners
                or not _is_grantable(address, pools[name])
                or (stable and owners[owner] != address)
                or address in addresses
                or owner[0] in macs
            ):
                raise ValueError("A lease table holds a row outside the plan.")
            addresses.add(address)
            macs.add(owner[0])


def _reader_matches(
    snapshot: dict, first: dict | None, context: LeaseReaderContext
) -> bool:
    if "reader_provenance_ref" in snapshot:
        return (
            first is not None
            and "reader_provenance" not in snapshot
            and snapshot["reader_provenance_ref"] == _FIRST
            and first.get("reader_provenance") == context.as_facts()
        )
    return snapshot.get("reader_provenance") == context.as_facts()


def _scan_rows(
    scan: dict,
    first: dict | None,
    reference: str,
    pool: ConfigureServerDhcpPool,
    context: LeaseReaderContext,
) -> dict[str, tuple[str, str]]:
    entries = scan.get("entries")
    if "entries_ref" in scan:
        if (
            entries is not None
            or first is None
            or scan["entries_ref"] != reference + ".entries"
        ):
            raise ValueError("The compact lease scan has a foreign reference.")
        entries = first.get("entries")
        digest = hashlib.sha256(
            json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if scan.get("entries_sha256") != digest:
            raise ValueError("The compact lease scan does not match its reference.")
    elif "entries_sha256" in scan:
        raise ValueError("The compact lease scan has an orphaned reference digest.")
    if scan.get("window") != pool.max_users + 2:
        raise ValueError("The lease scan has a different policy window.")
    decoded = decode_scan({**scan, "entries": entries}, context)
    if decoded["scan_error"] or any(
        decoded[key] != scan.get(key)
        for key in ("row_indices", "termination", "first_end_index", "confirming_index")
    ):
        raise ValueError("The recorded lease rows differ from the indexed scan.")
    return {
        item["ipAddress"]: (normalized_mac(item["macAddress"]), item["port"])
        for item in decoded["rows"]
    }


def _host_exclusions(
    pools: Mapping[str, ConfigureServerDhcpPool],
) -> set[tuple[str, str]]:
    return {
        (item.start, item.end)
        for pool in pools.values()
        for item in pool.excluded_ranges
    }


def _policy_matches(
    value: object,
    pool: ConfigureServerDhcpPool,
    pools: Mapping[str, ConfigureServerDhcpPool],
) -> bool:
    # Named-pool readbacks retain their verified result and scope. The raw
    # process-wide exclusion set and pool inventory are in the native row.
    if pool.effective_pool_name != _NATIVE_POOL:
        return value == ""
    policy = _object(_decode_json(value))
    ranges = [_object(item) for item in _array(policy.get("exclusions"))]
    observed_exclusions = [(item.get("start"), item.get("end")) for item in ranges]
    return (
        all(
            policy.get(key) is True
            for key in (
                "enabled",
                "enabled_valid",
                "found",
                "pool_found",
                "process_found",
            )
        )
        and policy.get("error") == ""
        and policy.get("interface") == pool.interface
        and policy.get("pool_name") == pool.effective_pool_name
        and policy.get("pool_count") == len(pools)
        and _lists_exactly(policy.get("pool_names"), pools)
        and policy.get("logical_pool_present") is (pool.pool_name in pools)
        and policy.get("network") == pool.network
        and policy.get("mask") == pool.netmask
        and policy.get("gateway") == pool.gateway
        and policy.get("dns") == pool.dns_server
        and policy.get("start") == pool.lease_start
        and policy.get("end") == pool.lease_end
        and type(policy.get("max")) is int
        and policy["max"] == pool.max_users
        and all(
            isinstance(start, str) and isinstance(end, str)
            for start, end in observed_exclusions
        )
        and sorted(observed_exclusions) == sorted(_host_exclusions(pools))
    )


def _lists_exactly(value: object, names: Collection[str]) -> bool:
    """Whether a native listing names each pool once, in whatever order.

    Packet Tracer lists pools in its own order, which carries no meaning here.
    """
    return (
        isinstance(value, list)
        and all(isinstance(name, str) for name in value)
        and sorted(value) == sorted(names)
    )


def _decode_json(value: object) -> object:
    if not isinstance(value, str):
        raise ValueError("Missing recorded JSON evidence.")
    return json.loads(value)


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Expected a recorded evidence object.")
    return value


def _array(value: object) -> list:
    if not isinstance(value, list):
        raise ValueError("Expected a recorded evidence array.")
    return value
