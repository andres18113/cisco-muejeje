"""Define the indexed DHCP readings shared by the native adapter and replay.

The repeated index exception is empirical. It proves neither universal absence
nor renewal, and historical readers that merged field exceptions remain leads.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import IPv4Address
from math import isfinite

from ...domain.enterprise.services.dhcp_lease_evidence import normalized_mac

READER_CONTRACT = "getLeaseAt-index-and-fields-v2"
INDEX_END_SEMANTICS = "observed_native_index_end"
_NATIVE_END_ERROR = "invalid vector subscript"
_SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class LeaseReaderContext:
    """Immutable observed execution scope; no unknown context inherits a rule."""

    source_sha: str
    source_tree: str
    build: str
    channel: str
    reader_contract: str = READER_CONTRACT

    @property
    def admitted(self) -> bool:
        """Whether this is the measured build/channel and maintained reader."""
        return bool(
            _SHA.fullmatch(self.source_sha)
            and _SHA.fullmatch(self.source_tree)
            and self.build == "9.0.1.0858"
            and self.channel == "file"
            and self.reader_contract == READER_CONTRACT
        )

    def as_facts(self) -> dict[str, str]:
        """Bind each current raw observation to its executed source and scope."""
        return {
            "backend": "packet_tracer",
            "source_sha": self.source_sha,
            "source_tree": self.source_tree,
            "build": self.build,
            "channel": self.channel,
            "reader_contract": self.reader_contract,
            "convention": "repeated_exact_index_exception_observed_prefix",
            "limitation": "not_universal_absence_exhaustion_or_renewal",
        }


def reader_context(observed: Mapping[str, object] | None) -> LeaseReaderContext | None:
    """Resolve only a clean, explicitly observed execution identity."""
    if (
        not isinstance(observed, Mapping)
        or observed.get("clean") is not True
        or observed.get("backend") != "packet_tracer"
    ):
        return None
    fields: list[str] = []
    for name in ("source_sha", "source_tree", "build", "channel"):
        value = observed.get(name)
        if not isinstance(value, str):
            return None
        fields.append(value)
    context = LeaseReaderContext(*fields)
    return context if context.admitted else None


def _lease_mac(row: Mapping[str, object], clean: Mapping[str, object]) -> str:
    """Return a canonical MAC only when the whole observed row is usable."""
    address = clean["ipAddress"]
    mac = clean["macAddress"]
    port = clean["port"]
    seconds = clean["leaseTime"]
    if not (
        isinstance(address, str)
        and isinstance(mac, str)
        and isinstance(port, str)
        and port
        and all(
            row.get(key + "_type") == "string"
            for key in ("ipAddress", "macAddress", "port")
        )
        and row.get("leaseTime_type") == "number"
        and (type(seconds) is int or type(seconds) is float)
    ):
        return ""
    try:
        IPv4Address(address)
        if isfinite(seconds) and seconds >= 0:
            return normalized_mac(mac)
    except (TypeError, ValueError, OverflowError):
        return ""
    return ""


def decode_scan(
    scan: dict, context: LeaseReaderContext | None, *, first: int = 0
) -> dict:
    """Retain raw bytes' meaning and derive only a scoped finite-prefix end.

    `first` is the index at which the requested window starts.
    """
    result = dict(scan)
    entries = scan.get("entries")
    window = scan.get("window")
    result.update(rows=[], termination="error", scan_error="scan_window_incoherent")
    result["reader_provenance"] = (
        context.as_facts() if context and context.admitted else {}
    )
    if (
        not isinstance(entries, list)
        or type(window) is not int
        or window < 2
        or len(entries) != window
    ):
        return result
    entries = [dict(e) if isinstance(e, Mapping) else e for e in entries]
    result["entries"] = entries
    rows, row_indices, addresses, macs = [], [], set(), set()
    tail_start = None
    invalid = str(scan.get("scan_error") or "")
    for index, entry in enumerate(entries, first):
        if (
            not isinstance(entry, dict)
            or type(entry.get("index")) is not int
            or entry["index"] != index
        ):
            invalid = invalid or "scan_index_incoherent"
            continue
        entry.pop("end_semantics", None)
        kind = entry.get("return_kind")
        if (
            not isinstance(kind, str)
            or not isinstance(entry.get("error"), str)
            or (kind != "object" and entry.get("row") is not None)
        ):
            invalid = invalid or "scan_return_incoherent"
        if kind == "object" and entry.get("error") == "":
            row = entry.get("row")
            if not isinstance(row, dict):
                invalid = invalid or "lease_row_malformed"
                continue
            clean = {
                key: row.get(key)
                for key in ("ipAddress", "macAddress", "leaseTime", "port")
            }
            mac = _lease_mac(row, clean)
            if not mac:
                invalid = invalid or "lease_row_malformed"
            else:
                address = str(clean["ipAddress"])
                if address in addresses or mac in macs:
                    invalid = invalid or "duplicate_or_conflicting_lease_identity"
                addresses.add(address)
                macs.add(mac)
                rows.append(clean)
                row_indices.append(index)
            if tail_start is not None:
                invalid = invalid or "row_after_alleged_end"
        else:
            if tail_start is None:
                tail_start = index
            native = (
                kind == "throw"
                and entry.get("error") == _NATIVE_END_ERROR
                and context is not None
                and context.admitted
            )
            if not native and (kind != "null" or entry.get("error") != ""):
                invalid = invalid or str(entry.get("error") or "lease_index_unreadable")
    result["rows"] = rows
    result["row_indices"] = row_indices
    result["first_end_index"] = tail_start
    result["confirming_index"] = None if tail_start is None else tail_start + 1
    if tail_start is None:
        invalid = invalid or "scan_bound_exhausted"
    elif first + window - tail_start < 2:
        invalid = invalid or "scan_end_unconfirmed"
    if tail_start is not None and not invalid:
        tail = entries[tail_start - first :]
        first_kind = tail[0]["return_kind"]
        if any(e.get("return_kind") != first_kind for e in tail):
            invalid = "scan_end_inconsistent"
        elif first_kind == "throw":
            for entry in tail:
                entry["end_semantics"] = INDEX_END_SEMANTICS
    result["scan_error"] = invalid
    if not invalid and tail_start is not None:
        result["termination"] = (
            "end_throw"
            if any(
                e.get("end_semantics") == INDEX_END_SEMANTICS
                for e in entries[tail_start - first :]
            )
            else "null"
        )
    return result
