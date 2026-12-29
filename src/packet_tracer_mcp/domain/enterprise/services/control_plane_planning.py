"""Inputs, stable identities and findings shared by control plane planners."""

from __future__ import annotations

import hashlib
import ipaddress
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal, cast

from ...models.plans import DevicePlan, LinkPlan, TopologyPlan
from ..models.configuration import (
    ConfigurationIssue,
    ConfigurationIssueCode,
    ConfigurationIssueSeverity,
    ConfigurationPlan,
    ConfigureRoutedInterface,
    ConfigureSubinterface,
    ConfigureSvi,
)
from ..models.control_plane import (
    ControlPlaneAction,
    ControlPlaneFoundationRequirement,
    ControlPlaneVerificationExpectation,
)

ExpectedValues = dict[str, str | int | bool | list[str] | list[int] | dict[int, int]]
L3Action = ConfigureRoutedInterface | ConfigureSvi | ConfigureSubinterface
FoundationKind = Literal[
    "l3_interface",
    "endpoint_address",
    "vlan",
    "access_port",
    "trunk",
    "link",
    "security",
]
L3_ACTIONS = (ConfigureRoutedInterface, ConfigureSvi, ConfigureSubinterface)


def device_identity(device: DevicePlan) -> str:
    """Return the E4 identity, or the name when a legacy plan has no ID."""
    return device.id or device.name


def stable_id(kind: str, *parts: object) -> str:
    """Derive an identity from semantic parts, independent of input order."""
    semantic = "|".join((kind, *(str(part) for part in parts)))
    digest = hashlib.sha256(semantic.encode("utf-8")).hexdigest()[:16]
    return f"cp/{kind}/{digest}"


def interface_of(action: L3Action) -> str:
    """Return the IOS interface name addressed by an E5 L3 action."""
    if isinstance(action, ConfigureSubinterface):
        return f"{action.parent_interface}.{action.vlan_id}"
    if isinstance(action, ConfigureSvi):
        return f"Vlan{action.vlan_id}"
    return action.interface


def network_of(action: L3Action) -> ipaddress.IPv4Network:
    """Return the network that contains an E5 L3 address."""
    # E5 declares these fields as IPv4. The version-neutral parser stays so a
    # malformed plan reaches the same planner checks and refusals as before.
    interface = ipaddress.ip_interface(f"{action.ipv4}/{action.prefix}")
    return cast(ipaddress.IPv4Network, interface.network)


def path_exists(source: str, target: str, edges: Iterable[tuple[str, str]]) -> bool:
    """Report whether undirected edges join two devices."""
    adjacency: dict[str, set[str]] = defaultdict(set)
    for left, right in edges:
        adjacency[left].add(right)
        adjacency[right].add(left)
    pending = [source]
    visited: set[str] = set()
    while pending:
        current = pending.pop()
        if current == target:
            return True
        if current in visited:
            continue
        visited.add(current)
        pending.extend(adjacency[current] - visited)
    return False


@dataclass(frozen=True)
class PlanningSources:
    """The E4 and E5 plans with the lookups every planner needs."""

    topology: TopologyPlan
    configuration: ConfigurationPlan
    devices: dict[str, DevicePlan]
    names_to_ids: dict[str, str]
    links: dict[str, LinkPlan]

    @classmethod
    def from_plans(
        cls, topology: TopologyPlan, configuration: ConfigurationPlan
    ) -> PlanningSources:
        """Index the source plans without copying or changing them."""
        return cls(
            topology=topology,
            configuration=configuration,
            devices={device_identity(item): item for item in topology.devices},
            names_to_ids={
                item.name: device_identity(item) for item in topology.devices
            },
            links={item.id: item for item in topology.links if item.id},
        )

    def link_devices(self, link: LinkPlan) -> tuple[str, str]:
        """Return both device IDs, empty where E4 does not resolve one."""
        return (
            link.device_a_id or self.names_to_ids.get(link.device_a, ""),
            link.device_b_id or self.names_to_ids.get(link.device_b, ""),
        )

    def in_site(self, device_id: str, site_id: str) -> bool:
        """Report whether a device belongs to an optional policy site."""
        if not site_id:
            return True
        device = self.devices.get(device_id)
        return device is not None and device.site_id == site_id


@dataclass
class PlanningRecord:
    """Issues and consumed foundations, in the order planners report them."""

    issues: list[ConfigurationIssue] = field(default_factory=list)
    foundations: dict[str, ControlPlaneFoundationRequirement] = field(
        default_factory=dict
    )

    def error(
        self,
        code: ConfigurationIssueCode,
        message: str,
        subject: str = "",
        **details: str | int | bool,
    ) -> None:
        """Record a finding that withholds the plan."""
        self._report(ConfigurationIssueSeverity.ERROR, code, message, subject, details)

    def warning(
        self,
        code: ConfigurationIssueCode,
        message: str,
        subject: str = "",
        **details: str | int | bool,
    ) -> None:
        """Record a limit that the plan carries without being withheld."""
        self._report(
            ConfigurationIssueSeverity.WARNING, code, message, subject, details
        )

    def require(
        self, kind: FoundationKind, source_id: str, source_hash: str = ""
    ) -> None:
        """Bind the plan to one source identity. The latest binding wins."""
        foundation_id = f"foundation/{kind}/{source_id}"
        self.foundations[foundation_id] = ControlPlaneFoundationRequirement(
            id=foundation_id,
            kind=kind,
            source_id=source_id,
            source_hash=source_hash,
        )

    def _report(
        self,
        severity: ConfigurationIssueSeverity,
        code: ConfigurationIssueCode,
        message: str,
        subject: str,
        details: dict[str, str | int | bool],
    ) -> None:
        self.issues.append(
            ConfigurationIssue(
                severity=severity,
                code=code,
                message=message,
                subject=subject,
                details=details,
            )
        )


@dataclass
class ProtocolPlan:
    """Actions and expectations in their emission order."""

    actions: list[ControlPlaneAction] = field(default_factory=list)
    expectations: list[ControlPlaneVerificationExpectation] = field(
        default_factory=list
    )

    def extend(self, other: ProtocolPlan) -> None:
        """Append another plan after the current one."""
        self.actions.extend(other.actions)
        self.expectations.extend(other.expectations)


def allocate_numbers(
    requested: list[tuple[str, int | None]],
    minimum: int,
    maximum: int,
    conflict_code: ConfigurationIssueCode,
    record: PlanningRecord,
) -> dict[str, int]:
    """Honor explicit numbers and allocate omitted values in stable ID order."""
    result: dict[str, int] = {}
    owners: dict[int, str] = {}
    for item_id, number in sorted(requested):
        if number is None:
            continue
        if number in owners:
            record.error(
                conflict_code,
                f"Numeric identifier {number} is shared by "
                f"{owners[number]!r} and {item_id!r}.",
                item_id,
            )
            continue
        owners[number] = item_id
        result[item_id] = number
    available = (
        number for number in range(minimum, maximum + 1) if number not in owners
    )
    for item_id, number in sorted(requested):
        if number is not None:
            continue
        try:
            allocated = next(available)
        except StopIteration:
            record.error(
                conflict_code,
                "No deterministic numeric identifier remains available.",
                item_id,
            )
            continue
        owners[allocated] = item_id
        result[item_id] = allocated
    return result
