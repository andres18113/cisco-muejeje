"""Aplicación E5 con preflight, dependencias y verificación independiente."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from time import monotonic

from ...domain.enterprise.models.capabilities import (
    CapabilityStatus,
    DeviceCapabilities,
)
from ...domain.enterprise.models.configuration import (
    ConfigurationAction,
    ConfigurationPhase,
    ConfigurationPlan,
    ConfigureAccessPort,
    ConfigureDhcpRelay,
    ConfigureRoutedInterface,
    ConfigureSerialClock,
    ConfigureSubinterface,
    ConfigureTrunk,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
    VerificationExpectation,
    VerificationKind,
)
from ...domain.enterprise.models.configuration_runtime import (
    ActionApplicationResult,
    ActionExecutionStatus,
    ConfigurationApplicationResult,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
    ConfigurationRuntimeContext,
    DhcpRelayObservation,
    FieldVerificationStatus,
    RuntimeActionMutation,
    RuntimeConfigurationTarget,
    RuntimeVerification,
    VerificationResult,
    VoiceSignalBarrierResult,
    decide_mutation,
    mutation_execution_status,
    sanitized_mutation_snapshot,
)
from ...domain.enterprise.models.deployment import (
    DeploymentIdentityError,
    DeploymentManifest,
    requires_deployment_manifest,
    resolve_manifest_targets,
    validate_manifest_environment,
)
from ...domain.enterprise.models.evidence import evidence_from_legacy_result
from ...domain.enterprise.models.execution import (
    DispatchFact,
    journal_from_action_results,
    satisfies_apply_dependency,
)
from ...domain.enterprise.models.verification import (
    legacy_action_prerequisites,
    prerequisites_satisfied,
)
from ...domain.enterprise.services.configuration_dependencies import (
    ConfigurationDependencyError,
    order_configuration_actions,
)
from ...domain.enterprise.services.dhcp_relay_effects import (
    DhcpRelayEffectBinding,
    admits_unknown_relay,
)
from ..ports.enterprise_runtime import (
    ConfigurationDispatchInterrupted,
    ConfigurationRuntime,
    PreDispatchRefusal,
)


@dataclass
class _DispatchState:
    """One application only. A cut is terminal even for independent phases."""

    stopped: bool = False
    transport_unknown: bool = False

    def interrupt(
        self,
        actions: Sequence[ConfigurationAction],
        cut: ConfigurationDispatchInterrupted | PreDispatchRefusal,
    ) -> dict[str, RuntimeActionMutation]:
        """Preserve the dispatch report, or record a whole-batch gate refusal."""
        self.stopped = True
        if cut.mutations or not isinstance(cut, PreDispatchRefusal):
            return {item.action_id: item for item in cut.mutations}
        return {
            action.id: RuntimeActionMutation.refused_before_submission(
                action.id, action.operation
            )
            for action in actions
        }

    def project(
        self, action: ConfigurationAction, mutation: RuntimeActionMutation
    ) -> ActionApplicationResult:
        """Keep channel acceptance separate from an unobserved transition."""
        decision = decide_mutation(mutation)
        snapshot = None
        failure = mutation.failure_code
        if decision.sticky:
            self.stopped = True
            self.transport_unknown = True
            failure = decision.failure_code
            # A vendor diagnostic may contain arbitrary transport details.
            safe = mutation.model_copy(update={"call_error": ""})
            snapshot = sanitized_mutation_snapshot(safe)
        elif (
            mutation.dispatch is DispatchFact.NOT_SUBMITTED
            and failure is ConfigurationFailureCode.DEPENDENCY_BLOCKED
        ):
            return self.blocked(action)
        elif mutation.applied:
            failure = ConfigurationFailureCode.NONE
        elif failure is ConfigurationFailureCode.NONE:
            failure = ConfigurationFailureCode.APPLICATION_FAILED
        return ActionApplicationResult(
            action_id=action.id,
            status=decision.status,
            failure_code=failure,
            message=mutation.message,
            batch_id=mutation.batch_id,
            operation=action.operation,
            disposition=decision.disposition
            if decision.sticky
            else mutation.disposition,
            dispatch=mutation.dispatch,
            result=mutation.result,
            postcondition=mutation.postcondition,
            transition=mutation.transition,
            footprint=mutation.footprint,
            attempted=mutation.attempted,
            cause=decision.cause if decision.sticky else "",
            received_mutation=snapshot,
        )

    @staticmethod
    def blocked(action: ConfigurationAction) -> ActionApplicationResult:
        """Do not classify an unsent action as a failed or uncertain send."""
        return ActionApplicationResult(
            action_id=action.id,
            operation=action.operation,
            status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
            failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
            dispatch=DispatchFact.NOT_SUBMITTED,
            message="Skipped after an interrupted configuration batch.",
        )

    @staticmethod
    def unverified(item: VerificationExpectation) -> VerificationResult:
        """Preserve a missing observation without calling the runtime again."""
        return VerificationResult(
            expectation_id=item.id,
            action_id=item.action_id,
            status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
            message="Verification stopped after an interrupted configuration batch.",
        )


class ConfigurationApplicator:
    """No planifica: ejecuta exactamente las acciones ya compiladas."""

    def __init__(self, runtime: ConfigurationRuntime) -> None:
        """Bind the applicator to one configuration runtime."""
        self._runtime = runtime

    _VOICE_FOUNDATION_KINDS = frozenset(
        {
            VerificationKind.VLAN,
            VerificationKind.TRUNK,
            VerificationKind.L3_INTERFACE,
            VerificationKind.DHCP_POOL,
        }
    )

    def apply(
        self,
        plan: ConfigurationPlan,
        *,
        actual_source_topology_hash: str,
        capabilities: dict[str, DeviceCapabilities] | None = None,
        runtime_context: ConfigurationRuntimeContext | None = None,
        deployment_manifest: DeploymentManifest | None = None,
        defer_voice_signal_until_bootstrap: bool = False,
        mutation_action_ids: Collection[str] | None = None,
        excluded_action_ids: Collection[str] = (),
        retained_action_results: Sequence[ActionApplicationResult] = (),
        retained_deferred_voice_action_ids: Collection[str] = (),
        phase_observer: (Callable[[int, tuple[str, ...]], None] | None) = None,
        pre_dhcp_readiness: (
            Callable[[Sequence[SetEndpointDhcp]], Mapping[str, bool]] | None
        ) = None,
        dhcp_relay_binding: DhcpRelayEffectBinding | None = None,
    ) -> ConfigurationApplicationResult:
        """Apply one ConfigurationPlan and return its full typed outcome."""
        started = monotonic()
        runtime_context = runtime_context or ConfigurationRuntimeContext()
        if actual_source_topology_hash != plan.source_topology_hash:
            return self._preflight_failure(
                plan,
                ConfigurationFailureCode.SOURCE_TOPOLOGY_MISMATCH,
                "ConfigurationPlan source hash does not match the deployed E4 topology.",
                runtime_context=runtime_context,
                deployment_id=deployment_manifest.deployment_id
                if deployment_manifest
                else "",
                started=started,
            )
        if (
            deployment_manifest is not None
            and deployment_manifest.physical_topology_hash != plan.source_topology_hash
        ):
            return self._preflight_failure(
                plan,
                ConfigurationFailureCode.TARGET_IDENTITY_MISMATCH,
                "DeploymentManifest physical topology hash does not match ConfigurationPlan.",
                runtime_context=runtime_context,
                deployment_id=deployment_manifest.deployment_id,
                started=started,
            )
        if deployment_manifest is None and requires_deployment_manifest(
            plan.source_topology_hash_schema
        ):
            return self._preflight_failure(
                plan,
                ConfigurationFailureCode.DEPLOYMENT_MANIFEST_REQUIRED,
                "ConfigurationPlan uses physical-topology-v2 identity and requires a "
                "DeploymentManifest; name-only runtime fallback is legacy-only.",
                runtime_context=runtime_context,
                started=started,
            )
        if deployment_manifest is not None:
            try:
                validate_manifest_environment(
                    deployment_manifest,
                    runtime_context.environment_fingerprint,
                )
            except DeploymentIdentityError as exc:
                return self._preflight_failure(
                    plan,
                    ConfigurationFailureCode.ENVIRONMENT_FINGERPRINT_MISMATCH,
                    str(exc),
                    runtime_context=runtime_context,
                    deployment_id=deployment_manifest.deployment_id,
                    started=started,
                )

        try:
            ordered = order_configuration_actions(plan.actions)
        except ConfigurationDependencyError as exc:
            return self._preflight_failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                str(exc),
                runtime_context=runtime_context,
                deployment_id=deployment_manifest.deployment_id
                if deployment_manifest
                else "",
                started=started,
            )
        if [action.id for action in ordered] != [action.id for action in plan.actions]:
            return self._preflight_failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                "ConfigurationPlan actions are not in deterministic dependency order.",
                runtime_context=runtime_context,
                deployment_id=deployment_manifest.deployment_id
                if deployment_manifest
                else "",
                started=started,
            )

        (
            mutation_ids,
            excluded_ids,
            retained_results,
            mutation_scope_errors,
        ) = self._mutation_scope(
            plan,
            mutation_action_ids=mutation_action_ids,
            excluded_action_ids=excluded_action_ids,
            retained_action_results=retained_action_results,
        )
        retained_deferred_voice_ids = frozenset(retained_deferred_voice_action_ids)
        actions_by_id = {item.id: item for item in plan.actions}
        invalid_retained_deferred = sorted(
            identifier
            for identifier in retained_deferred_voice_ids
            if (
                identifier in mutation_ids
                or identifier not in retained_results
                or not isinstance(
                    (retained_action := actions_by_id.get(identifier)),
                    ConfigureAccessPort,
                )
                or retained_action.voice_vlan_id is None
            )
        )
        if retained_deferred_voice_ids and not defer_voice_signal_until_bootstrap:
            mutation_scope_errors.append(
                "Retained deferred Voice actions require the Voice signal barrier."
            )
        if invalid_retained_deferred:
            mutation_scope_errors.append(
                "Retained deferred Voice action scope is invalid: "
                + ", ".join(invalid_retained_deferred)
            )
        if mutation_scope_errors:
            return self._preflight_failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                *mutation_scope_errors,
                runtime_context=runtime_context,
                deployment_id=(
                    deployment_manifest.deployment_id if deployment_manifest else ""
                ),
                started=started,
            )
        governed_action_ids = mutation_ids | frozenset(retained_results)
        governed_device_ids = (
            {item.device_id for item in plan.devices}
            if mutation_action_ids is None
            else {
                item.device_id
                for item in plan.actions
                if item.id in governed_action_ids
            }
        )

        try:
            inventory = self._runtime.inventory()
        except Exception as exc:
            return self._preflight_failure(
                plan,
                ConfigurationFailureCode.SESSION_FAILED,
                f"Runtime inventory failed: {exc}",
                runtime_context=runtime_context,
                deployment_id=deployment_manifest.deployment_id
                if deployment_manifest
                else "",
                started=started,
            )
        semantic_targets: dict[str, RuntimeConfigurationTarget] = {}
        if deployment_manifest is not None:
            try:
                semantic_targets = resolve_manifest_targets(
                    deployment_manifest,
                    physical_topology_hash=plan.source_topology_hash,
                    semantic_device_ids=sorted(governed_device_ids),
                    inventory=inventory,
                )
            except DeploymentIdentityError as exc:
                return self._preflight_failure(
                    plan,
                    ConfigurationFailureCode.TARGET_IDENTITY_MISMATCH,
                    str(exc),
                    runtime_context=runtime_context,
                    deployment_id=deployment_manifest.deployment_id,
                    started=started,
                )
            targets = {
                item.device_name: semantic_targets[item.device_id]
                for item in plan.devices
                if item.device_id in governed_device_ids
            }
            try:
                for action in plan.actions:
                    if action.id not in mutation_ids or not isinstance(
                        action, ConfigureSerialClock
                    ):
                        continue
                    if not action.source_link_id:
                        raise DeploymentIdentityError(
                            f"Serial clock action {action.id!r} has no source link identity."
                        )
                    deployment_manifest.resolve_serial_clock_target(
                        action.source_link_id,
                        action.device_id,
                        inventory,
                        observed_interface=action.interface,
                    )
            except DeploymentIdentityError as exc:
                return self._preflight_failure(
                    plan,
                    ConfigurationFailureCode.TARGET_IDENTITY_MISMATCH,
                    str(exc),
                    runtime_context=runtime_context,
                    deployment_id=deployment_manifest.deployment_id,
                    started=started,
                )
        else:
            targets = {item.device_name: item for item in inventory}
        deployed_names = {
            item.device_id: targets[item.device_name].device_name
            for item in plan.devices
            if item.device_id in governed_device_ids
            if item.device_name in targets
        }
        preflight_errors = self._validate_targets(
            plan,
            targets,
            action_ids=(None if mutation_action_ids is None else governed_action_ids),
        )
        if preflight_errors:
            code = (
                ConfigurationFailureCode.TARGET_IDENTITY_MISMATCH
                if any("model" in message.casefold() for message in preflight_errors)
                else ConfigurationFailureCode.TARGET_NOT_FOUND
            )
            if any("interface" in message.casefold() for message in preflight_errors):
                code = ConfigurationFailureCode.INTERFACE_NOT_FOUND
            return self._preflight_failure(
                plan,
                code,
                *preflight_errors,
                runtime_context=runtime_context,
                started=started,
                deployment_id=deployment_manifest.deployment_id
                if deployment_manifest
                else "",
            )

        bound_relay_ids: frozenset[str] = frozenset()
        if dhcp_relay_binding is not None:
            try:
                bound_relay_ids = dhcp_relay_binding.validate_e5(
                    plan,
                    deployment_manifest,
                    runtime_context.environment_fingerprint,
                    action_ids=governed_action_ids,
                    targets=semantic_targets,
                )
            except ValueError as exc:
                return self._preflight_failure(
                    plan,
                    ConfigurationFailureCode.CAPABILITY_UNKNOWN,
                    str(exc),
                    runtime_context=runtime_context,
                    deployment_id=deployment_manifest.deployment_id
                    if deployment_manifest
                    else "",
                    started=started,
                )

        # El conjunto REQUERIDO del plan es UNA unidad de preflight. Si alguna
        # accion critica no esta autorizada, el plan no se aplica en parte:
        # mutar un device en vivo por una transaccion que ya se sabe
        # incompletable es exactamente lo que midio MEG-4 run 4, donde el reloj
        # serial llego al router mientras doce acciones requeridas ya estaban
        # resueltas UNKNOWN. `critical` es la distincion tipada que el modelo
        # declara; una accion NO critica sigue pudiendo saltarse.
        refusals = self._capability_refusals(
            plan,
            targets,
            capabilities,
            action_ids=mutation_ids,
            bound_relay_ids=bound_relay_ids,
        )
        # An excluded action is not rendered, so it can neither be refused
        # for want of a capability nor block a required action.
        blocked = self._unexecutable_closure(plan, refusals) - excluded_ids
        required_blocked = sorted(
            (
                action
                for action in plan.actions
                if action.critical and action.id in blocked
            ),
            key=lambda item: item.id,
        )
        if required_blocked:
            refused_status = {action.id: status for action, status, _model in refusals}
            refused_model = {action.id: model for action, _status, model in refusals}
            return self._preflight_failure(
                plan,
                (
                    ConfigurationFailureCode.CAPABILITY_UNSUPPORTED
                    if any(
                        status is CapabilityStatus.UNSUPPORTED
                        for status in refused_status.values()
                    )
                    else ConfigurationFailureCode.CAPABILITY_UNKNOWN
                ),
                *sorted(
                    {
                        (
                            f"{action.id} ({action.device_name}): required capability "
                            f"{action.required_capability} is "
                            f"{refused_status[action.id].value} for {refused_model[action.id]}."
                        )
                        if action.id in refused_status
                        else (
                            f"{action.id} ({action.device_name}): required action depends on "
                            "a refused action and can never execute."
                        )
                        for action in required_blocked
                    }
                ),
                runtime_context=runtime_context,
                deployment_id=deployment_manifest.deployment_id
                if deployment_manifest
                else "",
                started=started,
            )

        if bound_relay_ids:
            code, errors = self._scoped_relay_baseline(
                plan, bound_relay_ids, mutation_ids, deployed_names
            )
            if errors:
                return self._preflight_failure(
                    plan,
                    code,
                    *errors,
                    runtime_context=runtime_context,
                    deployment_id=deployment_manifest.deployment_id
                    if deployment_manifest
                    else "",
                    started=started,
                )

        deferred_voice_actions = {
            action.id: action
            for action in plan.actions
            if (
                action.id in mutation_ids | retained_deferred_voice_ids
                and isinstance(action, ConfigureAccessPort)
                and action.voice_vlan_id is not None
            )
        }
        deferred_voice_ids = frozenset(deferred_voice_actions)
        results = dict(retained_results)
        for action in plan.actions:
            if action.id not in excluded_ids:
                continue
            results[action.id] = ActionApplicationResult(
                action_id=action.id,
                status=ActionExecutionStatus.SKIPPED,
                failure_code=ConfigurationFailureCode.OUT_OF_SCOPE,
                message=(
                    "Outside the mutation scope this run was authorized to apply."
                ),
            )
        self._capability_refusal_results(refusals, results)
        relay_actions = {
            item.id: item
            for item in plan.actions
            if isinstance(item, ConfigureDhcpRelay)
        }
        needed_relays = {
            dependency
            for item in plan.actions
            if isinstance(item, SetEndpointDhcp) and item.id in mutation_ids
            for dependency in item.depends_on
            if dependency in relay_actions
        }
        relay_readbacks: dict[str, VerificationResult] = {}
        relay_statuses: dict[str, ActionExecutionStatus] = {}
        readiness_verdicts: dict[str, bool] = {}

        dispatch = _DispatchState()
        for phase in sorted({action.phase for action in plan.actions}):
            if phase is ConfigurationPhase.ENDPOINT_ADDRESSING:
                dhcp_actions = [
                    item
                    for item in plan.actions
                    if isinstance(item, SetEndpointDhcp)
                    and item.id in mutation_ids
                    and item.id not in results
                ]
                if dhcp_actions and pre_dhcp_readiness is not None:
                    try:
                        observed = pre_dhcp_readiness(tuple(dhcp_actions))
                        readiness_verdicts = {
                            item.id: observed.get(item.id) is True
                            for item in dhcp_actions
                        }
                    except Exception:
                        readiness_verdicts = {item.id: False for item in dhcp_actions}
            ready: list[ConfigurationAction] = []
            for action in (item for item in plan.actions if item.phase == phase):
                if action.id in results:
                    continue
                blocked_dependencies = [
                    dependency
                    for dependency in action.depends_on
                    if dependency not in results
                    or not satisfies_apply_dependency(results[dependency].status)
                ]
                if isinstance(action, SetEndpointDhcp):
                    requires_readiness = pre_dhcp_readiness is not None or any(
                        dependency in needed_relays for dependency in action.depends_on
                    )
                    if requires_readiness and not readiness_verdicts.get(action.id):
                        blocked_dependencies.append("pre_dhcp_readiness_not_admitted")
                    blocked_dependencies.extend(
                        dependency
                        for dependency in action.depends_on
                        if dependency in needed_relays
                        and relay_statuses.get(dependency)
                        is not ActionExecutionStatus.VERIFIED
                    )
                if blocked_dependencies:
                    results[action.id] = ActionApplicationResult(
                        action_id=action.id,
                        status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        message="Blocked by: "
                        + ", ".join(sorted(blocked_dependencies)),
                    )
                    continue
                ready.append(action)
            if ready:
                results.update(
                    self._apply_ready_actions(
                        ready,
                        deployed_names,
                        dispatch=dispatch,
                        data_only_action_ids=deferred_voice_ids,
                    )
                )
                if dispatch.stopped:
                    for pending in plan.actions:
                        if pending.id not in results:
                            results[pending.id] = dispatch.blocked(pending)
                    break
                if phase_observer is not None:
                    phase_observer(
                        int(phase),
                        tuple(item.id for item in ready),
                    )
            if phase is ConfigurationPhase.L3_ROUTING and needed_relays:
                relay_expectations = [
                    item
                    for item in plan.verification_expectations
                    if item.kind is VerificationKind.DHCP_RELAY
                    and item.action_id in needed_relays
                ]
                readable = [
                    item.model_copy(
                        update={
                            "device_name": deployed_names.get(
                                item.device_id, item.device_name
                            )
                        }
                    )
                    for item in relay_expectations
                    if item.action_id in results
                    and satisfies_apply_dependency(results[item.action_id].status)
                ]
                relay_readbacks.update(
                    {item.expectation_id: item for item in self._verify(plan, readable)}
                )
                for item in relay_expectations:
                    row = relay_readbacks.get(item.id)
                    if row is None:
                        row = VerificationResult(
                            expectation_id=item.id,
                            action_id=item.action_id,
                            status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                            message="Relay action was not established before DHCP mode.",
                        )
                        relay_readbacks[item.id] = row
                    relay_statuses[item.action_id] = row.status

        (
            action_results,
            verification_results,
            voice_signal_barrier,
        ) = self._verify_with_voice_signal_barrier(
            plan,
            results,
            deferred_voice_actions,
            deployed_names,
            defer_voice_signal_until_bootstrap=(defer_voice_signal_until_bootstrap),
            excluded_action_ids=excluded_ids,
            preverified=relay_readbacks,
            dispatch=dispatch,
        )
        status, failure_code = self._overall_status(
            action_results, verification_results, dispatch
        )
        if (
            not dispatch.stopped
            and voice_signal_barrier is not None
            and voice_signal_barrier.signal_status
            is ActionExecutionStatus.DEPENDENCY_BLOCKED
        ):
            failure_code = (
                ConfigurationFailureCode.OBSERVABILITY_LIMITATION
                if voice_signal_barrier.foundation_status
                is ActionExecutionStatus.UNOBSERVABLE
                else ConfigurationFailureCode.VERIFICATION_FAILED
            )
        deployment_id = deployment_manifest.deployment_id if deployment_manifest else ""
        journal = journal_from_action_results(
            plan_id=plan.id,
            deployment_id=deployment_id,
            actions=list(plan.actions),
            results=[item for item in action_results if item.action_id in mutation_ids],
        )
        if dispatch.transport_unknown:
            journal.mark_transport_unknown()
        expectations_by_id = {item.id: item for item in plan.verification_expectations}
        evidence_records = [
            evidence_from_legacy_result(
                identifier=f"evidence/{item.expectation_id}",
                subject=expectations_by_id[item.expectation_id].device_id,
                claim=expectations_by_id[item.expectation_id].kind.value,
                status=item.status,
                evidence_method=item.evidence_method,
                fresh_evidence=item.fresh_evidence,
                observed_value={
                    name: value.value for name, value in sorted(item.fields.items())
                },
                backend=runtime_context.evidence_backend,
                backend_version=runtime_context.evidence_backend_version,
                environment_fingerprint=runtime_context.environment_semantic_hash,
                capability_snapshot_hash=runtime_context.capability_snapshot_hash,
                limitations=[item.message] if item.message else [],
            )
            for item in verification_results
        ]
        return ConfigurationApplicationResult(
            config_plan_id=plan.id,
            config_semantic_hash=plan.semantic_hash,
            source_topology_hash=plan.source_topology_hash,
            runtime_context=runtime_context,
            status=status,
            failure_code=failure_code,
            action_results=action_results,
            mutation_action_ids=[
                item.id for item in plan.actions if item.id in mutation_ids
            ],
            retained_action_ids=[
                item.id
                for item in plan.actions
                if item.id not in mutation_ids and item.id not in excluded_ids
            ],
            excluded_action_ids=[
                item.id for item in plan.actions if item.id in excluded_ids
            ],
            verification_results=verification_results,
            deployment_id=deployment_id,
            execution_journal=journal,
            dirty_state=journal.dirty_state,
            evidence_records=evidence_records,
            voice_signal_barrier=voice_signal_barrier,
            duration_ms=int((monotonic() - started) * 1000),
        )

    def complete_deferred_voice_signals(
        self,
        plan: ConfigurationPlan,
        application: ConfigurationApplicationResult,
        *,
        deployment_manifest: DeploymentManifest | None = None,
        lifecycle_observer: Callable[[str], None] | None = None,
        retained_state_only: bool = False,
    ) -> ConfigurationApplicationResult:
        """Verify Voice VLANs, dispatching only a prepared mutation barrier."""
        started = monotonic()
        barrier = application.voice_signal_barrier
        voice_action_ids = {
            item.id
            for item in plan.actions
            if (
                isinstance(item, ConfigureAccessPort) and item.voice_vlan_id is not None
            )
        }
        if retained_state_only:
            mutation_ids = set(application.mutation_action_ids)
            retained_ids = set(application.retained_action_ids)
            expected_action_ids = Counter(item.id for item in plan.actions)
            observed_action_ids = Counter(
                item.action_id for item in application.action_results
            )
            expected_expectation_ids = Counter(
                item.id for item in plan.verification_expectations
            )
            observed_expectation_ids = Counter(
                item.expectation_id for item in application.verification_results
            )
            if (
                application.config_plan_id != plan.id
                or application.config_semantic_hash != plan.semantic_hash
                or barrier is not None
                or not voice_action_ids
                or not voice_action_ids.issubset(retained_ids)
                or bool(voice_action_ids & mutation_ids)
                or observed_action_ids != expected_action_ids
                or observed_expectation_ids != expected_expectation_ids
            ):
                return self._voice_signal_completion_failure(
                    application,
                    "Configuration result is not a zero-mutation retained "
                    "Voice qualification.",
                    started,
                )
            action_by_id = {item.action_id: item for item in application.action_results}
            verification_by_id = {
                item.expectation_id: item for item in application.verification_results
            }
            preparation_results = [
                action_by_id[item.id]
                for item in plan.actions
                if item.id in voice_action_ids
            ]
            foundation_expectations = [
                item
                for item in plan.verification_expectations
                if (
                    item.action_id not in voice_action_ids
                    and item.kind in self._VOICE_FOUNDATION_KINDS
                )
            ]
            foundation_results = [
                verification_by_id[item.id] for item in foundation_expectations
            ]
            foundation_status = self._voice_signal_foundation_status(
                preparation_results,
                foundation_expectations,
                foundation_results,
                list(application.verification_results),
            )
            barrier = VoiceSignalBarrierResult(
                required=False,
                foundation_expectation_ids=[
                    item.id for item in foundation_expectations
                ],
                preparation_results=preparation_results,
                foundation_verification_results=foundation_results,
                foundation_status=foundation_status,
                signal_status=ActionExecutionStatus.INTENDED,
                message=(
                    "Retained Voice signal state requires fresh direct and "
                    "forwarding verification; no access mutation is authorized."
                ),
            )
            deferred_ids: frozenset[str] = frozenset()
        else:
            if (
                application.config_plan_id != plan.id
                or application.config_semantic_hash != plan.semantic_hash
                or barrier is None
                or not barrier.required
                or barrier.foundation_status is not ActionExecutionStatus.VERIFIED
                or barrier.signal_status is not ActionExecutionStatus.INTENDED
            ):
                return self._voice_signal_completion_failure(
                    application,
                    "Configuration result is not a prepared deferred Voice signal.",
                    started,
                )
            deferred_ids = frozenset(barrier.deferred_action_ids)
        deferred_actions = [item for item in plan.actions if item.id in deferred_ids]
        if len(deferred_actions) != len(deferred_ids) or any(
            not isinstance(item, ConfigureAccessPort) or item.voice_vlan_id is None
            for item in deferred_actions
        ):
            return self._voice_signal_completion_failure(
                application,
                "Deferred Voice action identities do not match the plan.",
                started,
            )

        try:
            inventory = self._runtime.inventory()
            if deployment_manifest is not None:
                validate_manifest_environment(
                    deployment_manifest,
                    application.runtime_context.environment_fingerprint,
                )
                semantic_targets = resolve_manifest_targets(
                    deployment_manifest,
                    physical_topology_hash=plan.source_topology_hash,
                    semantic_device_ids=[item.device_id for item in plan.devices],
                    inventory=inventory,
                )
                deployed_names = {
                    item.device_id: semantic_targets[item.device_id].device_name
                    for item in plan.devices
                }
            else:
                targets = {item.device_name: item for item in inventory}
                missing = [
                    item.device_name
                    for item in plan.devices
                    if item.device_name not in targets
                ]
                if missing:
                    raise DeploymentIdentityError(
                        "Deferred Voice targets not found: "
                        + ", ".join(sorted(missing))
                    )
                deployed_names = {
                    item.device_id: targets[item.device_name].device_name
                    for item in plan.devices
                }
        except Exception as exc:
            return self._voice_signal_completion_failure(
                application,
                f"Deferred Voice target resolution failed: {exc}",
                started,
            )

        action_by_id = {item.action_id: item for item in application.action_results}
        dispatch = _DispatchState()
        signal_by_id = (
            {identifier: action_by_id[identifier] for identifier in voice_action_ids}
            if retained_state_only
            else self._apply_ready_actions(
                deferred_actions,
                deployed_names,
                dispatch=dispatch,
            )
        )
        action_by_id.update(signal_by_id)
        action_results = [action_by_id[item.id] for item in plan.actions]
        expectations = [
            item
            for item in plan.verification_expectations
            if item.action_id in voice_action_ids
        ]
        runtime_expectations = [
            item.model_copy(
                update={
                    "device_name": deployed_names.get(
                        item.device_id,
                        item.device_name,
                    ),
                }
            )
            for item in expectations
            if not dispatch.stopped
        ]
        direct_by_id = {
            item.expectation_id: item
            for item in self._verify(plan, runtime_expectations)
        }
        if (
            lifecycle_observer is not None
            and signal_by_id
            and all(
                satisfies_apply_dependency(item.status)
                for item in signal_by_id.values()
            )
            and direct_by_id
            and all(
                item.status is ActionExecutionStatus.VERIFIED
                for item in direct_by_id.values()
            )
        ):
            lifecycle_observer("VOICE_SIGNAL_VERIFIED")
        try:
            forwarding_raw = (
                {}
                if dispatch.stopped
                else {
                    item.expectation_id: item
                    for item in self._runtime.wait_for_voice_access_forwarding(
                        runtime_expectations
                    )
                }
            )
        except Exception as exc:
            forwarding_raw = {
                item.id: RuntimeVerification(
                    expectation_id=item.id,
                    status=ActionExecutionStatus.UNOBSERVABLE,
                    message=(f"Voice access forwarding could not be observed: {exc}"),
                )
                for item in runtime_expectations
            }
        forwarding_results: list[VerificationResult] = []
        verified_by_id = {
            item.id: dispatch.unverified(item)
            for item in expectations
            if dispatch.stopped
        }
        for expectation in runtime_expectations:
            observed = forwarding_raw.get(expectation.id)
            if observed is None:
                observed = RuntimeVerification(
                    expectation_id=expectation.id,
                    status=ActionExecutionStatus.UNOBSERVABLE,
                    message=("Runtime returned no Voice access forwarding result."),
                )
            forwarding = VerificationResult(
                expectation_id=expectation.id,
                action_id=expectation.action_id,
                status=observed.status,
                evidence_method=observed.evidence_method,
                fresh_evidence=observed.fresh_evidence,
                fields=observed.fields,
                message=observed.message,
                convergence=observed.convergence,
            )
            forwarding_results.append(forwarding)
            verified_by_id[expectation.id] = self._merge_voice_signal_verification(
                direct_by_id[expectation.id],
                forwarding,
            )
        if (
            lifecycle_observer is not None
            and forwarding_results
            and len(forwarding_results) == len(runtime_expectations)
            and len({item.expectation_id for item in forwarding_results})
            == len(runtime_expectations)
            and all(
                item.status is ActionExecutionStatus.VERIFIED
                and item.fields.get("voice_forwarding")
                is FieldVerificationStatus.VERIFIED
                for item in forwarding_results
            )
        ):
            lifecycle_observer("PHONE_ACCESS_FWD_VERIFIED")
        verification_by_id = {
            item.expectation_id: item for item in application.verification_results
        }
        verification_by_id.update(verified_by_id)
        verification_results = [
            verification_by_id[item.id] for item in plan.verification_expectations
        ]
        signal_status = (
            ActionExecutionStatus.FAILED
            if dispatch.stopped
            else self._voice_signal_status(
                list(signal_by_id.values()),
                list(verified_by_id.values()),
                barrier.foundation_status,
            )
        )
        completed_barrier = barrier.model_copy(
            update={
                "signal_results": list(signal_by_id.values()),
                "post_signal_convergence_results": forwarding_results,
                "signal_status": signal_status,
                "message": (
                    "Retained Voice signal state was independently verified; no "
                    "access action was dispatched."
                    if (
                        retained_state_only
                        and signal_status is ActionExecutionStatus.VERIFIED
                    )
                    else "Voice bootstrap completed; the original typed access actions "
                    "were dispatched and independently verified."
                    if signal_status is ActionExecutionStatus.VERIFIED
                    else "Deferred Voice signalling or verification failed."
                ),
            }
        )
        status, failure_code = self._overall_status(
            action_results,
            verification_results,
            dispatch,
        )
        deployment_id = application.deployment_id
        journal = journal_from_action_results(
            plan_id=plan.id,
            deployment_id=deployment_id,
            actions=list(plan.actions),
            results=[
                item
                for item in action_results
                if item.action_id in set(application.mutation_action_ids)
            ],
        )
        if dispatch.transport_unknown:
            journal.mark_transport_unknown()
        expectations_by_id = {item.id: item for item in plan.verification_expectations}
        evidence_records = [
            evidence_from_legacy_result(
                identifier=f"evidence/{item.expectation_id}",
                subject=expectations_by_id[item.expectation_id].device_id,
                claim=expectations_by_id[item.expectation_id].kind.value,
                status=item.status,
                evidence_method=item.evidence_method,
                fresh_evidence=item.fresh_evidence,
                observed_value={
                    name: value.value for name, value in sorted(item.fields.items())
                },
                backend=application.runtime_context.evidence_backend,
                backend_version=(application.runtime_context.evidence_backend_version),
                environment_fingerprint=(
                    application.runtime_context.environment_semantic_hash
                ),
                capability_snapshot_hash=(
                    application.runtime_context.capability_snapshot_hash
                ),
                limitations=[item.message] if item.message else [],
            )
            for item in verification_results
        ]
        return application.model_copy(
            update={
                "status": status,
                "failure_code": failure_code,
                "action_results": action_results,
                "verification_results": verification_results,
                "execution_journal": journal,
                "dirty_state": journal.dirty_state,
                "evidence_records": evidence_records,
                "voice_signal_barrier": completed_barrier,
                "duration_ms": (
                    application.duration_ms + int((monotonic() - started) * 1000)
                ),
            }
        )

    @staticmethod
    def _voice_signal_completion_failure(
        application: ConfigurationApplicationResult,
        message: str,
        started: float,
    ) -> ConfigurationApplicationResult:
        barrier = application.voice_signal_barrier
        if barrier is not None:
            barrier = barrier.model_copy(
                update={
                    "signal_status": ActionExecutionStatus.FAILED,
                    "message": message,
                }
            )
        return application.model_copy(
            update={
                "status": ConfigurationApplicationStatus.FAILED,
                "failure_code": ConfigurationFailureCode.APPLICATION_FAILED,
                "preflight_errors": [*application.preflight_errors, message],
                "voice_signal_barrier": barrier,
                "duration_ms": (
                    application.duration_ms + int((monotonic() - started) * 1000)
                ),
            }
        )

    @staticmethod
    def _merge_voice_signal_verification(
        direct: VerificationResult,
        forwarding: VerificationResult,
    ) -> VerificationResult:
        forwarding_fields = dict(forwarding.fields)
        forwarding_fields.setdefault(
            "voice_forwarding",
            (
                FieldVerificationStatus.VERIFIED
                if forwarding.status is ActionExecutionStatus.VERIFIED
                else FieldVerificationStatus.FAILED
                if forwarding.status is ActionExecutionStatus.FAILED
                else FieldVerificationStatus.UNOBSERVABLE
            ),
        )
        if (
            direct.status is ActionExecutionStatus.FAILED
            or forwarding.status is ActionExecutionStatus.FAILED
        ):
            status = ActionExecutionStatus.FAILED
        elif (
            direct.status is ActionExecutionStatus.VERIFIED
            and forwarding.status is ActionExecutionStatus.VERIFIED
        ):
            status = ActionExecutionStatus.VERIFIED
        else:
            status = ActionExecutionStatus.PARTIAL
        return direct.model_copy(
            update={
                "status": status,
                "evidence_method": "+".join(
                    filter(
                        None,
                        (
                            direct.evidence_method,
                            forwarding.evidence_method,
                        ),
                    )
                ),
                "fresh_evidence": (direct.fresh_evidence and forwarding.fresh_evidence),
                "fields": {**direct.fields, **forwarding_fields},
                "message": " ".join(
                    filter(
                        None,
                        (
                            direct.message,
                            forwarding.message,
                        ),
                    )
                ),
                "convergence": forwarding.convergence,
            }
        )

    def _verify_with_voice_signal_barrier(
        self,
        plan: ConfigurationPlan,
        results: dict[str, ActionApplicationResult],
        deferred_voice_actions: dict[str, ConfigureAccessPort],
        deployed_names: dict[str, str],
        *,
        defer_voice_signal_until_bootstrap: bool,
        dispatch: _DispatchState,
        excluded_action_ids: frozenset[str] = frozenset(),
        preverified: dict[str, VerificationResult] | None = None,
    ) -> tuple[
        list[ActionApplicationResult],
        list[VerificationResult],
        VoiceSignalBarrierResult | None,
    ]:
        deferred_ids = frozenset(deferred_voice_actions)

        def verify_subset(
            expectations: list[VerificationExpectation],
            action_statuses: dict[str, ActionExecutionStatus],
        ) -> dict[str, VerificationResult]:
            ready: list[VerificationExpectation] = []
            settled: dict[str, VerificationResult] = {
                item.id: preverified[item.id]
                for item in expectations
                if preverified is not None and item.id in preverified
            }
            for item in expectations:
                if item.id in settled:
                    continue
                if item.action_id in excluded_action_ids:
                    # Its action was never applied by this run, so there
                    # is nothing to read back. Reporting it as anything
                    # else would let a bounded run claim, or be blamed
                    # for, the whole plan.
                    settled[item.id] = VerificationResult(
                        expectation_id=item.id,
                        action_id=item.action_id,
                        status=ActionExecutionStatus.SKIPPED,
                        message=(
                            "Outside the mutation scope this run was "
                            "authorized to apply."
                        ),
                    )
                    continue
                if dispatch.stopped:
                    settled[item.id] = dispatch.unverified(item)
                    continue
                prerequisites = (
                    item.verification_prerequisites
                    or legacy_action_prerequisites([item.action_id])
                )
                satisfied, blocked = prerequisites_satisfied(
                    prerequisites,
                    action_statuses=action_statuses,
                    verification_statuses={},
                    resource_statuses={},
                )
                if satisfied:
                    ready.append(item)
                    continue
                settled[item.id] = VerificationResult(
                    expectation_id=item.id,
                    action_id=item.action_id,
                    status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                    message="Blocked by: " + ", ".join(blocked),
                )
            runtime_expectations = [
                item.model_copy(
                    update={
                        "device_name": deployed_names.get(
                            item.device_id,
                            item.device_name,
                        ),
                    }
                )
                for item in ready
            ]
            settled.update(
                {
                    item.expectation_id: item
                    for item in self._verify(plan, runtime_expectations)
                }
            )
            return settled

        initial_action_results = [results[action.id] for action in plan.actions]
        initial_statuses = {
            item.action_id: item.status for item in initial_action_results
        }
        if not deferred_ids:
            observed = verify_subset(
                list(plan.verification_expectations),
                initial_statuses,
            )
            return (
                initial_action_results,
                [observed[item.id] for item in plan.verification_expectations],
                None,
            )

        preparation_results = [
            results[action.id] for action in plan.actions if action.id in deferred_ids
        ]
        pre_signal_expectations = [
            item
            for item in plan.verification_expectations
            if item.action_id not in deferred_ids
        ]
        pre_signal_results = verify_subset(
            pre_signal_expectations,
            initial_statuses,
        )
        foundation_expectations = [
            item
            for item in pre_signal_expectations
            if item.kind in self._VOICE_FOUNDATION_KINDS
        ]
        foundation_results = [
            pre_signal_results[item.id] for item in foundation_expectations
        ]
        foundation_status = self._voice_signal_foundation_status(
            preparation_results,
            foundation_expectations,
            foundation_results,
            list(pre_signal_results.values()),
        )

        if dispatch.stopped:
            foundation_status = ActionExecutionStatus.FAILED
        signal_deferred = bool(
            defer_voice_signal_until_bootstrap
            and foundation_status is ActionExecutionStatus.VERIFIED
        )
        if signal_deferred:
            signal_results = {
                action_id: ActionApplicationResult(
                    action_id=action_id,
                    status=ActionExecutionStatus.PARTIAL,
                    message=(
                        "Data-only access preparation is applied; Voice VLAN "
                        "signalling is pending successful Voice bootstrap."
                    ),
                )
                for action_id in deferred_voice_actions
            }
        elif foundation_status is ActionExecutionStatus.VERIFIED:
            signal_results = self._apply_ready_actions(
                list(deferred_voice_actions.values()),
                deployed_names,
                dispatch=dispatch,
            )
        else:
            preparation_by_id = {item.action_id: item for item in preparation_results}
            signal_results = {
                action_id: (
                    ActionApplicationResult(
                        action_id=action_id,
                        status=ActionExecutionStatus.PARTIAL,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        message=(
                            "The data-only access preparation was applied, but "
                            "Voice VLAN signalling requires VERIFIED VLAN, trunk "
                            "and L3 foundations; DHCP-pool UNOBSERVABLE is the "
                            "only admitted measured ceiling."
                        ),
                    )
                    if satisfies_apply_dependency(preparation_by_id[action_id].status)
                    else preparation_by_id[action_id]
                )
                for action_id in deferred_voice_actions
            }
        results.update(signal_results)

        final_action_results = [results[action.id] for action in plan.actions]
        final_statuses = {item.action_id: item.status for item in final_action_results}
        post_signal_expectations = [
            item
            for item in plan.verification_expectations
            if item.action_id in deferred_ids
        ]
        if signal_deferred:
            post_signal_results = {
                item.id: VerificationResult(
                    expectation_id=item.id,
                    action_id=item.action_id,
                    status=ActionExecutionStatus.PARTIAL,
                    message=(
                        "Voice VLAN verification is pending successful Voice "
                        "bootstrap and deferred signal dispatch."
                    ),
                )
                for item in post_signal_expectations
            }
        else:
            post_signal_results = verify_subset(
                post_signal_expectations,
                final_statuses,
            )
        observed = {**pre_signal_results, **post_signal_results}
        verification_results = [
            observed[item.id] for item in plan.verification_expectations
        ]
        signal_status = (
            ActionExecutionStatus.FAILED
            if dispatch.stopped
            else ActionExecutionStatus.INTENDED
            if signal_deferred
            else self._voice_signal_status(
                list(signal_results.values()),
                list(post_signal_results.values()),
                foundation_status,
            )
        )
        barrier = VoiceSignalBarrierResult(
            required=True,
            deferred_action_ids=sorted(deferred_ids),
            foundation_expectation_ids=[item.id for item in foundation_expectations],
            preparation_results=preparation_results,
            foundation_verification_results=foundation_results,
            signal_results=list(signal_results.values()),
            foundation_status=foundation_status,
            signal_status=signal_status,
            message=(
                "Phone access ports were prepared without a Voice VLAN; "
                "signalling is pending Voice bootstrap."
                if signal_deferred
                else "Phone access ports were prepared without a Voice VLAN; "
                "the original typed actions were dispatched only after the "
                "network foundation verification barrier."
                if signal_status is ActionExecutionStatus.VERIFIED
                else "Voice VLAN signalling did not cross its verification barrier."
            ),
        )
        return final_action_results, verification_results, barrier

    @classmethod
    def _voice_signal_foundation_status(
        cls,
        preparation: list[ActionApplicationResult],
        expectations: list[VerificationExpectation],
        foundation: list[VerificationResult],
        all_pre_signal: list[VerificationResult],
    ) -> ActionExecutionStatus:
        if not preparation or any(
            not satisfies_apply_dependency(item.status) for item in preparation
        ):
            return ActionExecutionStatus.FAILED
        if not expectations or len(expectations) != len(foundation):
            return ActionExecutionStatus.UNOBSERVABLE
        by_id = {item.expectation_id: item for item in foundation}
        unresolved: list[ActionExecutionStatus] = []
        for expectation in expectations:
            status = by_id[expectation.id].status
            if expectation.kind is VerificationKind.DHCP_POOL and status in {
                ActionExecutionStatus.VERIFIED,
                ActionExecutionStatus.UNOBSERVABLE,
            }:
                continue
            if status is not ActionExecutionStatus.VERIFIED:
                unresolved.append(status)
        if any(
            item.status
            in {
                ActionExecutionStatus.FAILED,
                ActionExecutionStatus.UNKNOWN,
                ActionExecutionStatus.DEPENDENCY_BLOCKED,
                ActionExecutionStatus.SKIPPED,
            }
            for item in all_pre_signal
        ):
            return ActionExecutionStatus.FAILED
        if ActionExecutionStatus.FAILED in unresolved:
            return ActionExecutionStatus.FAILED
        for status in (
            ActionExecutionStatus.DEPENDENCY_BLOCKED,
            ActionExecutionStatus.UNKNOWN,
            ActionExecutionStatus.SKIPPED,
            ActionExecutionStatus.UNOBSERVABLE,
            ActionExecutionStatus.PARTIAL,
        ):
            if status in unresolved:
                return status
        if unresolved:
            return ActionExecutionStatus.UNKNOWN
        return ActionExecutionStatus.VERIFIED

    @staticmethod
    def _voice_signal_status(
        signal_results: list[ActionApplicationResult],
        verification_results: list[VerificationResult],
        foundation_status: ActionExecutionStatus,
    ) -> ActionExecutionStatus:
        if foundation_status is not ActionExecutionStatus.VERIFIED:
            return ActionExecutionStatus.DEPENDENCY_BLOCKED
        if not signal_results or any(
            not satisfies_apply_dependency(item.status) for item in signal_results
        ):
            return ActionExecutionStatus.FAILED
        if not verification_results:
            return ActionExecutionStatus.UNOBSERVABLE
        if all(
            item.status is ActionExecutionStatus.VERIFIED
            for item in verification_results
        ):
            return ActionExecutionStatus.VERIFIED
        if any(
            item.status is ActionExecutionStatus.FAILED for item in verification_results
        ):
            return ActionExecutionStatus.FAILED
        return ActionExecutionStatus.UNOBSERVABLE

    def _apply_ready_actions(
        self,
        actions: Sequence[ConfigurationAction],
        deployed_names: dict[str, str],
        *,
        dispatch: _DispatchState,
        data_only_action_ids: frozenset[str] = frozenset(),
    ) -> dict[str, ActionApplicationResult]:
        runtime_actions = []
        for item in actions:
            updates: dict[str, object] = {
                "device_name": deployed_names.get(
                    item.device_id,
                    item.device_name,
                ),
            }
            if item.id in data_only_action_ids:
                updates["voice_vlan_id"] = None
            runtime_actions.append(item.model_copy(update=updates))
        try:
            mutations = {
                item.action_id: item
                for item in self._runtime.apply_actions(runtime_actions)
            }
        except (ConfigurationDispatchInterrupted, PreDispatchRefusal) as cut:
            mutations = dispatch.interrupt(actions, cut)
        except Exception:
            dispatch.stopped = True
            mutations = {
                action.id: RuntimeActionMutation(
                    action_id=action.id,
                    applied=False,
                    failure_code=ConfigurationFailureCode.SESSION_FAILED,
                    message="Configuration runtime failed.",
                )
                for action in actions
            }

        results: dict[str, ActionApplicationResult] = {}
        for action in actions:
            mutation = mutations.get(action.id)
            if mutation is None:
                results[action.id] = ActionApplicationResult(
                    action_id=action.id,
                    status=ActionExecutionStatus.FAILED,
                    failure_code=ConfigurationFailureCode.APPLICATION_FAILED,
                    message="Runtime returned no mutation result.",
                )
                continue
            results[action.id] = dispatch.project(action, mutation)
        return results

    @staticmethod
    def _mutation_status(mutation: RuntimeActionMutation) -> ActionExecutionStatus:
        # Una sola definicion, en el dominio: encolar no es aplicar.
        return mutation_execution_status(mutation)

    @staticmethod
    def _validate_targets(
        plan: ConfigurationPlan,
        targets: dict[str, RuntimeConfigurationTarget],
        *,
        action_ids: Collection[str] | None = None,
    ) -> list[str]:
        errors: list[str] = []
        device_plans = {item.device_id: item for item in plan.devices}
        selected = set(action_ids) if action_ids is not None else None
        selected_devices = {
            action.device_id
            for action in plan.actions
            if selected is None or action.id in selected
        }
        for device in plan.devices:
            if device.device_id not in selected_devices:
                continue
            target = targets.get(device.device_name)
            if target is None:
                errors.append(f"Target {device.device_name} was not found.")
            elif target.model.casefold() != device.model.casefold():
                errors.append(
                    f"Target {device.device_name} model {target.model} does not match {device.model}."
                )
        for action in plan.actions:
            if selected is not None and action.id not in selected:
                continue
            target = targets.get(action.device_name)
            if target is None or not target.interfaces:
                continue
            interface = ConfigurationApplicator._physical_interface(action)
            if interface and interface.casefold() not in {
                item.casefold() for item in target.interfaces
            }:
                expected_model = device_plans[action.device_id].model
                errors.append(
                    f"Target {action.device_name} ({expected_model}) interface {interface} was not found."
                )
        return sorted(set(errors))

    @staticmethod
    def _mutation_scope(
        plan: ConfigurationPlan,
        *,
        mutation_action_ids: Collection[str] | None,
        retained_action_results: Sequence[ActionApplicationResult],
        excluded_action_ids: Collection[str] = (),
    ) -> tuple[
        frozenset[str],
        frozenset[str],
        dict[str, ActionApplicationResult],
        list[str],
    ]:
        """Validate one explicit mutation delta without weakening verification.

        The plan partitions into mutated, retained and excluded, and the
        three sets must cover every identity exactly once. Omitting
        `excluded_action_ids` keeps the previous contract unchanged,
        including the rule that every non-mutated action needs a retained
        result.
        """
        plan_ids = {item.id for item in plan.actions}
        excluded_ids = frozenset(excluded_action_ids)
        if mutation_action_ids is None:
            refusals: list[str] = []
            if retained_action_results:
                refusals.append(
                    "Retained action results require an explicit mutation action scope."
                )
            if excluded_ids:
                refusals.append(
                    "Excluded action ids require an explicit mutation action scope."
                )
            if refusals:
                return frozenset(), frozenset(), {}, refusals
            return frozenset(plan_ids), frozenset(), {}, []

        mutation_ids = frozenset(mutation_action_ids)
        unknown = sorted((mutation_ids | excluded_ids) - plan_ids)
        retained_by_id = {
            item.action_id: item.model_copy(deep=True)
            for item in retained_action_results
        }
        errors: list[str] = []
        if unknown:
            errors.append(
                "Mutation scope contains actions outside the typed plan: "
                + ", ".join(unknown)
            )
        overlap = sorted(mutation_ids & excluded_ids)
        if overlap:
            errors.append(
                "Actions cannot be mutated and excluded at once: " + ", ".join(overlap)
            )
        if len(retained_by_id) != len(retained_action_results):
            errors.append("Retained action results contain duplicate identities.")
        expected_retained = plan_ids - mutation_ids - excluded_ids
        missing = sorted(expected_retained - set(retained_by_id))
        extra = sorted(set(retained_by_id) - expected_retained)
        if missing:
            errors.append(
                "Mutation scope lacks retained application results for: "
                + ", ".join(missing)
            )
        if extra:
            errors.append(
                "Retained application results are outside the retained scope: "
                + ", ".join(extra)
            )
        invalid = sorted(
            f"{identifier}:{retained_by_id[identifier].status.value}"
            for identifier in expected_retained & set(retained_by_id)
            if not satisfies_apply_dependency(retained_by_id[identifier].status)
        )
        if invalid:
            errors.append(
                "Retained actions were not previously applied: " + ", ".join(invalid)
            )
        reverse_dependencies = sorted(
            item.id
            for item in plan.actions
            if item.id in expected_retained
            and any(
                dependency in mutation_ids
                for dependency in [*item.depends_on, *item.apply_dependencies]
            )
        )
        if reverse_dependencies:
            errors.append(
                "Retained actions depend on newly mutated actions: "
                + ", ".join(reverse_dependencies)
            )
        # A mutated action whose prerequisite is excluded can never
        # establish its effect: the prerequisite is not being applied and
        # has no retained result to stand in for it. Caught here, before
        # any effect, rather than halfway through the batch.
        excluded_prerequisites = sorted(
            f"{item.id}:{dependency}"
            for item in plan.actions
            if item.id in mutation_ids
            for dependency in sorted(
                {*item.depends_on, *item.apply_dependencies} & excluded_ids
            )
        )
        if excluded_prerequisites:
            errors.append(
                "Mutated actions depend on excluded actions: "
                + ", ".join(excluded_prerequisites)
            )
        return mutation_ids, excluded_ids, retained_by_id, errors

    @staticmethod
    def _physical_interface(action: ConfigurationAction) -> str:
        if isinstance(
            action,
            (
                ConfigureAccessPort,
                ConfigureTrunk,
                ConfigureRoutedInterface,
                SetEndpointStaticAddress,
                SetEndpointDhcp,
            ),
        ):
            return action.interface
        if isinstance(action, ConfigureSubinterface):
            return action.parent_interface
        return ""

    @staticmethod
    def _capability_refusals(
        plan: ConfigurationPlan,
        targets: dict[str, RuntimeConfigurationTarget],
        capabilities: dict[str, DeviceCapabilities] | None,
        *,
        action_ids: Collection[str] | None = None,
        bound_relay_ids: Collection[str] = (),
    ) -> list[tuple[ConfigurationAction, CapabilityStatus, str]]:
        """Resuelve TODA capacidad requerida antes de que exista una mutacion.

        Las acciones con prefijo `endpoint_` quedan fuera por contrato: su
        autorizacion no es una capacidad de modelo. Las que no declaran
        requisito tampoco se evaluan aca -- no porque no tengan autorizacion,
        sino porque la suya es de otra clase y vive en su propia barrera, como
        el reloj serial, que se autoriza con evidencia de version exacta y un
        DCE observado y ligado al manifiesto.
        """
        capabilities = capabilities or {}
        selected = set(action_ids) if action_ids is not None else None
        refusals: list[tuple[ConfigurationAction, CapabilityStatus, str]] = []
        for action in plan.actions:
            if selected is not None and action.id not in selected:
                continue
            if not action.required_capability or action.required_capability.startswith(
                "endpoint_"
            ):
                continue
            target = targets[action.device_name]
            profile = capabilities.get(target.model)
            status = (
                getattr(profile, action.required_capability, CapabilityStatus.UNKNOWN)
                if profile
                else CapabilityStatus.UNKNOWN
            )
            if status is CapabilityStatus.SUPPORTED or admits_unknown_relay(
                action, status, bound_relay_ids
            ):
                continue
            refusals.append((action, status, target.model))
        return refusals

    def _scoped_relay_baseline(
        self,
        plan: ConfigurationPlan,
        relay_ids: frozenset[str],
        mutation_ids: frozenset[str],
        deployed_names: Mapping[str, str],
    ) -> tuple[ConfigurationFailureCode, list[str]]:
        """Read both bound interfaces before the first configuration effect."""
        read = getattr(self._runtime, "observe_dhcp_relay", None)
        if not callable(read):
            return ConfigurationFailureCode.OBSERVABILITY_LIMITATION, [
                "Scoped DHCP relay baseline reader is unavailable."
            ]

        unobserved: list[str] = []
        conflicts: list[str] = []
        for action in plan.actions:
            if not isinstance(action, ConfigureDhcpRelay) or action.id not in relay_ids:
                continue
            name = deployed_names[action.device_id]
            subject = f"{name}:{action.interface}"
            try:
                observed = read(name, action.interface)
            except Exception:
                observed = DhcpRelayObservation(cause="relay_read_failed")
            if (
                not isinstance(observed, DhcpRelayObservation)
                or not observed.fresh_evidence
                or not observed.matching_interface
                or observed.addresses is None
            ):
                cause = (
                    observed.cause if isinstance(observed, DhcpRelayObservation) else ""
                )
                unobserved.append(
                    f"{subject}: scoped DHCP relay baseline unobservable ({cause or 'relay_interface_unproven'})."
                )
            elif observed.addresses == (action.server_address,):
                continue
            elif observed.addresses == () and action.id in mutation_ids:
                continue
            elif observed.addresses == ():
                conflicts.append(f"{subject}: retained DHCP helper is now absent.")
            else:
                conflicts.append(
                    f"{subject}: scoped DHCP relay baseline has a foreign or multiple helper."
                )

        code = (
            ConfigurationFailureCode.VERIFICATION_FAILED
            if conflicts
            else ConfigurationFailureCode.OBSERVABILITY_LIMITATION
        )
        return code, [*conflicts, *unobserved]

    @staticmethod
    def _unexecutable_closure(
        plan: ConfigurationPlan,
        refusals: list[tuple[ConfigurationAction, CapabilityStatus, str]],
    ) -> set[str]:
        """Lo rechazado, mas todo lo que depende de ello, transitivamente.

        Saltarse una accion OPCIONAL es legitimo; dejar una REQUERIDA colgando
        de ella no lo es. `satisfies_apply_dependency` ya impide que la
        dependiente se ejecute, pero eso se descubre a mitad del lote, con
        mutaciones ya hechas. Se sabe antes, asi que se decide antes.

        Las acciones se compilan en orden de dependencia, de modo que una sola
        pasada hacia adelante alcanza el cierre completo.
        """
        blocked = {action.id for action, _status, _model in refusals}
        for action in plan.actions:
            if action.id in blocked:
                continue
            if any(dependency in blocked for dependency in action.depends_on):
                blocked.add(action.id)
        return blocked

    @staticmethod
    def _capability_refusal_results(
        refusals: list[tuple[ConfigurationAction, CapabilityStatus, str]],
        results: dict[str, ActionApplicationResult],
    ) -> None:
        for action, status, model in refusals:
            results[action.id] = ActionApplicationResult(
                action_id=action.id,
                status=ActionExecutionStatus.SKIPPED,
                failure_code=(
                    ConfigurationFailureCode.CAPABILITY_UNSUPPORTED
                    if status is CapabilityStatus.UNSUPPORTED
                    else ConfigurationFailureCode.CAPABILITY_UNKNOWN
                ),
                message=f"{action.required_capability} is {status.value} for {model}.",
            )

    def _verify(
        self,
        plan: ConfigurationPlan,
        expectations: list[VerificationExpectation],
    ) -> list[VerificationResult]:
        if not expectations:
            return []
        try:
            observed = {
                item.expectation_id: item for item in self._runtime.verify(expectations)
            }
        except Exception:
            observed = {
                expectation.id: RuntimeVerification(
                    expectation_id=expectation.id,
                    status=ActionExecutionStatus.UNOBSERVABLE,
                    message="Verification reader raised before a correlated observation.",
                )
                for expectation in expectations
            }
        results: list[VerificationResult] = []
        for expectation in expectations:
            item = observed.get(expectation.id)
            if item is None:
                results.append(
                    VerificationResult(
                        expectation_id=expectation.id,
                        action_id=expectation.action_id,
                        status=ActionExecutionStatus.UNKNOWN,
                        message="Runtime returned no verification result.",
                    )
                )
                continue
            results.append(
                VerificationResult(
                    expectation_id=expectation.id,
                    action_id=expectation.action_id,
                    status=item.status,
                    evidence_method=item.evidence_method,
                    fresh_evidence=item.fresh_evidence,
                    fields=item.fields,
                    message=item.message,
                    convergence=item.convergence,
                )
            )
        return results

    @staticmethod
    def _overall_status(
        actions: list[ActionApplicationResult],
        verification: list[VerificationResult],
        dispatch: _DispatchState,
    ) -> tuple[ConfigurationApplicationStatus, ConfigurationFailureCode]:
        if dispatch.stopped:
            return (
                ConfigurationApplicationStatus.FAILED,
                ConfigurationFailureCode.OUTCOME_UNKNOWN
                if dispatch.transport_unknown
                else ConfigurationFailureCode.SESSION_FAILED,
            )
        if any(item.status is ActionExecutionStatus.FAILED for item in actions):
            return (
                ConfigurationApplicationStatus.FAILED,
                ConfigurationFailureCode.APPLICATION_FAILED,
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
        if any(
            item.status is ActionExecutionStatus.UNOBSERVABLE for item in verification
        ) and not any(
            item.status is ActionExecutionStatus.FAILED for item in verification
        ):
            return (
                ConfigurationApplicationStatus.PARTIAL,
                ConfigurationFailureCode.OBSERVABILITY_LIMITATION,
            )
        if any(
            item.status is not ActionExecutionStatus.VERIFIED for item in verification
        ):
            return (
                ConfigurationApplicationStatus.PARTIAL,
                ConfigurationFailureCode.VERIFICATION_FAILED,
            )
        if verification:
            return (
                ConfigurationApplicationStatus.VERIFIED,
                ConfigurationFailureCode.NONE,
            )
        if actions:
            return ConfigurationApplicationStatus.APPLIED, ConfigurationFailureCode.NONE
        return ConfigurationApplicationStatus.SKIPPED, ConfigurationFailureCode.NONE

    @staticmethod
    def _preflight_failure(
        plan: ConfigurationPlan,
        code: ConfigurationFailureCode,
        *messages: str,
        runtime_context: ConfigurationRuntimeContext,
        deployment_id: str = "",
        started: float,
    ) -> ConfigurationApplicationResult:
        journal = journal_from_action_results(
            plan_id=plan.id,
            deployment_id=deployment_id,
            actions=list(plan.actions),
            results=[],
        )
        for message in messages:
            journal.mark_preflight_failure(message)
        return ConfigurationApplicationResult(
            config_plan_id=plan.id,
            config_semantic_hash=plan.semantic_hash,
            source_topology_hash=plan.source_topology_hash,
            runtime_context=runtime_context,
            status=ConfigurationApplicationStatus.FAILED,
            failure_code=code,
            preflight_errors=list(messages),
            deployment_id=deployment_id,
            execution_journal=journal,
            dirty_state=journal.dirty_state,
            duration_ms=int((monotonic() - started) * 1000),
        )
