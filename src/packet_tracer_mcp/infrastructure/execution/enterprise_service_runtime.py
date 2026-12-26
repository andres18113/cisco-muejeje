"""Adapter Packet Tracer para aplicar y observar ServicePlan E6.

Every fact this adapter reports comes from a typed read it actually performed.
The generated batch script brackets each setter with a pre-read and an
unconditional post-read, computes the postcondition and the transition from
the actual typed values inside the same evaluation, and reports digests only
as bounded diagnostics. Python derives no fact from a digest: equal hashes,
equal lengths and a true native return are never UNCHANGED, SATISFIED or
CLEAN. The decision that turns these observations into a product outcome
lives in the domain, not here.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, replace
from enum import Enum, StrEnum
from ipaddress import ip_address, ip_network
from math import isfinite
from time import monotonic, sleep

from ...application.ports.secret_resolver import SecretResolver, SecretUnavailable
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationFailureCode,
    RuntimeActionMutation,
    RuntimeConfigurationTarget,
)
from ...domain.enterprise.models.execution import (
    DispatchFact,
    FootprintFact,
    PostconditionFact,
    ResultFact,
    TransitionFact,
)
from ...domain.enterprise.models.service_plan import (
    SECRET_BEARING_ACTIONS,
    AcquireDhcpLease,
    AddDnsRecord,
    ConfigureEmailClient,
    ConfigureNtpService,
    ConfigureServerDhcpPool,
    EnableDnsService,
    EnableHttpService,
    EnableHttpsService,
    EnablePop3Service,
    EnableServerDhcp,
    EnableSmtpService,
    EnableTftpService,
    EnsureEmailAccount,
    PublishTftpFile,
    SendMailMessage,
    ServiceAction,
    ServiceEvidenceKind,
    ServiceType,
    ServiceVerificationExpectation,
    ServiceVerificationKind,
    SetHttpContent,
    mail_message_text,
)
from ...domain.enterprise.models.service_runtime import (
    ObservationFact,
    RuntimeObservationStep,
    RuntimeServiceVerification,
)
from ...domain.enterprise.services.dhcp_lease_evidence import (
    is_dhcp_fallback_address,
    normalized_mac,
)
from ...domain.enterprise.services.native_dhcp_policy import native_policy_network
from ...domain.enterprise.services.nslookup import HOSTNAME as _HOSTNAME
from ...domain.enterprise.services.nslookup import assess_answer, invalid_lookup
from .command_dispatch import PAGER_GUARD_JS
from .dhcp_lease_reader import LEASE_SCAN_SCRIPT, LeaseReaderContext, decode_scan
from .runtime_inventory import normalize_runtime_inventory
from .secret_resolver import EvidenceSanitizer
from .sp4_probe import capture_product_lookup, lookup_refusal, sanitized_transcript
from .transport_outcome import BridgeDispatchOutcome

_NOT_FOUND = re.compile(r"could not find host|unknown host", re.I)

#: The two shapes in which a typed `ping` reports the address it resolved:
#: `Pinging <address> with ...` and `Ping statistics for <address>:`, plus the
#: bracketed hostname form `Pinging <host> [<address>] with ...`. These lines
#: are the ONLY resolution evidence. `expected in window` accepted any IP-like
#: occurrence anywhere -- the echoed command, a reply line, an unrelated line
#: -- and, being a substring test, accepted `192.0.2.10` inside a window that
#: resolved `192.0.2.100` (R3b).
_PING_TARGET = re.compile(
    r"^[ \t]*pinging[ \t]+(?:\S+[ \t]+\[(?P<bracketed>[^\]\s]+)\]|(?P<plain>[^\s\[]+))",
    re.I | re.M,
)
_PING_STATISTICS = re.compile(
    r"^[ \t]*ping statistics for[ \t]+(?P<address>[^\s:]+)[ \t]*:",
    re.I | re.M,
)

#: What the bounded finalization established about the background client a web
#: read may own. `released` is the only value that proves the owned client is
#: gone, and `nothing_owned` the only other resolved one -- it needs a
#: correlated start payload that reported no client was ever created. The rest
#: are unresolved ownership and are named in the row's limitations, because an
#: absent slot after an unobserved start is not evidence of a release (R1).
_RELEASE_RELEASED = "released"
_RELEASE_NOTHING_OWNED = "nothing_owned"
_RELEASE_UNVERIFIED = "release_unverified"
_RELEASE_FAILED = "release_failed"
_RELEASE_OWNERSHIP_UNKNOWN = "ownership_unknown"
_RESOLVED_RELEASE = frozenset({_RELEASE_RELEASED, _RELEASE_NOTHING_OWNED})

#: The process each service type is reached through.
_PROCESS = {
    ServiceType.DNS: "DnsServer",
    ServiceType.HTTP: "HttpServer",
    ServiceType.HTTPS: "HttpsServer",
    ServiceType.NTP: "NtpServer",
    ServiceType.TFTP: "TftpServer",
    ServiceType.SMTP: "SmtpServer",
    ServiceType.POP3: "Pop3Server",
    ServiceType.DHCP: "DhcpServerMain",
}

#: Stateful mail and DHCP families. Their batches and reads run one at a time
#: per process behind `_STATEFUL_LOCK`: the applicator already dispatches
#: one batch at a time within an invocation, and this closes the gap between
#: two invocations in one MCP process. Across processes only the engine claim
#: remains.
_SERIALIZED_ACTIONS = (
    EnableSmtpService,
    EnablePop3Service,
    EnsureEmailAccount,
    ConfigureEmailClient,
    SendMailMessage,
    EnableServerDhcp,
    ConfigureServerDhcpPool,
    AcquireDhcpLease,
)
_STATEFUL_LOCK = threading.RLock()

#: The production claim global and the per-client subject key (R-EVT-06/07).
_CLAIMS = "this.__mcpE6Claims"
_CLAIM_PREFIX = "email_client:"
_DHCP_CLAIM_PREFIX = "dhcp_client:"

#: One read cannot enumerate more rows than this even when a pool declares more.
DHCP_LEASE_SCAN_LIMIT = 256
#: Pools read from one DHCP process inventory; a larger process is unobserved.
DHCP_POOL_INVENTORY_LIMIT = 64
#: One native read cannot let an engine-supplied exclusion count control an
#: unbounded loop. The product already admits at most 4096 DHCP users, while
#: compact exclusion ranges normally make this ceiling much larger than needed.
DHCP_EXCLUSION_SCAN_LIMIT = 4096
_MAC_TEXT = re.compile(
    r"^(?:[0-9A-Fa-f]{4}\.){2}[0-9A-Fa-f]{4}$|"
    r"^(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$|^[0-9A-Fa-f]{12}$"
)


def _web_listener_flag(service_type: ServiceType) -> str:
    """Select the native listener matching the page handle."""
    return {
        ServiceType.HTTP: "p.isEnabled()",
        ServiceType.HTTPS: "p.isHttpsEnabled()",
    }[service_type]


def _expected_host_pools(expected: dict[str, object]):
    """Return the planned physical pools of one process, or None if invalid.

    Absent means a single-pool plan and returns an empty list; a present but
    malformed value is refused rather than read as a single pool.
    """
    raw = expected.get("host_pools_json")
    if raw is None:
        return []
    try:
        pools = json.loads(str(raw))
    except json.JSONDecodeError:
        return None
    if not isinstance(pools, list) or any(
        not isinstance(item, dict)
        or set(item) != {"pool_name", "excluded_ranges"}
        or not isinstance(item["pool_name"], str)
        or not item["pool_name"]
        or not isinstance(item["excluded_ranges"], list)
        or any(
            not isinstance(value, dict)
            or set(value) != {"start", "end"}
            or not all(isinstance(value[key], str) for key in ("start", "end"))
            for value in item["excluded_ranges"]
        )
        for item in pools
    ):
        return None
    if len({item["pool_name"] for item in pools}) != len(pools):
        return None
    return pools


#: How a fully read lease table ends: a null, or the out-of-range throw
#: measured on 9.0.1.0858 and confirmed at the next index.
_TABLE_ENDS = frozenset({"null", "end_throw"})


def _competing_pool_rows(
    payload: dict,
    physical: str,
    fixed_competing: list[str] | None,
    *,
    require_complete: bool = True,
):
    """Return every competing-pool lease row, or None when one is unreadable.

    With `fixed_competing` None, competition is every pool of the observed
    process inventory other than the intended one, planned or not; otherwise
    it is exactly those pools, whose presence the same sample's server
    readback established. An unreadable inventory, a pool named in it but not
    returned, a scan error, a scan that reached its bound without a
    terminating null or the measured out-of-range throw, or a malformed row
    leaves competition unknown.
    """
    inventory = payload.get("inventory")
    # A mixed native snapshot reads its own inventory in the same dispatch,
    # so a pool added after the server readback is still seen.
    if fixed_competing is not None and (
        not isinstance(inventory, list)
        or sorted(map(str, inventory)) != sorted([physical, *fixed_competing])
    ):
        return None
    scans = payload.get("competing")
    if (
        payload.get("inventory_error") != ""
        or not isinstance(inventory, list)
        or not all(isinstance(name, str) and name for name in inventory)
        or len(set(inventory)) != len(inventory)
        or physical not in inventory
        or not isinstance(scans, list)
        or [item.get("pool_name") if isinstance(item, dict) else None for item in scans]
        != [name for name in inventory if name != physical]
    ):
        return None
    rows: list[dict] = []
    for scan in scans:
        found_rows = scan.get("rows")
        if (
            scan.get("found") is not True
            or not isinstance(found_rows, list)
            or (require_complete and scan.get("scan_error") != "")
            or (require_complete and scan.get("termination") not in _TABLE_ENDS)
        ):
            return None
        for row in found_rows:
            if (
                not isinstance(row, dict)
                or set(row) != {"ipAddress", "macAddress", "leaseTime", "port"}
                or not all(
                    isinstance(row.get(key), str)
                    for key in ("ipAddress", "macAddress", "port")
                )
                or not _MAC_TEXT.fullmatch(row["macAddress"])
            ):
                return None
            rows.append(row)
    return rows


def _reference_equal_scan_entries(
    current: dict, previous: dict, reference: str
) -> None:
    """Store equal indexed raw content once after both fresh scans were decoded.

    A reference never establishes scan completion. Each scan keeps its own
    physical pool, window, end observations and decoder outcome. Changed or
    non-authorizing entries remain present in full.
    """
    entries = current.get("entries")
    if (
        current.get("termination") in _TABLE_ENDS
        and previous.get("termination") in _TABLE_ENDS
        and not current.get("scan_error")
        and not previous.get("scan_error")
        and isinstance(entries, list)
        and entries == previous.get("entries")
    ):
        current["entries_sha256"] = hashlib.sha256(
            json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        current["entries_ref"] = reference
        current.pop("entries")


def _lease_snapshot_trace(payload: dict, first_snapshot: dict | None = None) -> dict:
    """Retain each raw index once, with shared reader provenance per snapshot.

    `rows` is a derived projection of entries selected by `row_indices`, so
    persisting both repeats field values. Competing scans refer to the same
    snapshot context; their physical names, windows and raw entries remain.
    """
    facts = dict(payload)
    facts.pop("rows", None)
    if facts.get("scan_error") == "":
        facts.pop("scan_error", None)
    facts["competing_window_basis"] = "min_configured_capacity_and_scan_cap_plus_two"
    if first_snapshot is not None and payload.get(
        "reader_provenance"
    ) == first_snapshot.get("reader_provenance"):
        facts.pop("reader_provenance", None)
        facts["reader_provenance_ref"] = "samples[0].lease_snapshot"
    if first_snapshot is not None:
        _reference_equal_scan_entries(
            facts, first_snapshot, "samples[0].lease_snapshot.entries"
        )
    if isinstance(payload.get("competing"), list):
        previous_by_pool: dict[str, tuple[int, dict] | None] = {}
        if first_snapshot is not None:
            for index, previous in enumerate(first_snapshot.get("competing") or []):
                name = previous.get("pool_name") if isinstance(previous, dict) else None
                if isinstance(name, str) and name:
                    previous_by_pool[name] = (
                        None if name in previous_by_pool else (index, previous)
                    )
        competing = []
        for scan in payload["competing"]:
            if not isinstance(scan, dict):
                competing.append(scan)
                continue
            recorded = dict(scan)
            recorded.pop("rows", None)
            if recorded.get("scan_error") == "":
                recorded.pop("scan_error", None)
            # These are derivable from ordered inventory and the shared window
            # contract. Actual pool names, capacities and all index reads stay.
            recorded.pop("requested", None)
            recorded.pop("window_basis", None)
            if recorded.get("capacity_error") == "":
                recorded.pop("capacity_error", None)
            if scan.get("reader_provenance") == payload.get("reader_provenance"):
                # The snapshot context applies to every matching physical scan.
                recorded.pop("reader_provenance", None)
            name = scan.get("pool_name")
            previous_entry = (
                previous_by_pool.get(name) if isinstance(name, str) else None
            )
            if previous_entry is not None:
                previous_index, previous = previous_entry
                _reference_equal_scan_entries(
                    recorded,
                    previous,
                    f"samples[0].lease_snapshot.competing[{previous_index}].entries",
                )
            competing.append(recorded)
        facts["competing"] = competing
    return facts


def _expected_dhcp_allocation(expected: dict[str, object]):
    """Parse one compiler-owned allocation without deriving a replacement."""
    try:
        network = ip_network(
            f"{expected.get('network')}/{expected.get('prefix')}", strict=True
        )
        lease_start = ip_address(str(expected.get("lease_start") or ""))
        lease_end = ip_address(str(expected.get("lease_end") or ""))
        raw_ranges = json.loads(str(expected.get("excluded_ranges_json") or ""))
        ranges = [
            (ip_address(item["start"]), ip_address(item["end"])) for item in raw_ranges
        ]
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if (
        network.version != 4
        or lease_start.version != 4
        or lease_end.version != 4
        or lease_start > lease_end
        or lease_start not in network
        or lease_end not in network
        or not isinstance(raw_ranges, list)
        or any(
            not isinstance(item, dict)
            or set(item) != {"start", "end"}
            or not all(isinstance(item[key], str) for key in ("start", "end"))
            for item in raw_ranges
        )
        or any(
            start.version != 4
            or end.version != 4
            or start > end
            or start not in network
            or end not in network
            for start, end in ranges
        )
    ):
        return None
    return network, lease_start, lease_end, tuple(ranges)


def _in_address_ranges(address, ranges) -> bool:
    """Return whether an address is inside one compiler-carried compact range."""
    return any(start <= address <= end for start, end in ranges)


def _lease_rows_by_address(rows: Sequence[dict]) -> dict[str, list[dict]]:
    """Index one fresh lease scan by address, keeping every row in scan order.

    A last-wins map would hide a second row for the same address, and that
    second row is exactly the conflicting evidence a join has to see.
    """
    index: dict[str, list[dict]] = {}
    for row in rows:
        index.setdefault(row["ipAddress"], []).append(row)
    return index


def _is_ipv4_text(text: str) -> bool:
    """Return whether a reading names an IPv4 address rather than a degraded value.

    A getter can surface text such as `undefined`; that is an unobservable
    reading, never an address that could be present or shared.
    """
    try:
        return ip_address(text).version == 4
    except ValueError:
        return False


def _mac_identity(text: str) -> str | None:
    """Return one valid, nonempty 48-bit value without changing its raw form.

    Joins, stability and conflict checks use the same identity. Dotted,
    delimited, bare and case-equivalent readings remain original in results.
    An unset or invalid MAC names no identity and cannot join another absence.
    """
    if not isinstance(text, str):
        return None
    return normalized_mac(text).upper() or None


def _same_mac(left: str, right: str) -> bool:
    """Match two valid identities; two missing values never form a match."""
    value = _mac_identity(left)
    return value is not None and value == _mac_identity(right)


def _same_client_identity(
    previous: tuple[str, str, str] | None, current: tuple[str, str, str]
) -> bool:
    """Compare an address/mask/MAC binding while retaining original spelling."""
    return bool(
        previous is not None
        and previous[:2] == current[:2]
        and _same_mac(previous[2], current[2])
    )


def _selected_identity_conflict(
    selected: Sequence[dict],
    readable: dict[str, dict],
    assigned: dict[str, dict],
    joins: dict[str, str],
) -> tuple[str, str] | None:
    """Name one sample's shared identity contradiction among selected clients.

    Input is every authoritatively readable selected client, the addressed
    subset and its join classes; output is `(cause, device names)` or None.
    Addresses are compared among addressed clients and MAC values among all
    readable clients, so an unaddressed client reporting a peer's MAC in any
    accepted spelling is a duplicate while unset MACs name nobody. A duplicate
    takes precedence over a row that records one selected client's MAC on
    another selected client's address.
    """
    names = {item["expectation_id"]: item["device_name"] for item in selected}
    candidates = {
        "ipv4": {identifier: client["ipv4"] for identifier, client in assigned.items()},
        "mac": {
            identifier: _mac_identity(client["mac"])
            for identifier, client in readable.items()
        },
    }
    for values in candidates.values():
        holders: dict[str, list[str]] = {}
        for identifier, value in values.items():
            if value is not None:
                holders.setdefault(value, []).append(identifier)
        duplicated = sorted(
            names[identifier]
            for group in holders.values()
            if len(group) > 1
            for identifier in group
        )
        if duplicated:
            return "native_selected_identity_duplicate", ",".join(duplicated)
    conflicted = sorted(
        names[identifier]
        for identifier, join in joins.items()
        if join == "selected_conflict"
    )
    if conflicted:
        return "native_selected_lease_conflict", ",".join(conflicted)
    return None


#: The bound on one mailbox scan, newest first. A mailbox holding more mail
#: than this can prove presence but never absence.
MAILBOX_SCAN_LIMIT = 100

#: Why a mail row reports that no setter ran, beyond the two shared reasons.
#:
#: The last two exist because two different readings used to collapse into
#: "nothing is there". `getEmailUser(name)` returning an object whose
#: `getUser()` is a different name is an inconsistent identity, not an absent
#: account; an own claim key holding something that is not a readable claim is
#: unknown ownership, not a free slot. Neither admits an effect.
_SKIP_PRECONDITION_UNOBSERVED = "precondition_unobserved"
_SKIP_PAGE_UNAVAILABLE = "page_listener_unavailable"
_SKIP_SUBJECT_CLAIMED = "subject_claimed"
_SKIP_OWN_CLAIM_REPLAYED = "own_claim_replayed"
_SKIP_ACCOUNT_IDENTITY_MISMATCH = "account_identity_mismatch"
_SKIP_SUBJECT_CLAIM_UNREADABLE = "subject_claim_unreadable"
_SKIP_POOL_CONFLICT = "pool_conflict"
_SKIP_NATIVE_CLIENT_PRECONDITION = "native_client_precondition"
_SKIP_DHCP_CLIENT_NOT_LINK_LOCAL = "dhcp_client_not_link_local"
_SKIP_DHCP_CLIENT_STATE_UNOBSERVED = "dhcp_client_state_unobserved"
_SKIP_DHCP_IDENTITY_CHANGED = "dhcp_client_identity_changed"
_SKIP_DHCP_IDENTITY_UNOBSERVED = "dhcp_client_identity_unobserved"
_SKIP_DHCP_MODE_NOT_ENABLED = "dhcp_mode_not_enabled"
_SKIP_DHCP_MODE_INVALID = "dhcp_mode_invalid"
_SKIP_DHCP_MODE_GETTER_ERROR = "dhcp_mode_getter_error"
_SKIP_DHCP_ENABLE_INVALID = "dhcp_enable_invalid"
_SKIP_DHCP_ENABLE_GETTER_ERROR = "dhcp_enable_getter_error"
_REFUSALS = frozenset(
    {
        _SKIP_PRECONDITION_UNOBSERVED,
        _SKIP_PAGE_UNAVAILABLE,
        _SKIP_SUBJECT_CLAIMED,
        _SKIP_ACCOUNT_IDENTITY_MISMATCH,
        _SKIP_SUBJECT_CLAIM_UNREADABLE,
        _SKIP_POOL_CONFLICT,
        _SKIP_NATIVE_CLIENT_PRECONDITION,
        _SKIP_DHCP_CLIENT_NOT_LINK_LOCAL,
        _SKIP_DHCP_CLIENT_STATE_UNOBSERVED,
        _SKIP_DHCP_IDENTITY_CHANGED,
        _SKIP_DHCP_IDENTITY_UNOBSERVED,
        _SKIP_DHCP_MODE_NOT_ENABLED,
        _SKIP_DHCP_MODE_INVALID,
        _SKIP_DHCP_MODE_GETTER_ERROR,
        _SKIP_DHCP_ENABLE_INVALID,
        _SKIP_DHCP_ENABLE_GETTER_ERROR,
    }
)

#: The event-dependent kinds R-EVT-05's fallback leaves without an observer.
#: SP-1 client binding readers: process, documented getter, expected field.
#: The process names are the ones MEASURED on PC-PT: at 6e5e527 and 710faca
#: `getProcess('HostIp')` threw `invalid string position`, while the
#: documented suffixed form `HostIpProcess` answered every planned gateway.
_CLIENT_BINDING_READERS = {
    ServiceVerificationKind.CLIENT_GATEWAY: (
        "HostIpProcess",
        "getDefaultGateway",
        "gateway",
    ),
    ServiceVerificationKind.CLIENT_DNS_SERVER: (
        "DnsClient",
        "getServerIp",
        "server_address",
    ),
}

_GATED_EVENT_KINDS = frozenset(
    {
        ServiceVerificationKind.SMTP_SEND,
        ServiceVerificationKind.POP3_RETRIEVE,
        ServiceVerificationKind.EMAIL_END_TO_END,
    }
)
_GATED_EVENT_CAUSE = "event_observation_gated:r_evt_05_fallback"

#: What a mailbox-presence row never establishes, stated on every such row.
_MAIL_DELIVERY_LIMITATIONS = (
    "not_a_mailsent_success_event",
    "not_pop3_retrieval_evidence",
    "dispatch_outcome_reported_separately",
)

#: The digest helper and the bounded error reader, defined once per batch.
#:
#: FNV-1a 32 bit with the shift-add decomposition of the prime, not a
#: multiplication: `h*0x01000193` in JavaScript is a float64 product and loses
#: the low bits, which would make the digest depend on the engine. The five
#: shifted terms sum below 2^53, so `>>>0` converts them exactly.
#:
#: A digest is a bounded diagnostic and nothing else. It is deliberately a
#: 32-bit hash plus a length, which collides -- `yI76Uj5ZfPNL` and
#: `qx51K0WT5Lj1` are both `1bb90b62:12` -- and the harness exercises exactly
#: that pair, because a collision must not be able to produce a fact.
#:
#: `__er` returns a bounded copy of whatever the engine said. `__ec` returns
#: one of eight constants instead, and a batch that resolved a credential uses
#: it for every row: a 200-character crop of an external message can leave a
#: confidential prefix behind, and no redactor downstream can put the rest of
#: the value back to recognize it. A category is worth less than a message and
#: is the only thing such a script may safely return (R-SEC-01).
_ERROR_NAMES = (
    "Error",
    "EvalError",
    "RangeError",
    "ReferenceError",
    "SyntaxError",
    "TypeError",
    "URIError",
)
_ERROR_TEXT_HELPER = (
    "function __er(e){var s='';try{s=String(e&&e.message?e.message:e);}"
    "catch(x){s='error';}return s.length>200?s.substring(0,200):s;}"
)
_ERROR_CATEGORY_HELPER = (
    "function __ec(e){var n='';try{n=String(e&&e.name?e.name:'');}catch(x){n='';}"
    f"var k={json.dumps(list(_ERROR_NAMES), separators=(',', ':'))};"
    "for(var i=0;i<k.length;i++){if(n===k[i]){return 'engine_error:'+k[i];}}"
    "return 'engine_error:other';}"
)
_SCRIPT_HELPERS = (
    "function __dg(v){if(typeof v==='boolean'){return v?'1':'0';}"
    "var s=String(v);var h=0x811c9dc5;for(var i=0;i<s.length;i++){"
    "h^=s.charCodeAt(i);h=(h+((h<<1)+(h<<4)+(h<<7)+(h<<8)+(h<<24)))>>>0;}"
    "return ('0000000'+h.toString(16)).slice(-8)+':'+s.length;}"
    + _ERROR_TEXT_HELPER
    + _ERROR_CATEGORY_HELPER
)

#: The exact keys the row contract requires. An omitted key is invalid: it is
#: not null, and reading it as null would invent an observation.
_ROW_KEYS = (
    "id",
    "attempted",
    "skip_reason",
    "call_error",
    "call_result",
    "pre_read",
    "post_read",
    "ok",
    "changed",
    "pre",
    "post",
)

#: The only two reasons a row may report that no setter ran.
_SKIP_ALREADY_SATISFIED = "already_satisfied"
_SKIP_FAMILY_NOT_IMPLEMENTED = "family_not_implemented"

#: The observed scope of an attempted `AddDnsRecord` is membership of the one
#: wanted record, while the setter's footprint is the whole A-record table.
#: Widening the read is gate M-DNS-4, so until then the residue outside that
#: membership stays unobserved and is named here.
_DNS_PARTIAL_FOOTPRINT = "footprint_partial:dns_a_record_table"

#: Every family whose attempted setter writes more than its read observes,
#: with the unobserved scope it names. A mail credential is written and never
#: read back, so existence and field equality never prove it.
_PARTIAL_FOOTPRINTS: dict[type, str] = {
    AddDnsRecord: _DNS_PARTIAL_FOOTPRINT,
    EnsureEmailAccount: "footprint_partial:email_account_credential",
    ConfigureEmailClient: "footprint_partial:email_client_password",
    ConfigureServerDhcpPool: "footprint_partial:dhcp_pool_lease_state",
}

#: Observation fact -> (status, fresh_evidence). NOT_ATTEMPTED and UNSPECIFIED
#: are absent on purpose: they carry the status the producer stated.
_OBSERVATION_STATUS = {
    ObservationFact.OBSERVED: (ActionExecutionStatus.VERIFIED, True),
    ObservationFact.CONTRADICTED: (ActionExecutionStatus.FAILED, True),
    ObservationFact.INCONCLUSIVE: (ActionExecutionStatus.UNKNOWN, False),
    ObservationFact.SUBJECT_NOT_FOUND: (ActionExecutionStatus.UNOBSERVABLE, False),
    ObservationFact.MALFORMED: (ActionExecutionStatus.UNOBSERVABLE, False),
    ObservationFact.ENGINE_ERROR: (ActionExecutionStatus.UNOBSERVABLE, False),
    ObservationFact.NOT_OBSERVED: (ActionExecutionStatus.UNKNOWN, False),
    ObservationFact.LOST: (ActionExecutionStatus.UNKNOWN, False),
    ObservationFact.ACCEPTANCE_UNKNOWN: (ActionExecutionStatus.UNKNOWN, False),
    ObservationFact.NOT_SUBMITTED: (ActionExecutionStatus.UNKNOWN, False),
    ObservationFact.REJECTED: (ActionExecutionStatus.UNKNOWN, False),
}


class BridgeObservationKind(StrEnum):
    """What one command dispatch produced, before any product reading.

    `{}` used to stand for all four of these at once, so a Packet Tracer
    exception, a non-JSON answer, a result that never arrived and a device
    that genuinely reported an empty object were the same value.
    """

    __str__ = Enum.__str__

    PAYLOAD = "payload"
    ENGINE_ERROR = "engine_error"
    MALFORMED = "malformed"
    UNOBSERVED = "unobserved"


@dataclass(frozen=True)
class BridgeObservation:
    """One dispatch, its typed transport facts, and its parsed payload."""

    kind: BridgeObservationKind
    payload: dict | None
    message: str
    outcome: BridgeDispatchOutcome


class ClientOwnership(StrEnum):
    """What one web read knows about the background client it may own.

    NONE is before any dispatch, so nothing can exist to release. UNKNOWN is
    the fail-closed value from the moment the start command is handed to the
    channel: the script may have created and tracked a client whatever came
    back, so the finalization must still look. OWNED and ABSENT are the two
    answers a correlated start payload gives, and only they make a missing
    slot mean something.
    """

    __str__ = Enum.__str__

    NONE = "none"
    UNKNOWN = "unknown"
    OWNED = "owned"
    ABSENT = "absent"


@dataclass
class ClientLease:
    """The mutable ownership a web read carries to its own finalization.

    It exists so that the reader's result path and its cleanup path are not
    the same return statement: whatever the reader returns, raises or times
    out, the lease still says what has to be released.
    """

    state: ClientOwnership = ClientOwnership.NONE
    #: Set when the one bounded release attempt begins. An interruption that
    #: arrives after it began never starts a second one.
    finalization_started: bool = False
    #: Set once the start answer is fully validated (SP1-03). It outlives the
    #: fetch's own row, so an exception after the start cannot erase it.
    request_started: bool = False


@dataclass(frozen=True)
class ReleaseOutcome:
    """What one bounded finalization attempt established, and why."""

    outcome: str
    cause: str = ""

    @property
    def resolved(self) -> bool:
        """Whether ownership is settled; `False` is a reportable residue."""
        return self.outcome in _RESOLVED_RELEASE


@dataclass(frozen=True)
class TextReading:
    """One reader payload validated before any part of it is used.

    `admissible` is the whole point: until the declared fields are present
    and exactly typed, `content` is not a reading of anything, and `fact`
    names which non-observation the payload actually is.
    """

    admissible: bool
    content: str = ""
    fact: ObservationFact = ObservationFact.MALFORMED
    cause: str = ""


def _reply_shape(body: str) -> str:
    """Describe a reply that is not a JSON object, without any of its text.

    The text can hold console output or a resolved secret. Its length, its
    outer braces and where parsing stopped are enough to tell an empty, a cut
    and a foreign reply apart.
    """
    if not body:
        return "empty"
    try:
        value = json.loads(body)
    except ValueError as error:
        stopped = getattr(error, "pos", None)
        return (
            f"length={len(body)},opens={body.lstrip().startswith('{')},"
            f"closes={body.rstrip().endswith('}')},stopped_at={stopped}"
        )
    return f"length={len(body)},json_type={type(value).__name__}"


def _typed_payload(payload: dict, spec: dict[str, type]) -> str:
    """Name the first declared field the payload does not actually carry.

    `spec` declares `bool` or `str` and they are checked as exact types. A
    permissive check is what let `{"found": false, "content": {...}}` become
    a page: truthiness accepted a numeric or non-empty-string flag as a
    boolean, and `str(...)` turned a JSON object into text that contained the
    expected marker (R3a). An absent key is reported as absent rather than
    defaulted, because a field the payload never carried establishes nothing
    about its subject.

    Returns the empty string when every declared field is present and typed.
    """
    for name, kind in spec.items():
        if name not in payload:
            return f"missing:{name}"
        value = payload[name]
        if kind is bool:
            if not isinstance(value, bool):
                return f"not_a_boolean:{name}"
        elif not isinstance(value, str):
            return f"not_a_string:{name}"
    return ""


def _text_reading(payload: dict, field_name: str, absent_cause: str) -> TextReading:
    """Validate one `{found, <field_name>}` reader payload, in stage order.

    `found` is READ, not assumed. A payload that reports its subject was not
    there says nothing about the subject's text, so it is a missing subject
    rather than an empty reading, and the text is only typed once the subject
    is known to exist.
    """
    shape = _typed_payload(payload, {"found": bool})
    if shape:
        return TextReading(
            False,
            fact=ObservationFact.MALFORMED,
            cause=f"inspect_shape:{shape}",
        )
    if not payload["found"]:
        return TextReading(
            False,
            fact=ObservationFact.SUBJECT_NOT_FOUND,
            cause=absent_cause,
        )
    shape = _typed_payload(payload, {field_name: str})
    if shape:
        return TextReading(
            False,
            fact=ObservationFact.MALFORMED,
            cause=f"inspect_shape:{shape}",
        )
    return TextReading(True, content=payload[field_name])


class DnsWindowKind(StrEnum):
    """What one terminal `ping` window is, before any expectation is applied.

    The window is read ONCE and the reading is shared by both claim
    directions. The negative control used to return before the address was
    ever parsed, so an unreadable window was inconclusive for a positive
    expectation and fresh negative evidence for a negative one, and a window
    carrying both a not-found line and a successful resolution was whichever
    signal happened to be tested first (V2).
    """

    __str__ = Enum.__str__

    NOT_FOUND = "not_found"
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class DnsWindowReading:
    """One terminal window classified, with what it reported."""

    kind: DnsWindowKind
    address: str = ""
    reason: str = ""


def _dns_window_reading(window: str) -> DnsWindowReading:
    """Classify one terminal window as an observation, or as neither.

    AMBIGUOUS covers every window no supported shape reads as one thing:
    mutually conflicting signals, a resolution with no readable address, an
    unparsable address, and two addresses that disagree. None of them may
    produce a verdict in either direction, and an unsupported output dialect
    stays unqualified rather than being guessed at.
    """
    not_found = bool(_NOT_FOUND.search(window))
    statistics = "packets: sent" in window.casefold()
    address, reason = _dns_resolution(window)
    resolution_line = bool(address) or reason != "address_not_reported"
    if not_found and (statistics or resolution_line):
        return DnsWindowReading(
            DnsWindowKind.AMBIGUOUS,
            reason="mixed_not_found_and_resolution",
        )
    if not_found:
        return DnsWindowReading(DnsWindowKind.NOT_FOUND)
    if statistics and address:
        return DnsWindowReading(DnsWindowKind.RESOLVED, address=address)
    return DnsWindowReading(
        DnsWindowKind.AMBIGUOUS,
        reason=reason or "no_terminal_line",
    )


def mailbox_scan_incoherence(payload: dict) -> str:
    """Name the first relation one mailbox scan breaks, or "" when coherent.

    `payload` must already carry every counter of the scan's typed shape;
    the caller establishes that first, and this rule raises `KeyError` rather
    than reading a missing key as a zero, which is the mistake it exists to
    prevent.

    The relations are the bounded scanner's own, read off the script
    `_verify_smtp_delivered` generates: it reads `count` once, walks the
    mailbox newest first while `scanned < MAILBOX_SCAN_LIMIT`, increments
    exactly one of `matches`/`mismatched` per subject hit, sets `truncated`
    from what it did not reach, and touches nothing at all when the recipient
    account is absent. Nothing here is an assumption about how a `Mail` field
    is spelled or typed; that stays unqualified until Q2 measures it.

    A payload that breaks one of them is not a mailbox that held nothing. It
    is an answer this reader cannot use, so it establishes neither presence
    nor absence and the caller reports MALFORMED.
    """
    counters = ("count", "scanned", "matches", "mismatched")
    if any(payload[name] < 0 for name in counters):
        return "negative_counter"
    if not payload["found_user"]:
        # The script never enters the scan, so every counter is its default.
        if any(payload[name] for name in counters) or payload["truncated"]:
            return "absent_subject_carries_counters"
        return ""
    if payload["scanned"] > MAILBOX_SCAN_LIMIT:
        return "scan_exceeds_bound"
    if payload["scanned"] != min(payload["count"], MAILBOX_SCAN_LIMIT):
        return "scan_not_the_bounded_walk"
    if payload["matches"] + payload["mismatched"] > payload["scanned"]:
        return "match_total_exceeds_scanned"
    if payload["truncated"] is not (payload["count"] > payload["scanned"]):
        return "truncation_contradicts_counts"
    return ""


def _no_client_contradiction(payload: dict) -> str:
    """Name the field that refutes a start payload's claim of no client.

    Derived from what the builder can emit, not from taste. `owned` is
    `!!(m&&p)`, and `p` is `m&&m.createClient()`, so no client means `p` is
    falsy, which forces `content_before` to `''`, `started` to `false`,
    `https_mode` to `null` and the owner read to `false`. A payload that
    denies the client while reporting any of those is not a coherent
    observation of absence, and absence is the one answer that lets the
    reader skip its cleanup entirely (V1).

    The mode check is no longer conditioned on the HTTPS path: the client
    mode is now read in both modes, so a reported mode contradicts an absent
    client whichever scheme asked for it.

    Returns the empty string when the no-client tuple is coherent.
    """
    if payload["started"]:
        return "started_without_client"
    if payload["content_before"]:
        return "content_without_client"
    if isinstance(payload.get("https_mode"), bool):
        return "https_mode_without_client"
    if payload.get("owner_read") is True:
        return "owner_read_without_client"
    if isinstance(payload.get("go_result_type"), str) and payload[
        "go_result_type"
    ] not in ("absent", ""):
        return "go_dispatched_without_client"
    return ""


def _client_identity_facts(payload: dict) -> dict[str, str | int | bool]:
    """Project what the start payload observed about the client itself.

    Every value is recorded as it came back, with the `typeof` companions
    that keep a missing reader, a refused one and a real answer apart. The
    mode is named `not_read_back` only when the payload really did not carry
    it, which is now a fact about the engine rather than about the reader.
    """
    mode = payload.get("https_mode")
    mode_type = str(payload.get("https_mode_type") or "absent")
    go_type = str(payload.get("go_result_type") or "absent")
    go_result = payload.get("go_result")
    facts: dict[str, str | int | bool] = {
        "owner_device": str(payload.get("owner_device") or ""),
        "owner_read": payload.get("owner_read") is True,
        "client_mode_type": mode_type,
        "client_mode": (
            ("https" if mode else "http") if isinstance(mode, bool) else "not_read_back"
        ),
        "go_result_type": go_type,
    }
    if isinstance(go_result, bool):
        facts["go_result"] = go_result
    elif isinstance(go_result, (int, str)):
        facts["go_result"] = go_result
    return facts


def _release_contradiction(payload: dict) -> str:
    """Name what refutes a release payload, field types being satisfied.

    `deleted` is only ever set inside `if(found)`, after `deleteClient`
    returned and before the `catch` that fills `error`, and the slot is
    dropped in the same evaluation. So a deletion cannot coexist with a
    missing slot, a surviving slot, or an error, and a slot that was found and
    not deleted cannot have vanished. Each of those combinations came back
    with correct field TYPES and still described nothing that could have
    happened; `deleted && !present` alone was read as success (V1).

    Returns the empty string when the tuple is one the script can produce.
    """
    if payload["deleted"]:
        if not payload["found"]:
            return "deleted_without_slot"
        if payload["present"]:
            return "deleted_but_present"
        if payload["error"]:
            return "deleted_with_error"
    elif payload["found"] and not payload["present"]:
        return "not_deleted_but_absent"
    return ""


def _dns_resolution(window: str) -> tuple[str, str]:
    """Return the address the window reported, or why it cannot be read.

    Only the supported shapes are read, every candidate must parse as an
    address, and all candidates must agree. A window that reports no address,
    one that reports something unparsable, and one that reports two different
    addresses each decide nothing; the caller reports that as inconclusive
    instead of comparing substrings.
    """
    candidates = [
        match.group("bracketed") or match.group("plain")
        for match in _PING_TARGET.finditer(window)
    ]
    candidates.extend(
        match.group("address") for match in _PING_STATISTICS.finditer(window)
    )
    if not candidates:
        return "", "address_not_reported"
    parsed: set[str] = set()
    for candidate in candidates:
        try:
            parsed.add(str(ip_address(candidate)))
        except ValueError:
            return "", "address_not_parsable"
    if len(parsed) != 1:
        return "", "address_ambiguous"
    return parsed.pop(), ""


#: Who the started client actually belongs to, and which mode it holds.
#:
#: `Process::getOwnerDevice()` is inherited by `HttpClient`, so the record can
#: name the device this row speaks for instead of repeating the device the
#: caller asked about. `isHttps()` is read in BOTH modes: an HTTP-mode record
#: used to carry `client_mode: not_read_back` for no reason other than the
#: reader not asking. Each getter is guarded on its own so one refusal is a
#: named absence rather than a missing payload.
_CLIENT_IDENTITY_JS = (
    "var owner_device='',owner_read=false;"
    "try{if(p&&typeof p.getOwnerDevice==='function'){var __od=p.getOwnerDevice();"
    "if(__od&&typeof __od.getName==='function'){"
    "owner_device=String(__od.getName());owner_read=true;}}}catch(__oe){}"
    "var https_mode=null,https_mode_type='absent';"
    "try{if(p&&typeof p.isHttps==='function'){var __hm=p.isHttps();"
    "https_mode_type=typeof __hm;"
    "if(https_mode_type==='boolean'){https_mode=__hm;}}}catch(__me){"
    "https_mode_type='threw';}"
)

#: The request itself, with its native result kept as it came back.
#:
#: `go_result` and `go_result_type` are the observation; `started` is the
#: strict boolean projection used only when the engine actually returned one.
#: The previous `!!(p&&p.go(url))` turned `undefined`, `null` and any object
#: into `false`, which the reader then reported as "the client did not start
#: the request" -- a claim about the client made out of a coercion.
_CLIENT_GO_JS = (
    "var go_result=null,go_result_type='absent',started=false;"
    "if(p){try{var __g=p.go(__URL__);go_result_type=typeof __g;"
    "if(go_result_type==='boolean'){go_result=__g;started=__g;}"
    "else if(go_result_type==='number'||go_result_type==='string'){"
    "go_result=__g;}}catch(__ge){go_result_type='threw';}}"
)


#: How long one DNS read waits for its `ping <host>` window to end. A routed
#: ping sends four echoes and may time some out; LIVE at 6e5e527 a routed
#: HQ client missed the former 5 s bound. The poll stops as soon as the
#: window is complete, so this bounds only the slow case.
DNS_READ_TIMEOUT_SECONDS = 20.0


class PacketTracerEnterpriseServiceRuntime:
    """Usa procesos documentados de PT; no ofrece JS ni comandos arbitrarios."""

    def __init__(
        self,
        query_inventory: Callable[[], list[dict] | dict],
        send_and_wait: Callable[[str, float], str | None],
        *,
        dispatch_and_wait: Callable[[str, float], BridgeDispatchOutcome] | None = None,
        dns_timeout_seconds: float = DNS_READ_TIMEOUT_SECONDS,
        http_timeout_seconds: float = 8.0,
        mail_timeout_seconds: float = 8.0,
        convergence_interval_seconds: float = 0.25,
        clock: Callable[[], float] = monotonic,
        sleeper: Callable[[float], None] = sleep,
        secret_resolver: SecretResolver | None = None,
        web_inspection_schedule: Sequence[float] | None = None,
        web_late_read_offset: float | None = None,
        budget_reader: Callable[[], tuple[int, float]] | None = None,
        owned_release: (Callable[[str], AbstractContextManager[None]] | None) = None,
        lease_reader_context: LeaseReaderContext | None = None,
        wait_allowance: Callable[[], float] | None = None,
    ) -> None:
        """Bind the runtime to one inventory reader and one command channel.

        `dispatch_and_wait` is the channel that reports typed transport facts.
        When only the legacy `send_and_wait` is available its `None` is
        wrapped as ACCEPTANCE_UNKNOWN plus NOT_OBSERVED -- never
        NOT_SUBMITTED, because a callable that returns `None` cannot prove the
        payload stayed inside this process.

        `secret_resolver` is the one source of credential values. Without it a
        secret-bearing action is refused before any script exists. One runtime
        serves one invocation, so its `EvidenceSanitizer` holds exactly the
        values this invocation resolved and nothing else.

        `web_inspection_schedule` decouples the inspection cadence of a web
        fetch from its deadline: a finite, explicit list of monotonic offsets
        from the request start. Without it the reader keeps the interval-based
        poll it has always used, so no existing composition changes. A slot
        whose moment has already passed when the previous read returned is
        recorded as missed; it is never replayed as a burst.

        `web_late_read_offset` grants exactly one bounded read after the HTTP
        deadline, before the owned client is released. It starts no request
        and retries nothing; what it finds is late evidence, never success
        inside the earlier window.

        `budget_reader` lets the caller's operation ledger be recorded beside
        each observation. It is read, never consulted for permission: the
        ledger itself refuses a call the budget cannot pay for.

        `owned_release` is entered, with the expectation id, around the one
        release dispatch of an owned web client and around nothing else. It
        lets a caller that owns a protected release reserve admit exactly
        that dispatch against it without reading any script. When it refuses,
        the release is reported as failed and ownership as unresolved.
        """
        self._lease_reader_context = lease_reader_context
        self._sanitizer = EvidenceSanitizer()
        self._query_inventory = query_inventory
        self._send_and_wait = send_and_wait
        self._dispatch_and_wait = dispatch_and_wait
        self._dns_timeout = dns_timeout_seconds
        self._http_timeout = http_timeout_seconds
        self._mail_timeout = mail_timeout_seconds
        self._secret_resolver = secret_resolver
        self._interval = convergence_interval_seconds
        self._dhcp_state_interval = 10.0
        self._dhcp_state_max_samples = 13
        self._dhcp_state_wait_allowance = wait_allowance
        self._dhcp_read_deadline: float | None = None
        self._clock = clock
        self._sleep = sleeper
        self._web_schedule = (
            tuple(float(item) for item in web_inspection_schedule)
            if web_inspection_schedule is not None
            else None
        )
        self._web_late_read = (
            float(web_late_read_offset) if web_late_read_offset is not None else None
        )
        self._budget_reader = budget_reader
        self._owned_release = owned_release
        self._native_group_results: dict[
            str, dict[str, RuntimeServiceVerification]
        ] = {}

    def inventory(self) -> list[RuntimeConfigurationTarget]:
        """Return the runtime inventory, normalized to typed targets."""
        return normalize_runtime_inventory(self._query_inventory())

    # -- application ----------------------------------------------------

    def apply_actions(
        self,
        actions: Sequence[ServiceAction],
    ) -> list[RuntimeActionMutation]:
        """Apply one single-host batch and report the observed facts per action.

        The returned mutations carry observations and `applied` only. Status,
        disposition, failure code, residue, frontier and stickiness are the
        applicator's, through the one domain decision.
        """
        if any(
            isinstance(item, (ConfigureServerDhcpPool, EnableServerDhcp))
            for item in actions
        ):
            self._native_group_results.clear()
        if not actions:
            return []
        host_names = {item.host_device_name for item in actions}
        if len(host_names) != 1:
            # A local contract error, not a transport fact: nothing was
            # dispatched, so the row stays a legacy definite failure.
            return [
                RuntimeActionMutation(
                    action_id=item.id,
                    applied=False,
                    failure_code=ConfigurationFailureCode.APPLICATION_FAILED,
                    message="A service runtime batch must target exactly one host.",
                )
                for item in actions
            ]
        serialized = any(isinstance(item, _SERIALIZED_ACTIONS) for item in actions)
        with _STATEFUL_LOCK if serialized else nullcontext():
            return self._apply_batch(actions, next(iter(host_names)))

    def _apply_batch(
        self,
        actions: Sequence[ServiceAction],
        host_name: str,
    ) -> list[RuntimeActionMutation]:
        """Build, dispatch and read one batch; refuse what cannot be built.

        A secret-bearing action whose reference does not resolve, and a send
        with no bound nonce, are refused before any script exists, so their
        rows are NOT_SUBMITTED: the payload provably never left this process.

        Redaction is the invocation's, not this batch's: every string of every
        returned row passes the runtime's `EvidenceSanitizer`, which holds
        every value resolved so far, so a value this batch never used cannot
        leave through a row of it either.
        """
        secrets: dict[str, str] = {}
        refused: dict[str, RuntimeActionMutation] = {}
        for action in actions:
            if isinstance(action, SendMailMessage) and not action.nonce:
                refused[action.id] = self._not_submitted(
                    action, "message_nonce_unbound"
                )
                continue
            if isinstance(action, AcquireDhcpLease) and not action.nonce:
                refused[action.id] = self._not_submitted(
                    action, "acquisition_nonce_unbound"
                )
                continue
            if (
                isinstance(action, AcquireDhcpLease)
                and action.observed_client_mac
                and (
                    action.required_address_state != "link_local"
                    or not normalized_mac(action.observed_client_mac)
                )
            ):
                refused[action.id] = self._not_submitted(
                    action, "acquisition_identity_binding_invalid"
                )
                continue
            if not isinstance(action, SECRET_BEARING_ACTIONS):
                continue
            try:
                secrets[action.secret_ref] = self._secret(action.secret_ref)
            except SecretUnavailable as error:
                refused[action.id] = self._not_submitted(
                    action, f"secret_unresolved:{error.reason}"
                )
        ready = [item for item in actions if item.id not in refused]
        rows: dict[str, RuntimeActionMutation] = dict(refused)
        if ready:
            host = json.dumps(host_name)
            lines = [
                f"var d=ipc.network().getDevice({host});var results=[];",
                _SCRIPT_HELPERS,
                "if(!d){reportResult(JSON.stringify({results:[]}));}else{",
            ]
            for action in ready:
                lines.extend(
                    self._mutation_lines(
                        action,
                        secrets,
                        category_errors=self._sanitizer.holds_values,
                    )
                )
            lines.append("reportResult(JSON.stringify({results:results}));}")
            observation = self._observe("".join(lines), 10.0)
            rows.update(
                {
                    item.action_id: item
                    for item in self._batch_mutations(ready, observation)
                }
            )
        ordered = [rows[item.id] for item in actions]
        if not self._sanitizer.holds_values:
            return ordered
        return [
            row.model_copy(
                update={
                    field: self._sanitizer.redact(getattr(row, field))
                    for field in ("message", "cause", "call_error")
                }
            )
            for row in ordered
        ]

    def _secret(self, secret_ref: str) -> str:
        """Resolve one reference through the bound resolver, or refuse.

        Every value this invocation reveals is remembered by the sanitizer at
        the moment it is revealed, so no later diagnostic of this runtime --
        of this batch, of the next one, or of a verification read -- can
        return it.
        """
        if self._secret_resolver is None:
            raise SecretUnavailable(secret_ref, "no_resolver")
        value = self._secret_resolver.resolve(secret_ref).reveal()
        self._sanitizer.remember(value)
        return value

    def _safe(self, value: object) -> str:
        """Return one bounded diagnostic that crossed the secret boundary."""
        return self._sanitizer.safe(value)

    @staticmethod
    def _not_submitted(action: ServiceAction, cause: str) -> RuntimeActionMutation:
        """Report an action refused before its script existed (row 1)."""
        return RuntimeActionMutation(
            action_id=action.id,
            applied=False,
            operation=action.operation,
            dispatch=DispatchFact.NOT_SUBMITTED,
            result=ResultFact.NOT_APPLICABLE,
            postcondition=PostconditionFact.NOT_APPLICABLE,
            transition=TransitionFact.NOT_APPLICABLE,
            footprint=FootprintFact.NOT_APPLICABLE,
            attempted=None,
            cause=cause,
            message="The action was refused before any script was dispatched.",
        )

    def _batch_mutations(
        self,
        actions: Sequence[ServiceAction],
        observation: BridgeObservation,
    ) -> list[RuntimeActionMutation]:
        """Turn one batch observation into one typed mutation per action."""
        batch_id_for = {
            item.id: f"{item.host_device_name}:{int(item.phase)}" for item in actions
        }
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return [
                self._whole_batch_mutation(item, observation, batch_id_for[item.id])
                for item in actions
            ]

        payload = observation.payload or {}
        rows = payload.get("results")
        if not isinstance(rows, list):
            malformed = self._malformed_batch(observation, "results_not_a_list")
            return [
                self._whole_batch_mutation(item, malformed, batch_id_for[item.id])
                for item in actions
            ]
        identifiers = [
            str(row.get("id")) for row in rows if isinstance(row, dict) and "id" in row
        ]
        if len(identifiers) != len(set(identifiers)):
            malformed = self._malformed_batch(observation, "duplicate_row_ids")
            return [
                self._whole_batch_mutation(item, malformed, batch_id_for[item.id])
                for item in actions
            ]
        wanted = {item.id for item in actions}
        foreign = sorted(set(identifiers) - wanted)
        by_id = {
            str(row["id"]): row
            for row in rows
            if isinstance(row, dict) and "id" in row and str(row["id"]) in wanted
        }
        note = f" Foreign row ids ignored: {', '.join(foreign)}." if foreign else ""
        if any(isinstance(item, SendMailMessage) for item in actions) and (
            payload.keys() != {"results"}
            or len(rows) != len(actions)
            or set(identifiers) != wanted
        ):
            note = " Ambiguous send response."
        return [
            self._row_mutation(
                item,
                by_id.get(item.id),
                batch_id_for[item.id],
                note,
            )
            for item in actions
        ]

    @staticmethod
    def _malformed_batch(
        observation: BridgeObservation,
        check: str,
    ) -> BridgeObservation:
        """Re-state a correlated batch whose envelope shape is inadmissible."""
        return BridgeObservation(
            kind=BridgeObservationKind.MALFORMED,
            payload=None,
            message=f"Batch response was malformed: {check}.",
            outcome=BridgeDispatchOutcome(
                dispatch=observation.outcome.dispatch,
                result=ResultFact.MALFORMED,
                disposition=observation.outcome.disposition,
                detail=check,
            ),
        )

    def _whole_batch_mutation(
        self,
        action: ServiceAction,
        observation: BridgeObservation,
        batch_id: str,
    ) -> RuntimeActionMutation:
        """Report a batch-wide outcome identically for every action in it.

        NOT_SUBMITTED and REJECTED are answers about the channel, so nothing
        about the state was observed and the observation fields stay
        NOT_APPLICABLE (rows 1 and 2). Every other batch-wide outcome did
        reach, or may have reached, the engine, so the postcondition and the
        transition are UNOBSERVED (rows 3 to 6) -- unobserved, not
        unsatisfied.
        """
        outcome = observation.outcome
        applied = outcome.dispatch is DispatchFact.ACCEPTED
        if outcome.dispatch in {DispatchFact.NOT_SUBMITTED, DispatchFact.REJECTED}:
            postcondition = PostconditionFact.NOT_APPLICABLE
            transition = TransitionFact.NOT_APPLICABLE
        else:
            postcondition = PostconditionFact.UNOBSERVED
            transition = TransitionFact.UNOBSERVED
        return RuntimeActionMutation(
            action_id=action.id,
            applied=applied,
            operation=action.operation,
            batch_id=batch_id,
            dispatch=outcome.dispatch,
            result=outcome.result,
            postcondition=postcondition,
            transition=transition,
            footprint=FootprintFact.NOT_APPLICABLE,
            attempted=None,
            cause=self._safe(outcome.detail),
            message=self._sanitizer.redact(observation.message),
        )

    def _row_mutation(
        self,
        action: ServiceAction,
        row: dict | None,
        batch_id: str,
        note: str,
    ) -> RuntimeActionMutation:
        """Keep correlated startup getter data apart from classifier facts."""
        mutation = self._row_mutation_facts(action, row, batch_id, note)
        # Preserve only an unambiguous native return. This does not settle
        # the sticky operation or establish a protocol result.
        if (
            isinstance(action, SendMailMessage)
            and row is not None
            and row.keys() == set(_ROW_KEYS)
            and row["id"] == action.id
            and mutation.attempted is True
            and mutation.cause == "no_qualified_observation"
            and not row["call_error"]
            and type(row["call_result"]) is bool
            and row["pre_read"] is row["post_read"] is False
            and row["pre"] is row["post"] is None
            and not note
        ):
            mutation.observation_details = {"smtp_request_return": row["call_result"]}
        if (
            isinstance(action, EnableServerDhcp)
            and action.native_policy is not None
            and isinstance(row, dict)
            and isinstance(row.get("startup_observations"), dict)
        ):
            details = row["startup_observations"]
            if set(details) == {"pre", "post"} and len(json.dumps(details)) <= 65_536:
                mutation.observation_details = self._redact_observation_details(details)
        return mutation

    def _redact_observation_details(self, value):
        """Redact structured diagnostics without trimming observed values."""
        if isinstance(value, str):
            return self._sanitizer.redact(value)
        if isinstance(value, dict):
            return {
                key: self._redact_observation_details(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self._redact_observation_details(item) for item in value]
        return value

    def _row_mutation_facts(
        self,
        action: ServiceAction,
        row: dict | None,
        batch_id: str,
        note: str,
    ) -> RuntimeActionMutation:
        """Derive one action's facts from its reported row.

        A row that is absent or inadmissible is row 7, not row 15: this
        adapter holds the observed ACCEPTED, CORRELATED envelope, so channel
        acceptance IS proven for this batch and only the action's own outcome
        is unknown. The applicator, which holds no envelope, must not reach
        the same conclusion from a missing item.

        The row's `call_error` reaches `RuntimeActionMutation.call_error` on
        every admitted row, whatever `cause` the row needs for its canonical
        reason. The two fields are not alternatives.
        """
        if row is None:
            return self._invalid_row_mutation(action, batch_id, "row_missing", note)
        check = self._row_invalid_check(row, self._allowed_skips(action))
        if check:
            return self._invalid_row_mutation(
                action,
                batch_id,
                f"row_invalid:{check}",
                note,
            )

        attempted = bool(row["attempted"])
        call_error = self._safe(row["call_error"])
        skip = row["skip_reason"]
        if skip in _REFUSALS:
            # Row 21: the engine refused before any setter. Nothing was
            # called, so nothing was changed and nothing is in doubt.
            return RuntimeActionMutation(
                action_id=action.id,
                applied=True,
                operation=action.operation,
                batch_id=batch_id,
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.NOT_APPLICABLE,
                footprint=FootprintFact.COVERED,
                attempted=False,
                cause=skip,
                message=f"The engine refused before any setter: {skip}." + note,
            )
        if isinstance(action, SendMailMessage | AcquireDhcpLease):
            # Row 22: the execute-once call returns before its outcome exists,
            # and no qualified observer is admitted. A
            # replay that met this operation's own claim cannot say whether
            # the earlier evaluation sent, so it states nothing (`None`).
            replayed = skip == _SKIP_OWN_CLAIM_REPLAYED
            is_dhcp = isinstance(action, AcquireDhcpLease)
            return RuntimeActionMutation(
                action_id=action.id,
                applied=True,
                operation=action.operation,
                batch_id=batch_id,
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.NOT_APPLICABLE,
                footprint=FootprintFact.PARTIAL,
                attempted=None if replayed else True,
                cause=(
                    _SKIP_OWN_CLAIM_REPLAYED if replayed else "no_qualified_observation"
                ),
                call_error=call_error,
                message=(
                    "An earlier evaluation of this operation holds its claim."
                    if replayed
                    else (
                        "DHCP acquisition was started once under its claim."
                        if is_dhcp
                        else "The message was dispatched once under its claim."
                    )
                )
                + note,
            )
        if skip == _SKIP_FAMILY_NOT_IMPLEMENTED:
            return RuntimeActionMutation(
                action_id=action.id,
                applied=True,
                operation=action.operation,
                batch_id=batch_id,
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.NOT_APPLICABLE,
                footprint=FootprintFact.NOT_APPLICABLE,
                attempted=False,
                message="The runtime declines this action family." + note,
            )

        footprint = self._footprint(action, attempted=attempted)
        if not row["post_read"]:
            return RuntimeActionMutation(
                action_id=action.id,
                applied=True,
                operation=action.operation,
                batch_id=batch_id,
                dispatch=DispatchFact.ACCEPTED,
                result=ResultFact.CORRELATED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.UNOBSERVED,
                footprint=footprint,
                attempted=attempted,
                cause=(
                    _SKIP_PAGE_UNAVAILABLE
                    if isinstance(action, SetHttpContent)
                    and row.get("page_unavailable") is True
                    else call_error
                ),
                call_error=call_error,
                message="The post-read did not complete." + note,
            )

        postcondition = (
            PostconditionFact.SATISFIED if row["ok"] else PostconditionFact.UNSATISFIED
        )
        if not row["pre_read"]:
            # The canonical reason is the table's `pre_read_failed`, so this
            # row states none of its own. The setter's own diagnostic is a
            # different meaning and travels in `call_error`; assigning it here
            # would have let a vendor message stand where the classification
            # belongs, and leaving it out entirely dropped it (R5).
            transition = TransitionFact.UNOBSERVED
            cause = ""
        else:
            transition = (
                TransitionFact.CHANGED if row["changed"] else TransitionFact.UNCHANGED
            )
            if footprint is FootprintFact.PARTIAL and attempted:
                cause = _PARTIAL_FOOTPRINTS[type(action)]
            elif isinstance(action, EnsureEmailAccount) and not attempted:
                # R-SEC-05: an existing account was left untouched, and its
                # existence says nothing about the credential it holds.
                cause = "account_preexisting:credential_unverified"
            else:
                cause = call_error
        return RuntimeActionMutation(
            action_id=action.id,
            applied=True,
            operation=action.operation,
            batch_id=batch_id,
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.CORRELATED,
            postcondition=postcondition,
            transition=transition,
            footprint=footprint,
            attempted=attempted,
            cause=cause,
            call_error=call_error,
            message=self._row_message(row, attempted=attempted) + note,
        )

    @staticmethod
    def _invalid_row_mutation(
        action: ServiceAction,
        batch_id: str,
        cause: str,
        note: str,
    ) -> RuntimeActionMutation:
        """Report row 7 for an action whose own row said nothing usable."""
        return RuntimeActionMutation(
            action_id=action.id,
            applied=True,
            operation=action.operation,
            batch_id=batch_id,
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.CORRELATED,
            postcondition=PostconditionFact.UNOBSERVED,
            transition=TransitionFact.UNOBSERVED,
            footprint=FootprintFact.NOT_APPLICABLE,
            attempted=None,
            cause=cause,
            message=f"The batch response carried no admissible row: {cause}.{note}",
        )

    @staticmethod
    def _row_message(row: dict, *, attempted: bool) -> str:
        """Describe one admitted row without asserting anything from it."""
        if not attempted:
            return "The setter was not called: the pre-read already showed the state."
        if row["ok"]:
            return "The post-read showed the intended state."
        return "The post-read did not show the intended state."

    @staticmethod
    def _footprint(action: ServiceAction, *, attempted: bool) -> FootprintFact:
        """State whether the read covers everything the setter can change.

        A skipped add is COVERED because no call was made: the ABSENCE of the
        call proves no effect, and that is a stronger proof than any read. An
        attempted add is PARTIAL because a false/false membership cannot
        distinguish "nothing changed" from "a different record was written",
        and a false/true membership cannot say what happened to an existing
        record for the same name.
        """
        if not attempted:
            return FootprintFact.COVERED
        if isinstance(action, tuple(_PARTIAL_FOOTPRINTS)):
            return FootprintFact.PARTIAL
        return FootprintFact.COVERED

    @staticmethod
    def _allowed_skips(action: ServiceAction) -> frozenset[str]:
        """Return the only skip reasons this family's script can report.

        A reason a family never generates is not an answer from that family:
        a DNS row that says `subject_claimed` is an invalid row, not a refusal.
        """
        if isinstance(action, EnsureEmailAccount):
            return frozenset(
                {
                    _SKIP_ALREADY_SATISFIED,
                    _SKIP_PRECONDITION_UNOBSERVED,
                    _SKIP_ACCOUNT_IDENTITY_MISMATCH,
                }
            )
        if isinstance(action, SetHttpContent):
            return frozenset({_SKIP_PAGE_UNAVAILABLE})
        if isinstance(action, ConfigureEmailClient):
            return frozenset({_SKIP_SUBJECT_CLAIMED})
        if isinstance(action, SendMailMessage):
            return frozenset(
                {
                    _SKIP_SUBJECT_CLAIMED,
                    _SKIP_OWN_CLAIM_REPLAYED,
                    _SKIP_PRECONDITION_UNOBSERVED,
                    _SKIP_SUBJECT_CLAIM_UNREADABLE,
                }
            )
        if isinstance(action, AcquireDhcpLease):
            return frozenset(
                {
                    _SKIP_SUBJECT_CLAIMED,
                    _SKIP_OWN_CLAIM_REPLAYED,
                    _SKIP_PRECONDITION_UNOBSERVED,
                    _SKIP_SUBJECT_CLAIM_UNREADABLE,
                    _SKIP_DHCP_CLIENT_NOT_LINK_LOCAL,
                    _SKIP_DHCP_CLIENT_STATE_UNOBSERVED,
                    _SKIP_DHCP_IDENTITY_CHANGED,
                    _SKIP_DHCP_IDENTITY_UNOBSERVED,
                    _SKIP_DHCP_MODE_NOT_ENABLED,
                    _SKIP_DHCP_MODE_INVALID,
                    _SKIP_DHCP_MODE_GETTER_ERROR,
                }
            )
        if isinstance(action, EnableServerDhcp):
            return frozenset(
                {
                    _SKIP_ALREADY_SATISFIED,
                    _SKIP_PRECONDITION_UNOBSERVED,
                    _SKIP_DHCP_ENABLE_INVALID,
                    _SKIP_DHCP_ENABLE_GETTER_ERROR,
                    _SKIP_POOL_CONFLICT,
                    _SKIP_NATIVE_CLIENT_PRECONDITION,
                }
            )
        if isinstance(action, ConfigureServerDhcpPool):
            return frozenset(
                {
                    _SKIP_ALREADY_SATISFIED,
                    _SKIP_PRECONDITION_UNOBSERVED,
                    _SKIP_POOL_CONFLICT,
                }
            )
        return frozenset({_SKIP_ALREADY_SATISFIED, _SKIP_FAMILY_NOT_IMPLEMENTED})

    @staticmethod
    def _row_invalid_check(
        row: dict,
        allowed_skips: frozenset[str] = frozenset(
            {_SKIP_ALREADY_SATISFIED, _SKIP_FAMILY_NOT_IMPLEMENTED}
        ),
    ) -> str:
        """Name the first contract check the row fails, or "" when admissible.

        Flags must be actual booleans. `isinstance(value, bool)` is the point:
        numeric `0` and `1` compare equal to False and True, so an
        equality-based membership test would admit a row whose flags are
        integers and treat an engine that reported `ok=1` as if it had
        reported a boolean.
        """
        for key in _ROW_KEYS:
            if key not in row:
                return f"absent_{key}"
        for key in ("attempted", "pre_read", "post_read"):
            if not isinstance(row[key], bool):
                return f"{key}_type"
        for key in ("ok", "changed", "call_result"):
            if row[key] is not None and not isinstance(row[key], bool):
                return f"{key}_type"
        for key in ("pre", "post"):
            if row[key] is not None and not isinstance(row[key], str):
                return f"{key}_type"
        for key in ("call_error", "skip_reason"):
            if not isinstance(row[key], str):
                return f"{key}_type"

        if not row["post_read"]:
            if row["ok"] is not None or row["changed"] is not None:
                return "post_read_false_requires_null"
        elif not isinstance(row["ok"], bool):
            return "post_read_requires_ok"
        if row["pre_read"] and row["post_read"]:
            if row["changed"] is None:
                return "complete_reads_require_changed"
        elif row["changed"] is not None:
            return "incomplete_reads_require_null_changed"

        if row["attempted"]:
            if row["skip_reason"]:
                return "attempted_requires_empty_skip_reason"
            return ""
        if row["skip_reason"] not in allowed_skips:
            return "skip_reason_unknown"
        if row["call_result"] is not None:
            return "skipped_requires_no_call_result"
        if row["call_error"]:
            return "skipped_requires_no_call_error"
        if row["skip_reason"] == _SKIP_ALREADY_SATISFIED:
            if not row["pre_read"]:
                return "already_satisfied_requires_pre_read"
            # A skip is justified by the pre-read. If the post-read then says
            # the state is not there, the two readings contradict each other
            # and the row cannot be used to claim a satisfied no-op.
            if row["post_read"] and row["ok"] is not True:
                return "already_satisfied_contradicted"
        elif row["skip_reason"] in {
            _SKIP_ACCOUNT_IDENTITY_MISMATCH,
            _SKIP_POOL_CONFLICT,
            _SKIP_NATIVE_CLIENT_PRECONDITION,
            _SKIP_DHCP_CLIENT_NOT_LINK_LOCAL,
            _SKIP_DHCP_IDENTITY_CHANGED,
            _SKIP_DHCP_IDENTITY_UNOBSERVED,
            _SKIP_DHCP_MODE_NOT_ENABLED,
        }:
            # Unlike the other refusals, this one IS a completed pre-read: it
            # reports what the lookup returned. A row that claims it without
            # having read anything has invented the contradiction.
            if not row["pre_read"]:
                return "refusal_requires_pre_read"
        elif row["skip_reason"] == _SKIP_PAGE_UNAVAILABLE:
            # The listener may disappear between the pre-read and the write.
            if row["post_read"]:
                return "declined_requires_no_post_read"
        elif row["pre_read"] or row["post_read"]:
            return "declined_requires_no_reads"
        return ""

    @staticmethod
    def _mutation_lines(
        action: ServiceAction,
        secrets: dict[str, str] | None = None,
        *,
        category_errors: bool = False,
    ) -> list[str]:
        """Generate one action's pre-read, setter and unconditional post-read.

        Each of the three steps has its own try/catch, so a setter that throws
        does not hide a post-read that would have shown its effect, and a
        failed pre-read does not stop the post-read from running. `secrets`
        holds this batch's resolved values by reference; a value reaches the
        script only through `json.dumps`.

        A batch that resolved anything reads its caught errors with `__ec`,
        which returns a category, instead of `__er`, which returns a bounded
        copy of the engine's own text. The choice is the batch's, not the
        action's: the credential is in the evaluation, so no row of it may
        carry external text that a later redactor might no longer recognize.
        """
        action_id = json.dumps(action.id)
        row = (
            "var r={id:"
            + action_id
            + ',attempted:false,skip_reason:"",call_error:"",call_result:null,'
            "pre_read:false,post_read:false,ok:null,changed:null,pre:null,post:null};"
        )
        reader = "__ec" if category_errors else "__er"
        runtime = PacketTracerEnterpriseServiceRuntime
        if isinstance(action, EnsureEmailAccount):
            return runtime._account_lines(row, action, secrets or {}, reader)
        if isinstance(action, ConfigureEmailClient):
            return runtime._client_lines(row, action, secrets or {}, reader)
        if isinstance(action, SendMailMessage):
            return runtime._send_lines(row, action, secrets or {}, reader)
        if isinstance(action, EnableServerDhcp):
            return runtime._enable_server_dhcp_lines(row, action, reader)
        if isinstance(action, ConfigureServerDhcpPool):
            return runtime._server_dhcp_pool_lines(row, action, reader)
        if isinstance(action, AcquireDhcpLease):
            return runtime._acquire_dhcp_lines(row, action, reader)
        if isinstance(action, PublishTftpFile):
            # A declined family: no process lookup, no call, no reads. The
            # baseline reported `ok=false` here and the outcome stays FAILED.
            return [
                row,
                'r.skip_reason="' + _SKIP_FAMILY_NOT_IMPLEMENTED + '";results.push(r);',
            ]

        process = json.dumps(_PROCESS[action.service_type])
        read, setter, ok_expression = PacketTracerEnterpriseServiceRuntime._family(
            action
        )
        lines = [row, f"var p=d.getProcess({process});var pv=null,qv=null;"]
        if isinstance(action, SetHttpContent):
            # A native page fault cannot be caught by Script Engine try/catch.
            flag = _web_listener_flag(action.service_type)
            return [
                *lines,
                "var ready=function(){try{return "
                + flag
                + "===true;}catch(e){return false;}};",
                'r.skip_reason="' + _SKIP_PAGE_UNAVAILABLE + '";if(ready()){',
                "try{pv=" + read + ";r.pre_read=true;r.pre=__dg(pv);}catch(e){}",
                'if(ready()){r.skip_reason="";r.attempted=true;try{'
                + setter
                + ";}catch(e){r.call_error="
                + reader
                + "(e);}",
                "if(ready()){try{qv=" + read + ";r.post_read=true;r.post=__dg(qv);"
                "r.ok=(" + ok_expression + ");if(r.pre_read){r.changed=(pv!==qv);}"
                "}catch(e){}}else{r.page_unavailable=true;}}}results.push(r);",
            ]
        lines.append(f"try{{pv={read};r.pre_read=true;r.pre=__dg(pv);}}catch(e){{}}")
        if isinstance(action, AddDnsRecord):
            # Ensure-present: the pre-read already showing the wanted record is
            # what justifies not calling the add at all.
            lines.append(
                'if(r.pre_read&&pv===true){r.skip_reason="'
                + _SKIP_ALREADY_SATISFIED
                + '";}else{try{r.attempted=true;r.call_result='
                + setter
                + f";}}catch(e){{r.call_error={reader}(e);}}}}"
            )
        else:
            lines.append(
                "try{r.attempted=true;"
                + setter
                + f";}}catch(e){{r.call_error={reader}(e);}}"
            )
        lines.append(f"try{{qv={read};r.post_read=true;r.post=__dg(qv);}}catch(e){{}}")
        lines.append(f"if(r.post_read){{r.ok=({ok_expression});}}")
        lines.append("if(r.pre_read&&r.post_read){r.changed=(pv!==qv);}")
        lines.append("results.push(r);")
        return lines

    @staticmethod
    def _family(action: ServiceAction) -> tuple[str, str, str]:
        """Return the typed read, the setter call, and the `ok` predicate.

        `ok` is computed from the actual typed post value `qv`, never from a
        digest and never from the setter's own return: an ensure-present call
        that returns true has not been read back, and a return value is not an
        observation of state.
        """
        if isinstance(action, EnableDnsService | EnableHttpService | EnablePop3Service):
            return "!!p.isEnabled()", "p.setEnable(true)", "qv===true"
        if isinstance(action, EnableSmtpService):
            # One typed read covers both setters, so the footprint is covered:
            # the flag and the domain are compared together as one value.
            domain = json.dumps(action.domain_name)
            wanted = json.dumps(
                json.dumps([True, action.domain_name], separators=(",", ":"))
            )
            return (
                "JSON.stringify([!!p.isEnabled(),String(p.getServerDomainName())])",
                f"p.setServerDomainName({domain});p.setEnable(true)",
                f"qv==={wanted}",
            )
        if isinstance(action, EnableHttpsService):
            return "!!p.isHttpsEnabled()", "p.setHttpsEnable(true)", "qv===true"
        if isinstance(action, SetHttpContent):
            path = json.dumps(action.path)
            content = json.dumps(action.content)
            return (
                f"String(p.getPage({path}))",
                f"p.setPageContents({path},{content})",
                f"qv==={content}",
            )
        if isinstance(action, AddDnsRecord):
            hostname = json.dumps(action.hostname)
            address = json.dumps(action.address)
            return (
                f"!!p.getARecordWithAddress({hostname},{address})",
                f"!!p.addARecordToNameServerDb({hostname},{address})",
                "qv===true",
            )
        if isinstance(action, ConfigureNtpService | EnableTftpService):
            return "!!p.isEnabled()", "p.setEnabled(true)", "qv===true"
        raise ValueError(f"No registered mutation family for {type(action).__name__}.")

    @staticmethod
    def _account_lines(
        row: str, action: EnsureEmailAccount, secrets: dict[str, str], reader: str
    ) -> list[str]:
        """Ensure one server account exists without ever changing one.

        `__ex` classifies the lookup into three readings instead of one
        boolean: `absent` when `getEmailUser(name)` returned nothing,
        `present` when it returned a user whose `getUser()` is that name, and
        `mismatch` when it returned a user whose `getUser()` is a different
        name. A getter that throws is a fourth outcome -- no reading at all --
        because the pre-read never completes.

        Only `absent` authorizes `addUser`. `present` is the documented no-op,
        and its password is never read, compared or changed (R-SEC-05).
        `mismatch` and an unobserved pre-read both refuse: an inconsistent
        identity is the engine contradicting itself about this name, and
        neither it nor a failed getter is evidence that the account is free to
        create. Folding `mismatch` into `absent` is what let an add run
        against a name the server had already answered for.
        """
        name = json.dumps(action.username)
        password = json.dumps(secrets[action.secret_ref])
        return [
            row,
            'var p=d.getProcess("EmailServer");var pv=null,qv=null;',
            f"var __ex=function(){{var u=p.getEmailUser({name});"
            "if(u===null||u===undefined){return 'absent';}"
            f"return String(u.getUser())==={name}?'present':'mismatch';}};",
            "try{pv=__ex();r.pre_read=true;r.pre=__dg(pv);}catch(e){}",
            'if(!r.pre_read){r.skip_reason="' + _SKIP_PRECONDITION_UNOBSERVED + '";}'
            "else if(pv==='present'){r.skip_reason=\"" + _SKIP_ALREADY_SATISFIED + '";}'
            "else if(pv!=='absent'){r.skip_reason=\""
            + _SKIP_ACCOUNT_IDENTITY_MISMATCH
            + '";}'
            f"else{{try{{r.attempted=true;r.call_result=!!p.addUser({name},{password});}}"
            f"catch(e){{r.call_error={reader}(e);}}}}",
            'if(r.skip_reason!=="' + _SKIP_PRECONDITION_UNOBSERVED + '"){'
            "try{qv=__ex();r.post_read=true;r.post=__dg(qv);}catch(e){}}",
            "if(r.post_read){r.ok=(qv==='present');}",
            "if(r.pre_read&&r.post_read){r.changed=(pv!==qv);}",
            "results.push(r);",
        ]

    @staticmethod
    def _client_lines(
        row: str, action: ConfigureEmailClient, secrets: dict[str, str], reader: str
    ) -> list[str]:
        """Configure one client's mail user and read every field but the password.

        Refused with no call while any claim is held on this client, so an
        `EmailClient` is never reconfigured while an operation on it is
        unresolved (R-OBS-04). The password is written and never read back,
        which is why the footprint is partial.
        """
        key = json.dumps(_CLAIM_PREFIX + action.host_device_name)
        fields = [
            action.display_name,
            action.username,
            action.mail_id,
            action.smtp_server,
            action.pop3_server,
        ]
        wanted = json.dumps(json.dumps(fields, separators=(",", ":")))
        name, user, mail_id, smtp, pop3 = (json.dumps(item) for item in fields)
        password = json.dumps(secrets[action.secret_ref])
        return [
            row,
            f"var __c={_CLAIMS}||{{}};",
            f"if(Object.prototype.hasOwnProperty.call(__c,{key})){{"
            'r.skip_reason="' + _SKIP_SUBJECT_CLAIMED + '";}else{',
            'var p=d.getProcess("EmailClient");var pv=null,qv=null;',
            "var __rd=function(){var u=p.getEmailUser();return JSON.stringify(["
            "String(u.getName()),String(u.getUser()),String(u.getMailId()),"
            "String(u.getSmtpServer()),String(u.getPop3Server())]);};",
            "try{pv=__rd();r.pre_read=true;r.pre=__dg(pv);}catch(e){}",
            "try{r.attempted=true;var u=p.getEmailUser();"
            f"u.setName({name});u.setUser({user});u.setMailId({mail_id});"
            f"u.setSmtpServer({smtp});u.setPop3Server({pop3});u.setPassword({password});"
            f"}}catch(e){{r.call_error={reader}(e);}}",
            "try{qv=__rd();r.post_read=true;r.post=__dg(qv);}catch(e){}",
            f"if(r.post_read){{r.ok=(qv==={wanted});}}",
            "if(r.pre_read&&r.post_read){r.changed=(pv!==qv);}",
            "}",
            "results.push(r);",
        ]

    @staticmethod
    def _send_lines(
        row: str, action: SendMailMessage, secrets: dict[str, str], reader: str
    ) -> list[str]:
        """Dispatch one message at most once, under a pre-effect claim.

        The prerequisite is the ABSENCE of an own key on the claim object,
        which is what `hasOwnProperty` answers. Reading the stored value for
        truth instead made every falsey entry -- `null`, `false`, `0`, `""` --
        look like a free slot, so a present, unreadable claim was overwritten
        and a message went out under it.

        A present key is therefore classified, never emptied. A readable claim
        (`op_id` and `nonce` both strings) refuses as `own_claim_replayed`
        when it is this operation's claim for this run's nonce and as
        `subject_claimed` otherwise; anything else under the key is unknown
        ownership and refuses as `subject_claim_unreadable`. None of the three
        writes, adopts, resets or sends.

        With no own key the claim is written `in_progress` BEFORE `sendMail`,
        and becomes `completed` when the call returns or `unknown` when it
        throws. No claim is ever cleared here: under the event fallback no
        send is ever observed to have resolved, so the claim stays as the
        quarantine of the subject for the Packet Tracer session
        (R-EVT-06/07). This bounds duplicates only within one evaluation; it
        is not exactly-once, and the Python lock proves nothing about the
        engine.
        """
        key = json.dumps(_CLAIM_PREFIX + action.host_device_name)
        operation = json.dumps(action.id)
        reference = json.dumps(action.message_ref)
        nonce = json.dumps(action.nonce)
        text = json.dumps(mail_message_text(action.nonce))
        sender = json.dumps(action.sender_mail_id)
        recipient = json.dumps(action.recipient_mail_id)
        server = json.dumps(action.smtp_server)
        password = json.dumps(secrets[action.secret_ref])
        return [
            row,
            f"var __c={_CLAIMS}={_CLAIMS}||{{}};"
            f"var __present=Object.prototype.hasOwnProperty.call(__c,{key});"
            f"var __held=__present?__c[{key}]:null;"
            "var __readable=!!__held&&typeof __held==='object'"
            "&&typeof __held.op_id==='string'&&typeof __held.nonce==='string';",
            'if(__present&&!__readable){r.skip_reason="'
            + _SKIP_SUBJECT_CLAIM_UNREADABLE
            + '";}',
            f"else if(__present){{r.skip_reason=(__held.op_id==={operation}"
            f"&&__held.nonce==={nonce})?"
            '"' + _SKIP_OWN_CLAIM_REPLAYED + '":"' + _SKIP_SUBJECT_CLAIMED + '";}else{',
            'var __s=null;try{var __p=d.getProcess("EmailClient");'
            "__s=__p?__p.getSmtpClient():null;}catch(e){__s=null;}",
            'if(!__s){r.skip_reason="' + _SKIP_PRECONDITION_UNOBSERVED + '";}else{',
            "this.__mcpE6Seq=(this.__mcpE6Seq||0)+1;",
            f'__c[{key}]={{state:"in_progress",op_id:{operation},'
            f"message_ref:{reference},nonce:{nonce},seq:this.__mcpE6Seq}};",
            "try{r.attempted=true;"
            f"var __sent=__s.sendMail({sender},{recipient},{text},{text},"
            f"{password},{server});"
            "r.call_result=typeof __sent==='boolean'?__sent:null;"
            f'__c[{key}].state="completed";}}catch(e){{__c[{key}].state="unknown";'
            f"r.call_error={reader}(e);}}",
            "}}",
            "results.push(r);",
        ]

    @staticmethod
    def _enable_server_dhcp_lines(
        row: str,
        action: EnableServerDhcp,
        reader: str,
    ) -> list[str]:
        """Bracket the exact interface's documented DHCP enable flag."""
        if action.native_policy is not None:
            return PacketTracerEnterpriseServiceRuntime._native_enable_lines(
                row, action, reader
            )
        interface = json.dumps(action.interface)
        return [
            row,
            'var m=d.getProcess("DhcpServerMain");var p=null;var pv=null,qv=null;',
            f"try{{p=m&&m.getDhcpServerProcessByPortName({interface});}}catch(e){{p=null;}}",
            f'if(!p){{r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}else{{',
            "var __pe='';try{var __pr=p.isEnable();if(typeof __pr==='boolean'){"
            "pv=__pr;r.pre_read=true;r.pre=__dg(pv);}else{__pe='dhcp_enable_invalid';}}"
            "catch(e){__pe='dhcp_enable_getter_error';}",
            'if(!r.pre_read){r.skip_reason=__pe||"precondition_unobserved";}else{',
            f"try{{r.attempted=true;p.setEnable(true);}}catch(e){{r.call_error={reader}(e);}}",
            "try{var __qr=p.isEnable();if(typeof __qr==='boolean'){qv=__qr;"
            "r.post_read=true;r.post=__dg(qv);}}catch(e){}",
            "if(r.post_read){r.ok=qv===true;}if(r.pre_read&&r.post_read){r.changed=pv!==qv;}",
            "}}results.push(r);",
        ]

    @staticmethod
    def _server_dhcp_pool_lines(
        row: str,
        action: ConfigureServerDhcpPool,
        reader: str,
    ) -> list[str]:
        """Ensure one named pool without deleting or overwriting conflicts."""
        if action.effective_pool_name == "serverPool":
            return PacketTracerEnterpriseServiceRuntime._native_pool_policy_lines(
                row, action, reader
            )
        named_binding = bool(action.effective_pool_name)
        interface = json.dumps(action.interface)
        pool_name = json.dumps(action.pool_name)
        wanted_ranges = [
            item.model_dump(mode="json") for item in action.excluded_ranges
        ]
        wanted = {
            "name": action.pool_name,
            "network": action.network,
            "mask": action.netmask,
            "gateway": action.gateway,
            "dns": action.dns_server,
            "start": action.lease_start,
            "end": action.lease_end,
            "max": action.max_users,
            "exclusions": wanted_ranges,
        }
        wanted_json = json.dumps(wanted, sort_keys=True, separators=(",", ":"))
        wanted_js = json.dumps(wanted_json)
        ranges_js = json.dumps(wanted_ranges, separators=(",", ":"))
        max_users_js = json.dumps(action.max_users)
        exclusion_limit_js = json.dumps(DHCP_EXCLUSION_SCAN_LIMIT)
        setters = (
            f"pool.setNetworkMask({json.dumps(action.network)},{json.dumps(action.netmask)});"
            f"pool.setDefaultRouter({json.dumps(action.gateway)});"
            + (
                f"pool.setDnsServerIp({json.dumps(action.dns_server)});"
                if action.dns_server
                else ""
            )
            + f"pool.setStartIp({json.dumps(action.lease_start)});"
            f"pool.setEndIp({json.dumps(action.lease_end)});"
            f"pool.setMaxUsers({max_users_js});"
        )
        return [
            row,
            'var m=d.getProcess("DhcpServerMain");var p=null;var pv=null,qv=null;',
            f"var __want=JSON.parse({wanted_js});var __ranges={ranges_js};",
            "function __xs(){var out=[];var n=p.getExcludedAddressCount();"
            "if(typeof n!=='number'||!isFinite(n)||n<0||Math.floor(n)!==n||n>"
            + exclusion_limit_js
            + "){throw new Error('excluded_count');}"
            "for(var i=0;i<n;i++){var x=p.getExcludedAddressAt(i);"
            "if(!x){throw new Error('excluded_row');}"
            "out.push({start:String(x.first),end:String(x.second)});}return out;}",
            f"function __rd(){{var pool=p.getPool({pool_name});var xs=__xs();"
            "if(!pool){return JSON.stringify({exists:false,exclusions:xs});}"
            "return JSON.stringify({exists:true,name:String(pool.getDhcpPoolName()),"
            "network:String(pool.getNetworkAddress()),mask:String(pool.getSubnetMask()),"
            "gateway:String(pool.getDefaultRouter()),dns:String(pool.getDnsServerIp()),"
            "start:String(pool.getStartIp()),end:String(pool.getEndIp()),"
            "max:pool.getMaxUsers(),exclusions:xs});}",
            "function __base(v){return v.exists===true&&v.name===__want.name&&"
            "v.network===__want.network&&v.mask===__want.mask&&"
            "v.gateway===__want.gateway&&v.dns===__want.dns&&"
            "v.start===__want.start&&v.end===__want.end&&v.max===__want.max;}",
            "function __has(xs,w){for(var i=0;i<xs.length;i++){"
            "if(xs[i].start===w.start&&xs[i].end===w.end){return true;}}return false;}",
            (
                # A named binding shares its process with pools the plan may
                # never name. Before any setter, every other pool must be
                # readable, on a disjoint network, and clear of the new
                # process-wide exclusions; null means unobserved.
                "function __ip(a){var q=String(a).split('.');if(q.length!==4){return NaN;}"
                "return ((+q[0])*16777216)+((+q[1])*65536)+((+q[2])*256)+(+q[3]);}"
                "function __others(pre){try{var n=p.getPoolCount();"
                "if(typeof n!=='number'||!isFinite(n)||n<0||Math.floor(n)!==n||n>"
                + json.dumps(DHCP_POOL_INVENTORY_LIMIT)
                + "){return null;}"
                f"var wn=__ip({json.dumps(action.network)}),"
                f"wb=wn+{2 ** (32 - action.prefix) - 1};"
                "for(var i=0;i<n;i++){var o=p.getPoolAt(i);if(!o){return null;}"
                "if(String(o.getDhcpPoolName())===__want.name){continue;}"
                "var on=__ip(o.getNetworkAddress()),om=__ip(o.getSubnetMask()),"
                "os=__ip(o.getStartIp()),oe=__ip(o.getEndIp());"
                "if(isNaN(on)||isNaN(om)||isNaN(os)||isNaN(oe)){return null;}"
                "var ob=on+(4294967295-om);"
                "if(on<=wb&&wn<=ob){return true;}"
                f"if(os<=__ip({json.dumps(action.lease_end)})&&"
                f"__ip({json.dumps(action.lease_start)})<=oe){{return true;}}"
                "for(var j=0;j<__ranges.length;j++){"
                "if(__ip(__ranges[j].start)<=oe&&os<=__ip(__ranges[j].end)){return true;}}}"
                # A new pool must leave the inventory readable, and no existing
                # process-wide exclusion may fall inside its own lease window.
                "if(!pre.exists&&n>="
                + json.dumps(DHCP_POOL_INVENTORY_LIMIT)
                + "){return true;}"
                f"var ws=__ip({json.dumps(action.lease_start)}),"
                f"we=__ip({json.dumps(action.lease_end)});"
                "for(var x=0;x<pre.exclusions.length;x++){var e=pre.exclusions[x];"
                "if(!__has(__ranges,e)&&__ip(e.start)<=we&&ws<=__ip(e.end)){return true;}}"
                "return false;}catch(e){return null;}}"
                if named_binding
                else ""
            )
            + "function __ok(v){if(!__base(v)){return false;}"
            "for(var i=0;i<__want.exclusions.length;i++){"
            "if(!__has(v.exclusions,__want.exclusions[i])){return false;}}return true;}",
            f"try{{p=m&&m.getDhcpServerProcessByPortName({interface});}}catch(e){{p=null;}}",
            f'if(!p){{r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}else{{',
            "try{pv=__rd();r.pre_read=true;r.pre=__dg(pv);}catch(e){}",
            f'if(!r.pre_read){{r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}else{{',
            "var pre=JSON.parse(pv);"
            + (
                "var __oc=__others(pre);if(__oc===null){"
                f'r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}'
                "else if(__oc){"
                f'r.skip_reason="{_SKIP_POOL_CONFLICT}";}}else '
                if named_binding
                else ""
            )
            + "if(pre.exists&&!__base(pre)){"
            f'r.skip_reason="{_SKIP_POOL_CONFLICT}";}}else if(__ok(pre)){{'
            f'r.skip_reason="{_SKIP_ALREADY_SATISFIED}";}}else{{',
            "try{r.attempted=true;var pool=null;if(!pre.exists){"
            f"p.addPool({pool_name});pool=p.getPool({pool_name});"
            "if(!pool){throw new Error('pool_missing_after_add');}"
            f"}}else{{pool=p.getPool({pool_name});}}"
            "for(var i=0;i<__ranges.length;i++){if(!__has(pre.exclusions,__ranges[i])){"
            "p.addExcludedAddress(__ranges[i].start,__ranges[i].end);}}"
            "if(!pre.exists){" + setters + "}"
            f"}}catch(e){{r.call_error={reader}(e);}}}}"
            "try{qv=__rd();r.post_read=true;r.post=__dg(qv);}catch(e){}"
            "if(r.post_read){r.ok=__ok(JSON.parse(qv));}"
            "if(r.pre_read&&r.post_read){r.changed=pv!==qv;}",
            "}}results.push(r);",
        ]

    @staticmethod
    def _native_enable_lines(
        row: str,
        action: EnableServerDhcp,
        reader: str,
    ) -> list[str]:
        """Enable only the exact stored policy with selected client admission."""
        policy = action.native_policy
        if policy is None:
            raise ValueError("native policy missing")
        exclusions = sorted([[item.start, item.end] for item in policy.excluded_ranges])
        subnet = native_policy_network(
            network=policy.network,
            netmask=policy.netmask,
            gateway=policy.gateway,
            dns_server=policy.dns_server,
            lease_start=policy.lease_start,
            lease_end=policy.lease_end,
            max_users=policy.max_users,
            excluded_ranges=[(item.start, item.end) for item in policy.excluded_ranges],
            selected_count=len(policy.selected_clients),
        )
        selected = [
            [item.device_name, item.interface] for item in policy.selected_clients
        ]
        inactive = [
            [item.device_name, item.interface] for item in policy.inactive_clients
        ]
        candidate = (
            subnet is not None
            and action.host_model == "Server-PT"
            and action.interface == "FastEthernet0"
            and action.effective_pool_name == policy.effective_pool_name == "serverPool"
            and len(selected) == len({tuple(item) for item in selected})
            and len(inactive) == len({tuple(item) for item in inactive})
            and not (
                {tuple(item) for item in selected} & {tuple(item) for item in inactive}
            )
        )
        if not candidate:
            return [
                row,
                f'r.skip_reason="{_SKIP_FAMILY_NOT_IMPLEMENTED}";results.push(r);',
            ]
        # Named companions follow the native transition on the same process,
        # so the enable expects exactly their pools and the exclusion union.
        process_exclusions = sorted(
            {tuple(item) for item in exclusions}
            | {
                (item.start, item.end)
                for companion in policy.companion_pools
                for item in companion.excluded_ranges
            }
        )
        wanted = {
            "name": "serverPool",
            "network": policy.network,
            "mask": policy.netmask,
            "gateway": policy.gateway,
            "dns": policy.dns_server,
            "start": policy.lease_start,
            "end": policy.lease_end,
            "max": policy.max_users,
            "exclusions": [list(item) for item in process_exclusions],
            "enabled": False,
            "pool_count": 1 + len(policy.companion_pools),
            "companions": sorted(item.pool_name for item in policy.companion_pools),
        }
        after = {**wanted, "enabled": True}
        return [
            row,
            'var m=d.getProcess("DhcpServerMain"),p=null,pv=null,qv=null;',
            f"var __if={json.dumps(action.interface)},__want={json.dumps(wanted)},"
            f"__after={json.dumps(after)},__selected={json.dumps(selected)},"
            f"__inactive={json.dumps(inactive)};",
            "function __same(a,b){for(var k in b){if(JSON.stringify(a[k])!=="
            "JSON.stringify(b[k])){return false;}}return true;}"
            "function __state(){var n=p.getPoolCount();"
            "if(typeof n!=='number'||!isFinite(n)||Math.floor(n)!==n||"
            "n!==__want.pool_count){"
            "throw new Error('native_pool_count');}"
            "var q=p.getPool('serverPool');if(!q){throw new Error('native_pool_absent');}"
            "var cs=[];for(var c=0;c<__want.companions.length;c++){"
            "if(p.getPool(__want.companions[c])){cs.push(__want.companions[c]);}}"
            "var x=p.getExcludedAddressCount();"
            "if(typeof x!=='number'||!isFinite(x)||Math.floor(x)!==x||"
            "x!==__want.exclusions.length){"
            "throw new Error('native_exclusion_count');}"
            "var xs=[];for(var i=0;i<x;i++){var e=p.getExcludedAddressAt(i);"
            "if(!e){throw new Error('native_exclusion_row');}"
            "xs.push([String(e.first),String(e.second)]);}xs.sort();"
            "var enabled=p.isEnable();if(typeof enabled!=='boolean'){"
            "throw new Error('native_enable_type');}"
            "return {name:String(q.getDhcpPoolName()),"
            "network:String(q.getNetworkAddress()),mask:String(q.getSubnetMask()),"
            "gateway:String(q.getDefaultRouter()),dns:String(q.getDnsServerIp()),"
            "start:String(q.getStartIp()),end:String(q.getEndIp()),"
            "max:q.getMaxUsers(),exclusions:xs,enabled:enabled,pool_count:n,"
            "companions:cs};}"
            "function __port(name,iface){var dev=ipc.network().getDevice(name);"
            "if(!dev){return null;}var n=dev.getPortCount();"
            "if(typeof n!=='number'||n<0||n>32){return null;}"
            "for(var i=0;i<n;i++){var p=dev.getPortAt(i);"
            "if(p&&String(p.getName())===iface){return p;}}return null;}"
            "var __macPattern=new RegExp(" + json.dumps(_MAC_TEXT.pattern) + ");"
            "function __apipa(a,m){if(m!=='255.255.0.0'){return false;}"
            "var v=a.split('.');if(v.length!==4||v[0]!=='169'||v[1]!=='254'){return false;}"
            "for(var i=0;i<4;i++){if(!/^[0-9]{1,3}$/.test(v[i])){return false;}"
            "var n=Number(v[i]);if(n<0||n>255||String(n)!==v[i]){return false;}}"
            "return a!=='169.254.0.0'&&a!=='169.254.255.255';}"
            "function __raw(v){var t=v===null?'null':typeof v;"
            "return {kind:t,value:t==='string'||t==='boolean'||t==='null'||"
            "(t==='number'&&isFinite(v))?v:null};}"
            "function __clients(){var rows=[],ok=true;"
            "for(var section=0;section<2;section++){var names=section===0?__selected:__inactive;"
            "for(var i=0;i<names.length;i++){var x={device:names[i][0],interface:names[i][1],"
            "selected:section===0,port_found:false,mode:null,mode_type:'unobserved',"
            "ipv4:null,ipv4_type:'unobserved',netmask:null,netmask_type:'unobserved',"
            "mac:null,mac_type:'unobserved',state:'unknown',error:''};var field='';"
            "try{var c=__port(x.device,x.interface);"
            "if(c){x.port_found=true;field='mode';var mode=c.isDhcpClientOn();x.mode_type=typeof mode;"
            "x.mode=__raw(mode).value;field='ipv4';var a=__raw(c.getIpAddress());"
            "x.ipv4=a.value;x.ipv4_type=a.kind;field='netmask';var s=__raw(c.getSubnetMask());"
            "x.netmask=s.value;x.netmask_type=s.kind;field='mac';var m=__raw(c.getMacAddress());"
            "x.mac=m.value;x.mac_type=m.kind;"
            "var clear=(x.ipv4===''||x.ipv4==='0.0.0.0')&&(x.netmask===''||x.netmask==='0.0.0.0');"
            "if(x.mode_type==='boolean'&&x.ipv4_type==='string'&&"
            "x.netmask_type==='string'&&x.mac_type==='string'&&__macPattern.test(x.mac)){"
            "if(x.selected&&x.mode===true&&clear){x.state='pending';}"
            "else if(x.selected&&x.mode===true&&__apipa(x.ipv4,x.netmask)){x.state='apipa';}"
            "else if(!x.selected&&x.mode===false&&clear){x.state='inactive';}"
            "else{x.state='client_conflict';}}}}catch(e){if(field){"
            "x[field+'_type']='error';x.failed_field=field;}x.error=" + reader + "(e);}"
            "if(x.state!=='pending'&&x.state!=='apipa'&&x.state!=='inactive'){ok=false;}"
            "rows.push(x);}}return {ok:ok,rows:rows};}"
            "var __beforeClients=null,__afterClients=null;"
            "try{p=m&&m.getDhcpServerProcessByPortName(__if);}catch(e){p=null;}"
            f'if(!p){{r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}else{{',
            "try{pv=__state();r.pre_read=true;r.pre=__dg(JSON.stringify(pv));}"
            "catch(e){}",
            f'if(!r.pre_read){{r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}'
            "else if(__same(pv,__after)){"
            f'r.skip_reason="{_SKIP_ALREADY_SATISFIED}";}}'
            "else if(!__same(pv,__want)){"
            f'r.skip_reason="{_SKIP_POOL_CONFLICT}";}}else{{'
            "__beforeClients=__clients();if(!__beforeClients.ok){"
            f'r.skip_reason="{_SKIP_NATIVE_CLIENT_PRECONDITION}";}}else{{',
            "try{r.attempted=true;p.setEnable(true);}"
            f"catch(e){{r.call_error={reader}(e);}}}}}}"
            "try{qv=__state();r.post_read=true;r.post=__dg(JSON.stringify(qv));}"
            "catch(e){}"
            "if(r.post_read){r.ok=__same(qv,__after);}"
            "if(r.pre_read&&r.post_read){r.changed=JSON.stringify(pv)!==JSON.stringify(qv);}",
            "if(!__beforeClients){__beforeClients=__clients();}"
            "__afterClients=__clients();r.startup_observations={pre:{server:pv,clients:__beforeClients.rows},"
            "post:{server:qv,clients:__afterClients.rows}};"
            "}results.push(r);",
        ]

    @staticmethod
    def _native_pool_policy_lines(
        row: str,
        action: ConfigureServerDhcpPool,
        reader: str,
    ) -> list[str]:
        """Apply a bounded native transition with a read after every setter."""
        exclusions = sorted([[item.start, item.end] for item in action.excluded_ranges])
        subnet = native_policy_network(
            network=action.network,
            netmask=action.netmask,
            gateway=action.gateway,
            dns_server=action.dns_server,
            lease_start=action.lease_start,
            lease_end=action.lease_end,
            max_users=action.max_users,
            excluded_ranges=[(item.start, item.end) for item in action.excluded_ranges],
            selected_count=1,
        )
        candidate = (
            subnet is not None
            and action.host_model == "Server-PT"
            and action.interface == "FastEthernet0"
            and action.effective_pool_name == "serverPool"
            and action.pool_name != "serverPool"
        )
        if not candidate:
            return [
                row,
                f'r.skip_reason="{_SKIP_FAMILY_NOT_IMPLEMENTED}";results.push(r);',
            ]
        assert subnet is not None
        base = {
            "name": "serverPool",
            "network": action.network,
            "mask": action.netmask,
            "gateway": "0.0.0.0",
            "dns": "0.0.0.0",
            "start": str(subnet.network_address),
            "end": str(ip_address(int(subnet.network_address) + 511)),
            "max": 512,
            "exclusions": [],
            "enabled": False,
            "pool_count": 1,
        }
        after_start = {
            **base,
            "start": action.lease_start,
            "end": str(subnet.broadcast_address),
            "max": int(subnet.broadcast_address)
            - int(ip_address(action.lease_start))
            + 1,
        }
        after_size = {
            **after_start,
            "end": action.lease_end,
            "max": action.max_users,
        }
        after_gateway = {**after_size, "gateway": action.gateway}
        after_dns = {**after_gateway, "dns": action.dns_server}
        wanted = {**after_dns, "exclusions": exclusions}
        return [
            row,
            'var m=d.getProcess("DhcpServerMain"),p=null,pv=null,qv=null;',
            f"var __if={json.dumps(action.interface)},__base={json.dumps(base)},"
            f"__start={json.dumps(after_start)},__size={json.dumps(after_size)},"
            f"__gateway={json.dumps(after_gateway)},__dns={json.dumps(after_dns)},"
            f"__want={json.dumps(wanted)};",
            "function __state(){var n=p.getPoolCount();"
            "if(typeof n!=='number'||!isFinite(n)||Math.floor(n)!==n||n!==1){"
            "throw new Error('native_pool_count');}"
            "var q=p.getPool('serverPool');if(!q){throw new Error('native_pool_absent');}"
            "var x=p.getExcludedAddressCount();"
            "if(typeof x!=='number'||!isFinite(x)||Math.floor(x)!==x||"
            "x<0||x>16){throw new Error('native_exclusion_count');}"
            "var xs=[];for(var i=0;i<x;i++){var e=p.getExcludedAddressAt(i);"
            "if(!e){throw new Error('native_exclusion_row');}"
            "xs.push([String(e.first),String(e.second)]);}xs.sort();"
            "var enabled=p.isEnable();if(typeof enabled!=='boolean'){"
            "throw new Error('native_enable_type');}"
            "return {name:String(q.getDhcpPoolName()),"
            "network:String(q.getNetworkAddress()),mask:String(q.getSubnetMask()),"
            "gateway:String(q.getDefaultRouter()),dns:String(q.getDnsServerIp()),"
            "start:String(q.getStartIp()),end:String(q.getEndIp()),"
            "max:q.getMaxUsers(),exclusions:xs,enabled:enabled,pool_count:n};}"
            "function __same(a,b){for(var k in b){if(JSON.stringify(a[k])!=="
            "JSON.stringify(b[k])){return false;}}return true;}"
            f"try{{p=m&&m.getDhcpServerProcessByPortName(__if);}}catch(e){{p=null;}}"
            f'if(!p){{r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}else{{',
            "try{pv=__state();r.pre_read=true;r.pre=__dg(JSON.stringify(pv));}"
            "catch(e){}",
            f'if(!r.pre_read){{r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}'
            "else if(__same(pv,__want)){"
            f'r.skip_reason="{_SKIP_ALREADY_SATISFIED}";}}'
            "else if(!__same(pv,__base)){"
            f'r.skip_reason="{_SKIP_POOL_CONFLICT}";}}else{{',
            "try{r.attempted=true;var q=p.getPool('serverPool');"
            "q.setStartIp(__want.start);"
            "if(!__same(__state(),__start)){throw new Error('native_start_drift');}"
            "q.setMaxUsers(__want.max);"
            "if(!__same(__state(),__size)){throw new Error('native_size_drift');}"
            "q.setDefaultRouter(__want.gateway);"
            "if(!__same(__state(),__gateway)){throw new Error('native_gateway_drift');}"
            "q.setDnsServerIp(__want.dns);"
            "if(!__same(__state(),__dns)){throw new Error('native_dns_drift');}"
            "for(var j=0;j<__want.exclusions.length;j++){"
            "p.addExcludedAddress(__want.exclusions[j][0],__want.exclusions[j][1]);"
            "var step=__state(),expected=JSON.parse(JSON.stringify(__dns));"
            "expected.exclusions=__want.exclusions.slice(0,j+1).sort();"
            "if(!__same(step,expected)){throw new Error('native_exclusion_drift');}}"
            "if(!__same(__state(),__want)){throw new Error('native_final_drift');}"
            f"}}catch(e){{r.call_error={reader}(e);}}}}"
            "try{qv=__state();r.post_read=true;r.post=__dg(JSON.stringify(qv));}"
            "catch(e){}"
            "if(r.post_read){r.ok=__same(qv,__want);}"
            "if(r.pre_read&&r.post_read){r.changed=JSON.stringify(pv)!==JSON.stringify(qv);}",
            "}results.push(r);",
        ]

    @staticmethod
    def _acquire_dhcp_lines(
        row: str,
        action: AcquireDhcpLease,
        reader: str,
    ) -> list[str]:
        """Call documented void `dhcpRun(port)` once under a subject claim."""
        action_id = json.dumps(action.id)
        nonce = json.dumps(action.nonce)
        interface = json.dumps(action.interface)
        key = json.dumps(
            f"{_DHCP_CLAIM_PREFIX}{action.host_device_id}:{action.interface}"
        )
        address_guard: list[str] = []
        identity_guard: list[str] = []
        if action.required_address_state == "link_local":
            address_guard = [
                "var __eligible=false;try{if(port&&typeof port.getIpAddress==='function'&&"
                "typeof port.getSubnetMask==='function'){var __ip=port.getIpAddress(),"
                "__mask=port.getSubnetMask();if(typeof __ip==='string'&&typeof __mask==='string'){"
                "r.pre_read=true;r.pre=__dg(__ip+'/'+__mask);"
                "var __parts=__ip.split('.');__eligible=__parts.length===4&&"
                "__parts[0]==='169'&&__parts[1]==='254'&&__mask==='255.255.0.0';"
                "for(var __j=0;__j<__parts.length&&__eligible;__j++){"
                "if(!/^(0|[1-9][0-9]{0,2})$/.test(__parts[__j])||Number(__parts[__j])>255){__eligible=false;}}"
                "if(!__eligible){r.skip_reason='dhcp_client_not_link_local';}}"
                "else{r.skip_reason='dhcp_client_state_unobserved';}}"
                "else{r.skip_reason='dhcp_client_state_unobserved';}}"
                "catch(e){r.skip_reason='dhcp_client_state_unobserved';}if(__eligible){"
            ]
        if action.observed_client_mac:
            expected_mac = json.dumps(normalized_mac(action.observed_client_mac))
            mac_pattern = json.dumps(_MAC_TEXT.pattern)
            identity_guard = [
                "var __matched=false;try{var __mac=port.getMacAddress();"
                f"if(typeof __mac==='string'&&new RegExp({mac_pattern}).test(__mac)){{"
                f"__matched=__mac.toLowerCase().replace(/[.:-]/g,'')==={expected_mac};"
                f"if(!__matched){{r.skip_reason='{_SKIP_DHCP_IDENTITY_CHANGED}';}}}}"
                f"else{{r.skip_reason='{_SKIP_DHCP_IDENTITY_UNOBSERVED}';}}}}"
                f"catch(e){{r.skip_reason='{_SKIP_DHCP_IDENTITY_UNOBSERVED}';}}"
                "if(__matched){"
            ]
        return [
            row,
            f"var __key={key},__aid={action_id},__if={interface},__nonce={nonce};",
            f"var __c={_CLAIMS}={_CLAIMS}||{{}};",
            "var __has=Object.prototype.hasOwnProperty.call(__c,__key);",
            "if(__has){var __v=__c[__key];if(!__v||typeof __v!=='object'||"
            "typeof __v.op_id!=='string'||typeof __v.interface!=='string'||"
            "typeof __v.nonce!=='string'){"
            f'r.skip_reason="{_SKIP_SUBJECT_CLAIM_UNREADABLE}";}}'
            "else if(__v.op_id===__aid&&__v.interface===__if&&__v.nonce===__nonce){"
            f'r.skip_reason="{_SKIP_OWN_CLAIM_REPLAYED}";}}else{{'
            f'r.skip_reason="{_SKIP_SUBJECT_CLAIMED}";}}}}else{{',
            "var port=null;for(var i=0;i<d.getPortCount();i++){var q=d.getPortAt(i);"
            "if(q&&typeof q.getName==='function'&&String(q.getName())===__if){port=q;break;}}",
            'var p=d.getProcess("DhcpClient");var mode=null,mode_state="unavailable";'
            "if(port&&typeof port.isDhcpClientOn==='function'){try{var mode_raw=port.isDhcpClientOn();"
            "if(typeof mode_raw==='boolean'){mode=mode_raw;mode_state='valid';}"
            "else{mode_state='invalid';}}catch(e){mode_state='error';}}",
            f'if(mode===false){{r.pre_read=true;r.pre=__dg(mode);r.skip_reason="{_SKIP_DHCP_MODE_NOT_ENABLED}";}}'
            f'else if(mode_state==="invalid"){{r.skip_reason="{_SKIP_DHCP_MODE_INVALID}";}}'
            f'else if(mode_state==="error"){{r.skip_reason="{_SKIP_DHCP_MODE_GETTER_ERROR}";}}'
            f'else if(mode!==true||!p){{r.skip_reason="{_SKIP_PRECONDITION_UNOBSERVED}";}}else{{',
            *address_guard,
            *identity_guard,
            "r.pre_read=true;r.pre=__dg(mode);"
            "__c[__key]={state:'in_progress',op_id:__aid,interface:__if,nonce:__nonce};",
            f"try{{r.attempted=true;p.dhcpRun(__if);__c[__key].state='completed';}}"
            f"catch(e){{__c[__key].state='unknown';r.call_error={reader}(e);}}",
            "}" * (bool(identity_guard) + bool(address_guard)),
            "}}results.push(r);",
        ]

    # -- verification ---------------------------------------------------

    def verify(
        self,
        expectation: ServiceVerificationExpectation,
    ) -> RuntimeServiceVerification:
        """Observe one expectation and state the observation fact it supports.

        Any exception raised while observing is caught here and reported as
        UNKNOWN with `exception:<TypeName>`. A reader that crashed observed
        nothing, and an uncaught error at this boundary would be recorded by
        the applicator as a session failure of the whole plan.
        """
        try:
            return self._verify(expectation)
        except Exception as error:
            return RuntimeServiceVerification(
                expectation_id=expectation.id,
                status=ActionExecutionStatus.UNKNOWN,
                evidence_kind=expectation.evidence_kind,
                evidence_method="typed_client_operation",
                fresh_evidence=False,
                observation=ObservationFact.INCONCLUSIVE,
                cause=f"exception:{type(error).__name__}",
                message="The verification reader raised before observing anything.",
            )

    def _verify(
        self,
        expectation: ServiceVerificationExpectation,
    ) -> RuntimeServiceVerification:
        """Route one expectation to its reader."""
        if expectation.kind in _GATED_EVENT_KINDS:
            return self._gated_event_row(expectation)
        if expectation.kind is ServiceVerificationKind.EMAIL_CLIENT_STATE:
            with _STATEFUL_LOCK:
                return self._verify_email_client(expectation)
        if expectation.kind is ServiceVerificationKind.SMTP_DELIVERED:
            with _STATEFUL_LOCK:
                return self._verify_smtp_delivered(expectation)
        if expectation.kind is ServiceVerificationKind.DHCP_SERVER_STATE:
            with _STATEFUL_LOCK:
                return self._verify_dhcp_server_state(expectation)
        if expectation.kind is ServiceVerificationKind.DHCP_LEASE:
            with _STATEFUL_LOCK:
                return self._verify_dhcp_lease(expectation)
        if expectation.kind is ServiceVerificationKind.DHCP_LEASE_ATTRIBUTED:
            with _STATEFUL_LOCK:
                return self._verify_dhcp_lease_attributed(expectation)
        if expectation.kind is ServiceVerificationKind.NSLOOKUP:
            with _STATEFUL_LOCK:
                return self._verify_nslookup(expectation)
        if expectation.kind in _CLIENT_BINDING_READERS:
            return self._verify_client_binding(expectation)
        if expectation.evidence_kind is ServiceEvidenceKind.DIRECT_STATE:
            return self._verify_direct(expectation)
        if expectation.kind in {
            ServiceVerificationKind.DNS_RESOLUTION,
            ServiceVerificationKind.DNS_NEGATIVE_CONTROL,
        }:
            return self._verify_dns(expectation)
        if expectation.kind in {
            ServiceVerificationKind.HTTP_FETCH,
            ServiceVerificationKind.HTTPS_FETCH,
            ServiceVerificationKind.HTTP_BY_HOSTNAME,
            ServiceVerificationKind.HTTPS_BY_HOSTNAME,
        }:
            return self._verify_http(expectation)
        return RuntimeServiceVerification(
            expectation_id=expectation.id,
            status=ActionExecutionStatus.UNOBSERVABLE,
            evidence_kind=expectation.evidence_kind,
            evidence_method="packet_tracer_client_observation_unavailable",
            fresh_evidence=False,
            observation=ObservationFact.NOT_ATTEMPTED,
            cause="no_registered_client_proof",
            message=(
                "Packet Tracer exposes no registered independent client proof "
                "for this service."
            ),
        )

    def _observed(
        self,
        expectation: ServiceVerificationExpectation,
        *,
        observation: ObservationFact,
        method: str,
        claim_level: str = "",
        cause: str = "",
        message: str = "",
        observed: dict[str, str | int | bool] | None = None,
        limitations: Sequence[str] = (),
        trace: Sequence[RuntimeObservationStep] = (),
    ) -> RuntimeServiceVerification:
        """Build one verification row from its observation fact.

        The status comes from the fact, not from a second interpretation of the
        same reading, which is what let a lost result and a contradicted read
        share one status.

        This is also the one funnel every read exit passes, so it is where the
        invocation's secret boundary sits for them. `_apply_batch` redacts its
        own rows, but a verification resolves nothing and used to hand
        `observation.outcome.detail` straight through: a value resolved
        earlier in the same invocation could come back in an engine error the
        reader merely bounded (R-SEC-01).
        """
        status, fresh = _OBSERVATION_STATUS[observation]
        redact = self._sanitizer.redact
        return RuntimeServiceVerification(
            expectation_id=expectation.id,
            status=status,
            evidence_kind=expectation.evidence_kind,
            evidence_method=method,
            fresh_evidence=fresh,
            observed={
                key: redact(value) if isinstance(value, str) else value
                for key, value in (observed or {}).items()
            },
            trace=list(trace),
            observation=observation,
            cause=self._safe(cause),
            claim_level=claim_level,
            limitations=[redact(item) for item in limitations],
            message=redact(message),
        )

    @staticmethod
    def _transport_fact(observation: BridgeObservation) -> ObservationFact:
        """Name which way a read failed to deliver a correlated answer."""
        if observation.kind is BridgeObservationKind.ENGINE_ERROR:
            return ObservationFact.ENGINE_ERROR
        if observation.kind is BridgeObservationKind.MALFORMED:
            return ObservationFact.MALFORMED
        dispatch = observation.outcome.dispatch
        if dispatch is DispatchFact.NOT_SUBMITTED:
            return ObservationFact.NOT_SUBMITTED
        if dispatch is DispatchFact.REJECTED:
            return ObservationFact.REJECTED
        if dispatch is DispatchFact.ACCEPTANCE_UNKNOWN:
            return ObservationFact.ACCEPTANCE_UNKNOWN
        if observation.outcome.result is ResultFact.LOST:
            return ObservationFact.LOST
        return ObservationFact.NOT_OBSERVED

    def _verify_dhcp_server_state(self, expectation):
        """Read exact stored DHCP fields without claiming lease-state cleanliness."""
        expected = expectation.expected
        host = json.dumps(expectation.host_device_name)
        interface = json.dumps(str(expected.get("interface") or ""))
        pool_name = json.dumps(str(expected.get("pool_name") or ""))
        effective_name = str(
            expected.get("effective_pool_name") or expected.get("pool_name") or ""
        )
        physical_name = json.dumps(effective_name)
        native_binding = effective_name == "serverPool" and (
            effective_name != expected.get("pool_name")
        )
        exclusion_limit_js = json.dumps(DHCP_EXCLUSION_SCAN_LIMIT)
        reader = "__ec" if self._sanitizer.holds_values else "__er"
        helper = (
            _ERROR_CATEGORY_HELPER
            if self._sanitizer.holds_values
            else _ERROR_TEXT_HELPER
        )
        script = (
            helper + f"try{{var d=ipc.network().getDevice({host});"
            'var m=d&&d.getProcess("DhcpServerMain");'
            f"var p=m&&m.getDhcpServerProcessByPortName({interface});"
            f"var q=p&&p.getPool({physical_name});"
            f"var logical=p&&p.getPool({pool_name});"
            "var pool_count=p?p.getPoolCount():null;var xs=[],pool_names=[];"
            "if(p&&typeof pool_count==='number'&&pool_count>=0&&pool_count<="
            + json.dumps(DHCP_POOL_INVENTORY_LIMIT)
            + "){for(var pi=0;pi<pool_count;pi++){var pq=p.getPoolAt(pi);"
            "if(!pq){throw new Error('pool_row');}"
            "pool_names.push(String(pq.getDhcpPoolName()));}}"
            "if(p){var n=p.getExcludedAddressCount();"
            "if(typeof n!=='number'||!isFinite(n)||n<0||Math.floor(n)!==n||n>"
            + exclusion_limit_js
            + "){throw new Error('excluded_count');}"
            "for(var i=0;i<n;i++){var x=p.getExcludedAddressAt(i);"
            "if(!x){throw new Error('excluded_row');}"
            "xs.push({start:String(x.first),end:String(x.second)});}}"
            "var ev=null,ev_valid=false;if(p){var eraw=p.isEnable();"
            "ev_valid=typeof eraw==='boolean';if(ev_valid){ev=eraw;}}"
            "var out={found:!!d,process_found:!!p,pool_found:!!q,"
            f"interface:{interface},pool_name:q?String(q.getDhcpPoolName()):'',"
            "pool_count:pool_count,pool_names:pool_names,logical_pool_present:!!logical,"
            "enabled:ev,enabled_valid:ev_valid,network:q?String(q.getNetworkAddress()):'',"
            "mask:q?String(q.getSubnetMask()):'',gateway:q?String(q.getDefaultRouter()):'',"
            "dns:q?String(q.getDnsServerIp()):'',start:q?String(q.getStartIp()):'',"
            "end:q?String(q.getEndIp()):'',max:q?q.getMaxUsers():null,exclusions:xs,error:''};"
            "reportResult(JSON.stringify(out));}catch(e){reportResult(JSON.stringify({"
            f"found:false,process_found:false,pool_found:false,interface:{interface},"
            f"pool_name:'',pool_count:null,pool_names:[],logical_pool_present:false,enabled:null,enabled_valid:false,network:'',mask:'',gateway:'',dns:'',start:'',end:'',max:null,exclusions:[],error:{reader}(e)}}));}}"
        )
        observation = self._observe(script, 5.0)
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(observation),
                method="dhcp_server_configuration_readback",
                cause=observation.outcome.detail or observation.message,
            )
        payload = observation.payload or {}
        scalar_types = {
            "found": bool,
            "process_found": bool,
            "pool_found": bool,
            "interface": str,
            "pool_name": str,
            "network": str,
            "mask": str,
            "gateway": str,
            "dns": str,
            "start": str,
            "end": str,
            "error": str,
        }
        shape = _typed_payload(payload, scalar_types)
        if (
            shape
            or not isinstance(payload.get("enabled_valid"), bool)
            or not isinstance(payload.get("exclusions"), list)
            or (
                native_binding
                and (
                    isinstance(payload.get("pool_count"), bool)
                    or not isinstance(payload.get("pool_count"), int)
                    or not isinstance(payload.get("logical_pool_present"), bool)
                    or not isinstance(payload.get("pool_names"), list)
                    or not all(isinstance(name, str) for name in payload["pool_names"])
                )
            )
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause=f"dhcp_server_shape:{shape or 'envelope'}",
            )
        if payload["error"]:
            return self._observed(
                expectation,
                observation=ObservationFact.ENGINE_ERROR,
                method="dhcp_server_configuration_readback",
                cause=payload["error"],
            )
        found = payload["found"]
        process_found = payload["process_found"]
        pool_found = payload["pool_found"]
        if (process_found and not found) or (pool_found and not process_found):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_server_subject_incoherent",
            )
        pool_fields = ("pool_name", "network", "mask", "gateway", "dns", "start", "end")
        if not process_found:
            impossible_absence = (
                payload["enabled_valid"]
                or payload.get("enabled") is not None
                or payload.get("max") is not None
                or bool(payload["exclusions"])
                or any(payload[key] for key in pool_fields)
            )
            if impossible_absence:
                return self._observed(
                    expectation,
                    observation=ObservationFact.MALFORMED,
                    method="dhcp_server_configuration_readback",
                    cause="dhcp_server_absence_incoherent",
                )
            return self._observed(
                expectation,
                observation=ObservationFact.SUBJECT_NOT_FOUND,
                method="dhcp_server_configuration_readback",
                cause="dhcp_server_process_not_found",
            )
        if not payload["enabled_valid"] or not isinstance(payload.get("enabled"), bool):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_server_shape:enabled",
            )
        ranges = payload["exclusions"]
        if any(
            not isinstance(item, dict)
            or set(item) != {"start", "end"}
            or not all(isinstance(item[key], str) for key in ("start", "end"))
            for item in ranges
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_exclusion_shape",
            )
        if not pool_found:
            if payload.get("max") is not None or any(
                payload[key] for key in pool_fields
            ):
                return self._observed(
                    expectation,
                    observation=ObservationFact.MALFORMED,
                    method="dhcp_server_configuration_readback",
                    cause="dhcp_pool_absence_incoherent",
                )
            return self._observed(
                expectation,
                observation=ObservationFact.CONTRADICTED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_pool_not_found",
            )
        if isinstance(payload.get("max"), bool) or not isinstance(
            payload.get("max"), int
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_server_shape:max",
            )
        try:
            wanted_ranges = json.loads(
                str(expected.get("excluded_ranges_json") or "[]")
            )
        except json.JSONDecodeError:
            wanted_ranges = None
        if not isinstance(wanted_ranges, list) or any(
            not isinstance(item, dict)
            or set(item) != {"start", "end"}
            or not all(isinstance(item[key], str) for key in ("start", "end"))
            for item in wanted_ranges
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_expected_exclusions_invalid",
            )
        try:
            parsed_ranges = [
                (ip_address(item["start"]), ip_address(item["end"])) for item in ranges
            ]
            parsed_wanted = {
                (ip_address(item["start"]), ip_address(item["end"]))
                for item in wanted_ranges
            }
            lease_start = ip_address(str(expected.get("lease_start") or ""))
            lease_end = ip_address(str(expected.get("lease_end") or ""))
        except ValueError:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_exclusion_not_parsable",
            )
        if any(start > end for start, end in parsed_ranges) or lease_start > lease_end:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_exclusion_range_invalid",
            )
        exclusion_conflict = any(
            (start, end) not in parsed_wanted
            and start <= lease_end
            and end >= lease_start
            for start, end in parsed_ranges
        )
        host_pools = _expected_host_pools(expected)
        if host_pools is None:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_expected_host_pools_invalid",
            )
        # A native process shared with planned named pools holds exactly those
        # pools and the union of their process-wide exclusions.
        native_pool_count = len(host_pools) or 1
        native_pool_names = sorted(
            [item["pool_name"] for item in host_pools] or ["serverPool"]
        )
        native_exclusions = (
            {
                (item["start"], item["end"])
                for pool in host_pools
                for item in pool["excluded_ranges"]
            }
            if host_pools
            else {(item["start"], item["end"]) for item in wanted_ranges}
        )
        # The native service's requested name is only a label. A pool of that
        # name is stale unless it is a planned companion, which the exact
        # inventory comparison below already pins.
        logical_companion = str(expected.get("pool_name") or "") in {
            name for name in native_pool_names if name != "serverPool"
        }
        # The expected process state is part of the expectation, defaulting to
        # the enabled configuration every product plan asks for. A diagnostic
        # that configures a pool while the process is still disabled states
        # `enabled=False` and is verified against exactly that, instead of
        # having its own intent read back as a mismatch.
        expected_enabled = expected.get("enabled", True)
        if not isinstance(expected_enabled, bool):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_server_configuration_readback",
                cause="dhcp_expected_enabled_invalid",
            )
        matches = (
            payload["enabled"] is expected_enabled
            and payload["interface"] == expected.get("interface")
            and payload["pool_name"] == effective_name
            and payload["network"] == expected.get("network")
            and payload["mask"] == expected.get("netmask")
            and payload["gateway"] == expected.get("gateway")
            and payload["dns"] == expected.get("dns_server")
            and payload["start"] == expected.get("lease_start")
            and payload["end"] == expected.get("lease_end")
            and payload["max"] == expected.get("max_users")
            and all(item in ranges for item in wanted_ranges)
            and not exclusion_conflict
            and (
                not native_binding
                or (
                    payload["pool_count"] == native_pool_count
                    and sorted(payload["pool_names"]) == native_pool_names
                    and payload["logical_pool_present"] is logical_companion
                    and len(ranges) == len(native_exclusions)
                    and {(item["start"], item["end"]) for item in ranges}
                    == native_exclusions
                )
            )
        )
        return self._observed(
            expectation,
            observation=(
                ObservationFact.OBSERVED if matches else ObservationFact.CONTRADICTED
            ),
            method="dhcp_server_configuration_readback",
            claim_level="stored_dhcp_configuration" if matches else "",
            cause=(
                ""
                if matches
                else "dhcp_exclusion_conflict"
                if exclusion_conflict
                else "dhcp_server_state_mismatch"
            ),
            observed={
                "interface": payload["interface"],
                "pool_name": payload["pool_name"],
                "requested_pool_name": str(expected.get("pool_name") or ""),
                "effective_pool_name": effective_name,
                "physical_pool_count": payload.get("pool_count") or 0,
                "excluded_range_count": len(ranges),
                "expected_enabled": expected_enabled,
                "observed_enabled": payload["enabled"],
                "native_policy_json": (
                    json.dumps(payload, sort_keys=True, separators=(",", ":"))
                    if native_binding
                    else ""
                ),
            },
            limitations=("lease_allocation_state_unobserved",),
        )

    def _verify_dhcp_lease(self, expectation):
        """Read mode/address/lease-time without attributing acquisition."""
        if expectation.expected.get("state_only") is True:
            return self._verify_native_dhcp_usable_state(expectation)
        if expectation.expected.get("configure_only") is True:
            return RuntimeServiceVerification(
                expectation_id=expectation.id,
                status=ActionExecutionStatus.UNKNOWN,
                evidence_kind=expectation.evidence_kind,
                evidence_method="dhcp_client_readback",
                fresh_evidence=False,
                observation=ObservationFact.NOT_ATTEMPTED,
                claim_level="acquisition_not_attempted",
                cause="configure_only",
                message="No explicit DHCP acquisition was requested.",
            )
        host = json.dumps(expectation.client_device_name)
        interface = json.dumps(str(expectation.expected.get("interface") or ""))
        reader = "__ec" if self._sanitizer.holds_values else "__er"
        helper = (
            _ERROR_CATEGORY_HELPER
            if self._sanitizer.holds_values
            else _ERROR_TEXT_HELPER
        )
        script = (
            helper
            + f"try{{var d=ipc.network().getDevice({host});var want={interface};var p=null;"
            "if(d){for(var i=0;i<d.getPortCount();i++){var c=d.getPortAt(i);"
            "if(c&&typeof c.getName==='function'&&String(c.getName())===want){p=c;break;}}}"
            "var modeable=!!p&&typeof p.isDhcpClientOn==='function';"
            "var addressable=!!p&&typeof p.getIpAddress==='function'&&typeof p.getSubnetMask==='function';"
            "var macable=!!p&&typeof p.getMacAddress==='function';"
            'var cp=d&&d.getProcess("DhcpClient");var data=cp&&cp.getDataOfPort(want);'
            "var mode=null,modevalid=false;if(modeable){var moderaw=p.isDhcpClientOn();"
            "modevalid=typeof moderaw==='boolean';if(modevalid){mode=moderaw;}}"
            "reportResult(JSON.stringify({found:!!d,port_found:!!p,interface:want,"
            "mode_channel:modeable,address_channel:addressable,mac_channel:macable,"
            "mode_value_valid:modevalid,dhcp_mode:mode,"
            "ipv4:addressable?String(p.getIpAddress()):'',"
            "netmask:addressable?String(p.getSubnetMask()):'',"
            "mac:macable?p.getMacAddress():'',"
            "lease_time:data?String(data.getLeaseTimeStr()):'',error:''}));}catch(e){"
            "reportResult(JSON.stringify({found:false,port_found:false,"
            f"interface:{interface},mode_channel:false,address_channel:false,mac_channel:false,mode_value_valid:false,"
            f"dhcp_mode:null,ipv4:'',netmask:'',mac:'',lease_time:'',error:{reader}(e)}}));}}"
        )
        observation = self._observe(script, self._mail_timeout)
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(observation),
                method="dhcp_client_readback",
                cause=observation.outcome.detail or observation.message,
            )
        payload = observation.payload or {}
        shape = _typed_payload(
            payload,
            {
                "found": bool,
                "port_found": bool,
                "interface": str,
                "mode_channel": bool,
                "address_channel": bool,
                "mac_channel": bool,
                "mode_value_valid": bool,
                "ipv4": str,
                "netmask": str,
                "mac": str,
                "lease_time": str,
                "error": str,
            },
        )
        mode = payload.get("dhcp_mode")
        if (
            shape
            or (mode is not None and not isinstance(mode, bool))
            or (payload.get("mode_channel") and not payload.get("mode_value_valid"))
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_client_readback",
                cause=f"dhcp_client_shape:{shape or 'dhcp_mode'}",
                observed={
                    "client_readback_json": json.dumps(
                        payload, sort_keys=True, separators=(",", ":")
                    )
                },
            )
        if payload["error"]:
            return self._observed(
                expectation,
                observation=ObservationFact.ENGINE_ERROR,
                method="dhcp_client_readback",
                cause=payload["error"],
            )
        if (
            not payload["found"]
            or not payload["port_found"]
            or payload["interface"] != expectation.expected.get("interface")
            or not payload["mode_channel"]
            or not payload["address_channel"]
            or not payload["mac_channel"]
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.SUBJECT_NOT_FOUND,
                method="dhcp_client_readback",
                cause="dhcp_client_subject_unreadable",
            )
        observed = {
            "interface": payload["interface"],
            "dhcp_mode": bool(payload["dhcp_mode"]),
            "ipv4": payload["ipv4"],
            "netmask": payload["netmask"],
            "mac": payload["mac"],
            "lease_time": payload["lease_time"],
        }
        if payload["dhcp_mode"] is not True:
            return self._observed(
                expectation,
                observation=ObservationFact.CONTRADICTED,
                method="dhcp_client_readback",
                cause="dhcp_mode_disabled",
                observed=observed,
            )
        if payload["ipv4"] in {"", "0.0.0.0"} and payload["netmask"] in {
            "",
            "0.0.0.0",
        }:
            return self._observed(
                expectation,
                observation=ObservationFact.INCONCLUSIVE,
                method="dhcp_client_readback",
                cause="acquisition_not_observed",
                observed=observed,
            )
        if not payload["ipv4"] or not payload["netmask"]:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_client_readback",
                cause="address_mask_incomplete",
                observed=observed,
            )
        allocation = _expected_dhcp_allocation(expectation.expected)
        if allocation is None:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_client_readback",
                cause="dhcp_expected_allocation_invalid",
                observed=observed,
            )
        network, lease_start, lease_end, excluded_ranges = allocation
        try:
            address = ip_address(payload["ipv4"])
        except ValueError:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_client_readback",
                cause="address_not_parsable",
                observed=observed,
            )
        if address.version != 4 or not _MAC_TEXT.fullmatch(payload["mac"]):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_client_readback",
                cause="dhcp_client_identity_invalid",
                observed=observed,
            )
        if is_dhcp_fallback_address(payload["ipv4"], payload["netmask"]):
            return self._observed(
                expectation,
                observation=ObservationFact.INCONCLUSIVE,
                method="dhcp_client_readback",
                cause="acquisition_not_observed",
                observed=observed,
            )
        compatible = address in network and address not in {
            network.network_address,
            network.broadcast_address,
        }
        if not compatible or payload["netmask"] != expectation.expected.get("netmask"):
            return self._observed(
                expectation,
                observation=ObservationFact.CONTRADICTED,
                method="dhcp_client_readback",
                cause="foreign_lease",
                observed=observed,
                limitations=("lease_time_causality_unqualified",),
            )
        if _in_address_ranges(address, excluded_ranges):
            return self._observed(
                expectation,
                observation=ObservationFact.CONTRADICTED,
                method="dhcp_client_readback",
                cause="address_excluded_from_allocation",
                observed=observed,
                limitations=("lease_time_causality_unqualified",),
            )
        in_window = lease_start <= address <= lease_end
        return self._observed(
            expectation,
            observation=(
                ObservationFact.INCONCLUSIVE
                if in_window
                else ObservationFact.CONTRADICTED
            ),
            method="dhcp_client_readback",
            claim_level=(
                "fresh_address_within_intended_allocation" if in_window else ""
            ),
            cause=(
                "acquisition_unattributed"
                if in_window
                else "address_outside_intended_allocation"
            ),
            observed=observed,
            limitations=("lease_time_causality_unqualified",),
        )

    def _verify_native_dhcp_usable_state(self, expectation):
        """Join fresh client, complete native policy and exact lease row twice."""
        expected = expectation.expected
        if "native_selected_clients_json" in expected:
            group = self._native_group_results.get(expectation.service_id)
            if group is None:
                group = self._verify_native_dhcp_group(expectation)
                self._native_group_results[expectation.service_id] = group
            return group.get(expectation.id) or self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="native_dhcp_group_state",
                cause="native_group_expectation_missing",
            )
        try:
            inactive = json.loads(
                str(expected.get("native_inactive_clients_json") or "")
            )
        except json.JSONDecodeError:
            inactive = None
        if (
            expected.get("effective_pool_name") != "serverPool"
            or expected.get("configure_only") is True
            or not isinstance(inactive, list)
            or len(inactive) > 16
            or any(
                not isinstance(item, dict)
                or set(item) != {"device_name", "interface"}
                or not all(isinstance(value, str) and value for value in item.values())
                for item in inactive
            )
            # MAC history is kept per device; a device named twice is refused.
            or len({item["device_name"] for item in inactive}) != len(inactive)
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="native_dhcp_usable_state",
                cause="native_state_contract_invalid",
            )
        client_expectation = expectation.model_copy(
            update={"expected": {**expected, "state_only": False}}
        )
        server_expectation = expectation.model_copy(
            update={"expected": {**expected, "enabled": True}}
        )
        prior: tuple[str, str, str] | None = None
        consecutive = 0
        assigned_unattributed = False
        saw_incomplete = False
        sampled = 0
        inactive_macs: dict[str, str] = {}
        window = self._dhcp_sampling_window(
            [5.0, self._mail_timeout, 5.0, *([5.0] * len(inactive))]
        )
        if window is None:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="native_dhcp_usable_state",
                cause="native_state_sampling_contract_invalid",
            )
        started = window["started_at_seconds"]
        deadline = started + window["wall_limit_seconds"]

        def sample_observed():
            return {
                "samples": sampled,
                "sampling_window_json": json.dumps(
                    window, sort_keys=True, separators=(",", ":")
                ),
            }

        def late_read(elapsed, timeout):
            if self._clock() > deadline:
                return "native_state_window_elapsed"
            return "native_state_read_late" if elapsed > timeout else ""

        def elapsed_result(cause):
            return self._observed(
                expectation,
                observation=ObservationFact.INCONCLUSIVE,
                method="native_dhcp_usable_state",
                cause=cause,
                observed=sample_observed(),
            )

        for index in range(self._dhcp_state_max_samples):
            if index:
                if self._clock() + self._dhcp_state_interval >= deadline:
                    return elapsed_result("native_state_window_elapsed")
                self._sleep(self._dhcp_state_interval)
            if self._clock() >= deadline:
                return elapsed_result("native_state_window_elapsed")
            sampled += 1
            timing = {"sample": sampled, "started_seconds": self._clock() - started}
            window["samples"].append(timing)
            read_started = self._clock()
            with self._dhcp_sampling_read(deadline):
                server = self._verify_dhcp_server_state(server_expectation)
            timing["server_seconds"] = self._clock() - read_started
            if reason := late_read(timing["server_seconds"], 5.0):
                timing["server_policy_json"] = server.observed.get(
                    "native_policy_json", ""
                )
                return elapsed_result(reason)
            if server.status is not ActionExecutionStatus.VERIFIED:
                return self._observed(
                    expectation,
                    observation=(
                        ObservationFact.CONTRADICTED
                        if server.observation is ObservationFact.CONTRADICTED
                        else ObservationFact.INCONCLUSIVE
                    ),
                    method="native_dhcp_usable_state",
                    cause=f"native_server_policy:{server.cause or server.observation.value}",
                    observed=sample_observed(),
                )
            for other in inactive:
                read_started = self._clock()
                with self._dhcp_sampling_read(deadline):
                    inactive_state, observed_mac, _reason = (
                        self._native_inactive_client_state(
                            other["device_name"], other["interface"]
                        )
                    )
                inactive_seconds = self._clock() - read_started
                timing["inactive_seconds"] = (
                    timing.get("inactive_seconds", 0.0) + inactive_seconds
                )
                if reason := late_read(inactive_seconds, 5.0):
                    return elapsed_result(reason)
                prior_mac = inactive_macs.get(other["device_name"])
                if inactive_state == "contradicted" or (
                    inactive_state == "clear"
                    and prior_mac is not None
                    and _mac_identity(observed_mac) != _mac_identity(prior_mac)
                ):
                    return self._observed(
                        expectation,
                        observation=ObservationFact.CONTRADICTED,
                        method="native_dhcp_usable_state",
                        cause="native_inactive_client_changed",
                        observed=sample_observed(),
                    )
                if inactive_state != "clear":
                    return self._observed(
                        expectation,
                        observation=ObservationFact.INCONCLUSIVE,
                        method="native_dhcp_usable_state",
                        cause="native_inactive_client_unobserved",
                        observed=sample_observed(),
                    )
                inactive_macs[other["device_name"]] = observed_mac
            read_started = self._clock()
            with self._dhcp_sampling_read(deadline):
                client = self._verify_dhcp_lease(client_expectation)
            timing["client_seconds"] = self._clock() - read_started
            if reason := late_read(timing["client_seconds"], self._mail_timeout):
                timing["client_reading"] = dict(client.observed)
                return elapsed_result(reason)
            if client.observation is ObservationFact.CONTRADICTED:
                return self._observed(
                    expectation,
                    observation=ObservationFact.CONTRADICTED,
                    method="native_dhcp_usable_state",
                    cause=f"native_client_state:{client.cause}",
                    observed=sample_observed(),
                )
            if client.observation in {
                ObservationFact.MALFORMED,
                ObservationFact.ENGINE_ERROR,
                ObservationFact.NOT_OBSERVED,
                ObservationFact.ACCEPTANCE_UNKNOWN,
            }:
                timing["client_reading"] = dict(client.observed)
                saw_incomplete = True
                consecutive = 0
                continue
            current = client.observed
            if (
                current.get("ipv4") in {"", "0.0.0.0"}
                or client.cause == "acquisition_not_observed"
            ):
                consecutive = 0
                continue
            if (
                client.claim_level != "fresh_address_within_intended_allocation"
                or current.get("dhcp_mode") is not True
                or not all(
                    isinstance(current.get(field), str)
                    for field in ("ipv4", "netmask", "mac")
                )
            ):
                return self._observed(
                    expectation,
                    observation=ObservationFact.INCONCLUSIVE,
                    method="native_dhcp_usable_state",
                    cause="native_client_state_unattributable",
                    observed=sample_observed(),
                )
            identity = (
                str(current["ipv4"]),
                str(current["netmask"]),
                str(current["mac"]),
            )
            read_started = self._clock()
            with self._dhcp_sampling_read(deadline):
                attributed = self._verify_dhcp_lease_attributed(expectation)
            timing["attribution_seconds"] = self._clock() - read_started
            if reason := late_read(timing["attribution_seconds"], 5.0):
                timing["attribution_reading"] = dict(attributed.observed)
                return elapsed_result(reason)
            if attributed.observation is ObservationFact.CONTRADICTED:
                return self._observed(
                    expectation,
                    observation=ObservationFact.CONTRADICTED,
                    method="native_dhcp_usable_state",
                    cause=f"native_pool_row:{attributed.cause}",
                    observed=sample_observed(),
                )
            joined = (
                attributed.status is ActionExecutionStatus.VERIFIED
                and attributed.observed.get("ipv4") == identity[0]
                and attributed.observed.get("netmask") == identity[1]
                and _same_mac(attributed.observed.get("mac"), identity[2])
                and attributed.observed.get("matching_row_observed") is True
            )
            if not joined:
                assigned_unattributed = True
                consecutive = 0
                continue
            consecutive = (
                consecutive + 1 if _same_client_identity(prior, identity) else 1
            )
            prior = identity
            if consecutive >= 2:
                return self._observed(
                    expectation,
                    observation=ObservationFact.OBSERVED,
                    method="native_dhcp_usable_state",
                    claim_level="attributed_to_effective_server_pool",
                    observed={
                        "client_ipv4": identity[0],
                        "client_netmask": identity[1],
                        "client_mac": identity[2],
                        "effective_pool_name": "serverPool",
                        "requested_pool_name": str(expected.get("pool_name") or ""),
                        "inactive_client_name": (
                            inactive[0]["device_name"] if len(inactive) == 1 else ""
                        ),
                        "inactive_client_mac": (
                            inactive_macs.get(inactive[0]["device_name"], "")
                            if len(inactive) == 1
                            else ""
                        ),
                        "inactive_clients_json": json.dumps(
                            inactive_macs, sort_keys=True
                        ),
                        "stable_samples": consecutive,
                        **sample_observed(),
                    },
                    limitations=(
                        "autonomous_state_not_explicit_dhcpRun_causality",
                        "positive_row_does_not_establish_table_end",
                    ),
                )
        return self._observed(
            expectation,
            observation=(
                ObservationFact.INCONCLUSIVE
                if assigned_unattributed or saw_incomplete or consecutive
                else ObservationFact.CONTRADICTED
            ),
            method="native_dhcp_usable_state",
            cause=(
                "native_lease_attribution_incomplete"
                if assigned_unattributed or saw_incomplete or consecutive
                else "native_client_unassigned_in_window"
            ),
            observed=sample_observed(),
        )

    def _native_group_snapshot(
        self, expectation, selected, bound, physical, fixed_competing
    ):
        """Read every selected port and the intended and competing lease tables.

        With `fixed_competing` None the process inventory is read and every
        other observed pool is scanned, including pools the plan never names.
        Otherwise the inventory must equal the intended pool plus exactly those
        named pools; an empty list is the single-pool native process.
        """
        server = json.dumps(expectation.host_device_name)
        interface = json.dumps(str(expectation.expected.get("server_interface") or ""))
        selected_json = json.dumps(selected)
        bound_json = json.dumps(bound)
        reader = "__ec" if self._sanitizer.holds_values else "__er"
        helper = (
            _ERROR_CATEGORY_HELPER
            if self._sanitizer.holds_values
            else _ERROR_TEXT_HELPER
        )
        script = (
            helper + f"try{{var sd=ipc.network().getDevice({server});"
            f"var sm=sd&&sd.getProcess('DhcpServerMain');"
            f"var sp=sm&&sm.getDhcpServerProcessByPortName({interface});"
            f"var pool=sp&&sp.getPool({json.dumps(physical)});"
            f"var group={selected_json},clients=[],rows=[],scanError='',"
            "termination='not_started';"
            "for(var i=0;i<group.length;i++){var item=group[i],"
            "dev=null,port=null;try{dev=ipc.network().getDevice(item.device_name);"
            "if(dev){var n=dev.getPortCount();"
            "if(typeof n==='number'&&n>=0&&n<=32){"
            "for(var k=0;k<n;k++){var q=dev.getPortAt(k);"
            "if(q&&String(q.getName())===item.interface){port=q;break;}}}}"
            "var mode=port?port.isDhcpClientOn():null;"
            "clients.push({expectation_id:item.expectation_id,"
            "device_name:item.device_name,interface:item.interface,"
            "found:!!dev,port_found:!!port,mode:mode,mode_type:typeof mode,"
            "ipv4:port?String(port.getIpAddress()):'',"
            "netmask:port?String(port.getSubnetMask()):'',"
            "mac:port?port.getMacAddress():'',error:''});}"
            "catch(e){clients.push({expectation_id:item.expectation_id,"
            "device_name:item.device_name,interface:item.interface,"
            "found:!!dev,port_found:!!port,mode:null,mode_type:'error',"
            "ipv4:'',netmask:'',mac:'',"
            f"error:{reader}(e)}});}}}}"
            + "var __leaseError="
            + reader
            + ";"
            + LEASE_SCAN_SCRIPT
            + "var entries=pool?__leaseScan(pool,"
            + bound_json
            + "):[];"
            + "var inventory=[],inventoryError='',competing=[];"
            + "try{var pc=sp?sp.getPoolCount():0;"
            "if(typeof pc!=='number'||!isFinite(pc)||pc<0||Math.floor(pc)!==pc||"
            "pc>"
            + json.dumps(DHCP_POOL_INVENTORY_LIMIT)
            + "){inventoryError='pool_count';}"
            "else{for(var c=0;c<pc;c++){var iq=sp.getPoolAt(c);"
            "if(!iq){inventoryError='pool_row';break;}"
            "inventory.push(String(iq.getDhcpPoolName()));}}}"
            "catch(e){inventoryError=" + reader + "(e);}"
            "for(var c=0;c<inventory.length&&!inventoryError;c++){var cn=inventory[c];"
            "if(cn===" + json.dumps(physical) + "){continue;}"
            "var cp=sp.getPool(cn),capacity=null,capacityError='';"
            "try{capacity=cp?cp.getMaxUsers():null;}catch(x){capacityError="
            + reader
            + "(x);}"
            "var capacityValid=typeof capacity==='number'&&isFinite(capacity)&&"
            "capacity>=0&&Math.floor(capacity)===capacity;"
            "var cw=capacityValid?Math.min(capacity,"
            + json.dumps(DHCP_LEASE_SCAN_LIMIT)
            + ")+2:0;"
            # Configuration supplies a bounded observation window, never a
            # lease count. Two later indexes remain actual independent reads.
            "competing.push({requested:cn,pool_name:cp?String(cp.getDhcpPoolName()):'',"
            "found:!!cp,capacity:capacity,capacity_type:typeof capacity,"
            "capacity_error:capacityError,window_basis:'configured_capacity_plus_two',"
            "window:cw,entries:cp&&capacityValid?__leaseScan(cp,cw):[],"
            "scan_error:capacityValid?'':'competing_pool_capacity_invalid'});}"
            "reportResult(JSON.stringify({server_found:!!sd,process_found:!!sp,"
            "pool_found:!!pool,pool_name:pool?String(pool.getDhcpPoolName()):'',"
            "clients:clients,entries:entries,window:" + bound_json + ",scan_error:'',"
            "inventory:inventory,inventory_error:inventoryError,competing:competing,"
            "error:''}));}catch(e){reportResult(JSON.stringify({error:"
            + reader
            + "(e)}));}"
        )
        observation = self._observe(script, self._mail_timeout)
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return observation
        payload = dict(observation.payload or {})
        payload.update(decode_scan(payload, self._lease_reader_context))
        if isinstance(payload.get("competing"), list):
            payload["competing"] = [
                decode_scan(item, self._lease_reader_context)
                if isinstance(item, dict)
                else item
                for item in payload["competing"]
            ]
        return replace(observation, payload=payload)

    def _dhcp_sampling_window(self, read_timeouts: Sequence[float]) -> dict | None:
        """Bound the unchanged sample/wait schedule by its actual read work.

        The caller's remaining phase time additionally caps this window. It
        cannot admit a dispatch; the transport's ledger retains that authority.
        """
        count = self._dhcp_state_max_samples
        interval = self._dhcp_state_interval
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or not 1 <= count <= 13
            or not isfinite(interval)
            or interval < 0
            or any(not isfinite(value) or value <= 0 for value in read_timeouts)
        ):
            return None
        work = count * sum(read_timeouts) + (count - 1) * interval
        limit = work
        if self._dhcp_state_wait_allowance is not None:
            try:
                allowance = self._dhcp_state_wait_allowance()
                limit = (
                    min(work, max(0.0, allowance))
                    if not isinstance(allowance, bool) and isfinite(allowance)
                    else 0.0
                )
            except (TypeError, ValueError, RuntimeError):
                limit = 0.0
        return {
            "started_at_seconds": self._clock(),
            "work_limit_seconds": work,
            "wall_limit_seconds": limit,
            "max_samples": count,
            "interval_seconds": interval,
            "samples": [],
        }

    @contextmanager
    def _dhcp_sampling_read(self, deadline: float):
        """Cap one read by the remaining acquisition window and restore scope."""
        previous = self._dhcp_read_deadline
        self._dhcp_read_deadline = deadline
        try:
            yield
        finally:
            self._dhcp_read_deadline = previous

    def _verify_native_dhcp_group(self, expectation):
        """Verify selected clients from shared, fresh group scans.

        Each client needs two stable exact joins. Its first local failure is
        sticky for that client only, but every later authoritative reading of
        it still enters the shared identity checks: a duplicate address or MAC,
        or a lease row recording one selected client on another's address,
        fails every selected client, as do server, inactive-client and scan
        failures. Each row keeps its local failure, any global failure and its
        own per-sample readings.
        """
        expected = expectation.expected
        try:
            selected = json.loads(str(expected["native_selected_clients_json"]))
            inactive = json.loads(str(expected["native_inactive_clients_json"]))
        except (KeyError, ValueError, TypeError):
            selected = None
            inactive = None
        # The native serverPool keeps its measured group bound; a relayed named
        # pool is bounded by the lease scan. Every other physical pool of the
        # process, and the stock default, is scanned for competing rows.
        # A native serverPool keeps its measured group bound, and its
        # per-sample server readback pins the exact pool inventory, so only its
        # planned companions are scanned. A relayed named pool is bounded by
        # the lease scan, and its readback does not pin the inventory, so its
        # snapshot reads the whole inventory and scans every other pool.
        physical = str(expected.get("effective_pool_name") or "")
        named = physical != "serverPool"
        group_cap = DHCP_LEASE_SCAN_LIMIT
        host_pools = _expected_host_pools(expected)
        fixed_competing = (
            None
            if named or host_pools is None
            else sorted(
                item["pool_name"]
                for item in host_pools
                if item["pool_name"] != physical
            )
        )
        competing: list[str] = list(fixed_competing or [])
        if (
            not isinstance(selected, list)
            or not 1 <= len(selected) <= group_cap
            or host_pools is None
            or not physical
            or not isinstance(inactive, list)
            or len(inactive) > 16
            # Inactive MAC history is kept per device, so a device named twice
            # could only be misread as a change; it is refused before reading.
            or len(
                {
                    item["device_name"]
                    for item in inactive
                    if isinstance(item, dict)
                    and isinstance(item.get("device_name"), str)
                }
            )
            != len(inactive)
            or any(
                not isinstance(item, dict)
                or set(item) != {"expectation_id", "device_name", "interface"}
                or not all(isinstance(value, str) and value for value in item.values())
                for item in selected
            )
            or len({item["expectation_id"] for item in selected}) != len(selected)
            or len({(item["device_name"], item["interface"]) for item in selected})
            != len(selected)
            or expectation.id not in {item["expectation_id"] for item in selected}
            or expected.get("configure_only") is True
        ):
            return {
                expectation.id: self._observed(
                    expectation,
                    observation=ObservationFact.MALFORMED,
                    method="native_dhcp_group_state",
                    cause="native_group_contract_invalid",
                )
            }
        allocation = _expected_dhcp_allocation(expected)
        bound = expected.get("max_users")
        if (
            allocation is None
            or isinstance(bound, bool)
            or not isinstance(bound, int)
            or not 1 <= len(selected) <= bound <= group_cap
        ):
            return {
                expectation.id: self._observed(
                    expectation,
                    observation=ObservationFact.MALFORMED,
                    method="native_dhcp_group_state",
                    cause="native_group_allocation_invalid",
                )
            }
        network, lease_start, lease_end, excluded = allocation
        expectations = {
            item["expectation_id"]: expectation.model_copy(
                update={
                    "id": item["expectation_id"],
                    "client_device_name": item["device_name"],
                }
            )
            for item in selected
        }
        history: list[dict] = []
        identities: dict[str, tuple[str, str, str]] = {}
        stable: dict[str, int] = {item["expectation_id"]: 0 for item in selected}
        saw_address: dict[str, bool] = {
            item["expectation_id"]: False for item in selected
        }
        # A client's first local failure is sticky, with the sample it was
        # observed in. It never removes the client from later global checks.
        failures: dict[str, tuple[ObservationFact, str, int]] = {}
        later_local_contradictions: dict[str, list[dict]] = {}
        readings: dict[str, list[dict]] = {
            item["expectation_id"]: [] for item in selected
        }
        inactive_macs: dict[str, str] = {}
        global_failure: tuple[ObservationFact, str] | None = None
        global_detail = ""
        sample = 0
        table_end_by_throw = False
        window = self._dhcp_sampling_window(
            [5.0, self._mail_timeout, *([5.0] * len(inactive))]
        )
        if window is None:
            return {
                identifier: self._observed(
                    item,
                    observation=ObservationFact.MALFORMED,
                    method="native_dhcp_group_state",
                    cause="native_group_sampling_contract_invalid",
                )
                for identifier, item in expectations.items()
            }
        started = window["started_at_seconds"]
        deadline = started + window["wall_limit_seconds"]
        for sample_index in range(self._dhcp_state_max_samples):
            if sample_index:
                if self._clock() + self._dhcp_state_interval >= deadline:
                    global_failure = (
                        ObservationFact.INCONCLUSIVE,
                        "native_group_window_elapsed",
                    )
                    break
                self._sleep(self._dhcp_state_interval)
            if self._clock() >= deadline:
                global_failure = (
                    ObservationFact.INCONCLUSIVE,
                    "native_group_window_elapsed",
                )
                break
            sample = sample_index + 1
            timing = {"sample": sample, "started_seconds": self._clock() - started}
            window["samples"].append(timing)
            read_started = self._clock()
            with self._dhcp_sampling_read(deadline):
                server = self._verify_dhcp_server_state(
                    expectation.model_copy(
                        update={"expected": {**expected, "enabled": True}}
                    )
                )
            timing["server_seconds"] = self._clock() - read_started
            if self._clock() > deadline or timing["server_seconds"] > 5.0:
                timing["server_policy_json"] = server.observed.get(
                    "native_policy_json", ""
                )
                global_failure = (
                    ObservationFact.INCONCLUSIVE,
                    "native_group_window_elapsed"
                    if self._clock() > deadline
                    else "native_group_read_late",
                )
                break
            if server.status is not ActionExecutionStatus.VERIFIED:
                global_failure = (
                    ObservationFact.CONTRADICTED
                    if server.observation is ObservationFact.CONTRADICTED
                    else ObservationFact.INCONCLUSIVE,
                    "native_server_policy:"
                    + (server.cause or server.observation.value),
                )
                break
            for other in inactive:
                if not isinstance(other, dict) or set(other) != {
                    "device_name",
                    "interface",
                }:
                    global_failure = (
                        ObservationFact.MALFORMED,
                        "native_inactive_shape",
                    )
                    break
                read_started = self._clock()
                with self._dhcp_sampling_read(deadline):
                    state, mac, reason = self._native_inactive_client_state(
                        other["device_name"], other["interface"]
                    )
                if self._clock() > deadline or self._clock() - read_started > 5.0:
                    global_failure = (
                        ObservationFact.INCONCLUSIVE,
                        "native_group_window_elapsed"
                        if self._clock() > deadline
                        else "native_group_read_late",
                    )
                    global_detail = other["device_name"]
                    break
                old_mac = inactive_macs.get(other["device_name"])
                # Only a fresh clear reading can show a changed MAC, and only
                # by a different 48-bit value, not another spelling. An
                # unknown reading carries no MAC, so it is unobserved even
                # when an earlier clear MAC is on record.
                if (
                    state == "clear"
                    and old_mac is not None
                    and _mac_identity(mac) != _mac_identity(old_mac)
                ):
                    state, reason = "contradicted", "mac_changed"
                if state != "clear":
                    changed = state == "contradicted"
                    global_failure = (
                        ObservationFact.CONTRADICTED
                        if changed
                        else ObservationFact.INCONCLUSIVE,
                        "native_inactive_client_changed"
                        if changed
                        else "native_inactive_client_unobserved",
                    )
                    global_detail = f"{other['device_name']}:{reason}"
                    break
                inactive_macs[other["device_name"]] = mac
            if global_failure:
                break
            # A named pool reads one row past its capacity, so a complete table
            # ends in a null or the measured throw; the native pool keeps its
            # recorded bound.
            read_started = self._clock()
            with self._dhcp_sampling_read(deadline):
                observation = self._native_group_snapshot(
                    expectation,
                    selected,
                    bound + 2,
                    physical,
                    fixed_competing,
                )
            timing["snapshot_seconds"] = self._clock() - read_started
            if observation.kind is not BridgeObservationKind.PAYLOAD:
                global_failure = (
                    self._transport_fact(observation),
                    "native_group_scan_unobserved",
                )
                break
            payload = observation.payload or {}
            history.append(
                {
                    "server_policy_json": server.observed.get("native_policy_json", ""),
                    "inactive_clients": dict(inactive_macs),
                    "lease_snapshot": _lease_snapshot_trace(
                        payload, history[0]["lease_snapshot"] if history else None
                    ),
                }
            )
            if (
                self._clock() > deadline
                or timing["snapshot_seconds"] > self._mail_timeout
            ):
                global_failure = (
                    ObservationFact.INCONCLUSIVE,
                    "native_group_window_elapsed"
                    if self._clock() > deadline
                    else "native_group_read_late",
                )
                break
            if (
                payload.get("error")
                or not all(
                    payload.get(key) is True
                    for key in ("server_found", "process_found", "pool_found")
                )
                or payload.get("pool_name") != physical
            ):
                global_failure = (
                    ObservationFact.INCONCLUSIVE,
                    "native_group_subject_unobserved",
                )
                break
            competing_rows = _competing_pool_rows(payload, physical, fixed_competing)
            if competing_rows is not None and fixed_competing is None:
                competing = [name for name in payload["inventory"] if name != physical]
            competing_complete = competing_rows is not None
            if not competing_complete:
                # Positive counterevidence survives an unread tail. It never
                # authorizes absence or serving: completeness still gates
                # every positive below, after local contradictions are saved.
                competing_rows = (
                    _competing_pool_rows(
                        payload, physical, fixed_competing, require_complete=False
                    )
                    or []
                )
            # Index counterevidence once per shared scan. An earlier local
            # failure cannot remove a readable client from these lookups.
            competing_macs = {
                identity
                for row in competing_rows
                if (identity := _mac_identity(row["macAddress"])) is not None
            }
            competing_addresses = {row["ipAddress"] for row in competing_rows}
            clients = payload.get("clients")
            rows = payload.get("rows")
            if (
                not isinstance(clients, list)
                or len(clients) != len(selected)
                or not isinstance(rows, list)
                or len(rows) > bound
                or payload.get("termination")
                not in {"bound", "null", "error", "end_throw"}
                or not isinstance(payload.get("scan_error"), str)
            ):
                global_failure = (ObservationFact.MALFORMED, "native_group_scan_shape")
                break
            if payload.get("termination") == "end_throw" or any(
                isinstance(item, dict) and item.get("termination") == "end_throw"
                for item in payload.get("competing") or []
            ):
                table_end_by_throw = True
            if any(
                not isinstance(row, dict)
                or set(row) != {"ipAddress", "macAddress", "leaseTime", "port"}
                or not all(
                    isinstance(row.get(key), str)
                    for key in ("ipAddress", "macAddress", "port")
                )
                or not _MAC_TEXT.fullmatch(row["macAddress"])
                or isinstance(row["leaseTime"], bool)
                or not isinstance(row["leaseTime"], (int, float))
                or not isfinite(float(row["leaseTime"]))
                for row in rows
            ):
                global_failure = (
                    ObservationFact.MALFORMED,
                    "native_group_lease_row_invalid",
                )
                break
            rows_by_address = _lease_rows_by_address(rows)
            readable: dict[str, dict] = {}
            for item, client in zip(selected, clients, strict=True):
                identifier = item["expectation_id"]
                if (
                    not isinstance(client, dict)
                    or client.get("expectation_id") != identifier
                    or client.get("device_name") != item["device_name"]
                    or client.get("interface") != item["interface"]
                    or client.get("found") is not True
                    or client.get("port_found") is not True
                    or not isinstance(client.get("error"), str)
                    or bool(client.get("error"))
                    or client.get("mode_type") != "boolean"
                    or not all(
                        isinstance(client.get(key), str) for key in ("ipv4", "netmask")
                    )
                ):
                    readings[identifier].append(
                        {"sample": sample, "reading": "unreadable"}
                    )
                    failures.setdefault(
                        identifier,
                        (
                            ObservationFact.INCONCLUSIVE,
                            "native_client_identity_unobserved",
                            sample,
                        ),
                    )
                    continue
                readable[identifier] = client
                if not isinstance(client.get("mac"), str):
                    # A malformed MAC names no identity and cannot join, but
                    # the independently successful IP read remains in the
                    # shared address census and raw snapshot.
                    failures.setdefault(
                        identifier,
                        (
                            ObservationFact.INCONCLUSIVE,
                            "native_client_identity_unobserved",
                            sample,
                        ),
                    )
            # Every authoritative reading takes part in the shared identity
            # checks, whatever that client's own sticky result already is. A
            # degraded address is that client's own policy failure; it names
            # no address another client could share or a row could record.
            addressed = {
                identifier: client
                for identifier, client in readable.items()
                if client["ipv4"] not in {"", "0.0.0.0"}
            }
            assigned = {
                identifier: client
                for identifier, client in addressed.items()
                if _is_ipv4_text(client["ipv4"])
            }
            owners: dict[str, set[str]] = {}
            for identifier, client in readable.items():
                mac = _mac_identity(client["mac"])
                if mac is not None:
                    owners.setdefault(mac, set()).add(identifier)
            joins: dict[str, str] = {}
            for identifier, client in assigned.items():
                interface = client["interface"]
                exact = 0
                join = ""
                for row in rows_by_address.get(client["ipv4"], ()):
                    if (
                        _same_mac(row["macAddress"], client["mac"])
                        and row["port"] == interface
                    ):
                        exact += 1
                    elif owners.get(_mac_identity(row["macAddress"]), set()) - {
                        identifier
                    }:
                        join = "selected_conflict"
                    elif not join:
                        join = "foreign"
                joins[identifier] = join or (
                    "exact" if exact == 1 else "multiple" if exact else "absent"
                )
            for identifier, client in readable.items():
                reading = {
                    "sample": sample,
                    "reading": "pending_apipa"
                    if client.get("mode") is True
                    and _mac_identity(client["mac"]) is not None
                    and is_dhcp_fallback_address(client["ipv4"], client["netmask"])
                    else "assigned"
                    if identifier in assigned
                    else "address_invalid"
                    if identifier in addressed
                    else "unassigned",
                    "mode": client["mode"],
                    "ipv4": client["ipv4"],
                    "mac": client["mac"],
                }
                if identifier in joins:
                    reading["join"] = joins[identifier]
                readings[identifier].append(reading)
                local = failures.get(identifier)
                if (
                    local is not None
                    and sample >= local[2]
                    and (
                        _mac_identity(client["mac"]) in competing_macs
                        or client["ipv4"] in competing_addresses
                    )
                ):
                    later_local_contradictions.setdefault(identifier, []).append(
                        {"sample": sample, "cause": "competing_pool_row"}
                    )
            for item in selected:
                identifier = item["expectation_id"]
                client = readable.get(identifier)
                if client is None or identifier in failures:
                    continue
                if client.get("mode") is not True:
                    failures[identifier] = (
                        ObservationFact.CONTRADICTED,
                        "native_client_mode_disabled",
                        sample,
                    )
                    continue
                if identifier not in addressed:
                    stable[identifier] = 0
                    continue
                if _mac_identity(
                    client["mac"]
                ) is not None and is_dhcp_fallback_address(
                    client["ipv4"], client["netmask"]
                ):
                    stable[identifier] = 0
                    if (
                        _mac_identity(client["mac"]) in competing_macs
                        or client["ipv4"] in competing_addresses
                    ):
                        failures[identifier] = (
                            ObservationFact.CONTRADICTED,
                            "competing_pool_row",
                            sample,
                        )
                    continue
                saw_address[identifier] = True
                try:
                    address = ip_address(client["ipv4"])
                except ValueError:
                    address = None
                if (
                    address is None
                    or address.version != 4
                    or client["netmask"] != expected.get("netmask")
                    or not _MAC_TEXT.fullmatch(client["mac"])
                    or address not in network
                    or not lease_start <= address <= lease_end
                    or _in_address_ranges(address, excluded)
                ):
                    failures[identifier] = (
                        ObservationFact.CONTRADICTED,
                        "native_client_outside_policy",
                        sample,
                    )
                    continue
                if (
                    _mac_identity(client["mac"]) in competing_macs
                    or client["ipv4"] in competing_addresses
                ):
                    failures[identifier] = (
                        ObservationFact.CONTRADICTED,
                        "competing_pool_row",
                        sample,
                    )
                    continue
                if joins[identifier] == "foreign":
                    failures[identifier] = (
                        ObservationFact.CONTRADICTED,
                        "foreign_lease_row",
                        sample,
                    )
                    continue
                if joins[identifier] != "exact":
                    # A selected-client conflict is decided globally below.
                    stable[identifier] = 0
                    continue
                identity = (client["ipv4"], client["netmask"], client["mac"])
                stable[identifier] = (
                    stable[identifier] + 1
                    if _same_client_identity(identities.get(identifier), identity)
                    else 1
                )
                identities[identifier] = identity
            conflict = _selected_identity_conflict(selected, readable, assigned, joins)
            if conflict is not None:
                global_failure = (ObservationFact.CONTRADICTED, conflict[0])
                global_detail = conflict[1]
                break
            if not competing_complete:
                global_failure = (
                    ObservationFact.INCONCLUSIVE,
                    "competing_pool_unobserved",
                )
                break
            if payload.get("termination") not in _TABLE_ENDS or payload.get(
                "scan_error"
            ):
                # Attribution in a named pool needs its whole table: an unread
                # tail could hold another selected client's row.
                global_failure = (
                    ObservationFact.INCONCLUSIVE,
                    "named_pool_scan_incomplete"
                    if named
                    else "native_pool_scan_incomplete",
                )
                break
            if all(
                identifier in failures or count >= 2
                for identifier, count in stable.items()
            ):
                break
        global_sample = sample if global_failure else 0
        # The applicator may have blocked an earlier selected expectation
        # before reaching this reader. The triggering row is guaranteed to
        # be returned and persisted; a positional first client is not.
        leader = expectation.id
        trace_json = json.dumps(history, sort_keys=True, separators=(",", ":"))
        results = {}
        for item in selected:
            identifier = item["expectation_id"]
            local = failures.get(identifier)
            failure = global_failure or (local[:2] if local else None)
            if failure:
                fact, cause = failure
            elif stable[identifier] >= 2:
                fact, cause = ObservationFact.OBSERVED, ""
            elif not saw_address[identifier]:
                fact, cause = (
                    ObservationFact.CONTRADICTED,
                    "native_client_unassigned_in_window",
                )
            else:
                fact, cause = (
                    ObservationFact.INCONCLUSIVE,
                    "native_lease_attribution_incomplete",
                )
            identity = identities.get(identifier, ("", "", ""))
            results[identifier] = self._observed(
                expectations[identifier],
                observation=fact,
                method="native_dhcp_group_state",
                cause=cause,
                claim_level="attributed_to_effective_server_pool"
                if fact is ObservationFact.OBSERVED
                else "",
                observed={
                    "client_ipv4": identity[0],
                    "client_netmask": identity[1],
                    "client_mac": identity[2],
                    "effective_pool_name": physical,
                    "requested_pool_name": str(expected.get("pool_name") or ""),
                    "competing_pools_json": json.dumps(competing),
                    "stable_samples": stable[identifier],
                    "samples": len(history),
                    "local_failure_cause": local[1] if local else "",
                    "local_failure_sample": local[2] if local else 0,
                    **(
                        {
                            "local_contradictions_json": json.dumps(
                                later_local_contradictions[identifier],
                                sort_keys=True,
                                separators=(",", ":"),
                            )
                        }
                        if identifier in later_local_contradictions
                        else {}
                    ),
                    "global_failure_sample": global_sample,
                    "global_failure_detail": global_detail,
                    "client_readings_json": json.dumps(
                        readings[identifier], sort_keys=True, separators=(",", ":")
                    ),
                    "group_trace_json": trace_json if identifier == leader else "",
                    "group_trace_ref": leader,
                    **(
                        {
                            "group_window_json": json.dumps(
                                window, sort_keys=True, separators=(",", ":")
                            )
                        }
                        if identifier == leader
                        else {}
                    ),
                },
                limitations=(
                    "autonomous_state_not_explicit_dhcpRun_causality",
                    "positive_row_does_not_establish_table_end",
                    *(
                        ("lease_table_end_by_out_of_range_throw",)
                        if table_end_by_throw
                        else ()
                    ),
                )
                if fact is ObservationFact.OBSERVED
                else (),
            )
        return results

    def _native_inactive_client_state(
        self, device_name: str, interface: str
    ) -> tuple[str, str, str]:
        """Read one exact inactive client without changing its DHCP state.

        Returns `(state, mac, reason)`. `state` is `clear`, `contradicted` or
        `unknown`; `mac` is set only for a fresh readable port; `reason` names
        why a reading is not clear, so an unobservable read is never reported
        as a change.
        """
        script = (
            f"var name={json.dumps(device_name)},want={json.dumps(interface)},"
            "d=ipc.network().getDevice(name),p=null;"
            "try{if(d){var n=d.getPortCount();"
            "if(typeof n==='number'&&n>=0&&n<=32){"
            "for(var i=0;i<n;i++){var q=d.getPortAt(i);"
            "if(q&&String(q.getName())===want){p=q;break;}}}}"
            "var mode=p?p.isDhcpClientOn():null;"
            "reportResult(JSON.stringify({device:name,interface:want,found:!!d,"
            "port_found:!!p,mode:mode,mode_type:typeof mode,"
            "ipv4:p?String(p.getIpAddress()):'',"
            "netmask:p?String(p.getSubnetMask()):'',"
            "mac:p?p.getMacAddress():'',error:''}));}"
            "catch(e){reportResult(JSON.stringify({device:name,interface:want,"
            "found:!!d,port_found:!!p,mode:null,mode_type:'error',"
            "ipv4:'',netmask:'',mac:'',error:'read_error'}));}"
        )
        observation = self._observe(script, 5.0)
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return (
                "unknown",
                "",
                "unobserved:" + self._transport_fact(observation).value,
            )
        payload = observation.payload or {}
        if (
            payload.get("device") != device_name
            or payload.get("interface") != interface
        ):
            return "unknown", "", "reading_invalid"
        if payload.get("found") is not True or payload.get("port_found") is not True:
            return "unknown", "", "subject_not_found"
        if payload.get("error"):
            return "unknown", "", "read_error"
        if (
            payload.get("mode_type") != "boolean"
            or not isinstance(payload.get("mode"), bool)
            or any(
                not isinstance(payload.get(key), str)
                for key in ("ipv4", "netmask", "mac", "error")
            )
            or not _MAC_TEXT.fullmatch(payload["mac"])
        ):
            return "unknown", "", "reading_invalid"
        if payload["mode"] is not False:
            return "contradicted", payload["mac"], "dhcp_mode_on"
        present = [
            value
            for value in (payload["ipv4"], payload["netmask"])
            if value not in {"", "0.0.0.0"}
        ]
        if not all(_is_ipv4_text(value) for value in present):
            return "unknown", "", "reading_invalid"
        if present:
            return "contradicted", payload["mac"], "address_present"
        return "clear", payload["mac"], ""

    def _verify_dhcp_lease_attributed(self, expectation):
        """Bound a positive intended-pool row without inventing scan completion."""
        expected = expectation.expected
        server = json.dumps(expectation.host_device_name)
        client = json.dumps(expectation.client_device_name)
        client_interface = json.dumps(str(expected.get("interface") or ""))
        server_interface = json.dumps(
            str(expected.get("server_interface") or expected.get("interface") or "")
        )
        physical_pool_name = str(
            expected.get("effective_pool_name") or expected.get("pool_name") or ""
        )
        pool_name = json.dumps(physical_pool_name)
        declared = expected.get("max_users")
        if isinstance(declared, bool) or not isinstance(declared, int) or declared <= 0:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_intended_pool_lease_scan",
                cause="lease_scan_bound_invalid",
            )
        bound = min(max(declared, 0), DHCP_LEASE_SCAN_LIMIT)
        bound_js = json.dumps(bound)
        reader = "__ec" if self._sanitizer.holds_values else "__er"
        helper = (
            _ERROR_CATEGORY_HELPER
            if self._sanitizer.holds_values
            else _ERROR_TEXT_HELPER
        )
        script = (
            helper
            + f"try{{var cd=ipc.network().getDevice({client});var want={client_interface};var cp=null;"
            "if(cd){for(var i=0;i<cd.getPortCount();i++){var c=cd.getPortAt(i);"
            "if(c&&typeof c.getName==='function'&&String(c.getName())===want){cp=c;break;}}}"
            f"var sd=ipc.network().getDevice({server});var sm=sd&&sd.getProcess('DhcpServerMain');"
            f"var sp=sm&&sm.getDhcpServerProcessByPortName({server_interface});"
            f"var pool=sp&&sp.getPool({pool_name});var rows=[];var repeated=false;"
            "var seen={};var scan_error='',termination='not_started';if(pool){"
            "termination='bound';for(var j=0;j<"
            + bound_js
            + ";j++){try{var r=pool.getLeaseAt(j);if(!r){termination='null';break;}"
            "var row={ipAddress:String(r.ipAddress),macAddress:String(r.macAddress),"
            "leaseTime:r.leaseTime,port:String(r.port)};var key=JSON.stringify(row);"
            "if(seen[key]){repeated=true;termination='repeat';break;}"
            "seen[key]=true;rows.push(row);"
            f"}}catch(e){{scan_error={reader}(e);termination='error';break;}}}}"
            "}reportResult(JSON.stringify({client_found:!!cd,port_found:!!cp,"
            "interface:want,ipv4:cp?String(cp.getIpAddress()):'',"
            "netmask:cp?String(cp.getSubnetMask()):'',mac:cp?cp.getMacAddress():'',"
            f"server_found:!!sd,process_found:!!sp,pool_found:!!pool,pool_name:pool?String(pool.getDhcpPoolName()):'',"
            "rows:rows,repeated:repeated,scan_error:scan_error,"
            f"scan_bound:{bound_js},rows_scanned:rows.length,termination:termination,error:''}}));}}catch(e){{"
            "reportResult(JSON.stringify({client_found:false,port_found:false,"
            f"interface:{client_interface},ipv4:'',netmask:'',mac:'',server_found:false,"
            f"process_found:false,pool_found:false,pool_name:'',rows:[],repeated:false,scan_error:'',scan_bound:{bound_js},rows_scanned:0,termination:'error',error:{reader}(e)}}));}}"
        )
        observation = self._observe(script, 5.0)
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(observation),
                method="dhcp_intended_pool_lease_scan",
                cause=observation.outcome.detail or observation.message,
            )
        payload = observation.payload or {}
        shape = _typed_payload(
            payload,
            {
                "client_found": bool,
                "port_found": bool,
                "interface": str,
                "ipv4": str,
                "netmask": str,
                "mac": str,
                "server_found": bool,
                "process_found": bool,
                "pool_found": bool,
                "pool_name": str,
                "repeated": bool,
                "scan_error": str,
                "termination": str,
                "error": str,
            },
        )
        rows = payload.get("rows")
        if (
            shape
            or isinstance(payload.get("scan_bound"), bool)
            or not isinstance(payload.get("scan_bound"), int)
            or isinstance(payload.get("rows_scanned"), bool)
            or not isinstance(payload.get("rows_scanned"), int)
            or not isinstance(rows, list)
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_intended_pool_lease_scan",
                cause=f"lease_scan_shape:{shape or 'rows'}",
            )
        if payload["error"]:
            return self._observed(
                expectation,
                observation=ObservationFact.ENGINE_ERROR,
                method="dhcp_intended_pool_lease_scan",
                cause=payload["error"],
            )
        termination = payload["termination"]
        scan_coherent = (
            payload["scan_bound"] == bound
            and payload["rows_scanned"] == len(rows)
            and len(rows) <= bound
            and termination in {"not_started", "null", "repeat", "error", "bound"}
            and payload["repeated"] is (termination == "repeat")
            and bool(payload["scan_error"]) is (termination == "error")
            and (termination != "bound" or len(rows) == bound)
        )
        if not scan_coherent:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_intended_pool_lease_scan",
                cause="lease_scan_metadata_incoherent",
            )
        allocation = _expected_dhcp_allocation(expected)
        if allocation is None:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_intended_pool_lease_scan",
                cause="dhcp_expected_allocation_invalid",
            )
        network, lease_start, lease_end, excluded_ranges = allocation
        if not (
            payload["client_found"]
            and payload["port_found"]
            and payload["server_found"]
            and payload["process_found"]
            and payload["pool_found"]
            and payload["interface"] == expected.get("interface")
            and payload["pool_name"] == physical_pool_name
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.SUBJECT_NOT_FOUND,
                method="dhcp_intended_pool_lease_scan",
                cause="lease_scan_subject_not_found",
            )
        try:
            client_address = ip_address(payload["ipv4"])
        except ValueError:
            client_address = None
        if (
            client_address is None
            or client_address.version != 4
            or client_address in {network.network_address, network.broadcast_address}
            or payload["netmask"] != expected.get("netmask")
            or not _MAC_TEXT.fullmatch(payload["mac"])
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method="dhcp_intended_pool_lease_scan",
                cause="lease_client_identity_invalid",
            )
        if _in_address_ranges(client_address, excluded_ranges):
            return self._observed(
                expectation,
                observation=ObservationFact.CONTRADICTED,
                method="dhcp_intended_pool_lease_scan",
                cause="address_excluded_from_allocation",
                observed={"ipv4": payload["ipv4"], "mac": payload["mac"]},
            )
        if not lease_start <= client_address <= lease_end:
            return self._observed(
                expectation,
                observation=ObservationFact.CONTRADICTED,
                method="dhcp_intended_pool_lease_scan",
                cause="address_outside_intended_allocation",
                observed={"ipv4": payload["ipv4"], "mac": payload["mac"]},
            )
        for row in rows:
            if (
                not isinstance(row, dict)
                or set(row) != {"ipAddress", "macAddress", "leaseTime", "port"}
                or not all(
                    isinstance(row[key], str)
                    for key in ("ipAddress", "macAddress", "port")
                )
                or isinstance(row["leaseTime"], bool)
                or not isinstance(row["leaseTime"], (int, float))
                or not isfinite(float(row["leaseTime"]))
            ):
                return self._observed(
                    expectation,
                    observation=ObservationFact.MALFORMED,
                    method="dhcp_intended_pool_lease_scan",
                    cause="lease_row_shape",
                )
            try:
                row_address = ip_address(row["ipAddress"])
            except ValueError:
                row_address = None
            if (
                row_address is None
                or row_address.version != 4
                or row_address in {network.network_address, network.broadcast_address}
                or not _MAC_TEXT.fullmatch(row["macAddress"])
                or not row["port"]
            ):
                return self._observed(
                    expectation,
                    observation=ObservationFact.MALFORMED,
                    method="dhcp_intended_pool_lease_scan",
                    cause="lease_row_identity_invalid",
                )
        same_ip = [row for row in rows if row["ipAddress"] == payload["ipv4"]]
        exact = [
            row
            for row in same_ip
            if _same_mac(row["macAddress"], payload["mac"])
            and row["port"] == expected.get("interface")
        ]
        conflicts = [
            row
            for row in same_ip
            if not _same_mac(row["macAddress"], payload["mac"])
            or row["port"] != expected.get("interface")
        ]
        truncated = declared > bound or termination == "bound"
        observed = {
            "interface": payload["interface"],
            "ipv4": payload["ipv4"],
            "netmask": payload["netmask"],
            "mac": payload["mac"],
            "rows_scanned": payload["rows_scanned"],
            "scan_limit": bound,
            "termination": termination,
            "truncated": truncated,
            "repeated": payload["repeated"],
            "matching_row_observed": bool(exact),
            "conflicting_same_ip_rows": len(conflicts),
        }
        limitations = ["lease_table_end_condition_unqualified"]
        if payload["scan_error"]:
            limitations.append("lease_scan_error")
        if payload["repeated"]:
            limitations.append("lease_row_repeated")
        if truncated:
            limitations.append("lease_scan_truncated")
        if conflicts:
            if exact:
                limitations.append("matching_row_also_observed")
            return self._observed(
                expectation,
                observation=ObservationFact.CONTRADICTED,
                method="dhcp_intended_pool_lease_scan",
                cause="foreign_lease_row",
                observed=observed,
                limitations=limitations,
            )
        if exact:
            return self._observed(
                expectation,
                observation=ObservationFact.OBSERVED,
                method="dhcp_intended_pool_lease_scan",
                claim_level="attributed_to_intended_server",
                observed=observed,
                limitations=(
                    "not_acquisition_in_this_run",
                    "not_sole_authority",
                    *limitations,
                ),
            )
        if payload["scan_error"]:
            return self._observed(
                expectation,
                observation=ObservationFact.ENGINE_ERROR,
                method="dhcp_intended_pool_lease_scan",
                cause=payload["scan_error"],
                observed=observed,
                limitations=limitations,
            )
        return self._observed(
            expectation,
            observation=ObservationFact.INCONCLUSIVE,
            method="dhcp_intended_pool_lease_scan",
            cause="lease_table_incomplete",
            observed=observed,
            limitations=limitations,
        )

    def _verify_direct(self, expectation):
        """Read the service's own getters back and compare typed values."""
        service_type = ServiceType(str(expectation.expected.get("service_type")))
        process = _PROCESS[service_type]
        host = json.dumps(expectation.host_device_name)
        lines = [
            f"var d=ipc.network().getDevice({host});var p=d&&d.getProcess({json.dumps(process)});",
            "var out={found:!!p,enabled:false};if(p){",
        ]
        if service_type in {ServiceType.HTTP, ServiceType.HTTPS}:
            lines.append(
                "out.enabled=null;try{out.enabled="
                + _web_listener_flag(service_type)
                + ";}catch(e){out.listener_error=true;}"
                "if(out.enabled===true){out.content=String(p.getPage('index.html'));}"
            )
        else:
            lines.append("out.enabled=!!p.isEnabled();")
        if service_type is ServiceType.DNS:
            records = str(expectation.expected.get("records_json") or "{}")
            lines.append(
                "out.records={};var wanted=JSON.parse(" + json.dumps(records) + ");"
                "for(var k in wanted){if(p.getARecordWithAddress(k,wanted[k])){"
                "out.records[k]=wanted[k];}}"
            )
        elif service_type is ServiceType.SMTP:
            # Existence per planned account, each in its own try: a getter
            # that throws leaves that account unread (null), never absent.
            accounts = str(expectation.expected.get("accounts_json") or "[]")
            lines.append(
                "out.domain=String(p.getServerDomainName());"
                'var es=d.getProcess("EmailServer");out.accounts={};'
                "var wanted=JSON.parse(" + json.dumps(accounts) + ");"
                "for(var i=0;i<wanted.length;i++){var n=wanted[i];"
                "try{var u=es.getEmailUser(n);out.accounts[n]=!!u&&String(u.getUser())===n;}"
                "catch(e){out.accounts[n]=null;}}"
            )
        lines.append("}reportResult(JSON.stringify(out));")
        observation = self._observe("".join(lines), 5.0)
        method = "structured_service_getters"
        claim = "direct_service_state"
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(observation),
                method=method,
                claim_level=claim,
                cause=observation.outcome.detail,
                message="The direct read-back did not deliver a correlated answer.",
            )

        payload = observation.payload or {}
        found = payload.get("found")
        enabled = payload.get("enabled")
        if not isinstance(found, bool) or not isinstance(enabled, bool):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause=(
                    "listener_read_failed"
                    if service_type in {ServiceType.HTTP, ServiceType.HTTPS}
                    and payload.get("listener_error") is True
                    else "typed_shape_missing"
                ),
                message="The direct read-back payload is not the typed shape.",
            )
        if not found:
            return self._observed(
                expectation,
                observation=ObservationFact.SUBJECT_NOT_FOUND,
                method=method,
                claim_level=claim,
                cause="process_not_found",
                message="The service process was not present on the device.",
            )

        matches = enabled
        if service_type is ServiceType.DNS:
            records = payload.get("records")
            if not isinstance(records, dict):
                return self._observed(
                    expectation,
                    observation=ObservationFact.MALFORMED,
                    method=method,
                    claim_level=claim,
                    cause="records_not_an_object",
                    message="The direct read-back payload is not the typed shape.",
                )
            wanted = json.loads(str(expectation.expected.get("records_json") or "{}"))
            matches = matches and records == wanted
        elif enabled and service_type in {ServiceType.HTTP, ServiceType.HTTPS}:
            content = payload.get("content")
            if not isinstance(content, str):
                return self._observed(
                    expectation,
                    observation=ObservationFact.MALFORMED,
                    method=method,
                    claim_level=claim,
                    cause="content_not_a_string",
                    message="The direct read-back payload is not the typed shape.",
                )
            marker = str(expectation.expected.get("marker") or "")
            matches = matches and (not marker or marker in content)
        elif service_type is ServiceType.SMTP:
            return self._smtp_state(expectation, payload, enabled, method, claim)
        return self._observed(
            expectation,
            observation=(
                ObservationFact.OBSERVED if matches else ObservationFact.CONTRADICTED
            ),
            method=method,
            claim_level=claim,
            observed={"enabled": enabled},
            message=(
                "Structured service state matched."
                if matches
                else "Structured service state differed."
            ),
        )

    def _smtp_state(self, expectation, payload, enabled, method, claim):
        """Judge the SMTP flag, domain and account existence together.

        Existence never proves a credential, so every row says so. An account
        whose getter threw is unread: the reading is inconclusive rather than
        a contradiction, because a getter failure is not an absent account.
        """
        domain = payload.get("domain")
        accounts = payload.get("accounts")
        limitations = ["credential_claim:unverified"]
        if not isinstance(domain, str) or not isinstance(accounts, dict):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause="typed_shape_missing",
                message="The direct read-back payload is not the typed shape.",
            )
        wanted = json.loads(str(expectation.expected.get("accounts_json") or "[]"))
        values = [accounts.get(name, "absent") for name in wanted]
        if any(value is not None and not isinstance(value, bool) for value in values):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause="account_shape",
                message="The account read-back is not the typed shape.",
            )
        if any(value is None for value in values):
            return self._observed(
                expectation,
                observation=ObservationFact.INCONCLUSIVE,
                method=method,
                claim_level=claim,
                cause="account_unreadable",
                limitations=limitations,
                message="An account could not be read, which is not an absence.",
            )
        matches = (
            enabled
            and domain == str(expectation.expected.get("domain_name") or "")
            and all(values)
        )
        return self._observed(
            expectation,
            observation=(
                ObservationFact.OBSERVED if matches else ObservationFact.CONTRADICTED
            ),
            method=method,
            claim_level=claim,
            observed={"enabled": enabled},
            limitations=limitations,
            message=(
                "Structured service state matched."
                if matches
                else "Structured service state differed."
            ),
        )

    def _verify_email_client(self, expectation):
        """Read one client's mail user back, every field except the password."""
        client = json.dumps(expectation.client_device_name)
        observation = self._observe(
            f"var d=ipc.network().getDevice({client});"
            'var p=d?d.getProcess("EmailClient"):null;var out={found:!!p};'
            "if(p){var u=p.getEmailUser();out.fields=[String(u.getName()),"
            "String(u.getUser()),String(u.getMailId()),String(u.getSmtpServer()),"
            "String(u.getPop3Server())];}reportResult(JSON.stringify(out));",
            5.0,
        )
        method = "structured_email_client_getters"
        claim = "direct_client_state"
        limitations = ["password_not_read"]
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(observation),
                method=method,
                claim_level=claim,
                cause=observation.outcome.detail,
                message="The client read-back did not deliver a correlated answer.",
            )
        payload = observation.payload or {}
        if payload.get("found") is not True:
            return self._observed(
                expectation,
                observation=(
                    ObservationFact.SUBJECT_NOT_FOUND
                    if payload.get("found") is False
                    else ObservationFact.MALFORMED
                ),
                method=method,
                claim_level=claim,
                cause="email_client_not_found",
                message="The client has no readable email process.",
            )
        fields = payload.get("fields")
        if not isinstance(fields, list) or not all(
            isinstance(item, str) for item in fields
        ):
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause="typed_shape_missing",
                message="The client read-back payload is not the typed shape.",
            )
        wanted = [
            str(expectation.expected.get(name) or "")
            for name in ("name", "user", "mail_id", "smtp_server", "pop3_server")
        ]
        matches = fields == wanted
        return self._observed(
            expectation,
            observation=(
                ObservationFact.OBSERVED if matches else ObservationFact.CONTRADICTED
            ),
            method=method,
            claim_level=claim,
            limitations=limitations,
            message=(
                "The client's mail fields matched."
                if matches
                else "The client's mail fields differed."
            ),
        )

    def _verify_smtp_delivered(self, expectation):
        """Scan the recipient's server mailbox for this pair's message, read-only.

        Presence and only presence: not the sender's `mailSent`, not a POP3
        retrieval, and never a change to the send row. The scan is bounded,
        newest first, and returns counts and flags -- another message's text
        never leaves the engine. Absence within the deadline is unknown, never
        a failure, and a truncated scan cannot prove absence at all.
        """
        method = "server_mailbox_scan"
        claim = "server_mailbox_presence"
        nonce = str(expectation.expected.get("nonce") or "")
        if not nonce:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause="message_nonce_unbound",
                message="The row carries no bound message nonce.",
            )
        host = json.dumps(expectation.host_device_name)
        user = json.dumps(str(expectation.expected.get("recipient_username") or ""))
        text = json.dumps(mail_message_text(nonce))
        sender = json.dumps(str(expectation.expected.get("sender_mail_id") or ""))
        recipient = json.dumps(str(expectation.expected.get("recipient_mail_id") or ""))
        script = (
            f"var d=ipc.network().getDevice({host});"
            'var es=d?d.getProcess("EmailServer"):null;'
            "var out={found_user:false,count:0,scanned:0,truncated:false,"
            "matches:0,mismatched:0};"
            f"if(es){{var u=es.getEmailUser({user});"
            f"if(u&&String(u.getUser())==={user}){{out.found_user=true;"
            "var ms=u.getMailBox().getMails();var n=ms?ms.length:0;out.count=n;"
            f"for(var i=n-1;i>=0&&out.scanned<{MAILBOX_SCAN_LIMIT};i--){{"
            f"var m=ms[i];out.scanned++;if(String(m.subject)==={text}){{"
            f"if(String(m.from)==={sender}&&String(m.rcpt)==={recipient}"
            f"&&String(m.content)==={text}){{out.matches++;}}"
            "else{out.mismatched++;}}}out.truncated=n>out.scanned;}}"
            "reportResult(JSON.stringify(out));"
        )
        spec = {
            "found_user": bool,
            "truncated": bool,
            "count": int,
            "scanned": int,
            "matches": int,
            "mismatched": int,
        }

        def admissible(item: BridgeObservation) -> dict | None:
            if item.kind is not BridgeObservationKind.PAYLOAD:
                return None
            payload = item.payload or {}
            for name, kind in spec.items():
                value = payload.get(name)
                if isinstance(value, bool) is not (kind is bool) or not isinstance(
                    value, kind
                ):
                    return None
            return payload

        def settled(item: BridgeObservation) -> bool:
            payload = admissible(item)
            if payload is None or mailbox_scan_incoherence(payload):
                # An answer whose counters contradict the scan is not an
                # answer. Ending the wait on one would let an unusable
                # payload stand where a real reading was still coming.
                return False
            return bool(
                not payload["found_user"] or payload["matches"] or payload["mismatched"]
            )

        observation = self._poll(
            lambda: self._observe(script, 3.0), settled, self._mail_timeout
        )
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(observation),
                method=method,
                claim_level=claim,
                cause=observation.outcome.detail,
                message="The mailbox scan did not deliver a correlated answer.",
            )
        payload = admissible(observation)
        if payload is None:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause="typed_shape_missing",
                message="The mailbox scan payload is not the typed shape.",
            )
        broken = mailbox_scan_incoherence(payload)
        if broken:
            # The fields are the right types and still describe a scan that
            # cannot have happened -- a match among zero examined messages,
            # say. Type-checking alone admitted that as presence.
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause=f"mailbox_scan_incoherent:{broken}",
                message="The mailbox scan counters contradict the scan itself.",
            )
        observed = {
            "scanned": payload["scanned"],
            "matches": payload["matches"],
            "truncated": payload["truncated"],
        }
        if not payload["found_user"]:
            return self._observed(
                expectation,
                observation=ObservationFact.SUBJECT_NOT_FOUND,
                method=method,
                claim_level=claim,
                cause="recipient_account_not_found",
                message="The recipient account was not present on the server.",
            )
        if payload["mismatched"]:
            return self._observed(
                expectation,
                observation=ObservationFact.CONTRADICTED,
                method=method,
                claim_level=claim,
                cause="nonce_message_fields_mismatch",
                observed=observed,
                limitations=list(_MAIL_DELIVERY_LIMITATIONS),
                message="A message carrying this pair's nonce has other fields.",
            )
        if payload["matches"]:
            count = payload["matches"]
            row = self._observed(
                expectation,
                observation=ObservationFact.OBSERVED,
                method=method,
                claim_level=claim,
                observed=observed,
                limitations=[
                    *_MAIL_DELIVERY_LIMITATIONS,
                    "supporting_evidence_only",
                    *([f"nonce_message_count:{count}"] if count > 1 else []),
                ],
                message="The pair's message is present in the recipient's mailbox.",
            )
            # The reading is an observation; the claim is not verification of
            # the mail service. VERIFIED would roll up into service usability
            # while the send's own outcome stays unobserved and no retrieval
            # exists, which is the false success R-EVT-05's fallback forbids
            # (the same shape as R-HTTPS-03's unattributable page).
            return row.model_copy(update={"status": ActionExecutionStatus.PARTIAL})
        return self._observed(
            expectation,
            observation=ObservationFact.INCONCLUSIVE,
            method=method,
            claim_level=claim,
            cause=(
                "mailbox_scan_truncated"
                if payload["truncated"]
                else "message_not_observed_within_deadline"
            ),
            observed=observed,
            limitations=list(_MAIL_DELIVERY_LIMITATIONS),
            message="The pair's message was not observed in the scanned mailbox.",
        )

    @staticmethod
    def _gated_event_row(expectation):
        """Report an event-dependent row that no observer may serve (R-EVT-05).

        Nothing is dispatched: no `registerEvent`, no `getMailIpc`. The row is
        a typed blocked result, never a success and never a failure.
        """
        return RuntimeServiceVerification(
            expectation_id=expectation.id,
            status=ActionExecutionStatus.UNOBSERVABLE,
            evidence_kind=expectation.evidence_kind,
            evidence_method="event_observation_not_admitted",
            fresh_evidence=False,
            observation=ObservationFact.NOT_ATTEMPTED,
            cause=_GATED_EVENT_CAUSE,
            message=(
                "Event-dependent verification is gated: no safe zero-event "
                "release is established, so no observer is registered."
            ),
        )

    def _verify_nslookup(
        self,
        expectation: ServiceVerificationExpectation,
    ) -> RuntimeServiceVerification:
        """Read one uniquely attributed PC lookup after the resolver prerequisite."""
        method = "typed_pc_nslookup"
        expected = expectation.expected
        pc = expectation.client_device_name
        error = invalid_lookup(expected)
        if error or not pc:
            return RuntimeServiceVerification(
                expectation_id=expectation.id,
                status=ActionExecutionStatus.FAILED,
                evidence_kind=expectation.evidence_kind,
                evidence_method=method,
                observation=ObservationFact.NOT_ATTEMPTED,
                cause=error or "missing_lookup_client",
                message="The planned name, client or address is invalid.",
            )
        hostname = str(expected["hostname"])
        facts = {"hostname": hostname, "client": pc, "command": "nslookup " + hostname}
        try:
            capture = capture_product_lookup(
                pc, hostname, self._dispatch_script, self._sleep
            )
        except Exception as exc:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                cause=f"lookup_start_error:{type(exc).__name__}",
                observed=facts,
            )
        facts["lookup_capture"] = sanitized_transcript(capture, self._sanitizer.redact)
        reason = lookup_refusal(capture)
        if reason:
            fact = (
                ObservationFact.INCONCLUSIVE
                if reason
                in {
                    "incomplete_window",
                    "empty_body",
                    "unexpected_output",
                    "missing_or_repeated_echo",
                    "unanchored_window",
                }
                else ObservationFact.SUBJECT_NOT_FOUND
                if reason
                in {
                    "nslookup_unavailable",
                    "terminal_not_started",
                    "unconfirmed_source",
                }
                else ObservationFact.MALFORMED
            )
        else:
            fresh = capture.polls[-1]["output"][len(capture.before) :]
            answer = assess_answer(
                "\n".join(fresh.rstrip().splitlines()[1:-1]), expected
            )
            fact, reason = answer.fact, answer.reason
            facts.update(address=answer.address, server_address=answer.server_address)
        facts["lookup_result"] = reason
        return self._observed(
            expectation,
            observation=fact,
            method=method,
            cause=reason,
            claim_level="independent_client_observation",
            observed=facts,
            message=f"Native PC nslookup result: {reason}.",
        )

    def _verify_dns(self, expectation):
        """Type one `ping <hostname>` and read only the window it opened."""
        negative = expectation.kind is ServiceVerificationKind.DNS_NEGATIVE_CONTROL
        method = (
            "typed_pc_ping_hostname_negative_control"
            if negative
            else "typed_pc_ping_hostname_fresh_output"
        )
        claim = "independent_client_observation"
        hostname = str(expectation.expected.get("hostname") or "")
        if not _HOSTNAME.fullmatch(hostname):
            # An admission error, not an observation: nothing was attempted,
            # and the baseline definite failure is preserved.
            return RuntimeServiceVerification(
                expectation_id=expectation.id,
                status=ActionExecutionStatus.FAILED,
                evidence_kind=expectation.evidence_kind,
                evidence_method="typed_client_operation",
                fresh_evidence=False,
                observation=ObservationFact.NOT_ATTEMPTED,
                cause="invalid_hostname",
                claim_level=claim,
                message="DNS verification hostname is invalid.",
            )
        expected = ""
        if not negative:
            # The positive expectation is compared to a parsed address, so an
            # expectation that is not an address cannot be compared at all.
            # The substring test hid this: an empty expected address was
            # contained in every window and passed (R3b).
            try:
                expected = str(
                    ip_address(str(expectation.expected.get("address") or ""))
                )
            except ValueError:
                return RuntimeServiceVerification(
                    expectation_id=expectation.id,
                    status=ActionExecutionStatus.FAILED,
                    evidence_kind=expectation.evidence_kind,
                    evidence_method="typed_client_operation",
                    fresh_evidence=False,
                    observation=ObservationFact.NOT_ATTEMPTED,
                    cause="invalid_expected_address",
                    claim_level=claim,
                    message="DNS verification expected address is invalid.",
                )
        client = json.dumps(expectation.client_device_name)
        command = "ping " + hostname
        command_json = json.dumps(command)
        start = self._observe(
            f"var d=ipc.network().getDevice({client});"
            "var cp=d&&typeof d.getCommandPrompt==='function'?d.getCommandPrompt():null;"
            "var before=cp&&typeof cp.getOutput==='function'?String(cp.getOutput()):'';"
            + PAGER_GUARD_JS
            +
            # Misma frontera que el resto: tipear sobre un pager activo se come
            # el primer caracter del comando.
            "var started=false;var blocked=false;"
            "if(__pager){blocked=true;}"
            "else if(cp&&typeof cp.enterCommand==='function'){"
            f"cp.enterCommand({command_json});started=true;}}"
            "reportResult(JSON.stringify({started:started,blocked:blocked,before:before}));",
            5.0,
        )
        if start.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(start),
                method=method,
                claim_level=claim,
                cause=start.outcome.detail,
                message="The typed DNS ping did not deliver a correlated answer.",
            )
        payload = start.payload or {}
        shape = _typed_payload(
            payload,
            {"started": bool, "blocked": bool, "before": str},
        )
        if shape:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause=f"start_shape:{shape}",
                message="The typed DNS ping start payload is not the typed shape.",
            )
        if payload["blocked"]:
            return self._observed(
                expectation,
                observation=ObservationFact.INCONCLUSIVE,
                method=method,
                claim_level=claim,
                cause="pager_active",
                message="Typed DNS ping was refused: the terminal pager was active.",
            )
        if not payload["started"]:
            return self._observed(
                expectation,
                observation=ObservationFact.INCONCLUSIVE,
                method=method,
                claim_level=claim,
                cause="command_not_started",
                message="Typed DNS ping did not start.",
            )
        before = payload["before"]

        def inspect():
            return self._observe(
                f"var d=ipc.network().getDevice({client});"
                "var cp=d&&typeof d.getCommandPrompt==='function'?d.getCommandPrompt():null;"
                "reportResult(JSON.stringify({found:!!cp,output:cp?String(cp.getOutput()):''}));",
                3.0,
            )

        def complete(item: BridgeObservation) -> bool:
            """Whether this reading already carries a terminal window."""
            if item.kind is not BridgeObservationKind.PAYLOAD:
                return False
            reading = _text_reading(
                item.payload or {}, "output", "command_prompt_absent"
            )
            if not reading.admissible:
                return False
            return self._dns_window_complete(
                self._fresh_command_window(before, reading.content, command)
            )

        observed = self._poll(inspect, complete, self._dns_timeout)
        if observed.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(observed),
                method=method,
                claim_level=claim,
                cause=observed.outcome.detail,
                message="The DNS command window could not be read.",
            )
        reading = _text_reading(
            observed.payload or {}, "output", "command_prompt_absent"
        )
        if not reading.admissible:
            return self._observed(
                expectation,
                observation=reading.fact,
                method=method,
                claim_level=claim,
                cause=reading.cause,
                message="The DNS command window read did not observe its subject.",
            )
        window = self._fresh_command_window(before, reading.content, command)
        if not self._dns_window_complete(window):
            # Nothing terminal arrived in this command's own window. An
            # incomplete window decides neither direction.
            return self._observed(
                expectation,
                observation=ObservationFact.INCONCLUSIVE,
                method=method,
                claim_level=claim,
                cause="incomplete_window",
                message="The DNS command window was still incomplete at the deadline.",
                observed={"incomplete_window": window[-400:]},
            )
        # The window is read once, before either expectation is applied, so
        # the admissibility policy cannot differ between the two directions.
        reading = _dns_window_reading(window)
        if reading.kind is DnsWindowKind.AMBIGUOUS:
            return self._observed(
                expectation,
                observation=ObservationFact.INCONCLUSIVE,
                method=method,
                claim_level=claim,
                cause=reading.reason,
                message="The DNS command window is not a readable observation.",
            )
        if reading.kind is DnsWindowKind.NOT_FOUND:
            return self._observed(
                expectation,
                observation=(
                    ObservationFact.OBSERVED
                    if negative
                    else ObservationFact.CONTRADICTED
                ),
                method=method,
                claim_level=claim,
                cause="" if negative else "host_not_found",
                observed={"hostname": hostname, "resolved": False} if negative else {},
                message=(
                    "DNS negative control did not resolve."
                    if negative
                    else "Fresh DNS command output contradicted the expectation."
                ),
            )
        matched = not negative and reading.address == expected
        return self._observed(
            expectation,
            observation=(
                ObservationFact.OBSERVED if matched else ObservationFact.CONTRADICTED
            ),
            method=method,
            claim_level=claim,
            observed={"hostname": hostname, "address": reading.address},
            message=(
                "DNS resolved expected address."
                if matched
                else "Fresh DNS command output contradicted the expectation."
            ),
        )

    def _verify_client_binding(self, expectation):
        """Read one client's configured gateway or resolver back, fresh.

        `HostIp.getDefaultGateway()` and `DnsClient.getServerIp()` are the
        documented getters (IpcAPI reference bundled with the install). They
        are only documented until a LIVE record measures them on the build, so
        a missing process or getter is UNOBSERVABLE, never a pass. A value is
        compared as a parsed address; any other value, including the unset
        `0.0.0.0`, is fresh contradicting evidence. The read creates nothing.
        """
        process, getter, field = _CLIENT_BINDING_READERS[expectation.kind]
        method = f"typed_client_getter:{process}.{getter}"
        claim = "client_configuration_readback"
        try:
            expected = str(ip_address(str(expectation.expected.get(field) or "")))
        except ValueError:
            return RuntimeServiceVerification(
                expectation_id=expectation.id,
                status=ActionExecutionStatus.FAILED,
                evidence_kind=expectation.evidence_kind,
                evidence_method=method,
                fresh_evidence=False,
                observation=ObservationFact.NOT_ATTEMPTED,
                cause="invalid_expected_address",
                claim_level=claim,
                message="The planned client binding is not an address.",
            )
        client = json.dumps(expectation.client_device_name)
        process_name = json.dumps(process)
        getter_name = json.dumps(getter)
        observation = self._observe(
            f"var d=ipc.network().getDevice({client});"
            "var p=d&&typeof d.getProcess==='function'?"
            f"d.getProcess({process_name}):null;"
            f"var api=!!(p&&typeof p[{getter_name}]==='function');"
            f"var v=api?String(p[{getter_name}]()):'';"
            "reportResult(JSON.stringify({found:!!d,process:!!p,api:api,value:v}));",
            3.0,
        )
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            return self._observed(
                expectation,
                observation=self._transport_fact(observation),
                method=method,
                claim_level=claim,
                cause=observation.outcome.detail,
                message="The client binding read did not deliver an answer.",
            )
        payload = observation.payload or {}
        shape = _typed_payload(
            payload, {"found": bool, "process": bool, "api": bool, "value": str}
        )
        if shape:
            return self._observed(
                expectation,
                observation=ObservationFact.MALFORMED,
                method=method,
                claim_level=claim,
                cause=f"shape:{shape}",
                message="The client binding payload is not the typed shape.",
            )
        if not payload["found"]:
            return self._observed(
                expectation,
                observation=ObservationFact.SUBJECT_NOT_FOUND,
                method=method,
                claim_level=claim,
                cause="client_not_found",
                message="The client device was not found.",
            )
        if not payload["process"] or not payload["api"]:
            return self._observed(
                expectation,
                observation=ObservationFact.SUBJECT_NOT_FOUND,
                method=method,
                claim_level=claim,
                cause=(
                    f"process_unavailable:{process}"
                    if not payload["process"]
                    else f"getter_unavailable:{process}.{getter}"
                ),
                message="The documented getter is not available on this client.",
            )
        value = payload["value"].strip()
        try:
            observed_value = str(ip_address(value))
        except ValueError:
            observed_value = ""
        matched = observed_value == expected
        return self._observed(
            expectation,
            observation=(
                ObservationFact.OBSERVED if matched else ObservationFact.CONTRADICTED
            ),
            method=method,
            claim_level=claim,
            cause="" if matched else f"{field}_differs",
            observed={field: value},
            message=(
                "The client's configured binding matches the plan."
                if matched
                else "The client's configured binding differs from the plan."
            ),
        )

    @staticmethod
    def _fresh_command_window(before: str, after: str, command: str) -> str:
        """Return only the output this command added to the terminal."""
        if after.startswith(before) and len(after) > len(before):
            return after[len(before) :]
        index = after.casefold().rfind(command.casefold())
        return after[index:] if index >= 0 and after[index:] != before[index:] else ""

    @staticmethod
    def _dns_window_complete(window: str) -> bool:
        """Whether the window already carries a terminal line to read.

        Completeness is a property of the OUTPUT, not of the expectation. The
        positive case used to require the expected address as a substring
        before it would stop polling, so a complete window that resolved a
        DIFFERENT address never satisfied the predicate and was then read at
        the deadline as an incomplete window instead of as the fresh
        contradiction it is (R3b).
        """
        if not window:
            return False
        return bool(_NOT_FOUND.search(window) or "packets: sent" in window.casefold())

    def _verify_http(self, expectation):
        """Fetch with an owned client and finalize that client on every exit.

        The reader and the finalization are deliberately separate paths. The
        fetch decides one primary fact and records in the lease what it may
        own; this method then releases that ownership exactly once, whatever
        the fetch returned or raised, and attaches the cleanup outcome
        without touching the primary fact. Before that split, five of the
        reader's exits released nothing at all -- a start that delivered no
        correlated answer returned immediately, and an exception anywhere in
        the polling escaped to `verify` -- so a client that had already been
        created stayed alive and untracked (R1).
        """
        scheme = str(expectation.expected.get("scheme") or "http").casefold()
        claim = "independent_client_observation"
        opted_in = (
            expectation.kind is ServiceVerificationKind.HTTPS_BY_HOSTNAME
            or expectation.expected.get("verify_by_name") is True
        )
        if opted_in:
            by_name = expectation.kind in {
                ServiceVerificationKind.HTTP_BY_HOSTNAME,
                ServiceVerificationKind.HTTPS_BY_HOSTNAME,
            }
            secure = expectation.kind in {
                ServiceVerificationKind.HTTPS_FETCH,
                ServiceVerificationKind.HTTPS_BY_HOSTNAME,
            }
            marker = expectation.expected.get("marker")
            hostname = expectation.expected.get("hostname")
            if (
                expectation.expected.get("scheme") != ("https" if secure else "http")
                or not isinstance(marker, str)
                or not marker.strip()
                or (
                    by_name
                    and (
                        not isinstance(hostname, str)
                        or not _HOSTNAME.fullmatch(hostname)
                    )
                )
                or (
                    not by_name
                    and (hostname or not expectation.expected.get("address"))
                )
            ):
                return RuntimeServiceVerification(
                    expectation_id=expectation.id,
                    status=ActionExecutionStatus.FAILED,
                    evidence_kind=expectation.evidence_kind,
                    evidence_method="typed_client_operation",
                    observation=ObservationFact.NOT_ATTEMPTED,
                    cause="invalid_web_request",
                    claim_level=claim,
                    message="The opt-in web request needs a matching scheme, target and marker.",
                )
        if scheme not in {"http", "https"}:
            # An admission error: nothing is dispatched, so nothing is owned.
            return RuntimeServiceVerification(
                expectation_id=expectation.id,
                status=ActionExecutionStatus.FAILED,
                evidence_kind=expectation.evidence_kind,
                evidence_method="typed_client_operation",
                fresh_evidence=False,
                observation=ObservationFact.NOT_ATTEMPTED,
                cause="scheme_not_registered",
                claim_level=claim,
                message="Web verification scheme is not registered.",
            )
        lease = ClientLease()
        try:
            try:
                row = self._web_fetch(expectation, scheme, lease)
            except Exception as error:
                # Caught HERE, not in `verify`: a reader that raised observed
                # nothing, and the client it may already own still has to be
                # released before this row leaves the reader.
                row = self._observed(
                    expectation,
                    observation=ObservationFact.INCONCLUSIVE,
                    method=f"{scheme}_client_fresh_content",
                    claim_level=claim,
                    cause=f"exception:{type(error).__name__}",
                    message="The web reader raised before completing its observation.",
                )
            if (
                lease.request_started
                and row.observed.get("request_started") is not True
            ):
                row = row.model_copy(
                    update={"observed": {**row.observed, "request_started": True}}
                )
            row = self._with_release(row, self._finalize_client(expectation, lease))
            if (
                opted_in
                and row.status is ActionExecutionStatus.VERIFIED
                and row.observed.get("released") != _RELEASE_RELEASED
            ):
                return row.model_copy(
                    update={
                        "status": ActionExecutionStatus.UNKNOWN,
                        "fresh_evidence": False,
                        "observation": ObservationFact.INCONCLUSIVE,
                        "cause": "client_release_unverified",
                        "message": "The page matched, but client release was not confirmed.",
                    }
                )
            return row
        except Exception:
            raise
        except BaseException:
            # An interruption (KeyboardInterrupt, SystemExit) is not an
            # observation and is never absorbed. The owned client still gets
            # its one bounded release, unless the interruption hit that very
            # release, and then the interruption continues outward.
            if not lease.finalization_started:
                self._finalize_client(expectation, lease)
            raise

    def _web_fetch(self, expectation, scheme: str, lease: ClientLease):
        """Observe one web fetch, recording ownership in `lease` as it moves.

        Every stage validates the shape it is about to read before it reads
        it. `started` must be an actual boolean, page text must be actual
        text, and the inspection's own `found` flag decides whether there is
        a page at all: coercing those made `{"found": false, "content":
        {"unexpected": "AUDIT_MARKER"}}` a matching page (R3a).
        """
        marker = str(expectation.expected.get("marker") or "")
        target = str(
            expectation.expected.get("hostname")
            or expectation.expected.get("address")
            or ""
        )
        claim = "independent_client_observation"
        method = f"{scheme}_client_fresh_content"
        secure = scheme == "https"
        client = json.dumps(expectation.client_device_name)
        path = "/"
        selected_url = scheme + "://" + target + path
        url = json.dumps(selected_url)
        timeline: list[RuntimeObservationStep] = []
        # The URL and path are INPUTS this reader selected. No documented
        # getter returns the URL a client is requesting, so they are recorded
        # as what was asked for and never as a read-back.
        request_inputs: dict[str, str | int | bool] = {
            "selected_url": selected_url,
            "selected_path": path,
            "selected_url_is_input": True,
            "scheme": scheme,
        }
        started_at = self._clock()
        start_builder = (
            self._background_https_start if secure else self._background_http_start
        )
        start_js = (
            f"var d=ipc.network().getDevice({client});"
            + start_builder(expectation.id, url)
            + "var before=content_before;"
            "reportResult(JSON.stringify({started:started,go_result:go_result,"
            "go_result_type:go_result_type,content_before:before,"
            "https_mode:https_mode,https_mode_type:https_mode_type,"
            "owner_device:owner_device,owner_read:owner_read,owned:owned}));"
        )
        # Set BEFORE the dispatch: from here on the script may have created
        # and tracked a client whatever the channel reports back, so the
        # finalization must look rather than assume.
        lease.state = ClientOwnership.UNKNOWN

        def exit_row(**kwargs) -> RuntimeServiceVerification:
            """Leave the fetch carrying its inputs and its whole timeline."""
            merged: dict[str, str | int | bool] = dict(request_inputs)
            merged.update(kwargs.pop("observed", None) or {})
            return self._observed(
                expectation,
                method=method,
                claim_level=claim,
                observed=merged,
                trace=tuple(timeline),
                **kwargs,
            )

        start = self._observe(start_js, 5.0)
        timeline.append(self._web_step(len(timeline), "start", start, started_at))
        if start.kind is not BridgeObservationKind.PAYLOAD:
            return exit_row(
                observation=self._transport_fact(start),
                cause=start.outcome.detail,
                message="The client request did not deliver a correlated answer.",
            )
        payload = start.payload or {}
        request_inputs.update(_client_identity_facts(payload))
        owned = payload.get("owned")
        if not isinstance(owned, bool):
            return exit_row(
                observation=ObservationFact.MALFORMED,
                cause=f"start_shape:{_typed_payload(payload, {'owned': bool})}",
                message="The start payload did not report client ownership.",
            )
        # A reported client settles the lease at once. A DENIED client does
        # not: absence is the only answer that lets the finalization skip its
        # one bounded attempt, so it is granted below and only from a payload
        # that is coherent about it. Until then the obligation stands (V1).
        lease.state = ClientOwnership.OWNED if owned else ClientOwnership.UNKNOWN
        shape = _typed_payload(payload, {"content_before": str, "started": bool})
        if shape:
            return exit_row(
                observation=ObservationFact.MALFORMED,
                cause=f"start_shape:{shape}",
                message="The start payload is not the typed shape.",
            )
        if not owned:
            contradiction = _no_client_contradiction(payload)
            if contradiction:
                return exit_row(
                    observation=ObservationFact.MALFORMED,
                    cause=f"start_inconsistent:{contradiction}",
                    message=(
                        "The start payload denied a client it also reported "
                        "working with."
                    ),
                )
            # No client exists, so nothing about the server was observed and
            # there is no page to attribute anything to.
            lease.state = ClientOwnership.ABSENT
            return exit_row(
                observation=ObservationFact.SUBJECT_NOT_FOUND,
                cause="client_not_created",
                message="The device did not provide a background HTTP client.",
            )
        # A guarded getter that raised is an engine error about that member,
        # named. Before the guards existed the same throw escaped to the outer
        # wrapper and arrived as one undifferentiated engine error.
        if payload.get("https_mode_type") == "threw":
            return exit_row(
                observation=ObservationFact.ENGINE_ERROR,
                cause="client_mode_reader_threw",
                message="Reading the client mode raised inside Packet Tracer.",
            )
        if payload.get("go_result_type") == "threw":
            return exit_row(
                observation=ObservationFact.ENGINE_ERROR,
                cause="client_go_threw",
                message="Starting the client request raised inside Packet Tracer.",
            )
        owner_device = str(payload.get("owner_device") or "")
        if payload.get("owner_read") is not True or not owner_device:
            return exit_row(
                observation=ObservationFact.NOT_OBSERVED,
                cause="client_owner_not_observed",
                message="The owned client did not report its owner device.",
            )
        if owner_device != expectation.client_device_name:
            return exit_row(
                observation=ObservationFact.CONTRADICTED,
                cause=f"client_owner_mismatch:{owner_device}",
                message="The owned client belongs to a different device.",
            )
        mode = payload.get("https_mode")
        if not isinstance(mode, bool):
            # Absent is neither HTTP nor HTTPS: both modes use this reader, so
            # nothing about the selected request mode was observed.
            return exit_row(
                observation=ObservationFact.MALFORMED,
                cause=f"{scheme}_mode_absent",
                message="The start payload did not report the client mode.",
            )
        if mode is not secure:
            return exit_row(
                observation=ObservationFact.CONTRADICTED,
                cause=f"{scheme}_mode_not_confirmed",
                message=f"The client did not confirm {scheme.upper()} mode.",
            )
        before = payload["content_before"]
        go_type = payload.get("go_result_type")
        if go_type != "boolean":
            # The engine answered `go()` with something that is not a boolean.
            # Coercing it would have produced "the client did not start the
            # request", which is a claim about the client, not an observation.
            return exit_row(
                observation=ObservationFact.MALFORMED,
                cause=f"go_result_not_boolean:{go_type or 'absent'}",
                message="The client reported a non-boolean result for go().",
            )
        go_result = payload.get("go_result")
        if not isinstance(go_result, bool):
            return exit_row(
                observation=ObservationFact.MALFORMED,
                cause="go_result_value_not_boolean",
                message="The client omitted the native boolean result of go().",
            )
        if payload["started"] is not go_result:
            return exit_row(
                observation=ObservationFact.MALFORMED,
                cause="go_result_inconsistent",
                message="The strict start projection contradicted the native result.",
            )
        if not go_result:
            return exit_row(
                observation=ObservationFact.INCONCLUSIVE,
                cause="client_go_false",
                message="The client did not start the request.",
            )
        # Every start fact is now validated: the owned client of this exact
        # device, in the requested mode, returned a native boolean true from
        # go() consistent with the strict projection. Only this fact, never the
        # raw `go_result`, tells the applicator the request left (SP1-03).
        request_inputs["request_started"] = True
        lease.request_started = True
        if marker and marker in before:
            return exit_row(
                observation=ObservationFact.INCONCLUSIVE,
                cause="marker_present_before_request",
                message=(
                    "The expected marker already existed before this request, so "
                    "no content can be attributed to it."
                ),
            )

        def inspect():
            return self._observe(self._background_http_inspect(expectation.id), 3.0)

        def fresh(item: BridgeObservation) -> bool:
            """Whether this reading is an admissible, fresh, matching page."""
            if item.kind is not BridgeObservationKind.PAYLOAD:
                return False
            reading = _text_reading(
                item.payload or {}, "content", "owned_client_absent"
            )
            return bool(
                reading.admissible
                and reading.content
                and reading.content != before
                and (not marker or marker in reading.content)
            )

        def record(label: str, item: BridgeObservation) -> BridgeObservation:
            timeline.append(
                self._web_step(
                    len(timeline),
                    label,
                    item,
                    started_at,
                    before=before,
                    marker=marker,
                )
            )
            return item

        if self._web_schedule is None:
            observed = self._poll(
                lambda: record("inspect", inspect()), fresh, self._http_timeout
            )
        else:
            observed = self._scheduled_inspect(
                inspect, fresh, record, started_at, timeline
            )
        late: BridgeObservation | None = None
        if self._web_late_read is not None:
            # One counted read, after the window, before the release. It
            # dispatches no `go` and retries nothing: whatever it finds is
            # late evidence about this request, never success inside the
            # earlier window.
            remaining = started_at + self._web_late_read - self._clock()
            if remaining > 0:
                self._sleep(remaining)
            late = record("late_control", inspect())
        if observed is None:
            return exit_row(
                observation=ObservationFact.INCONCLUSIVE,
                cause="inspection_schedule_elapsed_without_read",
                message="Every scheduled inspection slot elapsed before a read.",
                limitations=(
                    ["late_content_observed_after_deadline"]
                    if late is not None and fresh(late)
                    else []
                ),
            )
        if observed.kind is not BridgeObservationKind.PAYLOAD:
            return exit_row(
                observation=self._transport_fact(observed),
                cause=observed.outcome.detail,
                message="The client page content could not be read.",
            )
        reading = _text_reading(
            observed.payload or {}, "content", "owned_client_absent"
        )
        if not reading.admissible:
            return exit_row(
                observation=reading.fact,
                cause=reading.cause,
                message="The client page read did not observe its subject.",
            )
        content = reading.content
        if not content or content == before:
            return exit_row(
                observation=ObservationFact.INCONCLUSIVE,
                cause="no_response_within_deadline",
                message="No content change was observed before the deadline.",
                limitations=(
                    ["late_content_observed_after_deadline"]
                    if late is not None and fresh(late)
                    else []
                ),
            )
        if marker and marker not in content:
            return exit_row(
                observation=ObservationFact.CONTRADICTED,
                message=f"Fresh {scheme.upper()} content contradicted the expectation.",
            )
        row = exit_row(
            observation=ObservationFact.OBSERVED,
            observed={
                "marker": marker,
                "target": target,
                "scheme": scheme,
            },
            message=f"Fresh {scheme.upper()} content matched the expectation.",
            limitations=["no_https_marker"] if secure and not marker else [],
        )
        if secure and not marker:
            # The content changed and the client reported HTTPS mode, but with
            # no marker nothing ties the page to the HTTPS listener rather than
            # to any other reachable page. The observation stands; the claim
            # does not (R-HTTPS-03).
            return row.model_copy(
                update={
                    "status": ActionExecutionStatus.PARTIAL,
                    "message": (
                        "Fresh HTTPS content was observed, but with no marker it "
                        "cannot be attributed to the HTTPS listener."
                    ),
                },
            )
        return row

    @staticmethod
    def _background_http_start(expectation_id: str, url_json: str) -> str:
        """Create one owned client, track it at once, and start the request.

        The tracking assignment is the FIRST thing after `createClient()`,
        before the initial page read and before `go()`. It used to happen
        only after `go()` returned true, so any throw in between -- and a
        `go()` that returned false -- left a live client that no slot named.
        A later release then found no slot and reported success while the
        client was still there, which is the ownership hole R1 names. The
        stale slot is dropped only once the previous client has actually been
        deleted, so a client that could not be deleted stays named by its
        slot instead of being forgotten.
        """
        key = json.dumps(expectation_id)
        return (
            'var m=d&&d.getProcess("HttpBackgroundClientManager");'
            "this.__mcpE6HttpClients=this.__mcpE6HttpClients||{};"
            f"var old=this.__mcpE6HttpClients[{key}];"
            "if(old&&old.manager&&old.client){old.manager.deleteClient(old.client);}"
            f"delete this.__mcpE6HttpClients[{key}];"
            "var p=m&&m.createClient();"
            f"if(m&&p){{this.__mcpE6HttpClients[{key}]={{manager:m,client:p}};}}"
            "var owned=!!(m&&p);"
            "var content_before=p?String(p.getLastPageContent()):'';"
            + _CLIENT_IDENTITY_JS
            + _CLIENT_GO_JS.replace("__URL__", url_json)
        )

    @staticmethod
    def _background_https_start(expectation_id: str, url_json: str) -> str:
        """Start the request as HTTP does, plus the affirmative mode write.

        `HttpClient::setHttps(bool)` and `isHttps()` are documented members
        inherited by `HttpBackgroundClient` (`[CISCO]`
        `help/default/IpcAPI/class_http_client.html`). Setting the mode before
        `go()` is what distinguishes this start from the HTTP one; reading it
        back is shared with HTTP, because "this client was in HTTP mode" needs
        the same observation and used to be left unread.
        """
        key = json.dumps(expectation_id)
        return (
            'var m=d&&d.getProcess("HttpBackgroundClientManager");'
            "this.__mcpE6HttpClients=this.__mcpE6HttpClients||{};"
            f"var old=this.__mcpE6HttpClients[{key}];"
            "if(old&&old.manager&&old.client){old.manager.deleteClient(old.client);}"
            f"delete this.__mcpE6HttpClients[{key}];"
            "var p=m&&m.createClient();"
            f"if(m&&p){{this.__mcpE6HttpClients[{key}]={{manager:m,client:p}};}}"
            "var owned=!!(m&&p);"
            "var content_before=p?String(p.getLastPageContent()):'';"
            "if(p){p.setHttps(true);}"
            + _CLIENT_IDENTITY_JS
            + _CLIENT_GO_JS.replace("__URL__", url_json)
        )

    @staticmethod
    def _background_http_inspect(expectation_id: str) -> str:
        """Read the page content of the client owned by this expectation."""
        key = json.dumps(expectation_id)
        return (
            "var bag=this.__mcpE6HttpClients||{};"
            f"var slot=bag[{key}];var p=slot&&slot.client;"
            "reportResult(JSON.stringify({found:!!p,content:p?String(p.getLastPageContent()):''}));"
        )

    @staticmethod
    def _background_http_release(
        expectation_id: str,
        client_json: str,
        *,
        category_errors: bool = False,
    ) -> str:
        """Delete the client this expectation owns and report what it saw.

        It reports what it FOUND and what it DID, not whether a slot happens
        to be absent. `released:!slot||!bag[key]` was true whenever the slot
        was missing, so an untracked live client and a successful deletion
        produced the same answer. The deletion is guarded so a throwing
        `deleteClient` still reports, and the slot is dropped only when the
        deletion actually completed: a client that could not be deleted must
        stay named.
        """
        key = json.dumps(expectation_id)
        error_helper = _ERROR_CATEGORY_HELPER if category_errors else _ERROR_TEXT_HELPER
        error_reader = "__ec" if category_errors else "__er"
        return (
            error_helper + f"var d=ipc.network().getDevice({client_json});"
            "var bag=this.__mcpE6HttpClients||{};"
            f"var slot=bag[{key}];"
            "var found=!!(slot&&slot.manager&&slot.client);"
            "var deleted=false;var error='';"
            "if(found){try{slot.manager.deleteClient(slot.client);deleted=true;}"
            f"catch(e){{error={error_reader}(e);}}}}"
            f"if(deleted){{delete bag[{key}];}}"
            "reportResult(JSON.stringify({found:found,deleted:deleted,"
            f"present:!!bag[{key}],error:error}}));"
        )

    def _finalize_client(self, expectation, lease: ClientLease) -> ReleaseOutcome:
        """Release whatever this read owns, exactly once, and say what held.

        Bounded on purpose: one dispatch, no redispatch of the start, no
        channel switch and no second attempt. What it cannot establish it
        reports as unresolved ownership rather than as a release, because a
        command that may still execute late can leave a client this process
        will never see.
        """
        lease.finalization_started = True
        if lease.state is ClientOwnership.NONE:
            return ReleaseOutcome(_RELEASE_NOTHING_OWNED, "no_client_requested")
        if lease.state is ClientOwnership.ABSENT:
            return ReleaseOutcome(_RELEASE_NOTHING_OWNED, "client_not_created")
        client = json.dumps(expectation.client_device_name)
        scope = (
            self._owned_release(expectation.id)
            if self._owned_release is not None
            else nullcontext()
        )
        try:
            with scope:
                observation = self._observe(
                    self._background_http_release(
                        expectation.id,
                        client,
                        category_errors=self._sanitizer.holds_values,
                    ),
                    3.0,
                )
        except Exception as error:
            # A cleanup that raised replaces no primary fact: it is recorded
            # as its own failed cleanup.
            return ReleaseOutcome(
                _RELEASE_FAILED,
                f"exception:{type(error).__name__}",
            )
        if observation.kind is not BridgeObservationKind.PAYLOAD:
            # `_with_release` carries this cause into the row's limitations
            # without passing `_observed`, so the boundary is crossed here.
            return ReleaseOutcome(
                _RELEASE_FAILED,
                self._safe(observation.outcome.detail) or "release_not_correlated",
            )
        payload = observation.payload or {}
        shape = _typed_payload(
            payload,
            {"found": bool, "deleted": bool, "present": bool, "error": str},
        )
        if shape:
            return ReleaseOutcome(_RELEASE_UNVERIFIED, f"release_shape:{shape}")
        contradiction = _release_contradiction(payload)
        if contradiction:
            # Correct types describing an impossible evaluation. It proves
            # nothing, least of all a deletion.
            return ReleaseOutcome(
                _RELEASE_UNVERIFIED,
                f"release_inconsistent:{contradiction}",
            )
        if payload["deleted"]:
            return ReleaseOutcome(_RELEASE_RELEASED)
        if payload["found"]:
            return ReleaseOutcome(
                _RELEASE_UNVERIFIED,
                self._safe(payload["error"]) or "delete_not_confirmed",
            )
        if payload["present"]:
            # The slot survives without a manager or a client, so there is
            # something owned here that this release could not act on.
            return ReleaseOutcome(_RELEASE_UNVERIFIED, "slot_not_usable")
        if lease.state is ClientOwnership.OWNED:
            # The start reported a tracked client and the slot is gone
            # without this release removing it. Something else took it, and
            # that is not proof the client was deleted.
            return ReleaseOutcome(_RELEASE_UNVERIFIED, "owned_slot_absent")
        return ReleaseOutcome(
            _RELEASE_OWNERSHIP_UNKNOWN,
            "start_outcome_unobserved",
        )

    def _budget_fields(self) -> dict[str, object]:
        """Read the caller's remaining budget, or say it was not observable."""
        if self._budget_reader is None:
            return {"budget_observed": False}
        try:
            operations, seconds = self._budget_reader()
        except Exception:
            return {"budget_observed": False}
        return {
            "budget_observed": True,
            "remaining_operations": int(operations),
            "remaining_seconds": round(float(seconds), 3),
        }

    def _web_step(
        self,
        index: int,
        label: str,
        observation: BridgeObservation,
        started_at: float,
        *,
        before: str = "",
        marker: str = "",
    ) -> RuntimeObservationStep:
        """Retain one attempted observation of a web fetch, as it happened.

        The step states what the transport reported and what the payload
        contained. It never decides the fetch: a step that read nothing is a
        step that read nothing, and the row's conclusion is still taken from
        the reading the fetch returned on.
        """
        outcome = observation.kind.value
        content = ""
        if observation.kind is BridgeObservationKind.PAYLOAD:
            if label == "start":
                # The start payload is not a page reading: reporting it
                # through the inspect parser would name a missing `found` key
                # that the start never promised.
                outcome = "request_started"
            else:
                reading = _text_reading(
                    observation.payload or {}, "content", "owned_client_absent"
                )
                outcome = "content_read" if reading.admissible else reading.cause
                content = reading.content if reading.admissible else ""
        return RuntimeObservationStep(
            index=index,
            label=label,
            dispatch=observation.outcome.dispatch.value,
            result=observation.outcome.result.value,
            outcome=self._safe(outcome),
            offset_seconds=round(max(0.0, self._clock() - started_at), 3),
            content_length=len(content),
            content_changed=bool(content and content != before),
            marker_present=bool(marker and marker in content),
            detail=self._safe(observation.outcome.detail),
            **self._budget_fields(),
        )

    @staticmethod
    def _with_release(row: RuntimeServiceVerification, release: ReleaseOutcome):
        """Attach the finalization outcome without touching the primary fact.

        The two are separate records. A failed cleanup never overwrites the
        observation, its status, its cause or its freshness, and an
        unresolved ownership never disappears just because the read itself
        succeeded.
        """
        observed = dict(row.observed)
        observed["released"] = release.outcome
        limitations = list(row.limitations)
        if not release.resolved:
            detail = f":{release.cause}" if release.cause else ""
            limitations.append(f"client_ownership_unresolved:{release.outcome}{detail}")
        return row.model_copy(
            update={"observed": observed, "limitations": limitations},
        )

    def _poll(self, inspect, predicate, timeout):
        """Poll one reader until its predicate holds or the deadline passes."""
        deadline = self._clock() + timeout
        while True:
            last = inspect()
            if predicate(last) or self._clock() >= deadline:
                return last
            self._sleep(self._interval)

    def _scheduled_inspect(self, inspect, predicate, record, started_at, timeline):
        """Inspect at the explicit offsets, recording the slots that are missed.

        The cadence is the schedule's, not the deadline's. A slot names a
        moment; when that moment has already passed by the time the previous
        read returned, the slot is recorded as missed and skipped. It is never
        fabricated and never fired late, so the reads a slow engine costs are
        not replayed together at the end. The schedule is finite, so this
        terminates whatever the engine does.
        """
        last: BridgeObservation | None = None
        for index, offset in enumerate(self._web_schedule or ()):
            due = started_at + float(offset)
            remaining = due - self._clock()
            if remaining < 0:
                timeline.append(
                    RuntimeObservationStep(
                        index=len(timeline),
                        label="inspect",
                        performed=False,
                        outcome="slot_missed",
                        offset_seconds=round(float(offset), 3),
                        detail=f"slot:{index}",
                        **self._budget_fields(),
                    )
                )
                continue
            if remaining > 0:
                self._sleep(remaining)
            last = record("inspect", inspect())
            if predicate(last):
                return last
        return last

    # -- transport ------------------------------------------------------

    def _dispatch_script(self, js: str, timeout: float) -> BridgeDispatchOutcome:
        """Preserve the correlated body for readers that retain raw evidence."""
        if self._dispatch_and_wait is not None:
            outcome = self._dispatch_and_wait(js, timeout)
        else:
            raw = self._send_and_wait(js, timeout)
            outcome = BridgeDispatchOutcome(
                dispatch=(
                    DispatchFact.ACCEPTED
                    if raw is not None
                    else DispatchFact.ACCEPTANCE_UNKNOWN
                ),
                result=(
                    ResultFact.CORRELATED
                    if raw is not None
                    else ResultFact.NOT_OBSERVED
                ),
                body=raw,
                detail="" if raw is not None else "legacy_send_and_wait_returned_none",
            )
        return outcome

    def _observe(self, js: str, timeout: float) -> BridgeObservation:
        """Dispatch one command and classify what came back.

        The four outcomes are separate because they authorize different
        things. A Packet Tracer exception and a non-JSON answer both mean the
        read could not observe its subject; a result that never arrived means
        the transport did not deliver one, which is not evidence about the
        subject at all. Collapsing them into `{}` was what made a failed read
        indistinguishable from a device that reported nothing.
        """
        if self._dhcp_read_deadline is not None:
            timeout = max(0.0, min(timeout, self._dhcp_read_deadline - self._clock()))
        if self._sanitizer.holds_values:
            js = (
                _ERROR_CATEGORY_HELPER
                + "try{"
                + js
                + "}catch(e){reportResult(JSON.stringify({__mcp_error:__ec(e)}));}"
            )
        outcome = self._dispatch_script(js, timeout)
        if outcome.result is not ResultFact.CORRELATED:
            return BridgeObservation(
                kind=BridgeObservationKind.UNOBSERVED,
                payload=None,
                message="No correlated result was observed for this command.",
                outcome=outcome,
            )
        body = outcome.body
        if body is None or body.startswith(("ERROR:", "PT_ERROR:")):
            return BridgeObservation(
                kind=BridgeObservationKind.ENGINE_ERROR,
                payload=None,
                message="Packet Tracer reported an error while evaluating the command.",
                outcome=BridgeDispatchOutcome(
                    dispatch=outcome.dispatch,
                    result=ResultFact.ENGINE_ERROR,
                    disposition=outcome.disposition,
                    # The engine's own text, and the one place a resolved
                    # value can come back from the evaluation. It crosses the
                    # secret boundary here, before anything folds or crops it.
                    detail=self._safe(body or "engine_error"),
                ),
            )
        try:
            value = json.loads(body)
        except (json.JSONDecodeError, TypeError, ValueError):
            value = None
        if not isinstance(value, dict):
            return BridgeObservation(
                kind=BridgeObservationKind.MALFORMED,
                payload=None,
                message="The correlated result was not a JSON object.",
                outcome=BridgeDispatchOutcome(
                    dispatch=outcome.dispatch,
                    result=ResultFact.MALFORMED,
                    disposition=outcome.disposition,
                    detail=f"not_a_json_object:{_reply_shape(body)}",
                ),
            )
        if "__mcp_error" in value:
            category = value.get("__mcp_error")
            allowed = {f"engine_error:{name}" for name in _ERROR_NAMES} | {
                "engine_error:other"
            }
            if set(value) != {"__mcp_error"} or category not in allowed:
                return BridgeObservation(
                    kind=BridgeObservationKind.MALFORMED,
                    payload=None,
                    message="The generated error boundary returned an invalid category.",
                    outcome=BridgeDispatchOutcome(
                        dispatch=outcome.dispatch,
                        result=ResultFact.MALFORMED,
                        disposition=outcome.disposition,
                        detail="invalid_engine_error_category",
                    ),
                )
            return BridgeObservation(
                kind=BridgeObservationKind.ENGINE_ERROR,
                payload=None,
                message="Packet Tracer reported a categorized engine error.",
                outcome=BridgeDispatchOutcome(
                    dispatch=outcome.dispatch,
                    result=ResultFact.ENGINE_ERROR,
                    disposition=outcome.disposition,
                    detail=category,
                ),
            )
        return BridgeObservation(
            kind=BridgeObservationKind.PAYLOAD,
            payload=value,
            message="",
            outcome=outcome,
        )
