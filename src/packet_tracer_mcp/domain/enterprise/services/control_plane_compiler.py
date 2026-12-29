"""Compile E4, E5 and any consumed E8 plan into one deterministic E9 plan."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable

from ...models.plans import TopologyPlan
from ..models.configuration import (
    ConfigurationIssue,
    ConfigurationIssueCode,
    ConfigurationIssueSeverity,
    ConfigurationPlan,
)
from ..models.control_plane import (
    ControlPlaneAction,
    ControlPlaneCapabilityDimension,
    ControlPlaneCapabilityProfile,
    ControlPlaneCompileResult,
    ControlPlaneCompileSummary,
    ControlPlaneIntent,
    ControlPlanePlan,
    ControlPlaneVerificationExpectation,
    LinkFailureScenario,
    control_plane_action_type_counts,
)
from ..models.failure_domain import FailureDomain, FailureDomainCatalog
from ..models.forwarding import ForwardingWorkloadPolicy
from ..models.link_performance import TrafficFlowIntent
from ..models.security_plan import SecurityCapabilityStatus, SecurityPlan
from ..models.verification import PrerequisiteKind, VerificationPrerequisite
from .configuration_dependencies import (
    ConfigurationDependencyError,
    order_dependency_actions,
)
from .control_plane_etherchannel import plan_etherchannels
from .control_plane_failures import plan_link_failures
from .control_plane_hsrp import plan_first_hop_redundancy
from .control_plane_planning import PlanningRecord, PlanningSources, ProtocolPlan
from .control_plane_routing import plan_dynamic_routing
from .control_plane_routing_domain import (
    representative_static_endpoint_for_routing_device,
)
from .control_plane_stp import plan_spanning_tree
from .failure_domain_analyzer import build_failure_domain_catalog

__all__ = [
    "ControlPlaneCompiler",
    "control_plane_plan_semantic_hash",
    "representative_static_endpoint_for_routing_device",
]


class ControlPlaneCompiler:
    """Compile the control plane without CLI, JavaScript or PT runtime objects."""

    def compile(
        self,
        intent: ControlPlaneIntent,
        topology: TopologyPlan,
        configuration: ConfigurationPlan,
        *,
        security_plan: SecurityPlan | None = None,
        capabilities: dict[str, ControlPlaneCapabilityProfile] | None = None,
        failure_domains: Iterable[FailureDomain] = (),
        traffic_flows: Iterable[TrafficFlowIntent] = (),
        forwarding_target_policy: ForwardingWorkloadPolicy | None = None,
    ) -> ControlPlaneCompileResult:
        """Return the plan, or the issues that withhold it.

        Planners run in a fixed order because later ones consume earlier
        actions: bundles follow STP and failure scenarios follow every
        protocol. All of them run even after an error, so one result reports
        every finding.
        """
        # Select the fallback before either caller-supplied iterable can run.
        capabilities = capabilities or {}
        record = PlanningRecord()
        self._validate_sources(intent, topology, configuration, security_plan, record)
        self._validate_intent(intent, record)

        sources = PlanningSources.from_plans(topology, configuration)
        catalog = build_failure_domain_catalog(
            topology, explicit_domains=failure_domains
        )
        consumed_security = security_plan if intent.security_policy_ids else None
        if consumed_security is not None:
            self._bind_security(intent, consumed_security, record)

        protocols = ProtocolPlan()
        spanning_tree = plan_spanning_tree(intent, sources, record)
        protocols.extend(spanning_tree)
        protocols.extend(
            plan_etherchannels(
                intent, sources, spanning_tree.global_action_by_device, record
            )
        )
        protocols.extend(plan_first_hop_redundancy(intent, sources, record))
        protocols.extend(
            plan_dynamic_routing(
                intent, sources, record, tuple(traffic_flows), forwarding_target_policy
            )
        )
        failures = plan_link_failures(
            intent, sources, protocols.actions, catalog, record
        )
        expectations = [*protocols.expectations, *failures.expectations]

        self._gate_capabilities(protocols.actions, expectations, capabilities, record)
        actions = self._order_actions(protocols.actions, record)
        issues = self._deduplicate_issues(record.issues)
        plan: ControlPlanePlan | None = None
        if not any(
            item.severity is ConfigurationIssueSeverity.ERROR for item in issues
        ):
            self._bind_action_prerequisites(actions, expectations)
            plan = self._build_plan(
                intent,
                sources,
                consumed_security,
                actions,
                expectations,
                failures.scenarios,
                catalog,
                record,
            )
        return self._result(
            plan,
            actions,
            expectations,
            failures.scenarios,
            sources,
            consumed_security.semantic_hash if consumed_security is not None else "",
            issues,
        )

    @staticmethod
    def _validate_sources(
        intent: ControlPlaneIntent,
        topology: TopologyPlan,
        configuration: ConfigurationPlan,
        security_plan: SecurityPlan | None,
        record: PlanningRecord,
    ) -> None:
        if not topology.physical_identity_hash or not configuration.semantic_hash:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_SOURCE_HASH_MISSING,
                "E9 requires immutable E4 and E5 semantic hashes.",
                intent.id,
            )
        if configuration.source_topology_hash != topology.physical_identity_hash:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_SOURCE_MISMATCH,
                "The E5 ConfigurationPlan was compiled for a different E4 topology.",
                configuration.id,
            )
        if not intent.security_policy_ids:
            return
        if security_plan is None or not security_plan.semantic_hash:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_SECURITY_MISSING,
                "Explicit security policy dependencies require an immutable E8 plan.",
                intent.id,
            )
            return
        if (
            security_plan.source_topology_hash != topology.physical_identity_hash
            or security_plan.source_configuration_hash != configuration.semantic_hash
        ):
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_SOURCE_MISMATCH,
                "The E8 SecurityPlan does not match the supplied E4/E5 foundations.",
                security_plan.id,
            )
        known = {getattr(action, "policy_id", "") for action in security_plan.actions}
        for policy_id in sorted(set(intent.security_policy_ids) - (known - {""})):
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_SECURITY_POLICY_MISSING,
                f"Security policy {policy_id!r} is absent from E8 actions.",
                policy_id,
            )

    @staticmethod
    def _validate_intent(intent: ControlPlaneIntent, record: PlanningRecord) -> None:
        def reject(message: str, subject: str) -> None:
            record.error(
                ConfigurationIssueCode.CONTROL_PLANE_INTENT_INVALID, message, subject
            )

        seen: set[str] = set()
        for item_id in (
            *(item.id for item in intent.stp_domains),
            *(item.id for item in intent.etherchannels),
            *(item.id for item in intent.first_hop_redundancy),
            *(item.id for item in intent.routing_domains),
            *(item.id for item in intent.failure_scenarios),
        ):
            if item_id in seen:
                reject(f"Duplicate E9 intent id {item_id!r}.", item_id)
            seen.add(item_id)
        for channel in intent.etherchannels:
            if (
                channel.channel_group is not None
                and not 1 <= channel.channel_group <= 255
            ):
                reject(
                    "EtherChannel channel_group must be between 1 and 255.", channel.id
                )
        for group in intent.first_hop_redundancy:
            if (
                group.group_number is not None and not 0 <= group.group_number <= 255
            ) or len(set(group.device_ids)) < 2:
                reject(
                    "HSRP requires two distinct devices and a group in 0..255.",
                    group.id,
                )
            for device_id, priority in group.priority_by_device.items():
                if device_id not in group.device_ids:
                    reject(
                        f"HSRP priority references non-member {device_id!r}.", group.id
                    )
                if not 0 <= priority <= 255:
                    reject(
                        f"Invalid HSRP priority {priority} for {device_id}.", group.id
                    )
        routing_domains = [*intent.routing_domains]
        if intent.routing is not None:
            routing_domains.append(intent.routing)
        for routing in routing_domains:
            if routing.process_id < 1 or routing.eigrp_as_number < 1:
                reject(
                    "Routing process and EIGRP AS numbers must be positive.", intent.id
                )

    @staticmethod
    def _bind_security(
        intent: ControlPlaneIntent,
        security_plan: SecurityPlan,
        record: PlanningRecord,
    ) -> None:
        """Bind only the E8 actions of the policies that this intent consumes."""
        requested = set(intent.security_policy_ids)
        for action in security_plan.actions:
            if getattr(action, "policy_id", "") in requested:
                record.require("security", action.id, security_plan.semantic_hash)

    @staticmethod
    def _gate_capabilities(
        actions: list[ControlPlaneAction],
        expectations: list[ControlPlaneVerificationExpectation],
        capabilities: dict[str, ControlPlaneCapabilityProfile],
        record: PlanningRecord,
    ) -> None:
        """Report each model and dimension once, at its first use.

        An unsupported configuration withholds the plan. An unsupported or
        unknown verification only limits what the plan can later prove.
        """

        def status_of(
            model: str, dimension: ControlPlaneCapabilityDimension
        ) -> SecurityCapabilityStatus:
            profile = capabilities.get(model)
            return (
                profile.status(dimension)
                if profile
                else SecurityCapabilityStatus.UNKNOWN
            )

        reported: set[tuple[str, ControlPlaneCapabilityDimension]] = set()
        for action in actions:
            dimension = action.required_capability
            if (action.model, dimension) in reported:
                continue
            reported.add((action.model, dimension))
            status = status_of(action.model, dimension)
            if status is SecurityCapabilityStatus.SUPPORTED:
                continue
            if status is SecurityCapabilityStatus.UNSUPPORTED:
                record.error(
                    ConfigurationIssueCode.CONTROL_PLANE_CAPABILITY_UNSUPPORTED,
                    f"{action.model}:{dimension.value} is unsupported.",
                    action.id,
                    model=action.model,
                    capability=dimension.value,
                )
            else:
                record.warning(
                    ConfigurationIssueCode.CONTROL_PLANE_CAPABILITY_UNKNOWN,
                    f"{action.model}:{dimension.value} is {status.value}.",
                    action.id,
                    model=action.model,
                    capability=dimension.value,
                )
        model_by_action_id = {item.id: item.model for item in actions}
        reported.clear()
        for expectation in expectations:
            model = model_by_action_id.get(expectation.action_id)
            dimension = expectation.required_capability
            if model is None or (model, dimension) in reported:
                continue
            reported.add((model, dimension))
            status = status_of(model, dimension)
            if status is SecurityCapabilityStatus.SUPPORTED:
                continue
            record.warning(
                ConfigurationIssueCode.CONTROL_PLANE_CAPABILITY_UNSUPPORTED
                if status is SecurityCapabilityStatus.UNSUPPORTED
                else ConfigurationIssueCode.CONTROL_PLANE_CAPABILITY_UNKNOWN,
                f"{model}:{dimension.value} verification is {status.value}.",
                expectation.id,
                model=model,
                capability=dimension.value,
            )

    @staticmethod
    def _order_actions(
        actions: list[ControlPlaneAction], record: PlanningRecord
    ) -> list[ControlPlaneAction]:
        """Order by dependency, keeping emission order when that fails."""
        try:
            return order_dependency_actions(actions)
        except ConfigurationDependencyError as exc:
            record.error(
                ConfigurationIssueCode.DEPENDENCY_CYCLE
                if "cycle" in str(exc).casefold()
                else ConfigurationIssueCode.DEPENDENCY_MISSING,
                str(exc),
                ",".join(exc.action_ids),
            )
            return actions

    @staticmethod
    def _deduplicate_issues(
        issues: list[ConfigurationIssue],
    ) -> list[ConfigurationIssue]:
        unique = {
            (item.severity.value, item.code.value, item.subject, item.message): item
            for item in issues
        }
        return [unique[key] for key in sorted(unique)]

    @staticmethod
    def _bind_action_prerequisites(
        actions: list[ControlPlaneAction],
        expectations: list[ControlPlaneVerificationExpectation],
    ) -> None:
        """Derive applied-action prerequisites and keep the semantic ones.

        A planner may attach a prerequisite of another kind, such as the exact
        route that a declared flow needs. Replacing the list would lose it
        without any visible failure.
        """
        for action in actions:
            action.apply_dependencies = list(action.depends_on)
        for expectation in expectations:
            preserved = [
                prerequisite
                for prerequisite in expectation.verification_prerequisites
                if prerequisite.kind is not PrerequisiteKind.ACTION_APPLIED
            ]
            applied = sorted({expectation.action_id, *expectation.depends_on})
            expectation.verification_prerequisites = [
                *(
                    VerificationPrerequisite(
                        kind=PrerequisiteKind.ACTION_APPLIED, reference_id=identifier
                    )
                    for identifier in applied
                ),
                *preserved,
            ]

    @staticmethod
    def _build_plan(
        intent: ControlPlaneIntent,
        sources: PlanningSources,
        security_plan: SecurityPlan | None,
        actions: list[ControlPlaneAction],
        expectations: list[ControlPlaneVerificationExpectation],
        scenarios: list[LinkFailureScenario],
        catalog: FailureDomainCatalog,
        record: PlanningRecord,
    ) -> ControlPlanePlan:
        topology = sources.topology
        configuration = sources.configuration
        plan = ControlPlanePlan(
            id=f"control-plane_{topology.id or topology.physical_identity_hash[:16]}",
            source_topology_id=topology.id,
            source_topology_hash=topology.physical_identity_hash,
            source_topology_hash_schema=_topology_hash_schema(topology),
            source_configuration_id=configuration.id,
            source_configuration_hash=configuration.semantic_hash,
            source_security_id=security_plan.id if security_plan is not None else "",
            source_security_hash=(
                security_plan.semantic_hash if security_plan is not None else ""
            ),
            security_policy_ids=sorted(set(intent.security_policy_ids)),
            actions=actions,
            foundational_requirements=sorted(
                record.foundations.values(), key=lambda item: item.id
            ),
            verification_expectations=sorted(
                expectations,
                key=lambda item: (item.kind.value, item.device_id, item.id),
            ),
            failure_scenarios=sorted(scenarios, key=lambda item: item.id),
            failure_domain_catalog=catalog,
        )
        plan.semantic_hash = control_plane_plan_semantic_hash(plan)
        return plan

    @staticmethod
    def _result(
        plan: ControlPlanePlan | None,
        actions: list[ControlPlaneAction],
        expectations: list[ControlPlaneVerificationExpectation],
        scenarios: list[LinkFailureScenario],
        sources: PlanningSources,
        security_hash: str,
        issues: list[ConfigurationIssue],
    ) -> ControlPlaneCompileResult:
        summary = ControlPlaneCompileSummary(
            control_plane_plan_id=plan.id if plan else "",
            semantic_hash=plan.semantic_hash if plan else "",
            source_topology_hash=sources.topology.physical_identity_hash,
            source_topology_hash_schema=_topology_hash_schema(sources.topology),
            source_configuration_hash=sources.configuration.semantic_hash,
            source_security_hash=security_hash,
            action_count=len(actions),
            actions_by_type=control_plane_action_type_counts(actions),
            dependencies=sum(len(item.depends_on) for item in actions),
            verification_count=len(expectations),
            failure_scenario_count=len(scenarios),
            warnings=sum(
                item.severity is ConfigurationIssueSeverity.WARNING for item in issues
            ),
            errors=sum(
                item.severity is ConfigurationIssueSeverity.ERROR for item in issues
            ),
        )
        return ControlPlaneCompileResult(
            plan=plan,
            semantic_hash=plan.semantic_hash if plan else "",
            summary=summary,
            issues=issues,
        )


def _topology_hash_schema(topology: TopologyPlan) -> str:
    return (
        "physical-topology-v2" if topology.physical_topology_hash else "legacy-full-v1"
    )


def control_plane_plan_semantic_hash(plan: ControlPlanePlan) -> str:
    """Return the canonical identity for a product-owned E9 plan projection."""
    payload = plan.model_dump(mode="json")
    payload["semantic_hash"] = ""
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
