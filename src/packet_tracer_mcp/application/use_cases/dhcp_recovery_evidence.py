"""What one recovery reading showed, kept beside each refusal it causes.

A cause names a rule. The values that broke it are gone after the next reading,
so every refusal, unconfirmed reading and interrupted census keeps them here.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from itertools import zip_longest
from typing import Any

from ...domain.enterprise.services.dhcp_lease_evidence import (
    LeaseRow,
    LeaseScan,
    normalized_mac,
)
from ...domain.enterprise.services.sp2_acquisition_discriminator import (
    AcquisitionSample,
)


def reading_evidence(
    sample: AcquisitionSample, known: Mapping[str, LeaseScan] | None = None
) -> dict[str, Any]:
    """Return the whole reading as it was received, and what stands out in it.

    `reads` is the evidence: nothing decides which of its values are kept. The
    refused tables and the rows that differ from `known`, the tables of the last
    accepted reading, are a summary of the rows that could be decoded.
    """
    evidence: dict[str, Any] = {}
    if sample.raw:
        evidence["reads"] = sample.raw
    if refused := _refused_scans(sample):
        evidence["refused_scans"] = refused
    if changed := _changed_rows(known or {}, sample.scans):
        evidence["changed_rows"] = changed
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
