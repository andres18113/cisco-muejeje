"""Aplicación E7 con preflight, registro y verificación de llamadas frescas."""

from __future__ import annotations

import ipaddress
from collections.abc import Callable, Collection, Sequence
from time import monotonic, time_ns
from uuid import uuid4

from ...domain.enterprise.models.configuration_runtime import (
    ActionApplicationResult,
    ActionExecutionStatus,
    ConfigurationFailureCode,
    ConfigurationRuntimeContext,
    FieldVerificationStatus,
    RuntimeActionMutation,
    mutation_execution_status,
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
    MutationDisposition,
    journal_from_action_results,
    satisfies_apply_dependency,
)
from ...domain.enterprise.models.voice_plan import (
    BindPhoneToExtension,
    CallExpectationResult,
    VoiceCapabilityDimension,
    VoiceCapabilityProfile,
    VoiceCapabilityStatus,
    VoicePlan,
    VoiceVerificationKind,
)
from ...domain.enterprise.models.voice_runtime import (
    CallState,
    CallVerificationResult,
    PhoneRegistrationResult,
    PhoneVoiceOutcome,
    RuntimeCallObservation,
    RuntimePhoneRegistration,
    VoiceApplicationResult,
)
from ...domain.enterprise.services.configuration_dependencies import (
    ConfigurationDependencyError,
    order_dependency_actions,
)
from ..ports.enterprise_runtime import (
    VoiceRuntime,
)

#: What evidence each foundation kind may rest on.
#:
#: VERIFIED everywhere is the rule, and it is the right rule wherever the
#: backend has a read-back. `VerificationKind.DHCP_POOL` does not: Packet
#: Tracer exposes no DHCP-pool getter, so that verification is answered
#: UNOBSERVABLE unconditionally and the canonical stage gate already accepts it
#: as a governed ceiling. Demanding VERIFIED there is not fail-closed but
#: fail-impossible -- it asks for evidence the backend cannot produce, and
#: leaves voice unstageable no matter how healthy the pool is.
#:
#: The pool is still not taken on trust. A verification result exists for it
#: only because its action was applied, an observed FAILED still blocks, and on
#: the stage where it matters its effect is independently evidenced by every
#: other endpoint that leased from it and read its address back.
_VERIFIED_ONLY = frozenset({ActionExecutionStatus.VERIFIED})
_ADMISSIBLE_FOUNDATION_STATUSES: dict[str, frozenset[ActionExecutionStatus]] = {
    "voice_dhcp_pool": frozenset(
        {
            ActionExecutionStatus.VERIFIED,
            ActionExecutionStatus.UNOBSERVABLE,
        }
    ),
}


def _in_network(address: str, network: str, prefix: int) -> bool:
    try:
        host = ipaddress.ip_address(address)
        subnet = ipaddress.ip_network(f"{network}/{prefix}", strict=True)
    except ValueError:
        return False
    return host in subnet and host not in {
        subnet.network_address,
        subnet.broadcast_address,
    }


def _addressing_claim(
    assignment,
    observed: RuntimePhoneRegistration,
) -> tuple[ActionExecutionStatus, str]:
    """E7's claim about the address of a phone whose acquisition it owns.

    Two reads have to agree: what the call control says the phone registered
    from, and what the phone reports on its own voice SVI. Agreeing is the
    evidence. Disagreeing is a defect and is reported as one -- it is not
    resolved by preferring whichever read is more convenient.
    """
    if assignment is None or assignment.addressing_configuration_action_id:
        # E5 addressed this phone itself and claimed it in its own read-back;
        # E7 says nothing, because two plans must not claim one address.
        return ActionExecutionStatus.UNKNOWN, ""
    if not assignment.voice_network or not assignment.voice_prefix:
        return (
            ActionExecutionStatus.UNOBSERVABLE,
            "The assignment carries no voice network to judge an address against.",
        )
    control = observed.call_control_ipv4
    endpoint = observed.endpoint_ipv4
    if not control and not endpoint:
        if not observed.endpoint_interface_present:
            return (
                ActionExecutionStatus.UNOBSERVABLE,
                f"{observed.endpoint_interface} does not exist on this phone, so "
                "it never reached the point of acquiring an address.",
            )
        if not observed.endpoint_address_channel:
            # The SVI is there and exposes no address getter. Reporting this as
            # "the phone reported no address" states an observation about DHCP
            # that nothing here was able to make.
            return (
                ActionExecutionStatus.UNOBSERVABLE,
                f"{observed.endpoint_interface} exposes no address channel, so "
                "whether this phone acquired was never read on either channel.",
            )
        if observed.endpoint_dhcp_enabled is False:
            # The SVI is there, it can be asked, and it was never asked to
            # acquire. That is not a lease that failed, and calling it one would
            # send the investigation to the pool instead of to whatever was
            # supposed to turn DHCP on.
            return (
                ActionExecutionStatus.UNOBSERVABLE,
                f"{observed.endpoint_interface} holds no address and has DHCP "
                "disabled, so this phone never solicited one.",
            )
        return (
            ActionExecutionStatus.UNOBSERVABLE,
            "Neither the call control nor the phone reported an address, and "
            f"{observed.endpoint_interface} was readable and held none"
            + (
                " with DHCP enabled."
                if observed.endpoint_dhcp_enabled
                else "; whether it was asked to acquire was not readable."
            ),
        )
    if control and endpoint and control != endpoint:
        return (
            ActionExecutionStatus.FAILED,
            f"The call control reports {control} and {assignment.addressing_interface} "
            f"reports {endpoint}; one phone cannot hold two addresses.",
        )
    seen = control or endpoint
    if not _in_network(seen, assignment.voice_network, assignment.voice_prefix):
        return (
            ActionExecutionStatus.FAILED,
            f"{seen} is outside the voice segment "
            f"{assignment.voice_network}/{assignment.voice_prefix}.",
        )
    if not (control and endpoint):
        # One channel is silent. The address that was seen is real, but a claim
        # resting on a single read is weaker than this contract promises.
        return (
            ActionExecutionStatus.PARTIAL,
            f"{seen} was observed on one channel only.",
        )
    return ActionExecutionStatus.VERIFIED, ""


def call_observation_matches_expected_result(
    expected_result: CallExpectationResult,
    observation: RuntimeCallObservation,
) -> bool:
    """Apply E7's typed positive or negative call-behavior contract."""
    connected_state = CallState.CONNECTED in observation.states
    if expected_result is CallExpectationResult.ESTABLISHED:
        return observation.connected and connected_state
    if expected_result is CallExpectationResult.NOT_CONNECTED:
        return not observation.connected and not connected_state
    return False


class VoiceApplicator:
    """Ejecuta sólo VoicePlan; nunca recompila E4, E5 ni E6."""

    def __init__(self, runtime: VoiceRuntime) -> None:
        """Bind the applicator to the selected voice runtime."""
        self._runtime = runtime

    def apply(
        self,
        plan: VoicePlan,
        *,
        actual_source_topology_hash: str,
        actual_source_configuration_hash: str,
        foundational_statuses: dict[str, ActionExecutionStatus],
        actual_source_service_hash: str = "",
        capabilities: dict[str, VoiceCapabilityProfile] | None = None,
        runtime_context: ConfigurationRuntimeContext | None = None,
        deployment_manifest: DeploymentManifest | None = None,
        mutation_action_ids: Collection[str] | None = None,
        retained_action_results: Sequence[ActionApplicationResult] = (),
        complete_voice_signal: (
            Callable[[], dict[str, ActionExecutionStatus]] | None
        ) = None,
        lifecycle_observer: Callable[[str], None] | None = None,
    ) -> VoiceApplicationResult:
        """Apply the compiled voice plan in the current deployment."""
        started = monotonic()
        context = runtime_context or ConfigurationRuntimeContext()
        deployment_id = deployment_manifest.deployment_id if deployment_manifest else ""
        if actual_source_topology_hash != plan.source_topology_hash:
            return self._failure(
                plan,
                ConfigurationFailureCode.SOURCE_TOPOLOGY_MISMATCH,
                "VoicePlan source hash does not match deployed E4.",
                context,
                started,
                deployment_id=deployment_id,
            )
        if (
            deployment_manifest is not None
            and deployment_manifest.physical_topology_hash != plan.source_topology_hash
        ):
            return self._failure(
                plan,
                ConfigurationFailureCode.TARGET_IDENTITY_MISMATCH,
                "DeploymentManifest physical topology hash does not match VoicePlan.",
                context,
                started,
                deployment_id=deployment_id,
            )
        if deployment_manifest is None and requires_deployment_manifest(
            plan.source_topology_hash_schema
        ):
            return self._failure(
                plan,
                ConfigurationFailureCode.DEPLOYMENT_MANIFEST_REQUIRED,
                "VoicePlan uses physical-topology-v2 identity and requires a "
                "DeploymentManifest; name-only runtime fallback is legacy-only.",
                context,
                started,
                deployment_id=deployment_id,
            )
        if deployment_manifest is not None:
            try:
                validate_manifest_environment(
                    deployment_manifest,
                    context.environment_fingerprint,
                )
            except DeploymentIdentityError as exc:
                return self._failure(
                    plan,
                    ConfigurationFailureCode.ENVIRONMENT_FINGERPRINT_MISMATCH,
                    str(exc),
                    context,
                    started,
                    deployment_id=deployment_id,
                )
        if actual_source_configuration_hash != plan.source_configuration_hash:
            return self._failure(
                plan,
                ConfigurationFailureCode.SOURCE_CONFIGURATION_MISMATCH,
                "VoicePlan source hash does not match applied E5.",
                context,
                started,
                deployment_id=deployment_id,
            )
        if (
            plan.source_service_hash
            and actual_source_service_hash != plan.source_service_hash
        ):
            return self._failure(
                plan,
                ConfigurationFailureCode.SOURCE_CONFIGURATION_MISMATCH,
                "VoicePlan service hash does not match applied E6.",
                context,
                started,
                deployment_id=deployment_id,
            )
        try:
            ordered = order_dependency_actions(plan.actions)
        except ConfigurationDependencyError as exc:
            return self._failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                str(exc),
                context,
                started,
                deployment_id=deployment_id,
            )
        if [item.id for item in ordered] != [item.id for item in plan.actions]:
            return self._failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                "VoicePlan actions are not in deterministic dependency order.",
                context,
                started,
                deployment_id=deployment_id,
            )
        (
            mutation_ids,
            retained_results,
            mutation_scope_errors,
        ) = self._mutation_scope(
            plan,
            mutation_action_ids=mutation_action_ids,
            retained_action_results=retained_action_results,
        )
        if mutation_scope_errors:
            return self._failure(
                plan,
                ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                " ".join(mutation_scope_errors),
                context,
                started,
                deployment_id=deployment_id,
            )
        missing = self._missing_foundations(
            plan,
            foundational_statuses,
            allow_pending_voice_signal=complete_voice_signal is not None,
        )
        if missing:
            return self._failure(
                plan,
                ConfigurationFailureCode.FOUNDATIONAL_CONFIGURATION_MISSING,
                "Voice foundations are not VERIFIED: " + ", ".join(missing),
                context,
                started,
                deployment_id=deployment_id,
            )
        try:
            runtime_inventory = self._runtime.inventory()
        except Exception as exc:
            return self._failure(
                plan,
                ConfigurationFailureCode.SESSION_FAILED,
                f"Voice runtime inventory failed: {exc}",
                context,
                started,
                deployment_id=deployment_id,
            )
        deployed_names: dict[str, str] = {}
        if deployment_manifest is not None:
            semantic_device_ids = [
                item.host_device_id for item in plan.call_controls
            ] + [item.phone_id for item in plan.phone_assignments]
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
                    context,
                    started,
                    deployment_id=deployment_id,
                )
            deployed_names = {
                identifier: target.device_name
                for identifier, target in semantic_targets.items()
            }
            targets = semantic_targets
        else:
            inventory_by_name = {item.device_name: item for item in runtime_inventory}
            deployed_names = {
                item.host_device_id: item.host_device_name
                for item in plan.call_controls
            }
            deployed_names.update(
                {
                    item.phone_id: item.physical_device_name
                    for item in plan.phone_assignments
                }
            )
            targets = {
                item.host_device_id: inventory_by_name[item.host_device_name]
                for item in plan.call_controls
                if item.host_device_name in inventory_by_name
            }
            targets.update(
                {
                    item.phone_id: inventory_by_name[item.physical_device_name]
                    for item in plan.phone_assignments
                    if item.physical_device_name in inventory_by_name
                }
            )
        target_errors = []
        for control in plan.call_controls:
            target = targets.get(control.host_device_id)
            if target is None:
                target_errors.append(
                    f"Target {control.host_device_name} was not found."
                )
            elif target.model.casefold() != control.host_model.casefold():
                target_errors.append(
                    f"Target {control.host_device_name} model {target.model} does not match "
                    f"{control.host_model}."
                )
        for phone in plan.phone_assignments:
            target = targets.get(phone.phone_id)
            if target is None:
                target_errors.append(
                    f"Target {phone.physical_device_name} was not found."
                )
            elif target.model.casefold() != phone.model.casefold():
                target_errors.append(
                    f"Target {phone.physical_device_name} model {target.model} does not match "
                    f"{phone.model}."
                )
        if target_errors:
            return self._failure(
                plan,
                ConfigurationFailureCode.TARGET_NOT_FOUND,
                " ".join(sorted(target_errors)),
                context,
                started,
                deployment_id=deployment_id,
            )

        capabilities = capabilities or {}
        if lifecycle_observer is not None and mutation_ids:
            lifecycle_observer("VOICE_BOOTSTRAP_STARTED")
        action_results = self._apply_actions(
            plan,
            capabilities,
            deployed_names,
            mutation_ids=mutation_ids,
            retained_results=retained_results,
        )
        application_status = self._application_status(action_results)
        if (
            lifecycle_observer is not None
            and application_status is ActionExecutionStatus.APPLIED
        ):
            lifecycle_observer(
                "VOICE_BOOTSTRAP_APPLIED"
                if mutation_ids
                else "VOICE_BOOTSTRAP_RETAINED"
            )
        if complete_voice_signal is not None:
            if application_status is not ActionExecutionStatus.APPLIED:
                return self._after_application_failure(
                    plan,
                    action_results,
                    ConfigurationFailureCode.CALL_CONTROL_APPLICATION_FAILED,
                    "Voice bootstrap did not apply; deferred Voice signalling "
                    "remains closed.",
                    context,
                    started,
                    deployment_id,
                    mutation_ids,
                )
            try:
                if lifecycle_observer is not None:
                    lifecycle_observer("DEFERRED_VOICE_COMPLETION_STARTED")
                foundational_statuses = complete_voice_signal()
            except Exception as exc:
                return self._after_application_failure(
                    plan,
                    action_results,
                    ConfigurationFailureCode.APPLICATION_FAILED,
                    f"Deferred Voice signalling failed: {exc}",
                    context,
                    started,
                    deployment_id,
                    mutation_ids,
                )
            missing = self._missing_foundations(
                plan,
                foundational_statuses,
                allow_pending_voice_signal=False,
            )
            if missing:
                return self._after_application_failure(
                    plan,
                    action_results,
                    ConfigurationFailureCode.FOUNDATIONAL_CONFIGURATION_MISSING,
                    "Voice foundations remain unverified after signalling: "
                    + ", ".join(missing),
                    context,
                    started,
                    deployment_id,
                    mutation_ids,
                )
            if lifecycle_observer is not None:
                lifecycle_observer("DEFERRED_VOICE_COMPLETION_VERIFIED")
        if lifecycle_observer is not None:
            lifecycle_observer("REGISTRATION_STARTED")
        registrations = self._registrations(plan, action_results, capabilities)
        if lifecycle_observer is not None:
            lifecycle_observer("REGISTRATION_COMPLETED")
        calls = self._calls(plan, registrations, capabilities)
        phones = self._phone_outcomes(plan, action_results, registrations, calls)
        status, failure_code = self._overall(application_status, phones, calls)
        journal = journal_from_action_results(
            plan_id=plan.id,
            deployment_id=deployment_id,
            actions=list(plan.actions),
            results=[item for item in action_results if item.action_id in mutation_ids],
        )
        evidence_records = [
            evidence_from_legacy_result(
                identifier=f"evidence/{item.expectation_id}",
                subject=item.phone_id,
                claim="phone_registration",
                status=item.status,
                evidence_method=item.evidence_method,
                fresh_evidence=item.fresh_evidence,
                observed_value={
                    "extension": item.extension,
                    "direct_readback": item.direct_readback.value,
                    "addressing": item.addressing_status.value,
                    "call_control_ipv4": item.call_control_ipv4,
                    "endpoint_ipv4": item.endpoint_ipv4,
                    "endpoint_interface": item.endpoint_interface,
                },
                backend=context.evidence_backend,
                backend_version=context.evidence_backend_version,
                environment_fingerprint=context.environment_semantic_hash,
                capability_snapshot_hash=context.capability_snapshot_hash,
                limitations=[
                    text for text in (item.message, item.addressing_message) if text
                ],
            )
            for item in registrations
        ] + [
            evidence_from_legacy_result(
                identifier=f"evidence/{item.call_attempt_id or item.call_expectation_id}",
                subject=item.source_phone_id,
                claim="call_behavior",
                status=item.status,
                evidence_method=item.evidence_method,
                fresh_evidence=item.fresh_evidence,
                observed_value={
                    "connected": item.connected,
                    "destination_phone_id": item.destination_phone_id,
                    "states": [state.value for state in item.states],
                    "teardown_verified": item.teardown_verified,
                    "execution_method": item.execution_method.value,
                    "evidence_artifact_path": item.evidence_artifact_path,
                    "evidence_sha256": item.evidence_sha256,
                },
                backend=context.evidence_backend,
                backend_version=context.evidence_backend_version,
                environment_fingerprint=context.environment_semantic_hash,
                capability_snapshot_hash=context.capability_snapshot_hash,
                limitations=[item.message] if item.message else [],
            )
            for item in calls
        ]
        return VoiceApplicationResult(
            voice_plan_id=plan.id,
            voice_semantic_hash=plan.semantic_hash,
            source_topology_hash=plan.source_topology_hash,
            source_configuration_hash=plan.source_configuration_hash,
            source_service_hash=plan.source_service_hash,
            runtime_context=context,
            status=status,
            application_status=application_status,
            failure_code=failure_code,
            action_results=action_results,
            mutation_action_ids=[
                item.id for item in plan.actions if item.id in mutation_ids
            ],
            retained_action_ids=[
                item.id for item in plan.actions if item.id not in mutation_ids
            ],
            registrations=registrations,
            calls=calls,
            phones=phones,
            deployment_id=deployment_id,
            execution_journal=journal,
            dirty_state=journal.dirty_state,
            evidence_records=evidence_records,
            duration_ms=int((monotonic() - started) * 1000),
        )

    def _apply_actions(
        self,
        plan,
        capabilities,
        deployed_names,
        *,
        mutation_ids: frozenset[str],
        retained_results: dict[str, ActionApplicationResult],
    ):
        results = dict(retained_results)
        for action in plan.actions:
            if action.id not in mutation_ids:
                continue
            profile = capabilities.get(action.host_model)
            support = (
                profile.status(action.required_capability)
                if profile
                else VoiceCapabilityStatus.UNKNOWN
            )
            if support is VoiceCapabilityStatus.SUPPORTED:
                continue
            results[action.id] = ActionApplicationResult(
                action_id=action.id,
                status=ActionExecutionStatus.SKIPPED,
                failure_code=(
                    ConfigurationFailureCode.CAPABILITY_UNSUPPORTED
                    if support is VoiceCapabilityStatus.UNSUPPORTED
                    else ConfigurationFailureCode.CAPABILITY_UNKNOWN
                ),
                message=f"{action.host_model}:{action.required_capability.value} is {support.value}.",
            )
        pending = [item for item in plan.actions if item.id not in results]
        while pending:
            progress = False
            for action in list(pending):
                blocked = [
                    dependency
                    for dependency in action.depends_on
                    if dependency in results
                    and not satisfies_apply_dependency(results[dependency].status)
                ]
                if blocked:
                    results[action.id] = ActionApplicationResult(
                        action_id=action.id,
                        status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        message="Blocked by: " + ", ".join(sorted(blocked)),
                    )
                    pending.remove(action)
                    progress = True
            ready = [
                item
                for item in pending
                if all(
                    dependency in results
                    and satisfies_apply_dependency(results[dependency].status)
                    for dependency in item.depends_on
                )
            ]
            if ready:
                first = ready[0]
                batch = [
                    item
                    for item in ready
                    if item.phase == first.phase
                    and item.call_control_id == first.call_control_id
                ]
                try:
                    runtime_batch = []
                    for item in batch:
                        updates = {
                            "host_device_name": deployed_names[item.host_device_id],
                        }
                        if isinstance(item, BindPhoneToExtension):
                            updates["physical_device_name"] = deployed_names[
                                item.phone_id
                            ]
                        runtime_batch.append(item.model_copy(update=updates))
                    mutations = {
                        item.action_id: item
                        for item in self._runtime.apply_actions(runtime_batch)
                    }
                except Exception as exc:
                    mutations = {
                        item.id: RuntimeActionMutation(
                            action_id=item.id,
                            applied=False,
                            failure_code=ConfigurationFailureCode.SESSION_FAILED,
                            message=str(exc),
                        )
                        for item in batch
                    }
                batch_failures: list[str] = []
                for item in batch:
                    mutation = mutations.get(item.id)
                    applied = bool(mutation and mutation.applied)
                    result = ActionApplicationResult(
                        action_id=item.id,
                        status=(
                            self._mutation_status(mutation)
                            if mutation
                            else ActionExecutionStatus.FAILED
                        ),
                        failure_code=(
                            mutation.failure_code
                            if mutation
                            and mutation.failure_code
                            is not ConfigurationFailureCode.NONE
                            else ConfigurationFailureCode.NONE
                            if applied
                            else ConfigurationFailureCode.CALL_CONTROL_APPLICATION_FAILED
                        ),
                        message=mutation.message
                        if mutation
                        else "Runtime returned no mutation.",
                        batch_id=mutation.batch_id if mutation else "",
                        operation=item.operation,
                        disposition=(
                            mutation.disposition
                            if mutation
                            else MutationDisposition.FAILED
                        ),
                    )
                    results[item.id] = result
                    if (
                        result.failure_code is not ConfigurationFailureCode.NONE
                        or not satisfies_apply_dependency(result.status)
                    ):
                        batch_failures.append(item.id)
                    pending.remove(item)
                progress = True
                if batch_failures:
                    blocker = sorted(batch_failures)[0]
                    for item in pending:
                        results[item.id] = ActionApplicationResult(
                            action_id=item.id,
                            status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                            failure_code=(ConfigurationFailureCode.DEPENDENCY_BLOCKED),
                            message=(
                                "Voice dispatch stopped after runtime failure "
                                f"for {blocker}."
                            ),
                        )
                    pending.clear()
            if not progress:
                for item in pending:
                    results[item.id] = ActionApplicationResult(
                        action_id=item.id,
                        status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                    )
                break
        return [results[item.id] for item in plan.actions]

    @staticmethod
    def _mutation_status(mutation: RuntimeActionMutation) -> ActionExecutionStatus:
        # Especializacion propia de voz: una capacidad que el modelo no declara
        # no es un fallo de aplicacion, es algo que no se intento.
        if not mutation.applied and mutation.failure_code in {
            ConfigurationFailureCode.CAPABILITY_UNKNOWN,
            ConfigurationFailureCode.CAPABILITY_UNSUPPORTED,
        }:
            return ActionExecutionStatus.SKIPPED
        # El resto es la definicion unica del dominio: encolar no es aplicar.
        return mutation_execution_status(mutation)

    def _observe_registrations(self, expectations):
        """Observe a batch of expectations in as few episodes as it takes.

        `show ephone` is one table per call control, so a runtime that can read
        it once for the whole batch is not observing less -- it is observing the
        same rows without multiplying one bounded wait by the number of phones.
        A runtime that offers no batch entry point keeps the per-phone contract
        exactly as it was.
        """
        batch = getattr(self._runtime, "observe_registrations", None)
        if callable(batch):
            observed = list(batch(expectations))
            if len(observed) != len(expectations):
                raise RuntimeError(
                    "The voice runtime returned "
                    f"{len(observed)} observation(s) for {len(expectations)} "
                    "registration expectation(s).",
                )
            return observed
        return [self._runtime.observe_registration(item) for item in expectations]

    def _registrations(self, plan, actions, capabilities):
        action_results = {item.action_id: item for item in actions}
        controls = {item.id: item for item in plan.call_controls}
        expectations = [
            item
            for item in plan.verification_expectations
            if item.kind is VoiceVerificationKind.PHONE_REGISTRATION
        ]
        # Two passes on purpose: everything that can be settled without touching
        # the runtime is settled first, so the observation call carries exactly
        # the phones whose registration is still an open question.
        settled: dict[int, PhoneRegistrationResult] = {}
        observable: list[tuple[int, object]] = []
        for index, expectation in enumerate(expectations):
            action = action_results[expectation.action_id]
            if not satisfies_apply_dependency(action.status):
                settled[index] = PhoneRegistrationResult(
                    expectation_id=expectation.id,
                    phone_id=expectation.phone_id,
                    extension=expectation.extension,
                    status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                    failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                    message=f"Binding action {action.action_id} is not applied.",
                )
                continue
            control = controls[expectation.call_control_id]
            profile = capabilities.get(control.host_model)
            support = (
                profile.status(VoiceCapabilityDimension.PHONE_REGISTRATION)
                if profile
                else VoiceCapabilityStatus.UNKNOWN
            )
            if support is VoiceCapabilityStatus.UNOBSERVABLE:
                settled[index] = PhoneRegistrationResult(
                    expectation_id=expectation.id,
                    phone_id=expectation.phone_id,
                    extension=expectation.extension,
                    status=ActionExecutionStatus.UNOBSERVABLE,
                    direct_readback=FieldVerificationStatus.UNOBSERVABLE,
                    failure_code=ConfigurationFailureCode.PHONE_REGISTRATION_UNOBSERVABLE,
                    evidence_method="runtime_capability_matrix",
                    message="Direct phone registration is unobservable.",
                )
                continue
            if support is not VoiceCapabilityStatus.SUPPORTED:
                settled[index] = PhoneRegistrationResult(
                    expectation_id=expectation.id,
                    phone_id=expectation.phone_id,
                    extension=expectation.extension,
                    status=ActionExecutionStatus.SKIPPED,
                    failure_code=(
                        ConfigurationFailureCode.CAPABILITY_UNSUPPORTED
                        if support is VoiceCapabilityStatus.UNSUPPORTED
                        else ConfigurationFailureCode.CAPABILITY_UNKNOWN
                    ),
                    message=f"Phone registration is {support.value}.",
                )
                continue
            observable.append((index, expectation))
        if observable:
            try:
                observations = self._observe_registrations(
                    [item for _, item in observable],
                )
            except Exception as exc:
                # A batch that could not be read is not a batch of phones that
                # failed individually, but it is not evidence of anything
                # either: every phone it was going to answer stays fail-closed.
                observations = None
                for index, expectation in observable:
                    settled[index] = PhoneRegistrationResult(
                        expectation_id=expectation.id,
                        phone_id=expectation.phone_id,
                        extension=expectation.extension,
                        status=ActionExecutionStatus.FAILED,
                        failure_code=ConfigurationFailureCode.SESSION_FAILED,
                        message=str(exc),
                    )
            if observations is not None:
                for (index, expectation), observed in zip(
                    observable, observations, strict=True
                ):
                    failure = (
                        ConfigurationFailureCode.NONE
                        if observed.status is ActionExecutionStatus.VERIFIED
                        else ConfigurationFailureCode.PHONE_REGISTRATION_TIMEOUT
                    )
                    addressing, addressing_message = _addressing_claim(
                        plan.assignment_for_phone(expectation.phone_id),
                        observed,
                    )
                    settled[index] = PhoneRegistrationResult(
                        **observed.model_dump(),
                        failure_code=failure,
                        addressing_status=addressing,
                        addressing_message=addressing_message,
                    )
        return [settled[index] for index in range(len(expectations))]

    def _calls(self, plan, registrations, capabilities):
        binder = getattr(self._runtime, "bind_call_plan", None)
        if callable(binder):
            try:
                binder(plan)
            except Exception as exc:
                return [
                    CallVerificationResult(
                        call_expectation_id=expectation.id,
                        call_attempt_id="",
                        source_phone_id=expectation.source_phone_id,
                        destination_phone_id=expectation.expected_target_phone_id,
                        dialed_extension=expectation.dialed_extension,
                        expected_result=expectation.expected_result,
                        expected_target_phone_id=expectation.expected_target_phone_id,
                        status=ActionExecutionStatus.FAILED,
                        failure_code=ConfigurationFailureCode.SESSION_FAILED,
                        message=f"PhoneControl plan binding failed: {exc}",
                    )
                    for expectation in plan.call_expectations
                ]
        registration_by_phone = {item.phone_id: item for item in registrations}
        registration_by_expectation = {
            item.expectation_id: item for item in registrations
        }
        assignments = {item.phone_id: item for item in plan.phone_assignments}
        controls = {item.id: item for item in plan.call_controls}
        results = []
        for expectation in plan.call_expectations:
            prerequisite_ids = [
                item.reference_id
                for item in expectation.verification_prerequisites
                if item.kind.value in {"phone_registered", "verification_verified"}
            ] or list(expectation.depends_on)
            prerequisite_results = [
                registration_by_expectation.get(identifier)
                for identifier in prerequisite_ids
            ]
            source_registration = registration_by_phone.get(expectation.source_phone_id)
            target_registration = registration_by_phone.get(
                expectation.expected_target_phone_id
            )
            hard_block = (
                any(item is None for item in prerequisite_results)
                or any(
                    item is not None
                    and item.status
                    in {
                        ActionExecutionStatus.FAILED,
                        ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        ActionExecutionStatus.SKIPPED,
                    }
                    for item in prerequisite_results
                )
                or source_registration is None
                or source_registration.status
                in {
                    ActionExecutionStatus.FAILED,
                    ActionExecutionStatus.DEPENDENCY_BLOCKED,
                }
                or (
                    expectation.expected_target_phone_id
                    and (
                        target_registration is None
                        or target_registration.status
                        in {
                            ActionExecutionStatus.FAILED,
                            ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        }
                    )
                )
            )
            if hard_block:
                results.append(
                    CallVerificationResult(
                        call_expectation_id=expectation.id,
                        call_attempt_id="",
                        source_phone_id=expectation.source_phone_id,
                        dialed_extension=expectation.dialed_extension,
                        expected_result=expectation.expected_result,
                        expected_target_phone_id=expectation.expected_target_phone_id,
                        status=ActionExecutionStatus.DEPENDENCY_BLOCKED,
                        failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                        message="A required phone did not reach a usable registration state.",
                    )
                )
                continue
            assignment = assignments[expectation.source_phone_id]
            control = controls[assignment.call_control_id]
            profile = capabilities.get(control.host_model)
            initiation = (
                profile.status(VoiceCapabilityDimension.CALL_INITIATION)
                if profile
                else VoiceCapabilityStatus.UNKNOWN
            )
            readback = (
                profile.status(VoiceCapabilityDimension.CALL_STATE_READBACK)
                if profile
                else VoiceCapabilityStatus.UNKNOWN
            )
            qualified_phone_models = set(
                profile.call_observability_phone_models if profile else ()
            )
            source_model = assignments[expectation.source_phone_id].model
            target_model = (
                assignments[expectation.expected_target_phone_id].model
                if expectation.expected_target_phone_id
                else ""
            )
            models_covered = bool(
                source_model in qualified_phone_models
                and (not target_model or target_model in qualified_phone_models)
            )
            if (
                initiation is not VoiceCapabilityStatus.SUPPORTED
                or readback
                not in {
                    VoiceCapabilityStatus.SUPPORTED,
                    VoiceCapabilityStatus.UNOBSERVABLE,
                }
                or not models_covered
            ):
                results.append(
                    CallVerificationResult(
                        call_expectation_id=expectation.id,
                        call_attempt_id="",
                        source_phone_id=expectation.source_phone_id,
                        dialed_extension=expectation.dialed_extension,
                        expected_result=expectation.expected_result,
                        expected_target_phone_id=expectation.expected_target_phone_id,
                        status=ActionExecutionStatus.SKIPPED,
                        failure_code=ConfigurationFailureCode.CAPABILITY_UNKNOWN,
                        message=(
                            f"Call initiation/readback is {initiation.value}/{readback.value}; "
                            f"qualified phone models are {sorted(qualified_phone_models)}."
                        ),
                    )
                )
                continue
            attempt_id = f"call-{uuid4().hex}"
            started_ns = time_ns()
            try:
                observed = self._runtime.verify_call(
                    expectation, attempt_id, started_ns
                )
            except Exception as exc:
                results.append(
                    CallVerificationResult(
                        call_expectation_id=expectation.id,
                        call_attempt_id=attempt_id,
                        source_phone_id=expectation.source_phone_id,
                        dialed_extension=expectation.dialed_extension,
                        expected_result=expectation.expected_result,
                        expected_target_phone_id=expectation.expected_target_phone_id,
                        status=ActionExecutionStatus.FAILED,
                        failure_code=ConfigurationFailureCode.SESSION_FAILED,
                        message=str(exc),
                    )
                )
                continue
            fresh = bool(
                observed.fresh_evidence
                and observed.call_attempt_id == attempt_id
                and observed.observed_after_ns >= started_ns
                and observed.call_expectation_id == expectation.id
                and observed.source_phone_id == expectation.source_phone_id
                and observed.destination_phone_id
                == expectation.expected_target_phone_id
                and observed.dialed_extension == expectation.dialed_extension
            )
            behavior_matches = call_observation_matches_expected_result(
                expectation.expected_result,
                observed,
            )
            if observed.status is ActionExecutionStatus.UNOBSERVABLE:
                status = ActionExecutionStatus.UNOBSERVABLE
                failure = ConfigurationFailureCode.OBSERVABILITY_LIMITATION
            elif not fresh or not behavior_matches:
                status = ActionExecutionStatus.FAILED
                failure = ConfigurationFailureCode.CALL_SETUP_FAILED
            elif not observed.teardown_verified:
                status = ActionExecutionStatus.PARTIAL
                failure = ConfigurationFailureCode.CALL_TEARDOWN_FAILED
            else:
                status = ActionExecutionStatus.VERIFIED
                failure = ConfigurationFailureCode.NONE
            results.append(
                CallVerificationResult(
                    **observed.model_dump(exclude={"status", "fresh_evidence"}),
                    fresh_evidence=fresh,
                    status=status,
                    expected_result=expectation.expected_result,
                    expected_target_phone_id=expectation.expected_target_phone_id,
                    failure_code=failure,
                )
            )
        return results

    @staticmethod
    def _phone_outcomes(plan, actions, registrations, calls):
        action_results = {item.action_id: item for item in actions}
        registration_by_phone = {item.phone_id: item for item in registrations}
        outcomes = []
        for assignment in plan.phone_assignments:
            registration = registration_by_phone.get(assignment.phone_id)
            relevant = [
                item
                for item in calls
                if item.expected_result is CallExpectationResult.ESTABLISHED
                and (
                    item.source_phone_id == assignment.phone_id
                    or item.expected_target_phone_id == assignment.phone_id
                )
            ]
            call_status = (
                ActionExecutionStatus.VERIFIED
                if any(
                    item.status is ActionExecutionStatus.VERIFIED for item in relevant
                )
                else ActionExecutionStatus.FAILED
                if any(item.status is ActionExecutionStatus.FAILED for item in relevant)
                else ActionExecutionStatus.UNKNOWN
            )
            usability = (
                ActionExecutionStatus.VERIFIED
                if (
                    registration
                    and registration.status is ActionExecutionStatus.VERIFIED
                )
                or call_status is ActionExecutionStatus.VERIFIED
                else ActionExecutionStatus.UNKNOWN
            )
            outcomes.append(
                PhoneVoiceOutcome(
                    phone_id=assignment.phone_id,
                    extension=assignment.extension,
                    application_status=action_results[
                        assignment.binding_action_id
                    ].status,
                    registration_status=registration.status
                    if registration
                    else ActionExecutionStatus.UNKNOWN,
                    direct_registration_readback=(
                        registration.direct_readback
                        if registration
                        else FieldVerificationStatus.UNKNOWN
                    ),
                    call_behavior_status=call_status,
                    usability_status=usability,
                    addressing_status=(
                        registration.addressing_status
                        if registration
                        else ActionExecutionStatus.UNKNOWN
                    ),
                )
            )
        return outcomes

    @staticmethod
    def _missing_foundations(
        plan: VoicePlan,
        statuses: dict[str, ActionExecutionStatus],
        *,
        allow_pending_voice_signal: bool,
    ) -> list[str]:
        return sorted(
            item.source_id
            for item in plan.foundational_requirements
            if not (
                statuses.get(item.source_id)
                in _ADMISSIBLE_FOUNDATION_STATUSES.get(
                    item.kind,
                    _VERIFIED_ONLY,
                )
                or (
                    allow_pending_voice_signal
                    and item.kind == "voice_vlan"
                    and statuses.get(item.source_id) is ActionExecutionStatus.PARTIAL
                )
            )
        )

    @staticmethod
    def _mutation_scope(
        plan: VoicePlan,
        *,
        mutation_action_ids: Collection[str] | None,
        retained_action_results: Sequence[ActionApplicationResult],
    ) -> tuple[
        frozenset[str],
        dict[str, ActionApplicationResult],
        list[str],
    ]:
        """Validate an explicit Voice mutation delta and its retained facts."""
        plan_ids = {item.id for item in plan.actions}
        if mutation_action_ids is None:
            if retained_action_results:
                return (
                    frozenset(),
                    {},
                    [
                        "Retained action results require an explicit mutation "
                        "action scope."
                    ],
                )
            return frozenset(plan_ids), {}, []

        mutation_ids = frozenset(mutation_action_ids)
        retained_by_id = {
            item.action_id: item.model_copy(deep=True)
            for item in retained_action_results
        }
        errors: list[str] = []
        unknown = sorted(mutation_ids - plan_ids)
        if unknown:
            errors.append(
                "Mutation scope contains actions outside the typed Voice plan: "
                + ", ".join(unknown)
            )
        if len(retained_by_id) != len(retained_action_results):
            errors.append("Retained Voice action results contain duplicate identities.")
        expected_retained = plan_ids - mutation_ids
        missing = sorted(expected_retained - set(retained_by_id))
        extra = sorted(set(retained_by_id) - expected_retained)
        if missing:
            errors.append(
                "Mutation scope lacks retained application results for: "
                + ", ".join(missing)
            )
        if extra:
            errors.append(
                "Retained Voice application results are outside the retained "
                "scope: " + ", ".join(extra)
            )
        invalid = sorted(
            f"{identifier}:{retained_by_id[identifier].status.value}/"
            f"{retained_by_id[identifier].failure_code.value}"
            for identifier in expected_retained & set(retained_by_id)
            if not satisfies_apply_dependency(
                retained_by_id[identifier].status,
            )
            or retained_by_id[identifier].failure_code
            is not ConfigurationFailureCode.NONE
        )
        if invalid:
            errors.append(
                "Retained Voice actions were not previously applied: "
                + ", ".join(invalid)
            )
        reverse_dependencies = sorted(
            item.id
            for item in plan.actions
            if item.id in expected_retained
            and any(
                dependency in mutation_ids
                for dependency in [
                    *item.depends_on,
                    *item.apply_dependencies,
                ]
            )
        )
        if reverse_dependencies:
            errors.append(
                "Retained Voice actions depend on newly mutated actions: "
                + ", ".join(reverse_dependencies)
            )
        return mutation_ids, retained_by_id, errors

    @classmethod
    def _after_application_failure(
        cls,
        plan: VoicePlan,
        action_results: list[ActionApplicationResult],
        code: ConfigurationFailureCode,
        message: str,
        context: ConfigurationRuntimeContext,
        started: float,
        deployment_id: str,
        mutation_ids: frozenset[str],
    ) -> VoiceApplicationResult:
        journal = journal_from_action_results(
            plan_id=plan.id,
            deployment_id=deployment_id,
            actions=list(plan.actions),
            results=[item for item in action_results if item.action_id in mutation_ids],
        )
        return VoiceApplicationResult(
            voice_plan_id=plan.id,
            voice_semantic_hash=plan.semantic_hash,
            source_topology_hash=plan.source_topology_hash,
            source_configuration_hash=plan.source_configuration_hash,
            source_service_hash=plan.source_service_hash,
            runtime_context=context,
            status=ActionExecutionStatus.FAILED,
            application_status=cls._application_status(action_results),
            failure_code=code,
            action_results=action_results,
            mutation_action_ids=[
                item.id for item in plan.actions if item.id in mutation_ids
            ],
            retained_action_ids=[
                item.id for item in plan.actions if item.id not in mutation_ids
            ],
            preflight_errors=[message],
            deployment_id=deployment_id,
            execution_journal=journal,
            dirty_state=journal.dirty_state,
            duration_ms=int((monotonic() - started) * 1000),
        )

    @staticmethod
    def _application_status(results):
        if any(
            item.status is ActionExecutionStatus.FAILED
            or (
                satisfies_apply_dependency(item.status)
                and item.failure_code is not ConfigurationFailureCode.NONE
            )
            for item in results
        ):
            return ActionExecutionStatus.FAILED
        if any(not satisfies_apply_dependency(item.status) for item in results):
            return ActionExecutionStatus.PARTIAL
        return ActionExecutionStatus.APPLIED

    @staticmethod
    def _overall(application, phones, calls):
        if application is ActionExecutionStatus.FAILED:
            return (
                ActionExecutionStatus.FAILED,
                ConfigurationFailureCode.CALL_CONTROL_APPLICATION_FAILED,
            )
        if (
            calls
            and all(item.status is ActionExecutionStatus.VERIFIED for item in calls)
            and all(
                item.usability_status is ActionExecutionStatus.VERIFIED
                for item in phones
            )
        ):
            return ActionExecutionStatus.VERIFIED, ConfigurationFailureCode.NONE
        if any(item.status is ActionExecutionStatus.FAILED for item in calls):
            return (
                ActionExecutionStatus.FAILED,
                ConfigurationFailureCode.BEHAVIORAL_VERIFICATION_FAILED,
            )
        return ActionExecutionStatus.PARTIAL, ConfigurationFailureCode.NONE

    @staticmethod
    def _failure(plan, code, message, context, started, deployment_id=""):
        journal = journal_from_action_results(
            plan_id=plan.id,
            deployment_id=deployment_id,
            actions=list(plan.actions),
            results=[],
        )
        journal.mark_preflight_failure(message)
        return VoiceApplicationResult(
            voice_plan_id=plan.id,
            voice_semantic_hash=plan.semantic_hash,
            source_topology_hash=plan.source_topology_hash,
            source_configuration_hash=plan.source_configuration_hash,
            source_service_hash=plan.source_service_hash,
            runtime_context=context,
            status=ActionExecutionStatus.FAILED,
            failure_code=code,
            preflight_errors=[message],
            deployment_id=deployment_id,
            execution_journal=journal,
            dirty_state=journal.dirty_state,
            duration_ms=int((monotonic() - started) * 1000),
        )
