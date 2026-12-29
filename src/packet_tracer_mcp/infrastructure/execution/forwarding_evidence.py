"""Pure readings of registered spanning-tree, trunk and routing answers.

Nothing here dispatches, waits or reads a clock. Each function takes an answer
that a registered query already returned and says only what that answer
establishes, so one set of authority rules serves every forwarding observer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ...domain.enterprise.models.forwarding import AccessForwardingRow
from ...domain.enterprise.models.routed_forwarding import (
    DeviceForwardingReading,
    ObservedInterface,
)
from ...domain.enterprise.services.access_forwarding import FORWARDING_STATES
from ...domain.enterprise.services.trunk_continuity import TrunkPortReading
from ...shared.utils import same_interface_name
from .ios_terminal import (
    DeviceIdentityProvenance,
    IosCommandResult,
    parse_show_ip_interface_brief,
    parse_show_ip_route,
    parse_show_spanning_tree,
)
from .simulation_time_convergence import (
    PVST_LISTENING_SIMULATION_PROGRESS_WALL_CAP_SECONDS,
    PVST_SIMULATION_PROGRESS_WALL_CAP_SECONDS,
    pvst_learning_progress_target_ms,
    pvst_listening_progress_target_ms,
)


def attributed_read(show: IosCommandResult, device_name: str) -> bool:
    """Check the registered read independently of any query-specific rows."""
    return bool(
        show.executed
        and show.fresh_output_observed
        and show.output_complete
        and show.observed_device_name == device_name
        and show.device_identity_provenance
        == DeviceIdentityProvenance.CONFIRMED_UNIQUE.value
    )


def spanning_tree_sample_is_authoritative(
    show: IosCommandResult, device_name: str
) -> bool:
    """Whether one registered STP sample may be read as evidence at all.

    Execution, freshness, completeness and source identity are the four
    dimensions the registered reader already separates. All four must hold
    before any row of the output means anything, and this is the one place
    that decides it for every STP consumer of this runtime.
    """
    return attributed_read(show, device_name)


def spanning_tree_vlan_instance(output: str, vlan_id: int):
    """Return the parsed instance of one VLAN, or None when it is absent."""
    return next(
        (item for item in parse_show_spanning_tree(output) if item.vlan_id == vlan_id),
        None,
    )


def spanning_tree_interface_rows(instance, interface: str) -> tuple:
    """Return every row of one instance that names the requested interface.

    More than one row is an ambiguity the caller has to see: collapsing it to
    the first match would turn two contradictory rows into one state.
    """
    return tuple(
        item
        for item in instance.interfaces
        if same_interface_name(item.interface, interface)
    )


def access_forwarding_row(instance, interface: str) -> AccessForwardingRow:
    """Project one requested interface into its neutral observation row."""
    rows = spanning_tree_interface_rows(instance, interface)
    first = rows[0] if len(rows) == 1 else None
    return AccessForwardingRow(
        interface=interface,
        matches=len(rows),
        state=str(first.state).upper() if first is not None else "",
        role=str(first.role) if first is not None else "",
    )


@dataclass(frozen=True)
class AccessForwardingSample:
    """What one spanning-tree answer says about the requested interfaces.

    An answer without authority keeps every other field empty: no VLAN, no row
    and no forward delay may be read from it.
    """

    authoritative: bool = False
    vlan_present: bool = False
    rows: tuple[AccessForwardingRow, ...] = ()
    forward_delay_seconds: object = None

    @property
    def every_row_resolved(self) -> bool:
        """Whether each requested interface matched exactly one row."""
        return bool(self.rows) and all(row.matches == 1 for row in self.rows)

    @property
    def every_row_forwarding(self) -> bool:
        """Whether each requested interface resolved to a forwarding row."""
        return self.every_row_resolved and all(
            str(row.state).upper() in FORWARDING_STATES for row in self.rows
        )

    @property
    def extension_budget(self) -> tuple[float, float] | None:
        """Return the simulation-time budget this sample's rows earn, if any."""
        return access_forwarding_extension_budget(self.rows, self.forward_delay_seconds)


def read_access_forwarding_sample(
    show: IosCommandResult,
    device_name: str,
    vlan_id: int,
    interfaces: Sequence[str],
) -> AccessForwardingSample:
    """Project one spanning-tree answer, or nothing when it has no authority."""
    if not spanning_tree_sample_is_authoritative(show, device_name):
        return AccessForwardingSample()
    instance = spanning_tree_vlan_instance(show.output, vlan_id)
    if instance is None:
        return AccessForwardingSample(authoritative=True)
    return AccessForwardingSample(
        authoritative=True,
        vlan_present=True,
        rows=tuple(
            access_forwarding_row(instance, interface) for interface in interfaces
        ),
        forward_delay_seconds=instance.forward_delay_seconds,
    )


#: The PVST states a port passes through on its way to forwarding. `BLK` is
#: deliberately absent: a blocked port may stay blocked, so it earns nothing.
_TRANSITIONAL_STP_STATES = frozenset({"LIS", "LRN"})


def access_forwarding_extension_budget(
    rows: Sequence[AccessForwardingRow],
    forward_delay_seconds: object,
) -> tuple[float, float] | None:
    """Return the (simulation ms, wall cap) one transitional sample earns.

    Every requested port must resolve to exactly one row whose state is
    `LIS`, `LRN` or forwarding, at least one port must still be `LIS` or
    `LRN`, and the instance must report the qualified forward delay.
    `LRN` alone earns the qualified learning budget; any `LIS` earns the
    listening-plus-learning budget. Anything else earns nothing.
    """
    if not rows:
        return None
    states = []
    for row in rows:
        state = str(row.state).upper()
        if row.matches != 1 or (
            state not in _TRANSITIONAL_STP_STATES and state not in FORWARDING_STATES
        ):
            return None
        states.append(state)
    if not _TRANSITIONAL_STP_STATES.intersection(states):
        return None
    if "LIS" in states:
        target = pvst_listening_progress_target_ms(forward_delay_seconds)
        cap = PVST_LISTENING_SIMULATION_PROGRESS_WALL_CAP_SECONDS
    else:
        target = pvst_learning_progress_target_ms(forward_delay_seconds)
        cap = PVST_SIMULATION_PROGRESS_WALL_CAP_SECONDS
    return None if target is None else (target, cap)


def trunk_port_reading(
    rows: Sequence[Any],
    interface: str,
) -> TrunkPortReading:
    """Keep what one trunk table says about one requested interface."""
    matching = [row for row in rows if same_interface_name(row.interface, interface)]
    row = matching[0] if len(matching) == 1 else None
    return TrunkPortReading(
        interface=interface,
        matches=len(matching),
        status=str(row.status) if row is not None else "",
        allowed_vlans=(
            tuple(row.allowed_vlans)
            if row is not None and row.allowed_vlans is not None
            else None
        ),
        active_vlans=(
            tuple(row.active_vlans)
            if row is not None and row.active_vlans is not None
            else None
        ),
        forwarding_vlans=(
            tuple(row.forwarding_vlans)
            if row is not None and row.forwarding_vlans is not None
            else None
        ),
    )


def routed_reading(
    device_name: str,
    interfaces: IosCommandResult,
    routes: IosCommandResult,
    *,
    channel_calls: int,
    exhausted: bool,
    after_deadline: bool,
) -> DeviceForwardingReading:
    """Combine one router's two registered reads into one reading."""
    both = (interfaces, routes)
    names = {item.observed_device_name for item in both}
    provenances = {item.device_identity_provenance for item in both}
    complete = all(item.output_complete for item in both)
    return DeviceForwardingReading(
        device_name=device_name,
        executed=all(item.executed for item in both),
        fresh_output_observed=all(item.fresh_output_observed for item in both),
        output_complete=complete,
        observed_device_name=next(iter(names)) if len(names) == 1 else "",
        device_identity_provenance=(
            next(iter(provenances)) if len(provenances) == 1 else "disagreeing"
        ),
        route_table=(
            parse_show_ip_route(routes.output)
            if routes.executed and routes.output_complete
            else None
        ),
        interfaces=(
            tuple(
                ObservedInterface(
                    name=row.interface,
                    ipv4=row.ip_address,
                    status=row.status,
                    protocol=row.protocol,
                )
                for row in parse_show_ip_interface_brief(interfaces.output)
            )
            if interfaces.executed and interfaces.output_complete
            else ()
        ),
        channel_calls=channel_calls,
        call_budget_exhausted=exhausted,
        after_deadline=after_deadline,
        failure_reason=interfaces.failure_reason or routes.failure_reason,
    )
