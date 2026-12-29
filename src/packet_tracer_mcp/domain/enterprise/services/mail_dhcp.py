"""Bind mail clients to one native SP-2 pool and positive, per-port leases."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from typing import Any

from ...models.errors import ErrorCode, PlanError, ValidationResult
from ..models.configuration import (
    ConfigurationPlan,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ..models.configuration_runtime import RuntimeConfigurationTarget
from ..models.service_plan import (
    ConfigureServerDhcpPool,
    EnableServerDhcp,
    NativeDhcpClientPort,
    NativeDhcpPoolPolicy,
    ServicePhase,
    ServiceType,
)
from .dhcp_lease_evidence import (
    TERMINATION_NULL,
    TERMINATION_WINDOW,
    ClientReading,
    DhcpServerSubject,
    classify_lease_scan,
    is_dhcp_fallback_address,
    lease_reply_mismatch,
    normalized_mac,
)
from .native_dhcp_policy import MAX_NATIVE_CLIENTS, native_policy_network
from .qualification_terminal_evidence import (
    sp1_terminal_bindings_observed,
    sp2_mixed_bindings_usable,
)

PORT = "FastEthernet0"
POOL = "serverPool"


class MailDhcpError(ValueError):
    """A required DHCP prerequisite or reading was absent or contradictory."""


class MailDhcpPending(MailDhcpError):
    """An acquisition window still has empty slots and no conflicting lease."""


@dataclass(frozen=True)
class MailLease:
    """Matched evidence from a PC, its resolver and gateway, and its server."""

    client: str
    ipv4: str
    netmask: str
    gateway: str
    dns_server: str
    mac: str
    server: str
    client_lease: str
    server_lease: float
    server_ipv4: str
    lease_mac: str
    interface: str
    pool: str
    mode: bool
    mac_matches: bool


@dataclass(frozen=True)
class MailDhcpPlan:
    """A private snapshot of the authorized static stage and native actions."""

    server: SetEndpointStaticAddress
    clients: tuple[SetEndpointStaticAddress, ...]
    pool: ConfigureServerDhcpPool
    enable: EnableServerDhcp

    @property
    def names(self) -> tuple[str, ...]:
        """Return the original PC order, independently of lease order."""
        return tuple(pc.device_name for pc in self.clients)


def plan_mail_dhcp(
    plan: ConfigurationPlan,
    clients: tuple[str, ...],
    mail_host: str,
    inventory: tuple[RuntimeConfigurationTarget, ...],
) -> tuple[ValidationResult, MailDhcpPlan | None]:
    """Require a single isolated LAN, one server and a contiguous PC window."""
    endpoints = [a for a in plan.actions if isinstance(a, SetEndpointStaticAddress)]
    static = {a.device_name: a.model_copy(deep=True) for a in endpoints}
    models = {d.device_name: d for d in inventory}
    subjects = {mail_host: "Server-PT", **dict.fromkeys(clients, "PC-PT")}

    def invalid(reason: str) -> tuple[ValidationResult, None]:
        error = PlanError(ErrorCode.INVALID_IP_ADDRESS, reason)
        return ValidationResult(errors=[error]), None

    if (
        not 2 <= len(clients) <= MAX_NATIVE_CLIENTS
        or len(subjects) != len(clients) + 1
        or len(endpoints) != len(subjects)
        or set(static) != set(subjects)
        or len({a.device_id for a in endpoints if a.device_id}) != len(endpoints)
        or any(isinstance(a, SetEndpointDhcp) for a in plan.actions)
        or len(models) != len(inventory)
        or {d.device_name for d in inventory if d.model in {"Server-PT", "PC-PT"}}
        != set(subjects)
        or any(
            not name
            or models[name].model != model
            or models[name].interfaces.count(PORT) != 1
            for name, model in subjects.items()
        )
    ):
        return invalid("Mail DHCP needs the exact static PC and server inventory.")
    server = static[mail_host]
    pcs = tuple(static[name] for name in clients)
    try:
        network = IPv4Network((server.ipv4, server.netmask), strict=False)
        addresses = sorted(IPv4Address(pc.ipv4) for pc in pcs)
    except ValueError:
        return invalid("Invalid mail endpoint IPv4 settings.")
    if (
        not server.segment_id
        or not server.site_id
        or any(
            (a.segment_id, a.site_id, a.interface, a.netmask, a.gateway)
            != (server.segment_id, server.site_id, PORT, server.netmask, server.gateway)
            for a in endpoints
        )
        or len({a.ipv4 for a in endpoints} | {server.gateway}) != len(endpoints) + 1
        or IPv4Address(server.ipv4)
        in {network.network_address, network.broadcast_address}
        or str(network.netmask) != server.netmask
        or int(network.network_address) + 511 > 2**32 - 1
    ):
        return invalid("Mail DHCP requires distinct hosts on one LAN.")
    policy = NativeDhcpPoolPolicy(
        effective_pool_name=POOL,
        network=str(network.network_address),
        netmask=server.netmask,
        gateway=server.gateway,
        dns_server=server.ipv4,
        lease_start=str(addresses[0]),
        lease_end=str(addresses[-1]),
        max_users=len(pcs),
        selected_clients=[
            NativeDhcpClientPort(device_name=name, interface=PORT) for name in clients
        ],
    )
    settings = policy.model_dump(
        exclude={"selected_clients", "inactive_clients", "companion_pools"}
    )
    if (
        native_policy_network(
            **{k: v for k, v in settings.items() if k != "effective_pool_name"},
            selected_count=len(pcs),
        )
        != network
    ):
        return invalid("Mail PCs must occupy one usable, contiguous DHCP range.")
    owner: dict[str, Any] = dict(
        service_id="service/mail/dhcp",
        service_type=ServiceType.DHCP,
        host_device_id=server.device_id,
        host_device_name=mail_host,
        host_model="Server-PT",
        site_id=server.site_id,
        required_capability="service_dhcp_application",
        interface=PORT,
    )
    pool = ConfigureServerDhcpPool(
        id="mail/dhcp-pool",
        phase=ServicePhase.CONTENT,
        **owner,
        **settings,
        pool_name="MAIL_PCS",
        prefix=network.prefixlen,
        segment_id=server.segment_id,
    )
    enable = EnableServerDhcp(
        id="mail/dhcp-enable",
        phase=ServicePhase.ENABLE,
        **owner,
        depends_on=[pool.id],
        effective_pool_name=POOL,
        native_policy=policy,
    )
    return ValidationResult(), MailDhcpPlan(server, pcs, pool, enable)


def client_macs(rows: tuple[ClientReading, ...]) -> tuple[str, ...]:
    """Pin distinct, unicast, nonzero physical identities in plan order."""
    macs = tuple(normalized_mac(row.mac) for row in rows)
    if len(set(macs)) != len(rows) or any(
        not mac or int(mac, 16) == 0 or int(mac[:2], 16) & 1 for mac in macs
    ):
        raise MailDhcpError("ambiguous_client_mac")
    return macs


def clients_ready(
    plan: MailDhcpPlan, rows: tuple[ClientReading, ...], *, acquiring: bool
) -> bool:
    """Allow transient address loss only while waiting for the requested state."""
    allowed = {pc.ipv4 for pc in plan.clients}
    assigned: set[str] = set()
    ready = True
    for pc, row in zip(plan.clients, rows, strict=True):
        if row.mode is not True:
            raise MailDhcpError("client_mode_disabled")
        pending = (
            row.ipv4 in {"", "0.0.0.0"} and row.netmask in {"", "0.0.0.0"}
        ) or is_dhcp_fallback_address(row.ipv4, row.netmask)
        if pending:
            ready &= not acquiring
            continue
        if row.ipv4 not in allowed or row.netmask != pc.netmask or row.ipv4 in assigned:
            raise MailDhcpError("foreign_or_duplicate_address")
        assigned.add(row.ipv4)
        if not acquiring:
            if row.ipv4 != pc.ipv4:
                raise MailDhcpError("address_before_enable")
            ready = False
        elif not row.lease_time:
            ready = False
        elif not (
            re.fullmatch(
                r"(?:[0-9]+|[0-9]+ days? (?:[01]?[0-9]|2[0-3]):[0-5]?[0-9]:[0-5]?[0-9])",
                row.lease_time,
            )
            and any(c in "123456789" for c in row.lease_time)
        ):
            raise MailDhcpError("invalid_client_lease")
    return ready


def match_leases(
    plan: MailDhcpPlan,
    clients: tuple[ClientReading, ...],
    bindings: object,
    payload: Mapping[str, Any],
) -> tuple[MailLease, ...]:
    """Join a full positive lease window by MAC and IP, without inferring a tail."""
    if (
        tuple(pc.client for pc in clients) != plan.names
        or not clients_ready(plan, clients, acquiring=True)
        or not isinstance(bindings, list)
        or not sp1_terminal_bindings_observed(bindings, plan.names)
        or not sp2_mixed_bindings_usable(bindings, dict.fromkeys(plan.names, plan.pool))
    ):
        raise MailDhcpError("client_binding_mismatch")
    bound = {row["device"]: row["ipv4"] for row in bindings}
    subject = DhcpServerSubject(plan.server.device_name, PORT)
    if lease_reply_mismatch(payload, subject, [POOL]) or len(payload["pools"]) != 1:
        raise MailDhcpError("lease_subject_mismatch")
    entry = payload["pools"][0]
    scan = classify_lease_scan(entry, pool_name=POOL)
    if scan.termination == TERMINATION_NULL:
        # While enabling, a PC can report its address before the indexed
        # server read is full. Only an otherwise consistent prefix may wait.
        assigned = {normalized_mac(pc.mac): pc.ipv4 for pc in clients}
        if (
            scan.capacity == scan.window == len(clients)
            and entry.get("max_type") == "number"
            and scan.end_observation.get("scan_error") in ("", "scan_end_unconfirmed")
            and all(
                row.port == PORT
                and row.lease_time > 0
                and assigned.get(normalized_mac(row.mac)) == row.ip
                for row in scan.rows
            )
        ):
            raise MailDhcpPending("incomplete_server_leases")
    if not (
        # SP-2 cannot prove table termination with all requested indices
        # occupied. Its only admissible diagnostic here is that exact bound.
        scan.end_observation.get("scan_error") == "scan_bound_exhausted"
        and scan.termination == TERMINATION_WINDOW
        and scan.capacity == scan.window == len(scan.rows) == len(clients)
        and entry.get("max_type") == "number"
        and all(
            item.get("return_kind") == "object"
            and item.get("error") == ""
            and type(item.get("index")) is int
            and all(
                item["row"].get(key + "_type") == kind
                for key, kind in (
                    ("ipAddress", "string"),
                    ("macAddress", "string"),
                    ("port", "string"),
                    ("leaseTime", "number"),
                )
            )
            for item in scan.entries
        )
    ):
        raise MailDhcpError("incomplete_server_leases")
    leases = []
    for pc, mac in zip(clients, client_macs(clients), strict=True):
        rows = scan.rows_with_normalized_mac(mac)
        if not (
            len(rows) == 1
            and rows[0].port == PORT
            and rows[0].lease_time > 0
            and rows[0].ip == pc.ipv4 == bound[pc.client]
        ):
            raise MailDhcpError("server_lease_mismatch")
        leases.append(
            MailLease(
                client=pc.client,
                ipv4=pc.ipv4,
                netmask=pc.netmask,
                gateway=plan.pool.gateway,
                dns_server=plan.pool.dns_server,
                mac=mac,
                server=subject.device,
                client_lease=pc.lease_time,
                server_lease=rows[0].lease_time,
                server_ipv4=plan.server.ipv4,
                lease_mac=normalized_mac(rows[0].mac),
                interface=PORT,
                pool=POOL,
                mode=pc.mode is True,
                mac_matches=True,
            )
        )
    return tuple(leases)
