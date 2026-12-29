"""Link failure and restoration planning for the Enterprise control plane."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from ...models.plans import LinkPlan
from ..models.configuration import (
    ConfigurationIssueCode,
    ConfigurationPlan,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ..models.control_plane import (
    ControlPlaneAction,
    ControlPlaneActionType,
    ControlPlaneCapabilityDimension,
    ControlPlaneIntent,
    ControlPlaneVerificationExpectation,
    ControlPlaneVerificationKind,
    LinkFailureScenario,
    LinkFailureScenarioIntent,
)
from ..models.failure_domain import (
    FailureDomainCatalog,
    FailureDomainIndependenceResult,
    FailurePath,
    FailureScenario,
    FailureScenarioScope,
    IndependenceStatus,
)
from .control_plane_planning import (
    L3_ACTIONS,
    L3Action,
    PlanningRecord,
    PlanningSources,
    path_exists,
    stable_id,
)
from .failure_domain_analyzer import FailureDomainAnalyzer

_AddressAction = L3Action | SetEndpointStaticAddress
_EndpointAction = SetEndpointDhcp | SetEndpointStaticAddress

# The protocol that owns recovery when no bundle carries the failed link.
_FAILOVER_PRECEDENCE = (
    (
        {
            ControlPlaneActionType.CONFIGURE_OSPFV2,
            ControlPlaneActionType.CONFIGURE_EIGRP_IPV4,
        },
        ControlPlaneCapabilityDimension.ROUTING_FAILOVER,
    ),
    (
        {ControlPlaneActionType.CONFIGURE_HSRP},
        ControlPlaneCapabilityDimension.HSRP_FAILOVER,
    ),
    (
        {ControlPlaneActionType.CONFIGURE_STP},
        ControlPlaneCapabilityDimension.STP_FAILOVER,
    ),
)


@dataclass
class FailurePlan:
    """Typed failure scenarios with their verification expectations."""

    scenarios: list[LinkFailureScenario] = field(default_factory=list)
    expectations: list[ControlPlaneVerificationExpectation] = field(
        default_factory=list
    )


@dataclass(frozen=True)
class _ProbeAddresses:
    """E5 identities that a behavior probe can start from or address."""

    destination_by_device: dict[str, _AddressAction]
    source_by_device: dict[str, _EndpointAction]


@dataclass(frozen=True)
class _Fault:
    """One admitted scenario with exact E4 and E5 identities."""

    policy: LinkFailureScenarioIntent
    link: LinkPlan
    device_a_id: str
    device_b_id: str
    destination: _AddressAction

    @property
    def device_ids(self) -> set[str]:
        return {self.device_a_id, self.device_b_id}

    @property
    def surviving_link_ids(self) -> list[str]:
        return sorted(set(self.policy.expected_surviving_link_ids))


def plan_link_failures(
    intent: ControlPlaneIntent,
    sources: PlanningSources,
    actions: Sequence[ControlPlaneAction],
    catalog: FailureDomainCatalog,
    record: PlanningRecord,
) -> FailurePlan:
    """Plan each fault with its restoration, against already planned actions."""
    addresses = _index_probe_addresses(sources.configuration)
    plan = FailurePlan()
    for policy in sorted(intent.failure_scenarios, key=lambda item: item.id):
        fault = _admit_fault(policy, sources, addresses, record)
        if fault is None:
            continue
        independence = _assess_independence(fault, sources, catalog, record)
        if independence is None:
            continue
        anchor, capability = _failover_owner(fault, actions)
        failure, restore = _fault_expectations(
            fault, anchor, capability, independence, catalog
        )
        plan.expectations.extend((failure, restore))
        plan.scenarios.append(
            _scenario(fault, sources, independence, [failure.id, restore.id])
        )
        _require_foundations(fault, addresses, record)
    return plan


def _index_probe_addresses(configuration: ConfigurationPlan) -> _ProbeAddresses:
    ordered = sorted(configuration.actions, key=lambda item: item.id)
    return _ProbeAddresses(
        destination_by_device={
            item.device_id: item
            for item in ordered
            if isinstance(item, (*L3_ACTIONS, SetEndpointStaticAddress))
        },
        source_by_device={
            item.device_id: item
            for item in ordered
            if isinstance(item, (SetEndpointDhcp, SetEndpointStaticAddress))
        },
    )


def _admit_fault(
    policy: LinkFailureScenarioIntent,
    sources: PlanningSources,
    addresses: _ProbeAddresses,
    record: PlanningRecord,
) -> _Fault | None:
    """Refuse a fault that cannot be injected, observed or restored exactly."""
    link = sources.links.get(policy.link_id)
    if link is None:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_LINK_MISSING,
            f"Failure link {policy.link_id!r} is absent from E4.",
            policy.id,
        )
        return None
    if not policy.restore_required:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_FAILURE_RESTORE_REQUIRED,
            "Every E9 link failure scenario must require typed restoration.",
            policy.id,
        )
        return None
    missing = sorted(set(policy.expected_surviving_link_ids) - set(sources.links))
    if missing:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_LINK_MISSING,
            f"Unknown surviving E4 links: {missing}.",
            policy.id,
        )
        return None
    if (
        policy.probe_source_device_id not in sources.devices
        or policy.probe_destination_device_id not in sources.devices
    ):
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
            "Failure probe endpoints must be existing E4 devices.",
            policy.id,
        )
        return None
    destination = addresses.destination_by_device.get(
        policy.probe_destination_device_id
    )
    if destination is None:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_FAILURE_PROBE_MISSING,
            "Failure behavior probe destination requires an immutable E5 "
            "static or L3 IPv4 identity.",
            policy.id,
        )
        return None
    a_id, b_id = sources.link_devices(link)
    if not _survivors_bypass_fault(policy, a_id, b_id, sources, record):
        return None
    return _Fault(policy, link, a_id, b_id, destination)


def _survivors_bypass_fault(
    policy: LinkFailureScenarioIntent,
    a_id: str,
    b_id: str,
    sources: PlanningSources,
    record: PlanningRecord,
) -> bool:
    """Require declared survivors to join both ends without the failed link."""
    survivors = policy.expected_surviving_link_ids
    if policy.link_id in survivors:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
            "A failed E4 link cannot also be declared as surviving.",
            policy.id,
        )
        return False
    edges = (sources.link_devices(sources.links[link_id]) for link_id in survivors)
    if survivors and not path_exists(
        a_id, b_id, ((left, right) for left, right in edges if left and right)
    ):
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID,
            "Expected surviving E4 links do not form an alternate path "
            f"between {a_id!r} and {b_id!r}.",
            policy.id,
        )
        return False
    return True


def _assess_independence(
    fault: _Fault,
    sources: PlanningSources,
    catalog: FailureDomainCatalog,
    record: PlanningRecord,
) -> FailureDomainIndependenceResult | None:
    """Refuse shared failure domains and disclose incomplete coverage."""
    policy = fault.policy
    endpoints = sorted(fault.device_ids)
    surviving_devices = sorted(
        {
            device_id
            for link_id in policy.expected_surviving_link_ids
            for device_id in sources.link_devices(sources.links[link_id])
            if device_id
        }
    )
    result = FailureDomainAnalyzer().analyze(
        FailureScenario(
            id=policy.id,
            scope=FailureScenarioScope.LINK_FAULT,
            primary_path=FailurePath(
                id=f"{policy.id}/primary",
                device_ids=endpoints,
                link_ids=[fault.link.id],
                endpoint_device_ids=endpoints,
            ),
            surviving_path=FailurePath(
                id=f"{policy.id}/surviving",
                device_ids=surviving_devices,
                link_ids=fault.surviving_link_ids,
                endpoint_device_ids=endpoints,
            ),
            additional_relevant_domain_types=sorted(
                set(policy.required_independence_domains),
                key=lambda item: item.value,
            ),
        ),
        catalog,
    )
    if result.status is IndependenceStatus.NOT_INDEPENDENT:
        record.error(
            ConfigurationIssueCode.CONTROL_PLANE_FAILURE_DOMAIN_NOT_INDEPENDENT,
            "Expected surviving path shares blocking failure domains: "
            + ", ".join(result.blocking_domain_ids),
            policy.id,
        )
        return None
    if result.status is IndependenceStatus.UNKNOWN:
        record.warning(
            ConfigurationIssueCode.CONTROL_PLANE_FAILURE_DOMAIN_UNKNOWN,
            "Failure-domain independence remains UNKNOWN because required "
            "coverage is incomplete.",
            policy.id,
        )
    return result


def _failover_owner(
    fault: _Fault, actions: Sequence[ControlPlaneAction]
) -> tuple[str, ControlPlaneCapabilityDimension]:
    """Return the action that anchors the fault and the capability it needs.

    A bundle that contains the link owns the fault. Otherwise routing, HSRP
    and STP on either end own it in that order. Without declared survivors the
    scenario only exercises control of the link.
    """
    capability = ControlPlaneCapabilityDimension.LINK_FAILURE_CONTROL
    anchor = ""
    bundles = [
        item.id
        for item in actions
        if fault.link.id in getattr(item, "source_link_ids", [])
    ]
    if bundles:
        anchor = min(bundles)
        capability = ControlPlaneCapabilityDimension.ETHERCHANNEL_FAILOVER
    else:
        for action_types, protocol_capability in _FAILOVER_PRECEDENCE:
            owners = [
                item.id
                for item in actions
                if item.device_id in fault.device_ids
                and item.action_type in action_types
            ]
            if owners:
                anchor = min(owners)
                capability = protocol_capability
                break
    if not fault.surviving_link_ids:
        capability = ControlPlaneCapabilityDimension.LINK_FAILURE_CONTROL
    return anchor, capability


def _fault_expectations(
    fault: _Fault,
    anchor: str,
    capability: ControlPlaneCapabilityDimension,
    independence: FailureDomainIndependenceResult,
    catalog: FailureDomainCatalog,
) -> tuple[ControlPlaneVerificationExpectation, ControlPlaneVerificationExpectation]:
    """Expect convergence after the fault, then recovery that depends on it."""
    policy = fault.policy
    failure = ControlPlaneVerificationExpectation(
        id=stable_id("verify-link-failure", policy.id, fault.link.id),
        kind=ControlPlaneVerificationKind.LINK_FAILURE_CONVERGENCE,
        action_id=anchor,
        device_id=policy.probe_source_device_id,
        peer_device_id=policy.probe_destination_device_id,
        source_link_id=fault.link.id,
        required_capability=capability,
        expected={
            "link_down": True,
            "reachable": bool(fault.surviving_link_ids),
            "surviving_link_ids": fault.surviving_link_ids,
            "failure_domain_status": independence.status.value,
            "failure_domain_catalog_hash": catalog.semantic_hash,
        },
        depends_on=[anchor] if anchor else [],
    )
    restore = ControlPlaneVerificationExpectation(
        id=stable_id("verify-link-restore", policy.id, fault.link.id),
        kind=ControlPlaneVerificationKind.RESTORE_RECOVERY,
        action_id=anchor,
        device_id=policy.probe_source_device_id,
        peer_device_id=policy.probe_destination_device_id,
        source_link_id=fault.link.id,
        required_capability=capability,
        expected={"link_restored": True, "reachable": True},
        depends_on=[failure.id],
    )
    return failure, restore


def _scenario(
    fault: _Fault,
    sources: PlanningSources,
    independence: FailureDomainIndependenceResult,
    expectation_ids: list[str],
) -> LinkFailureScenario:
    policy = fault.policy
    link = fault.link
    return LinkFailureScenario(
        id=policy.id,
        link_id=link.id,
        device_a_id=fault.device_a_id,
        device_b_id=fault.device_b_id,
        target_device_id=fault.device_a_id,
        target_device_name=link.device_a,
        target_interface=link.port_a,
        peer_device_id=fault.device_b_id,
        peer_device_name=link.device_b,
        peer_interface=link.port_b,
        cable=link.cable,
        probe_source_device_id=policy.probe_source_device_id,
        probe_source_device_name=sources.devices[policy.probe_source_device_id].name,
        probe_destination_device_id=policy.probe_destination_device_id,
        probe_destination_device_name=sources.devices[
            policy.probe_destination_device_id
        ].name,
        probe_destination_ipv4=fault.destination.ipv4,
        expected_surviving_link_ids=fault.surviving_link_ids,
        failure_domain_result=independence,
        restore_required=True,
        verification_expectation_ids=expectation_ids,
    )


def _require_foundations(
    fault: _Fault, addresses: _ProbeAddresses, record: PlanningRecord
) -> None:
    record.require("link", fault.link.id)
    record.require(
        "endpoint_address"
        if isinstance(fault.destination, SetEndpointStaticAddress)
        else "l3_interface",
        fault.destination.id,
    )
    source = addresses.source_by_device.get(fault.policy.probe_source_device_id)
    if source is not None:
        record.require("endpoint_address", source.id)
    for link_id in fault.policy.expected_surviving_link_ids:
        record.require("link", link_id)
