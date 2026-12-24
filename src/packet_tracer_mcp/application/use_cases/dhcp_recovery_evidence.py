"""What one recovery reading showed, kept beside each refusal it causes.

A cause names a rule. The values that broke it are gone after the next reading,
so every refusal, unconfirmed reading and interrupted census keeps them here.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping
from itertools import zip_longest
from typing import Any

from ...domain.enterprise.services.dhcp_lease_evidence import (
    LeaseRow,
    LeaseScan,
    normalized_mac,
)
from ...domain.enterprise.services.sp2_acquisition_discriminator import (
    AcquisitionSample,
    binding_agrees,
)

_NO_ADDRESS = ("", "0.0.0.0")


def reading_evidence(
    sample: AcquisitionSample,
    *,
    known: Mapping[str, LeaseScan] | None = None,
    clients: Collection[str] = (),
    server: object = None,
) -> dict[str, Any]:
    """Return the refused tables, changed rows and concerned clients, if any.

    `known` holds the tables of the last accepted reading. `clients` adds names
    that the caller already doubts. `server` is given only when the policy
    itself was refused.
    """
    evidence: dict[str, Any] = {}
    if refused := _refused_scans(sample):
        evidence["refused_scans"] = refused
    if changed := _changed_rows(known or {}, sample.scans):
        evidence["changed_rows"] = changed
    if concerned := _concerned_clients(sample, clients):
        evidence["clients"] = concerned
    if server is not None:
        evidence["server"] = server
    return evidence


def _row(row: LeaseRow) -> dict[str, Any]:
    return {"index": row.index, "ip": row.ip, "mac": row.mac, "port": row.port}


def _refused_scans(sample: AcquisitionSample) -> dict[str, dict]:
    """Name why each unread pool was refused and which rows share an identity.

    The rows are counted over all pools, because one identity in two pools is
    the same contradiction as one identity twice in a pool.
    """
    rows = [row for scan in sample.scans.values() for row in scan.rows]
    addresses = Counter(row.ip for row in rows)
    macs = Counter(normalized_mac(row.mac) for row in rows)
    return {
        pool: {
            "cause": scan.cause or f"scan_ended_by:{scan.termination}",
            "scan_error": str(scan.end_observation.get("scan_error") or ""),
            "rows": len(scan.rows),
            "repeated_rows": [
                _row(row)
                for row in scan.rows
                if addresses[row.ip] > 1 or macs[normalized_mac(row.mac)] > 1
            ],
        }
        for pool, scan in sample.scans.items()
        if pool not in sample.complete_pools
    }


def _changed_rows(
    known: Mapping[str, LeaseScan], scans: Mapping[str, LeaseScan]
) -> list[dict[str, Any]]:
    """List each index whose row differs from the last accepted table."""
    changed = []
    for pool, before in known.items():
        after = scans.get(pool)
        if after is None or not (after.observed or after.rows):
            continue  # Nothing was read of this table.
        for old, new in zip_longest(before.rows, after.rows):
            if old is None or new is None or lease_identity(old) != lease_identity(new):
                changed.append(
                    {
                        "pool": pool,
                        "known": _row(old) if old else None,
                        "read": _row(new) if new else None,
                    }
                )
    return changed


def lease_identity(row: LeaseRow) -> tuple[str, str, str]:
    """Return what makes one lease row the same lease later."""
    return row.ip, normalized_mac(row.mac), row.port


def _concerned_clients(
    sample: AcquisitionSample, named: Collection[str]
) -> list[dict[str, Any]]:
    macs = Counter(
        mac
        for item in sample.readings.values()
        if item.observed and (mac := normalized_mac(item.mac))
    )
    addresses = Counter(
        item.ipv4
        for item in sample.readings.values()
        if item.observed
        and item.ipv4 not in _NO_ADDRESS
        and not item.ipv4.startswith("169.254.")
    )
    concerned = []
    for name in sorted({*sample.readings, *named}):
        reading = sample.readings.get(name)
        binding = sample.bindings_by_client.get(name)
        disagrees = (
            sample.bindings is not None
            and reading is not None
            and not binding_agrees(binding, reading)
        )
        repeated = reading is not None and (
            macs[normalized_mac(reading.mac)] > 1 or addresses[reading.ipv4] > 1
        )
        if name not in named and not disagrees and not repeated:
            continue
        mac = normalized_mac(reading.mac) if reading else ""
        address = reading.ipv4 if reading else ""
        concerned.append(
            {
                "client": name,
                "observed": bool(reading and reading.observed),
                "mode": reading.mode if reading else None,
                "mac": reading.mac if reading else "",
                "ipv4": address,
                "netmask": reading.netmask if reading else "",
                "binding": {
                    key: binding.get(key)
                    for key in ("found", "port_found", "ipv4", "netmask", "error")
                }
                if binding is not None
                else None,
                "rows": [
                    {"pool": pool, **_row(row)}
                    for pool, scan in sample.scans.items()
                    for row in scan.rows
                    if (mac and normalized_mac(row.mac) == mac)
                    or (address and row.ip == address)
                ],
            }
        )
    return concerned
