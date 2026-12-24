"""Follow known DHCP lease tables by their ends between two client starts.

In 65 native starts, Packet Tracer added each new lease after the last row and
changed no earlier one. That is an observation, so a short read never assumes
it: it re-reads the last known row and every index up to two past the end. Any
other shape leaves the table unconfirmed, and a complete census must decide.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from .dhcp_lease_evidence import (
    DhcpServerSubject,
    LeaseRow,
    LeaseScan,
    classify_lease_scan,
    lease_reply_mismatch,
    normalized_mac,
)

#: Two later indices must end a table before its last row counts as the last.
_END_INDICES = 2


@dataclass(frozen=True)
class LeaseTail:
    """The indices to read from one pool, after the rows already known."""

    known: LeaseScan
    #: Whether one started client may have added a lease to this pool.
    may_grow: bool

    @property
    def first(self) -> int:
        """Start at the last known row, which must still be there."""
        return max(len(self.known.rows) - 1, 0)

    @property
    def count(self) -> int:
        """Read the known row, a possible new one and the end indices."""
        return len(self.known.rows) - self.first + int(self.may_grow) + _END_INDICES


def lease_tails(known: Mapping[str, LeaseScan], growing: str) -> dict[str, LeaseTail]:
    """Plan one tail for each pool; only the `growing` pool may gain a row."""
    return {name: LeaseTail(scan, name == growing) for name, scan in known.items()}


def extended_scans(
    payload: object,
    subject: DhcpServerSubject,
    tails: Mapping[str, LeaseTail],
    started_mac: str,
) -> dict[str, LeaseScan]:
    """Join each tail to its known rows, or leave the pool unobserved with a cause.

    The joined scan is only used to judge the next step. It holds rows read
    earlier, so it is never reported as one observation.
    """
    cause = lease_reply_mismatch(payload, subject, tails)
    entries = payload.get("pools") if isinstance(payload, Mapping) else None
    replies: dict[str, list[Mapping]] = {}
    for item in entries if isinstance(entries, list) and not cause else ():
        replies.setdefault(item["requested"], []).append(item)
    scans = {
        name: _extended(name, tail, replies.get(name, ()), started_mac)
        if not cause
        else replace(tail.known, observed=False, cause=cause)
        for name, tail in tails.items()
    }
    return _with_unique_identities(scans)


def _extended(
    name: str, tail: LeaseTail, replies: Sequence[Mapping], started_mac: str
) -> LeaseScan:
    def refused(cause: str, scan: LeaseScan = tail.known) -> LeaseScan:
        return replace(scan, observed=False, cause=cause)

    if len(replies) != 1:
        return refused("tail_pool_not_answered_once")
    reply = replies[0]
    entries = reply.get("entries")
    if (
        reply.get("first") != tail.first
        or reply.get("window") != tail.count
        or type(reply.get("first")) is not int
        or type(reply.get("window")) is not int
        or not isinstance(entries, list)
        or len(entries) != tail.count
    ):
        return refused("tail_window_mismatch")
    scan = classify_lease_scan(
        {
            **reply,
            "window": tail.first + tail.count,
            "entries": [*tail.known.entries[: tail.first], *entries],
        },
        pool_name=name,
    )
    known = tail.known.rows
    if not scan.observed:
        detail = scan.end_observation.get("scan_error") or scan.cause
        return refused(f"tail_unreadable:{detail}", scan)
    if scan.capacity != tail.known.capacity:
        return refused("tail_capacity_mismatch", scan)
    if len(scan.rows) < len(known) or (
        known and _identity(scan.rows[len(known) - 1]) != _identity(known[-1])
    ):
        return refused("lease_table_changed", scan)
    added = scan.rows[len(known) :]
    if any(
        not tail.may_grow or normalized_mac(row.mac) != normalized_mac(started_mac)
        for row in added
    ):
        return refused("unexpected_lease_row", scan)
    return scan


def _identity(row: LeaseRow) -> tuple[str, str, str]:
    return row.ip, normalized_mac(row.mac), row.port


def _with_unique_identities(scans: dict[str, LeaseScan]) -> dict[str, LeaseScan]:
    """Refuse a pool whose new row repeats an address or MAC of any known row."""
    addresses: dict[str, int] = {}
    macs: dict[str, int] = {}
    for scan in scans.values():
        for row in scan.rows:
            mac = normalized_mac(row.mac)
            addresses[row.ip] = addresses.get(row.ip, 0) + 1
            macs[mac] = macs.get(mac, 0) + 1
    return {
        name: replace(scan, observed=False, cause="repeated_lease_identity")
        if scan.observed
        and any(
            addresses[row.ip] > 1 or macs[normalized_mac(row.mac)] > 1
            for row in scan.rows
        )
        else scan
        for name, scan in scans.items()
    }
