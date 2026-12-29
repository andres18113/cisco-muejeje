"""Aplicación E6 con preflight, DAG y verificación conductual independiente."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from ipaddress import IPv4Address, ip_address
from time import monotonic
from typing import Protocol

from ...domain.enterprise.models.capabilities import CapabilityStatus
from ...domain.enterprise.models.configuration_runtime import (
    ActionApplicationResult,
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
    ConfigurationRuntimeContext,
    MutationDecision,
    MutationResidue,
    RuntimeActionMutation,
    RuntimeConfigurationTarget,
    decide_mutation,
    sanitized_mutation_snapshot,
)
from ...domain.enterprise.models.deployment import (
    DeploymentIdentityError,
    DeploymentManifest,
    requires_deployment_manifest,
    resolve_manifest_targets,
    validate_manifest_environment,
)
from ...domain.enterprise.models.evidence import (
    ReadinessStatus,
)
from ...domain.enterprise.models.execution import (
    DispatchFact,
    FootprintFact,
    PostconditionFact,
    ResultFact,
    TransitionFact,
    journal_from_action_results,
    satisfies_apply_dependency,
)
from ...domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    ServiceAction,
    ServiceCapabilityRecord,
    ServiceEvidenceKind,
    ServicePlan,
    ServiceVerificationExpectation,
    ServiceVerificationKind,
)
from ...domain.enterprise.models.service_runtime import (
    ObservationFact,
    RuntimeServiceVerification,
    ServiceApplicationResult,
    ServiceOutcome,
    ServiceVerificationResult,
    evidence_from_service_verification,
)
from ...domain.enterprise.models.verification import (
    PrerequisiteKind,
    VerificationPrerequisite,
    order_verification_expectations,
    prerequisites_satisfied,
)
from ...domain.enterprise.services.configuration_dependencies import (
    ConfigurationDependencyError,
    order_dependency_actions,
)
from ...domain.enterprise.services.dhcp_lease_evidence import normalized_mac
from ...domain.enterprise.services.service_access_readiness import (
    CAUSE_READINESS_NOT_DECLARED,
    HTTP_REQUEST_KINDS,
    ReadinessDependentResult,
)
from ...domain.enterprise.services.service_capability_resolution import (
    resolve_action_capability,
    resolve_verification_capability,
)
from ...domain.enterprise.services.service_request_order import (
    LATER_TRAFFIC_PHASE,
    request_phases,
)
from .named_mail_trial import _NamedSetupExecution, consume_named_setup
from .recover_dhcp_clients import DhcpRecoveryResult
from .service_access_readiness_gate import (
    ReadinessNotRequired,
    ServiceAccessReadinessGate,
)

#: Either the gate that must admit a client request, or the explicit statement
#: that this caller takes that evidence itself. `None` is a third state and the
#: default: it means the caller declared nothing, and it BLOCKS every client
#: request rather than allowing one. See `ServiceApplicator.apply`.
_ReadinessDecision = ServiceAccessReadinessGate | ReadinessNotRequired


def bind_routed_lease_result(
    readiness: _ReadinessDecision | None,
    expectation: ServiceVerificationExpectation,
    result: ServiceVerificationResult,
) -> ServiceVerificationResult:
    """Bind only a fresh stable physical-pool lease to routed readiness."""
    if (
        not isinstance(readiness, ServiceAccessReadinessGate)
        or expectation.kind is not ServiceVerificationKind.DHCP_LEASE
        or not readiness.requires_lease_binding(expectation.client_device_id)
        or result.status is not ActionExecutionStatus.VERIFIED
    ):
        return result
    observed = result.observed
    address = observed.get("client_ipv4")
    mask = observed.get("client_netmask")
    mac = observed.get("client_mac")
    samples = observed.get("stable_samples")
    if (
        result.observation is not ObservationFact.OBSERVED
        or result.claim_level != "attributed_to_effective_server_pool"
        or not result.fresh_evidence
        or not isinstance(address, str)
        or not isinstance(mask, str)
        or not isinstance(mac, str)
        or not normalized_mac(mac)
        or isinstance(samples, bool)
        or not isinstance(samples, int)
        or samples < 2
    ):
        return result.model_copy(
            update={
                "status": ActionExecutionStatus.UNKNOWN,
                "failure_code": ConfigurationFailureCode.OUTCOME_UNKNOWN,
                "observation": ObservationFact.INCONCLUSIVE,
                "cause": "routed_lease_identity_unusable",
            }
        )
    expected_pool = expectation.expected.get("effective_pool_name")
    if not isinstance(expected_pool, str) or not expected_pool:
        return result.model_copy(
            update={
                "status": ActionExecutionStatus.UNKNOWN,
                "failure_code": ConfigurationFailureCode.OUTCOME_UNKNOWN,
                "observation": ObservationFact.INCONCLUSIVE,
                "cause": "routed_lease_expected_pool_unreadable",
            }
        )
    if observed.get("effective_pool_name") != expected_pool:
        return result.model_copy(
            update={
                "status": ActionExecutionStatus.FAILED,
                "failure_code": ConfigurationFailureCode.BEHAVIORAL_VERIFICATION_FAILED,
                "observation": ObservationFact.CONTRADICTED,
                "cause": "routed_lease_physical_pool_mismatch",
            }
        )
    try:
        lease_address = ip_address(address)
        first = ip_address(str(expectation.expected["lease_start"]))
        last = ip_address(str(expectation.expected["lease_end"]))
        raw_exclusions = json.loads(
            str(expectation.expected.get("excluded_ranges_json", "[]"))
        )
        if not isinstance(raw_exclusions, list):
            raise ValueError("excluded ranges are not a list")
        exclusions = [
            (ip_address(item["start"]), ip_address(item["end"]))
            for item in raw_exclusions
            if isinstance(item, dict)
        ]
        if len(exclusions) != len(raw_exclusions):
            raise ValueError("excluded range is not an object")
        if not all(
            isinstance(item, IPv4Address) for item in (lease_address, first, last)
        ):
            raise ValueError("lease policy is not IPv4")
    except (ValueError, KeyError, TypeError):
        return result.model_copy(
            update={
                "status": ActionExecutionStatus.UNKNOWN,
                "failure_code": ConfigurationFailureCode.OUTCOME_UNKNOWN,
                "observation": ObservationFact.INCONCLUSIVE,
                "cause": "routed_lease_policy_unreadable",
            }
        )
    if not first <= lease_address <= last or any(
        start <= lease_address <= end for start, end in exclusions
    ):
        return result.model_copy(
            update={
                "status": ActionExecutionStatus.FAILED,
                "failure_code": ConfigurationFailureCode.BEHAVIORAL_VERIFICATION_FAILED,
                "observation": ObservationFact.CONTRADICTED,
                "cause": "routed_lease_outside_pool_window",
            }
        )
    try:
        readiness.bind_verified_lease(expectation.client_device_id, address, mask)
    except ValueError:
        return result.model_copy(
            update={
                "status": ActionExecutionStatus.FAILED,
                "failure_code": ConfigurationFailureCode.BEHAVIORAL_VERIFICATION_FAILED,
                "observation": ObservationFact.CONTRADICTED,
                "cause": "routed_lease_outside_policy_or_changed",
            }
        )
    return result


#: How a verification expectation touches the environment it reads. It decides
#: what may still run after the action it depends on left its outcome
#: unresolved: a read-only probe and a probe that creates and releases its own
#: client can both run again safely, while a probe that changes user-visible
#: state cannot be repeated on an unresolved prerequisite.
VERIFICATION_EFFECT_CLASSES: dict[ServiceVerificationKind, str] = {
    ServiceVerificationKind.DIRECT_SERVICE_STATE: "read_only",
    ServiceVerificationKind.NSLOOKUP: "owned_temporary",
    ServiceVerificationKind.HTTPS_BY_HOSTNAME: "owned_temporary",
    ServiceVerificationKind.DNS_RESOLUTION: "owned_temporary",
    ServiceVerificationKind.DNS_NEGATIVE_CONTROL: "owned_temporary",
    ServiceVerificationKind.HTTP_FETCH: "owned_temporary",
    ServiceVerificationKind.HTTPS_FETCH: "owned_temporary",
    ServiceVerificationKind.HTTP_BY_HOSTNAME: "owned_temporary",
    # A direct getter read on the client. It creates nothing and releases
    # nothing, which is why it may still run as a recovery read.
    ServiceVerificationKind.CLIENT_DNS_SERVER: "read_only",
    ServiceVerificationKind.CLIENT_GATEWAY: "read_only",
    ServiceVerificationKind.NTP_SYNC: "read_only",
    ServiceVerificationKind.TFTP_RETRIEVE: "read_only",
    # S2. Client getters and the server mailbox scan create nothing, so they
    # may run as recovery reads -- the scan after an unresolved send is
    # exactly that, and it never lifts the send's own uncertainty.
    ServiceVerificationKind.EMAIL_CLIENT_STATE: "read_only",
    ServiceVerificationKind.SMTP_DELIVERED: "read_only",
    # Observing `mailSent`/`mailReceived` would register an observer, and a
    # retrieval changes the recipient's client state: neither may run on an
    # unresolved prerequisite, and under the event fallback neither runs.
    ServiceVerificationKind.SMTP_SEND: "user_state",
    ServiceVerificationKind.POP3_RETRIEVE: "user_state",
    ServiceVerificationKind.EMAIL_END_TO_END: "user_state",
    # S3. Acquisition is an action; every verification kind below is a
    # bounded getter/scan and never starts or releases DHCP by itself.
    ServiceVerificationKind.ENDPOINT_DHCP_MODE: "read_only",
    ServiceVerificationKind.DHCP_SERVER_STATE: "read_only",
    ServiceVerificationKind.DHCP_LEASE: "read_only",
    ServiceVerificationKind.DHCP_LEASE_ATTRIBUTED: "read_only",
}

#: Verification failure code per status, split by whether the read was a
#: direct read-back of the service's own state or an independent behavioral
#: observation. Derived from the status, never from the reader's own opinion:
#: the runtime states what it observed and the applicator names the code.
_DIRECT_FAILURE_CODES = {
    ActionExecutionStatus.VERIFIED: ConfigurationFailureCode.NONE,
    ActionExecutionStatus.FAILED: ConfigurationFailureCode.VERIFICATION_FAILED,
    ActionExecutionStatus.UNKNOWN: ConfigurationFailureCode.OUTCOME_UNKNOWN,
    ActionExecutionStatus.UNOBSERVABLE: (
        ConfigurationFailureCode.DIRECT_READBACK_UNOBSERVABLE
    ),
    ActionExecutionStatus.PARTIAL: ConfigurationFailureCode.OBSERVABILITY_LIMITATION,
}

_BEHAVIORAL_FAILURE_CODES = {
    ActionExecutionStatus.VERIFIED: ConfigurationFailureCode.NONE,
    ActionExecutionStatus.FAILED: (
        ConfigurationFailureCode.BEHAVIORAL_VERIFICATION_FAILED
    ),
    ActionExecutionStatus.UNKNOWN: ConfigurationFailureCode.OUTCOME_UNKNOWN,
    ActionExecutionStatus.UNOBSERVABLE: (
        ConfigurationFailureCode.OBSERVABILITY_LIMITATION
    ),
    ActionExecutionStatus.PARTIAL: ConfigurationFailureCode.OBSERVABILITY_LIMITATION,
}


class ServiceRuntime(Protocol):
    """The port an E6 service runtime must implement."""

    def inventory(self) -> list[RuntimeConfigurationTarget]:
        """Return the devices the runtime can see."""

    def apply_actions(
        self,
        actions: Sequence[ServiceAction],
    ) -> list[RuntimeActionMutation]:
        """Apply one batch and report what was observed per action."""

    def verify(
        self,
        expectation: ServiceVerificationExpectation,
    ) -> RuntimeServiceVerification:
        """Observe one expectation."""


def _check_recovery_lease_identity(
    row: ServiceVerificationResult, expected_mac: str, expected_address: str = ""
) -> ServiceVerificationResult:
    """Require every reading of the stable-lease window to match the pinned lease.

    `expected_address` is empty for a client whose lease recovery did not confirm.
    A confirmed lease must also be joined to its own row in every sample (S19). A
    value that differs contradicts the pin; a value that was not read leaves the
    check unknown.
    """
    readings = json.loads(str(row.observed.get("client_readings_json", "[]")))
    if not isinstance(readings, list) or not all(
        isinstance(item, dict) for item in readings
    ):
        raise ValueError("DHCP recovery identity history is malformed.")
    observed = [
        *readings,
        {
            "mac": row.observed.get("client_mac"),
            "ipv4": row.observed.get("client_ipv4"),
        },
    ]
    macs = [item["mac"] for item in observed if isinstance(item.get("mac"), str)]
    pinned = expected_address != ""
    addresses = [item["ipv4"] for item in observed if isinstance(item.get("ipv4"), str)]
    joins = [item["join"] for item in readings if isinstance(item.get("join"), str)]
    if any(normalized_mac(mac) != normalized_mac(expected_mac) for mac in macs) or (
        pinned
        and (
            any(address != expected_address for address in addresses)
            or any(join != "exact" for join in joins)
        )
    ):
        return row.model_copy(
            update={
                "status": ActionExecutionStatus.FAILED,
                "observation": ObservationFact.CONTRADICTED,
                "failure_code": ConfigurationFailureCode.BEHAVIORAL_VERIFICATION_FAILED,
                "cause": "dhcp_recovery_lease_identity_changed",
                "claim_level": "",
            }
        )
    if (
        len(readings) < 2
        or len(macs) < len(observed)
        or (pinned and len(addresses) < len(observed))
        or (pinned and len(joins) < len(readings))
    ):
        return row.model_copy(
            update={
                "status": ActionExecutionStatus.UNKNOWN,
                "observation": ObservationFact.INCONCLUSIVE,
                "failure_code": ConfigurationFailureCode.OBSERVABILITY_LIMITATION,
                "cause": "dhcp_recovery_lease_identity_unobserved",
                "claim_level": "",
            }
        )
    return row


def _cold_request_sent(result: ServiceVerificationResult) -> bool:
    """Whether a cold HTTP-by-address row proves its request was dispatched.

    Positive evidence only: a VERIFIED fetch necessarily ran, and otherwise
    the reader must have recorded `request_started`, which it sets only after
    validating ownership, device, mode and a consistent boolean true from
    go(). A raw `go_result` is never enough: a malformed start answer can
    carry one. Blocked, skipped, or UNKNOWN/FAILED rows without that fact
    (`client_go_false`, a lost or malformed start) prove nothing was sent.
    """
    if result.status is ActionExecutionStatus.VERIFIED:
        return True
    return (result.observed or {}).get("request_started") is True


class ServiceApplicator:
    """Ejecuta un ServicePlan; nunca compila ni aplica configuración E5."""

    def __init__(self, runtime: ServiceRuntime) -> None:
        """Bind the applicator to one service runtime."""
        self._runtime = runtime
        #: The readiness decision of the current `apply` call: either a gate
        #: bound to this one invocation, or an explicit declaration that this
        #: caller takes its own forwarding evidence. Never `None`, so "no gate"
        #: cannot be the shape a call happens to have.
        self._readiness: _ReadinessDecision | None = None

    def apply(
        self,
        plan: ServicePlan,
        *,
        actual_source_topology_hash: str,
        actual_source_configuration_hash: str,
        foundational_statuses: dict[str, ActionExecutionStatus],
        capabilities: Mapping[str, ServiceCapabilityRecord] | None = None,
        runtime_context: ConfigurationRuntimeContext | None = None,
        deployment_manifest: DeploymentManifest | None = None,
        operational_readiness: _ReadinessDecision | None = None,
        retained_action_results: Sequence[ActionApplicationResult] = (),
        recover_dhcp: Callable[[set[str]], DhcpRecoveryResult] | None = None,
        withheld_clients: Mapping[str, str] | None = None,
        named_setup: _NamedSetupExecution | None = None,
    ) -> ServiceApplicationResult:
        """Apply one ServicePlan and return its full typed outcome.

        `operational_readiness` is the caller's readiness decision: the gate
        that must admit a client request before it is dispatched, or
        `ReadinessNotRequired` stating why this caller takes that evidence
        itself. Omitting it declares nothing, and declaring nothing BLOCKS every
        client request. That is deliberate: the default had to be the safe
        answer rather than the convenient one, so a caller that forgets the
        decision cannot dispatch an unobserved request, and the mistake shows up
        as a named refusal instead of a silent pass.

        `withheld_clients` names, by device, the clients whose DHCP mode was
        never written because their relay failed, and why. Every check of such a
        client is reported as blocked by that cause and is never requested.
        """
        withheld_clients = withheld_clients or {}
        started = monotonic()
        self._readiness = operational_readiness
        if isinstance(operational_readiness, ServiceAccessReadinessGate):
            # Claims the gate for this application. A gate already used by
            # another one refuses here, before any effect.
            operational_readiness.begin_invocation()
        runtime_context = runtime_context or ConfigurationRuntimeContext()
        deployment_id = deployment_manifest.deployment_id if deployment_manifest else ""
        if not consume_named_setup(named_setup, plan, deployment_manifest):
            return self._failure(
                plan,
                ConfigurationFailureCode.CAPABILITY_UNKNOWN,
                "Private named setup has no current admission.",
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        if actual_source_topology_hash != plan.source_topology_hash:
            return self._failure(
                plan,
                ConfigurationFailureCode.SOURCE_TOPOLOGY_MISMATCH,
                "ServicePlan source hash does not match the deployed E4 topology.",
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        if (
            deployment_manifest is not None
            and deployment_manifest.physical_topology_hash != plan.source_topology_hash
        ):
            return self._failure(
                plan,
                ConfigurationFailureCode.TARGET_IDENTITY_MISMATCH,
                "DeploymentManifest physical topology hash does not match ServicePlan.",
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        if deployment_manifest is None and requires_deployment_manifest(
            plan.source_topology_hash_schema
        ):
            return self._failure(
                plan,
                ConfigurationFailureCode.DEPLOYMENT_MANIFEST_REQUIRED,
                "ServicePlan uses physical-topology-v2 identity and requires a "
                "DeploymentManifest; name-only runtime fallback is legacy-only.",
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        if deployment_manifest is not None:
            try:
                validate_manifest_environment(
                    deployment_manifest,
                    runtime_context.environment_fingerprint,
                )
            except DeploymentIdentityError as exc:
                return self._failure(
                    plan,
                    ConfigurationFailureCode.ENVIRONMENT_FINGERPRINT_MISMATCH,
                    str(exc),
                    context=runtime_context,
                    deployment_id=deployment_id,
                    started=started,
                )
        if actual_source_configuration_hash != plan.source_configuration_hash:
            return self._failure(
                plan,
                ConfigurationFailureCode.SOURCE_CONFIGURATION_MISMATCH,
                "ServicePlan source hash does not match the applied E5 configuration.",
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        try:
            ordered = order_dependency_actions(plan.actions)
        except ConfigurationDependencyError as exc:
            return self._failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                str(exc),
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        if [item.id for item in ordered] != [item.id for item in plan.actions]:
            return self._failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                "ServicePlan actions are not in deterministic dependency order.",
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        missing_foundation = sorted(
            item.configuration_action_id
            for item in plan.foundational_requirements
            if foundational_statuses.get(item.configuration_action_id)
            is not ActionExecutionStatus.VERIFIED
            and not (
                item.kind == "endpoint_dhcp_mode" and item.device_id in withheld_clients
            )
        )
        if missing_foundation:
            return self._failure(
                plan,
                ConfigurationFailureCode.FOUNDATIONAL_CONFIGURATION_MISSING,
                "Foundational E5 actions are not VERIFIED: "
                + ", ".join(missing_foundation),
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        actions_by_id = {item.id: item for item in plan.actions}
        retained_ids = [item.action_id for item in retained_action_results]
        retained_decisions: dict[str, MutationDecision] = {}
        retained_errors: list[str] = []
        if len(retained_ids) != len(set(retained_ids)):
            retained_errors.append("duplicate retained action result identity")
        for row in retained_action_results:
            action = actions_by_id.get(row.action_id)
            snapshot = row.received_mutation
            if action is None:
                retained_errors.append(
                    f"retained action result {row.action_id!r} is absent from the plan"
                )
                continue
            if snapshot is None or snapshot.action_id != row.action_id:
                retained_errors.append(
                    f"retained action result {row.action_id!r} has no exact input snapshot"
                )
                continue
            decision = decide_mutation(snapshot)
            agrees = (
                row.operation is action.operation
                and snapshot.operation is action.operation
                and row.status is decision.status
                and row.failure_code is decision.failure_code
                and row.disposition is decision.disposition
                and row.dispatch is snapshot.dispatch
                and row.result is snapshot.result
                and row.postcondition is snapshot.postcondition
                and row.transition is snapshot.transition
                and row.footprint is snapshot.footprint
                and row.attempted is snapshot.attempted
                and row.residual_change is (decision.residue is MutationResidue.CHANGED)
                and row.cause == decision.cause
                and decision.frontier
            )
            if not agrees:
                retained_errors.append(
                    f"retained action result {row.action_id!r} does not reproduce "
                    "its canonical decision"
                )
                continue
            retained_decisions[row.action_id] = decision
        if retained_errors:
            return self._failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                *retained_errors,
                context=runtime_context,
                started=started,
                deployment_id=deployment_id,
            )
        try:
            runtime_inventory = self._runtime.inventory()
        except Exception as exc:
            return self._failure(
                plan,
                ConfigurationFailureCode.SESSION_FAILED,
                f"Runtime inventory failed: {exc}",
                context=runtime_context,
                deployment_id=deployment_id,
                started=started,
            )
        deployed_names: dict[str, str] = {}
        if deployment_manifest is not None:
            semantic_device_ids = (
                [item.device_id for item in plan.foundational_requirements]
                + [item.host_device_id for item in plan.actions]
                + [
                    identifier
                    for item in plan.verification_expectations
                    for identifier in (item.host_device_id, item.client_device_id)
                    if identifier
                ]
            )
            try:
                semantic_targets = resolve_manifest_targets(
                    deployment_manifest,
                    physical_topology_hash=plan.source_topology_hash,
                    semantic_device_ids=semantic_device_ids,
                    inventory=runtime_inventory,
                )
            except DeploymentIdentityError as exc:
                return self._failure(
                    plan,
                    ConfigurationFailureCode.TARGET_IDENTITY_MISMATCH,
                    str(exc),
                    context=runtime_context,
                    deployment_id=deployment_id,
                    started=started,
                )
            deployed_names = {
                identifier: target.device_name
                for identifier, target in semantic_targets.items()
            }
            targets = semantic_targets
        else:
            inventory_by_name = {item.device_name: item for item in runtime_inventory}
            deployed_names = {
                item.device_id: item.device_name
                for item in plan.foundational_requirements
            }
            deployed_names.update(
                {item.host_device_id: item.host_device_name for item in plan.actions}
            )
            deployed_names.update(
                {
                    identifier: name
                    for item in plan.verification_expectations
                    for identifier, name in (
                        (item.host_device_id, item.host_device_name),
                        (item.client_device_id, item.client_device_name),
                    )
                    if identifier
                }
            )
            targets = {
                item.device_id: inventory_by_name[item.device_name]
                for item in plan.foundational_requirements
                if item.device_name in inventory_by_name
            }
        target_errors = []
        for requirement in plan.foundational_requirements:
            target = targets.get(requirement.device_id)
            if target is None:
                target_errors.append(f"Target {requirement.device_name} was not found.")
            elif target.model.casefold() != requirement.model.casefold():
                target_errors.append(
                    f"Target {requirement.device_name} model {target.model} does not match "
                    f"{requirement.model}."
                )
        if target_errors:
            code = (
                ConfigurationFailureCode.TARGET_IDENTITY_MISMATCH
                if any("model" in item.casefold() for item in target_errors)
                else ConfigurationFailureCode.TARGET_NOT_FOUND
            )
            return self._failure(
                plan,
                code,
                *sorted(target_errors),
                context=runtime_context,
                started=started,
                deployment_id=deployment_id,
            )

        capabilities = capabilities or {}
        results: dict[str, ActionApplicationResult] = {
            item.action_id: item.model_copy(deep=True)
            for item in retained_action_results
        }
        # One decision per mutation row, computed once and reused. A second
        # call would be a second chance to disagree, and an audit
        # re-evaluation must run on the retained input snapshot instead.
        decisions: dict[str, MutationDecision] = dict(retained_decisions)
        for action in plan.actions:
            if action.id in results:
                continue
            # Resolved on the model that actually hosts the action, through the
            # one resolution compilation and admission also use.
            resolution = resolve_action_capability(capabilities, action)
            if resolution.is_supported:
                continue
            failure = (
                ConfigurationFailureCode.CAPABILITY_UNSUPPORTED
                if resolution.support is CapabilityStatus.UNSUPPORTED
                else ConfigurationFailureCode.CAPABILITY_UNKNOWN
            )
            results[action.id] = ActionApplicationResult(
                action_id=action.id,
                status=ActionExecutionStatus.SKIPPED,
                failure_code=failure,
                message=f"{resolution.key} is {resolution.support.value}.",
            )

        pending = [item for item in plan.actions if item.id not in results]
        staged_verification: dict[str, ServiceVerificationResult] = {
            item.id: self._blocked_check(item, withheld_clients[item.client_device_id])
            for item in plan.verification_expectations
            if item.client_device_id in withheld_clients
        }
        staged_recovery_limitations: list[str] = []
        expectations_by_id = {item.id: item for item in plan.verification_expectations}
        while pending:
            progress = False
            stage_ids = {
                identifier
                for action in pending
                for identifier in action.verification_dependencies
                if identifier not in staged_verification
                and identifier in expectations_by_id
                and expectations_by_id[identifier].action_id in results
            }
            if stage_ids:
                staged_rows, stage_limitations = self._verify(
                    plan,
                    results,
                    capabilities,
                    deployed_names,
                    decisions,
                    retained_results=staged_verification,
                    only_ids=stage_ids,
                )
                for item in staged_rows:
                    staged_verification[item.expectation_id] = item
                staged_recovery_limitations.extend(stage_limitations)
                progress = bool(staged_rows)
            for action in list(pending):
                failed_dependencies = [
                    dependency
                    for dependency in action.depends_on
                    if dependency in results
                    and not self._effect_established(dependency, decisions, results)
                ]
                if failed_dependencies:
                    results[action.id] = ActionApplicationResult(
                        action_id=action.id,
                        status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        message="Blocked by: "
                        + ", ".join(
                            self._blocked_message(dependency, decisions, results)
                            for dependency in sorted(failed_dependencies)
                        ),
                    )
                    pending.remove(action)
                    progress = True
                    continue
                failed_verifications = [
                    dependency
                    for dependency in action.verification_dependencies
                    if dependency in staged_verification
                    and staged_verification[dependency].status
                    is not ActionExecutionStatus.VERIFIED
                ]
                if failed_verifications:
                    results[action.id] = ActionApplicationResult(
                        action_id=action.id,
                        status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        message="Blocked by: "
                        + ", ".join(
                            f"verification_not_verified:{identifier}"
                            for identifier in sorted(failed_verifications)
                        ),
                    )
                    pending.remove(action)
                    progress = True
            ready = [
                item
                for item in pending
                if all(
                    dependency in results
                    and self._effect_established(dependency, decisions, results)
                    for dependency in item.depends_on
                )
                and all(
                    dependency in staged_verification
                    and staged_verification[dependency].status
                    is ActionExecutionStatus.VERIFIED
                    for dependency in item.verification_dependencies
                )
            ]
            if ready:
                first = ready[0]
                batch = [
                    item
                    for item in ready
                    if item.phase == first.phase
                    and item.host_device_id == first.host_device_id
                ]
                try:
                    runtime_batch = [
                        item.model_copy(
                            update={
                                "host_device_name": deployed_names[item.host_device_id],
                            }
                        )
                        for item in batch
                    ]
                    mutation_rows = self._runtime.apply_actions(runtime_batch)
                    mutation_ids = [item.action_id for item in mutation_rows]
                    expected_ids = {item.id for item in batch}
                    invalid_result_set = len(mutation_ids) != len(
                        set(mutation_ids)
                    ) or bool(set(mutation_ids) - expected_ids)
                    mutations = (
                        {
                            item.id: self._session_failed_mutation(
                                item, "InvalidRuntimeMutationResultSet"
                            )
                            for item in batch
                        }
                        if invalid_result_set
                        else {item.action_id: item for item in mutation_rows}
                    )
                except Exception as exc:
                    mutations = {
                        item.id: self._session_failed_mutation(
                            item,
                            type(exc).__name__,
                        )
                        for item in batch
                    }
                # Whatever the batch did, it may have changed its hosts; a
                # readiness answer that depended on them is observed again.
                self._invalidate_readiness(item.host_device_id for item in batch)
                for item in batch:
                    mutation = mutations.get(item.id)
                    if mutation is None:
                        # TD-12.2. This port holds no acceptance evidence for
                        # the missing item, so it must not conclude row 7,
                        # which asserts a proven ACCEPTED, CORRELATED
                        # envelope. An absent item is a runtime-boundary
                        # contract error and takes the row 15 uncertainty
                        # path: the command may have run, and an empty list
                        # from a runtime that dispatched nothing is not proof
                        # of dispatch either way.
                        mutation = self._session_failed_mutation(
                            item,
                            "MissingRuntimeMutationResult",
                        )
                    decision = decide_mutation(mutation)
                    decisions[item.id] = decision
                    results[item.id] = ActionApplicationResult(
                        action_id=item.id,
                        status=decision.status,
                        failure_code=decision.failure_code,
                        message=mutation.message,
                        batch_id=mutation.batch_id,
                        operation=item.operation,
                        disposition=decision.disposition,
                        dispatch=mutation.dispatch,
                        result=mutation.result,
                        postcondition=mutation.postcondition,
                        transition=mutation.transition,
                        footprint=mutation.footprint,
                        attempted=mutation.attempted,
                        residual_change=decision.residue is MutationResidue.CHANGED,
                        cause=decision.cause,
                        received_mutation=sanitized_mutation_snapshot(mutation),
                    )
                    pending.remove(item)
                progress = True
            if not progress:
                for item in pending:
                    results[item.id] = ActionApplicationResult(
                        action_id=item.id,
                        status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        message="No executable dependency frontier remained.",
                    )
                break

        action_results = [results[item.id] for item in plan.actions]
        limitations = [
            f"residue_unknown:{identifier}:{decision.cause or decision.row}"
            for identifier, decision in sorted(decisions.items())
            if decision.residue is MutationResidue.UNKNOWN
        ]
        limitations.extend(staged_recovery_limitations)
        dhcp_recovery = (
            recover_dhcp(
                {
                    identifier
                    for identifier in results
                    if self._effect_established(identifier, decisions, results)
                }
                if not any(decision.sticky for decision in decisions.values())
                else set()
            )
            if recover_dhcp is not None
            else DhcpRecoveryResult()
        )
        for item in plan.verification_expectations:
            if (
                item.id in dhcp_recovery.blocked
                and item.client_device_id not in withheld_clients
            ):
                staged_verification[item.id] = self._blocked_check(
                    item, dhcp_recovery.blocked[item.id]
                )
        verification, recovery_limitations = self._verify(
            plan,
            results,
            capabilities,
            deployed_names,
            decisions,
            retained_results=staged_verification,
            dhcp_recovery=dhcp_recovery,
        )
        limitations.extend(recovery_limitations)
        limitations = list(dict.fromkeys(limitations))
        outcomes = self._outcomes(plan, results, verification)
        journal = journal_from_action_results(
            plan_id=plan.id,
            deployment_id=deployment_id,
            actions=list(plan.actions),
            results=action_results,
        )
        sticky = sorted(
            identifier for identifier, decision in decisions.items() if decision.sticky
        )
        if sticky:
            # Exactly the decisions that said so. No field predicate
            # re-derives this: the flag is an output of the decision, and
            # re-deriving it from fields is how a row could be sticky in one
            # place and not in another.
            journal.mark_transport_unknown(
                "transport_unknown: " + ", ".join(sticky),
            )
        if dhcp_recovery.outcome_unknown:
            journal.mark_transport_unknown("dhcp_recovery_outcome_unknown")
        status, failure_code = self._overall(
            action_results,
            outcomes,
            transport_unknown=bool(sticky) or dhcp_recovery.outcome_unknown,
        )
        if sticky:
            limitations.extend(
                f"transport_unknown:{identifier}" for identifier in sticky
            )
        expectations_by_id = {item.id: item for item in plan.verification_expectations}
        evidence_records = [
            evidence_from_service_verification(
                item,
                identifier=f"evidence/{item.expectation_id}",
                subject=item.service_id,
                claim=expectations_by_id[item.expectation_id].kind.value,
                backend=runtime_context.evidence_backend,
                backend_version=runtime_context.evidence_backend_version,
                environment_fingerprint=runtime_context.environment_semantic_hash,
                capability_snapshot_hash=runtime_context.capability_snapshot_hash,
            )
            for item in verification
        ]
        return ServiceApplicationResult(
            service_plan_id=plan.id,
            service_semantic_hash=plan.semantic_hash,
            source_topology_hash=plan.source_topology_hash,
            source_configuration_hash=plan.source_configuration_hash,
            runtime_context=runtime_context,
            status=status,
            failure_code=failure_code,
            action_results=action_results,
            verification_results=verification,
            services=outcomes,
            deployment_id=deployment_id,
            execution_journal=journal,
            dirty_state=journal.dirty_state,
            evidence_records=evidence_records,
            limitations=limitations,
            duration_ms=int((monotonic() - started) * 1000),
        )

    @staticmethod
    def _session_failed_mutation(
        action: ServiceAction,
        type_name: str,
    ) -> RuntimeActionMutation:
        """Build the row 15 fact tuple for one action of a failed batch.

        Row 15, not `applied=False` with FAILED. FAILED is a definite local
        negative -- the payload never left the process -- and a runtime that
        raised after dispatching cannot support that claim. The postcondition
        and the transition are UNOBSERVED, `attempted` stays None, and the
        decision turns this into UNKNOWN with SESSION_FAILED and a sticky
        flag.
        """
        return RuntimeActionMutation(
            action_id=action.id,
            applied=False,
            operation=action.operation,
            dispatch=DispatchFact.UNSPECIFIED,
            result=ResultFact.NOT_APPLICABLE,
            postcondition=PostconditionFact.UNOBSERVED,
            transition=TransitionFact.UNOBSERVED,
            footprint=FootprintFact.NOT_APPLICABLE,
            attempted=None,
            cause=f"exception:{type_name}",
            message=f"The service runtime raised {type_name} for this batch.",
        )

    @staticmethod
    def _effect_established(
        action_id: str,
        decisions: dict[str, MutationDecision],
        results: dict[str, ActionApplicationResult],
    ) -> bool:
        """Whether a dependent may proceed on this action's outcome.

        The decision's `frontier` is the only input. The raw `postcondition`
        field is never consulted: a SATISFIED postcondition inside an
        inconsistent tuple is exactly the value that must grant nothing, and
        reading the field directly is how it would have granted something.
        """
        decision = decisions.get(action_id)
        if decision is not None:
            return bool(decision.frontier)
        result = results.get(action_id)
        return result is not None and satisfies_apply_dependency(result.status)

    @staticmethod
    def _blocked_message(
        dependency: str,
        decisions: dict[str, MutationDecision],
        results: dict[str, ActionApplicationResult],
    ) -> str:
        """Name why a prerequisite did not open the frontier.

        Unresolved and unsatisfied are different problems and lead to
        different operator actions, so they get different messages.
        """
        result = results.get(dependency)
        decision = decisions.get(dependency)
        unsatisfied = (
            result is not None
            and result.postcondition is PostconditionFact.UNSATISFIED
            and decision is not None
            and decision.row != "inconsistent"
        )
        if unsatisfied:
            return f"prerequisite_unsatisfied:{dependency}"
        return f"prerequisite_outcome_unknown:{dependency}"

    @staticmethod
    def _blocked_check(
        item: ServiceVerificationExpectation, cause: str
    ) -> ServiceVerificationResult:
        """Report one check that was not requested because of an earlier cause."""
        return ServiceVerificationResult(
            expectation_id=item.id,
            service_id=item.service_id,
            status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
            failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
            evidence_kind=item.evidence_kind,
            observation=ObservationFact.NOT_ATTEMPTED,
            cause=cause,
        )

    def _verify(
        self,
        plan,
        action_results,
        capabilities,
        deployed_names,
        decisions,
        *,
        retained_results: dict[str, ServiceVerificationResult] | None = None,
        only_ids: set[str] | None = None,
        dhcp_recovery: DhcpRecoveryResult | None = None,
    ):
        """Observe every expectation the frontier and the capabilities admit.

        Returns the rows plus the limitations that recovery reads added, so a
        run that read anything after an unresolved action says so in its own
        result rather than only in a message.
        """
        results: dict[str, ServiceVerificationResult] = dict(retained_results or {})
        recovery_limitations: list[str] = []
        services = {item.id: item for item in plan.services}
        action_statuses = {
            identifier: result.status for identifier, result in action_results.items()
        }
        dag_expectations = [
            expectation
            if expectation.verification_prerequisites
            else expectation.model_copy(
                update={
                    "verification_prerequisites": [
                        VerificationPrerequisite(
                            kind=PrerequisiteKind.ACTION_APPLIED,
                            reference_id=expectation.action_id,
                        ),
                        *[
                            VerificationPrerequisite(
                                kind=PrerequisiteKind.VERIFICATION_VERIFIED,
                                reference_id=identifier,
                            )
                            for identifier in expectation.depends_on
                        ],
                    ],
                }
            )
            for expectation in plan.verification_expectations
        ]
        try:
            # SP-1: every HTTP-by-IP request, and every read that sends
            # nothing, runs before the first DNS query or other traffic.
            phases = request_phases(dag_expectations)
            ordered = order_verification_expectations(
                dag_expectations, rank=lambda item: phases[item.id]
            )
        except Exception as exc:
            return (
                [
                    ServiceVerificationResult(
                        expectation_id=expectation.id,
                        service_id=expectation.service_id,
                        status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        evidence_kind=expectation.evidence_kind,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        message=str(exc),
                    )
                    for expectation in plan.verification_expectations
                ],
                [],
            )
        native_group_json: dict[str, str] = {}
        # The physical pools this plan writes to each DHCP host. A process with
        # several pools shares its exclusions, so readers need the whole set.
        host_pools: dict[str, list[dict]] = {}
        for action in plan.actions:
            if isinstance(action, ConfigureServerDhcpPool):
                host_pools.setdefault(action.host_device_id, []).append(
                    {
                        "pool_name": action.effective_pool_name or action.pool_name,
                        "excluded_ranges": [
                            item.model_dump(mode="json")
                            for item in action.excluded_ranges
                        ],
                    }
                )
        host_pools_json = {
            host: json.dumps(
                sorted(pools, key=lambda item: item["pool_name"]),
                sort_keys=True,
                separators=(",", ":"),
            )
            for host, pools in host_pools.items()
            if len(pools) > 1
        }
        # SP1-03 at dispatch: a client's cold HTTP-by-address requests, so its
        # later traffic can be held until each of them was actually sent.
        cold_by_client: dict[str, list[str]] = {}
        for item in ordered:
            if (
                item.kind is ServiceVerificationKind.HTTP_FETCH
                and item.client_device_id
            ):
                cold_by_client.setdefault(item.client_device_id, []).append(item.id)
        for expectation in ordered:
            if expectation.id in results:
                continue
            if only_ids is not None and expectation.id not in only_ids:
                continue
            prerequisites = expectation.verification_prerequisites or [
                VerificationPrerequisite(
                    kind=PrerequisiteKind.ACTION_APPLIED,
                    reference_id=expectation.action_id,
                ),
                *[
                    VerificationPrerequisite(
                        kind=PrerequisiteKind.VERIFICATION_VERIFIED,
                        reference_id=identifier,
                    )
                    for identifier in expectation.depends_on
                ],
            ]
            satisfied, blocked = prerequisites_satisfied(
                prerequisites,
                action_statuses=action_statuses,
                verification_statuses={
                    identifier: result.status for identifier, result in results.items()
                },
                resource_statuses={},
            )
            unresolved = sorted(
                item.reference_id
                for item in prerequisites
                if item.kind is PrerequisiteKind.ACTION_APPLIED
                and item.reference_id in action_results
                and not self._effect_established(
                    item.reference_id, decisions, action_results
                )
            )
            recovery = ""
            if unresolved:
                # An ACTION_APPLIED prerequisite is satisfied only by the
                # frontier. A read-only or owned-temporary probe may still run
                # as a RECOVERY read: it creates nothing the operator has to
                # undo, and a fresh reading is exactly what an unresolved
                # action needs. It never rewrites the action row, never clears
                # the sticky flag and never claims an execution count. A
                # user-state probe cannot be repeated on an unresolved
                # prerequisite, so it stays blocked.
                effect_class = VERIFICATION_EFFECT_CLASSES.get(expectation.kind)
                if effect_class in {"read_only", "owned_temporary"}:
                    # Exactly the ACTION_APPLIED prerequisites the recovery
                    # rule admits are withheld, by typed `(kind,
                    # reference_id)` identity; every other prerequisite is
                    # then evaluated by the unchanged domain contract.
                    # Filtering the rendered diagnostics by suffix instead
                    # made an unresolved action `a` also lift
                    # `action_verified:a`, `resource_ready:a` and
                    # `verification_verified:check-a`, which are different
                    # prerequisites about different subjects (R2).
                    admitted = {
                        (PrerequisiteKind.ACTION_APPLIED, name) for name in unresolved
                    }
                    satisfied, blocked = prerequisites_satisfied(
                        [
                            item
                            for item in prerequisites
                            if (item.kind, item.reference_id) not in admitted
                        ],
                        action_statuses=action_statuses,
                        verification_statuses={
                            identifier: result.status
                            for identifier, result in results.items()
                        },
                        resource_statuses={},
                    )
                    if satisfied:
                        recovery = "recovery_read_after_unresolved_action:" + ",".join(
                            unresolved
                        )
                else:
                    blocked = sorted(
                        set(blocked)
                        | {
                            self._blocked_message(name, decisions, action_results)
                            for name in unresolved
                        }
                    )
                    satisfied = False
            if satisfied and phases.get(expectation.id) == LATER_TRAFFIC_PHASE:
                # A cold request with no proof it was sent may never have
                # left; the same client's later traffic would then be the
                # first to cross its path. Hold it, whatever its service.
                unsent = sorted(
                    identifier
                    for identifier in cold_by_client.get(
                        expectation.client_device_id, []
                    )
                    if identifier not in results
                    or not _cold_request_sent(results[identifier])
                )
                if unsent:
                    satisfied = False
                    blocked = [f"cold_request_not_sent:{item}" for item in unsent]
            if not satisfied:
                results[expectation.id] = ServiceVerificationResult(
                    expectation_id=expectation.id,
                    service_id=expectation.service_id,
                    status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                    evidence_kind=expectation.evidence_kind,
                    failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                    message="Blocked by: " + ", ".join(blocked),
                    observation=ObservationFact.NOT_ATTEMPTED,
                    cause=", ".join(blocked),
                    claim_level="request_not_attempted",
                )
                continue
            if (
                expectation.kind is ServiceVerificationKind.DHCP_LEASE
                and expectation.expected.get("configure_only") is True
            ):
                results[expectation.id] = ServiceVerificationResult(
                    expectation_id=expectation.id,
                    service_id=expectation.service_id,
                    status=ActionExecutionStatus.UNKNOWN,
                    evidence_kind=expectation.evidence_kind,
                    evidence_method="configure_only",
                    failure_code=ConfigurationFailureCode.NONE,
                    observation=ObservationFact.NOT_ATTEMPTED,
                    cause="configure_only",
                    claim_level="acquisition_not_attempted",
                    message="No explicit DHCP acquisition was requested.",
                )
                continue
            service = services[expectation.service_id]
            # The model that PERFORMS the observation decides, so a client
            # expectation resolves the client. Reading the server's profile
            # here is how a PC-PT was credited with the Server-PT's evidence.
            resolution = resolve_verification_capability(
                capabilities, expectation, service
            )
            support = resolution.support
            readiness = resolution.readiness
            if (
                readiness is not None
                and readiness.verify is ReadinessStatus.UNOBSERVABLE
            ):
                reasons = readiness.reasons.get("verify", [])
                results[expectation.id] = ServiceVerificationResult(
                    expectation_id=expectation.id,
                    service_id=expectation.service_id,
                    status=ActionExecutionStatus.UNOBSERVABLE,
                    evidence_kind=expectation.evidence_kind,
                    failure_code=ConfigurationFailureCode.OBSERVABILITY_LIMITATION,
                    message=" ".join(reasons) or "Behavioral state is unobservable.",
                )
                continue
            if support is not CapabilityStatus.SUPPORTED:
                results[expectation.id] = ServiceVerificationResult(
                    expectation_id=expectation.id,
                    service_id=expectation.service_id,
                    status=(
                        ActionExecutionStatus.UNKNOWN
                        if support is CapabilityStatus.UNKNOWN
                        else ActionExecutionStatus.PARTIAL
                    ),
                    evidence_kind=expectation.evidence_kind,
                    failure_code=(
                        ConfigurationFailureCode.DIRECT_READBACK_UNOBSERVABLE
                        if expectation.evidence_kind is ServiceEvidenceKind.DIRECT_STATE
                        else ConfigurationFailureCode.CAPABILITY_UNKNOWN
                    ),
                    message=(
                        f"Verification capability {resolution.key} is {support.value}."
                    ),
                )
                continue
            # Operational readiness, asked last and asked here on purpose. It
            # is not eligibility and not capability: those decide whether the
            # request is admissible at all, and this decides whether the path
            # it would travel forwards right now. Asking it at this point is
            # what makes the sample fresh for the request that follows it, and
            # what stops a run whose expectations are all blocked upstream
            # from querying a switch about nothing.
            readiness = self._readiness_verdict(expectation)
            if readiness is not None and not readiness.admitted:
                results[expectation.id] = ServiceVerificationResult(
                    expectation_id=expectation.id,
                    service_id=expectation.service_id,
                    status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                    evidence_kind=expectation.evidence_kind,
                    failure_code=(ConfigurationFailureCode.ACCESS_FORWARDING_NOT_READY),
                    observation=ObservationFact.NOT_ATTEMPTED,
                    cause=readiness.cause,
                    claim_level="request_not_attempted",
                    message=(
                        "Access forwarding was not admitted for "
                        + (readiness.client_device_id or readiness.host_device_id)
                        + " on "
                        + (", ".join(readiness.interfaces) or "no derived interface")
                        + ": "
                        + readiness.cause
                    ),
                )
                continue
            try:
                runtime_expected = dict(expectation.expected)
                if (
                    expectation.kind
                    in {
                        ServiceVerificationKind.DHCP_LEASE,
                        ServiceVerificationKind.DHCP_SERVER_STATE,
                    }
                    and expectation.host_device_id in host_pools_json
                ):
                    runtime_expected["host_pools_json"] = host_pools_json[
                        expectation.host_device_id
                    ]
                if (
                    expectation.kind is ServiceVerificationKind.DHCP_LEASE
                    and runtime_expected.get("state_only") is True
                ):
                    if expectation.service_id not in native_group_json:
                        group = [
                            {
                                "expectation_id": item.id,
                                "device_name": deployed_names[item.client_device_id],
                                "interface": item.expected["interface"],
                            }
                            for item in plan.verification_expectations
                            if item.service_id == expectation.service_id
                            and item.kind is ServiceVerificationKind.DHCP_LEASE
                            and item.expected.get("state_only") is True
                        ]
                        native_group_json[expectation.service_id] = json.dumps(
                            group, sort_keys=True, separators=(",", ":")
                        )
                    runtime_expected["native_selected_clients_json"] = (
                        native_group_json[expectation.service_id]
                    )
                runtime_expectation = expectation.model_copy(
                    update={
                        "expected": runtime_expected,
                        "host_device_name": deployed_names[expectation.host_device_id],
                        "client_device_name": (
                            deployed_names[expectation.client_device_id]
                            if expectation.client_device_id
                            else expectation.client_device_name
                        ),
                    }
                )
                observed = self._runtime.verify(runtime_expectation)
                row = ServiceVerificationResult(
                    **observed.model_dump(),
                    service_id=expectation.service_id,
                    failure_code=self._verification_failure_code(
                        observed.status,
                        direct=(
                            expectation.evidence_kind
                            is ServiceEvidenceKind.DIRECT_STATE
                        ),
                    ),
                )
                pins = dhcp_recovery or DhcpRecoveryResult()
                expected_mac = pins.expected_macs.get(expectation.id)
                if (
                    expected_mac is not None
                    and row.status is ActionExecutionStatus.VERIFIED
                ):
                    row = _check_recovery_lease_identity(
                        row,
                        expected_mac,
                        pins.expected_addresses.get(expectation.id, ""),
                    )
                if recovery:
                    recovery_limitations.append(recovery)
                    row = row.model_copy(
                        update={"limitations": [*row.limitations, recovery]},
                    )
                results[expectation.id] = bind_routed_lease_result(
                    self._readiness, expectation, row
                )
            except Exception as exc:
                # A reader that raised observed nothing, so the outcome is
                # unknown, not failed. FAILED here would be a fresh negative
                # observation the run never made.
                results[expectation.id] = ServiceVerificationResult(
                    expectation_id=expectation.id,
                    service_id=expectation.service_id,
                    status=ActionExecutionStatus.UNKNOWN,
                    evidence_kind=expectation.evidence_kind,
                    failure_code=ConfigurationFailureCode.SESSION_FAILED,
                    observation=ObservationFact.INCONCLUSIVE,
                    cause=f"exception:{type(exc).__name__}",
                    message=str(exc),
                )
        return (
            [
                results[item.id]
                for item in plan.verification_expectations
                if item.id in results
            ],
            recovery_limitations,
        )

    def _invalidate_readiness(self, device_ids) -> None:
        """Advance the revision of every readiness group these devices touch."""
        if isinstance(self._readiness, ServiceAccessReadinessGate):
            self._readiness.invalidate_devices(device_ids)

    def _readiness_verdict(
        self,
        expectation: ServiceVerificationExpectation,
    ) -> ReadinessDependentResult | None:
        """Return this expectation readiness verdict, or `None` when ungated.

        Three states, and only one of them dispatches. A gate decides, an
        explicit exemption stands aside, and an absent declaration refuses every
        client request: a caller that never said how forwarding would be
        established has not established it.
        """
        if isinstance(self._readiness, ServiceAccessReadinessGate):
            return self._readiness.decide(expectation.id)
        if isinstance(self._readiness, ReadinessNotRequired):
            return None
        if expectation.kind not in HTTP_REQUEST_KINDS:
            return None
        return ReadinessDependentResult(
            expectation_id=expectation.id,
            service_id=expectation.service_id,
            kind=expectation.kind.value,
            client_device_id=expectation.client_device_id,
            host_device_id=expectation.host_device_id,
            interfaces=(),
            admitted=False,
            cause=CAUSE_READINESS_NOT_DECLARED,
        )

    @staticmethod
    def _verification_failure_code(
        status: ActionExecutionStatus,
        *,
        direct: bool,
    ) -> ConfigurationFailureCode:
        """Name the code the verification status implies.

        Derived from the status alone, and split only by whether the read was
        a direct read-back or an independent behavioral observation. A reader
        never supplies its own code: it states what it observed.
        """
        table = _DIRECT_FAILURE_CODES if direct else _BEHAVIORAL_FAILURE_CODES
        return table.get(status, ConfigurationFailureCode.OUTCOME_UNKNOWN)

    @staticmethod
    def _outcomes(plan, actions, verification):
        outcomes = []
        for service in plan.services:
            service_actions = [actions[item] for item in service.action_ids]
            application = (
                ActionExecutionStatus.APPLIED
                if service_actions
                and all(
                    satisfies_apply_dependency(item.status) for item in service_actions
                )
                else ActionExecutionStatus.FAILED
                if any(
                    item.status is ActionExecutionStatus.FAILED
                    for item in service_actions
                )
                else ActionExecutionStatus.PARTIAL
            )
            # Every row is reported; only the REQUIRED ones aggregate. An
            # advisory reader with no evidence would otherwise drag a verified
            # service down to PARTIAL, which is the opposite of "optional".
            required_ids = {
                item.id for item in plan.verification_expectations if item.required
            }
            observed = [
                item
                for item in verification
                if item.service_id == service.id and item.expectation_id in required_ids
            ]
            direct = [
                item
                for item in observed
                if item.evidence_kind is ServiceEvidenceKind.DIRECT_STATE
            ]
            behavior = [
                item
                for item in observed
                if item.evidence_kind is not ServiceEvidenceKind.DIRECT_STATE
            ]
            direct_status = ServiceApplicator._aggregate(direct)
            behavior_status = ServiceApplicator._aggregate(behavior)
            usability = (
                ActionExecutionStatus.VERIFIED
                if behavior and behavior_status is ActionExecutionStatus.VERIFIED
                else ActionExecutionStatus.FAILED
                if behavior_status is ActionExecutionStatus.FAILED
                else ActionExecutionStatus.PARTIAL
                if behavior
                else application
            )
            # A direct read that FRESHLY contradicted the service's own state
            # caps usability even when behavior verified. The two readings
            # disagree, and the optimistic one does not get to win: PARTIAL or
            # UNOBSERVABLE direct state keeps the existing rule, because
            # neither of those observed a contradiction.
            if usability is ActionExecutionStatus.VERIFIED and any(
                item.status is ActionExecutionStatus.FAILED and item.fresh_evidence
                for item in direct
            ):
                usability = ActionExecutionStatus.PARTIAL
            outcomes.append(
                ServiceOutcome(
                    service_id=service.id,
                    service_type=service.service_type,
                    application_status=application,
                    direct_readback_status=direct_status,
                    behavioral_status=behavior_status,
                    usability_status=usability,
                )
            )
        return outcomes

    @staticmethod
    def _aggregate(items):
        if not items:
            return ActionExecutionStatus.UNKNOWN
        if any(item.status is ActionExecutionStatus.FAILED for item in items):
            return ActionExecutionStatus.FAILED
        if any(
            item.status is ActionExecutionStatus.DEPENDENCY_BLOCKED for item in items
        ):
            return ActionExecutionStatus.PARTIAL
        if all(item.status is ActionExecutionStatus.VERIFIED for item in items):
            return ActionExecutionStatus.VERIFIED
        return ActionExecutionStatus.PARTIAL

    @staticmethod
    def _overall(actions, outcomes, *, transport_unknown: bool = False):
        """Aggregate one run, never above what its weakest fact supports.

        `transport_unknown` caps the run at PARTIAL. A run holding a sticky
        row does not know whether one of its own mutations happened, and
        VERIFIED would assert that every intended state is in place.
        Residue-only uncertainty (rows 9 and 18) does NOT come through here:
        a satisfied postcondition with an unobserved residue is a different
        claim, so such a run may still be VERIFIED and reports its
        `residue_unknown` limitation and an UNKNOWN `dirty_state`.
        """
        if any(item.status is ActionExecutionStatus.FAILED for item in actions):
            return (
                ConfigurationApplicationStatus.FAILED,
                ConfigurationFailureCode.APPLICATION_FAILED,
            )
        critical_unsatisfied = any(
            item.status is ActionExecutionStatus.PARTIAL
            and item.failure_code is ConfigurationFailureCode.POSTCONDITION_UNSATISFIED
            for item in actions
        )
        if critical_unsatisfied:
            return (
                ConfigurationApplicationStatus.FAILED,
                ConfigurationFailureCode.POSTCONDITION_UNSATISFIED,
            )
        if transport_unknown:
            # Checked BEFORE the skipped and blocked rows. Both produce
            # PARTIAL, but only this one names the reason an operator has to
            # act on: a mutation whose outcome nobody knows. Reporting NONE
            # because something was also skipped would bury it.
            return (
                ConfigurationApplicationStatus.PARTIAL,
                ConfigurationFailureCode.OUTCOME_UNKNOWN,
            )
        if any(
            item.status
            in {
                ActionExecutionStatus.SKIPPED,
                ActionExecutionStatus.DEPENDENCY_BLOCKED,
            }
            for item in actions
        ):
            return ConfigurationApplicationStatus.PARTIAL, ConfigurationFailureCode.NONE
        if outcomes and all(
            item.usability_status is ActionExecutionStatus.VERIFIED for item in outcomes
        ):
            return (
                ConfigurationApplicationStatus.VERIFIED,
                ConfigurationFailureCode.NONE,
            )
        if any(
            item.usability_status is ActionExecutionStatus.FAILED for item in outcomes
        ):
            return (
                ConfigurationApplicationStatus.PARTIAL,
                ConfigurationFailureCode.BEHAVIORAL_VERIFICATION_FAILED,
            )
        if actions:
            return ConfigurationApplicationStatus.PARTIAL, ConfigurationFailureCode.NONE
        return ConfigurationApplicationStatus.SKIPPED, ConfigurationFailureCode.NONE

    @staticmethod
    def _failure(plan, code, *messages, context, deployment_id="", started):
        journal = journal_from_action_results(
            plan_id=plan.id,
            deployment_id=deployment_id,
            actions=list(plan.actions),
            results=[],
        )
        for message in messages:
            journal.mark_preflight_failure(message)
        return ServiceApplicationResult(
            service_plan_id=plan.id,
            service_semantic_hash=plan.semantic_hash,
            source_topology_hash=plan.source_topology_hash,
            source_configuration_hash=plan.source_configuration_hash,
            runtime_context=context,
            status=ConfigurationApplicationStatus.FAILED,
            failure_code=code,
            preflight_errors=list(messages),
            deployment_id=deployment_id,
            execution_journal=journal,
            dirty_state=journal.dirty_state,
            duration_ms=int((monotonic() - started) * 1000),
        )
