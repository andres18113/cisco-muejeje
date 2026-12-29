"""Read registered trunk, DHCP pool and routing tables as typed facts.

Each function takes an answer a registered query already returned. Freshness,
completeness and identity are reported beside the facts they qualify, never
folded into them.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from ...shared.utils import same_interface_name
from .ios_terminal import (
    DeviceIdentityProvenance,
    IosCommandResult,
    parse_show_interfaces_trunk,
    parse_show_ip_dhcp_pool,
    parse_show_ip_route,
)


@dataclass(frozen=True)
class TrunkReadbackObservation:
    """One exact, registered and read-only trunk observation.

    The four VLAN dimensions intentionally remain independent. ``None`` means
    that dimension was not exposed by a fresh complete query; an empty tuple is
    an observed empty IOS section.
    """

    device_name: str
    requested_interface: str
    interface: str = ""
    status: str = ""
    native_vlan: int | None = None
    allowed_vlans: tuple[int, ...] | None = None
    active_vlans: tuple[int, ...] | None = None
    forwarding_vlans: tuple[int, ...] | None = None
    executed: bool = False
    fresh_output_observed: bool = False
    fresh_evidence: bool = False
    output_complete: bool = False
    device_identity_provenance: str = DeviceIdentityProvenance.NOT_OBSERVED.value
    failure_reason: str = ""


@dataclass(frozen=True)
class DhcpPoolReadbackObservation:
    """Independent fields from one fresh complete global pool table."""

    device_name: str
    requested_pool_name: str
    requested_range_start: str
    requested_range_end: str
    pool_present: bool | None = None
    requested_range_covered: bool | None = None
    range_start: str = ""
    range_end: str = ""
    subnet_ranges: tuple[tuple[str, str], ...] = ()
    total_addresses: int | None = None
    leased_addresses: int | None = None
    excluded_addresses: int | None = None
    available_addresses: int | None = None
    fresh_evidence: bool = False
    output_complete: bool = False
    identity_confirmed: bool = False
    failure_reason: str = ""


def trunk_readback(
    show: IosCommandResult, device_name: str, interface: str
) -> TrunkReadbackObservation:
    """Keep one trunk's row and the first reason it may not be trusted."""
    row = (
        next(
            (
                item
                for item in parse_show_interfaces_trunk(show.output)
                if same_interface_name(item.interface, interface)
            ),
            None,
        )
        if show.executed
        else None
    )
    fresh = bool(show.executed and show.fresh_output_observed)
    complete = bool(show.output_complete)
    reason = show.failure_reason
    if not reason and not fresh:
        reason = "No fresh current show interfaces trunk output was observed."
    if not reason and not complete:
        reason = "The show interfaces trunk output was incomplete."
    if (
        not reason
        and show.device_identity_provenance
        != DeviceIdentityProvenance.CONFIRMED_UNIQUE.value
    ):
        reason = "The trunk table was not attributed to one device."
    if not reason and row is None:
        reason = f"The fresh trunk table did not contain {interface!r}."
    return TrunkReadbackObservation(
        device_name=device_name,
        requested_interface=interface,
        interface=row.interface if row is not None else "",
        status=row.status if row is not None else "",
        native_vlan=row.native_vlan if row is not None else None,
        allowed_vlans=row.allowed_vlans if row is not None else None,
        active_vlans=row.active_vlans if row is not None else None,
        forwarding_vlans=(row.forwarding_vlans if row is not None else None),
        executed=bool(show.executed),
        fresh_output_observed=bool(show.fresh_output_observed),
        fresh_evidence=fresh,
        output_complete=complete,
        device_identity_provenance=show.device_identity_provenance,
        failure_reason=reason,
    )


def dhcp_pool_readback(
    show: IosCommandResult,
    device_name: str,
    pool_name: str,
    lease_start: str,
    lease_end: str,
) -> DhcpPoolReadbackObservation:
    """Decide pool existence, range coverage and available space only."""
    fresh = bool(show.executed and show.fresh_output_observed)
    complete = bool(show.output_complete)
    identity = (
        show.device_identity_provenance
        == DeviceIdentityProvenance.CONFIRMED_UNIQUE.value
    )
    reason = show.failure_reason
    if not reason and not fresh:
        reason = "No fresh current show ip dhcp pool output was observed."
    if not reason and not complete:
        reason = "The show ip dhcp pool output was incomplete."
    if not reason and not identity:
        reason = "The DHCP pool table was not attributed to one device."
    pools = (
        parse_show_ip_dhcp_pool(show.output)
        if fresh and complete and identity
        else None
    )
    if pools is None:
        return DhcpPoolReadbackObservation(
            device_name=device_name,
            requested_pool_name=pool_name,
            requested_range_start=lease_start,
            requested_range_end=lease_end,
            fresh_evidence=fresh,
            output_complete=complete,
            identity_confirmed=identity,
            failure_reason=(reason or "The DHCP pool table did not parse."),
        )

    # `parse_show_ip_dhcp_pool` refuses a table holding two casefold-equal
    # pool identities, so matching the requested name the same way stays
    # unambiguous -- and letter case alone can never publish an absence,
    # which the ladder would read as a finding about the router.
    wanted = pool_name.casefold()
    selected = next(
        (item for item in pools if item.name.casefold() == wanted),
        None,
    )
    if selected is None:
        return DhcpPoolReadbackObservation(
            device_name=device_name,
            requested_pool_name=pool_name,
            requested_range_start=lease_start,
            requested_range_end=lease_end,
            pool_present=False,
            fresh_evidence=True,
            output_complete=True,
            identity_confirmed=True,
            failure_reason=f"Pool {pool_name!r} was absent from the table.",
        )
    try:
        requested_start = ipaddress.IPv4Address(lease_start)
        requested_end = ipaddress.IPv4Address(lease_end)
    except ipaddress.AddressValueError:
        return DhcpPoolReadbackObservation(
            device_name=device_name,
            requested_pool_name=pool_name,
            requested_range_start=lease_start,
            requested_range_end=lease_end,
            pool_present=True,
            fresh_evidence=True,
            output_complete=True,
            identity_confirmed=True,
            failure_reason="The requested lease range was not valid IPv4.",
        )
    ranges = tuple((item.range_start, item.range_end) for item in selected.subnets)
    covering = next(
        (
            item
            for item in selected.subnets
            if (
                ipaddress.IPv4Address(item.range_start)
                <= requested_start
                <= requested_end
                <= ipaddress.IPv4Address(item.range_end)
            )
        ),
        None,
    )
    only = selected.subnets[0] if len(selected.subnets) == 1 else None
    displayed = covering or only
    return DhcpPoolReadbackObservation(
        device_name=device_name,
        requested_pool_name=pool_name,
        requested_range_start=lease_start,
        requested_range_end=lease_end,
        pool_present=True,
        requested_range_covered=covering is not None,
        range_start=displayed.range_start if displayed is not None else "",
        range_end=displayed.range_end if displayed is not None else "",
        subnet_ranges=ranges,
        total_addresses=selected.total_addresses,
        leased_addresses=selected.leased_addresses,
        excluded_addresses=selected.excluded_addresses,
        available_addresses=selected.available_addresses,
        fresh_evidence=True,
        output_complete=True,
        identity_confirmed=True,
    )


def static_route_decision(
    show: IosCommandResult, network: str, prefix: int, next_hop: str
) -> tuple[bool, str]:
    """Say whether one table proves the planned static route, or why not.

    Only a fresh, complete and fully parsed table decides: the exact prefix
    needs an `S` row via the planned next hop and none via any other.
    """
    if not (show.executed and show.fresh_output_observed):
        return False, show.failure_reason or "route_table_not_fresh"
    if not show.output_complete:
        return False, "route_table_incomplete"
    table = parse_show_ip_route(show.output)
    if not table.parse_complete:
        return False, "route_table_unparsed"
    if table.routing_enabled is False:
        return False, "ipv4_routing_disabled"
    static = [row for row in table.exact(network, prefix) if row.code == "S"]
    hops = sorted({row.next_hop for row in static})
    if hops == [next_hop]:
        return True, ""
    if not hops:
        return False, "static_route_absent"
    return False, "static_route_next_hop_differs:" + ",".join(hops)
