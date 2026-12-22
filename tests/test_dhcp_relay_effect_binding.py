"""Test scoped relay admission at the configuration effect boundary."""

from __future__ import annotations

from dataclasses import replace

import pytest
from test_configuration_application import FakeConfigurationRuntime

from packet_tracer_mcp.adapters.cli.sp2_mixed_qualification import (
    sp2_mixed_product_contract,
)
from packet_tracer_mcp.application.use_cases.apply_configuration import (
    ConfigurationApplicator,
)
from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from packet_tracer_mcp.domain.enterprise.models.capabilities import (
    CapabilityStatus,
    DeviceCapabilities,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureDhcpRelay,
    VerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionApplicationResult,
    ActionExecutionStatus,
    ConfigurationRuntimeContext,
    DhcpRelayObservation,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    EnvironmentFingerprint,
    build_deployment_manifest,
    deployment_manifest_semantic_hash,
    runtime_target_fingerprint,
)
from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
)
from packet_tracer_mcp.domain.enterprise.services.configuration_compiler import (
    configuration_plan_semantic_hash,
)
from packet_tracer_mcp.domain.enterprise.services.dhcp_cohort_policy import (
    derive_dhcp_cohort_scope,
)
from packet_tracer_mcp.domain.enterprise.services.dhcp_relay_effects import (
    bind_dhcp_relay_effects,
)
from packet_tracer_mcp.domain.enterprise.services.service_compiler import (
    service_plan_semantic_hash,
)

BUILD = "9.0.1.0858"


class _RelayRuntime(FakeConfigurationRuntime):
    def observe_dhcp_relay(self, _name, _interface):
        return DhcpRelayObservation(
            addresses=(), matching_interface=True, fresh_evidence=True
        )


@pytest.fixture
def compiled(request):
    """Build the real plans and substitute the runtime inventory and provenance."""
    contract = sp2_mixed_product_contract(
        BUILD, "relay-effect-binding", capacity=getattr(request, "param", False)
    )
    configuration = contract.configuration_plan
    services = contract.service_plan
    server_id = next(
        item.host_device_id
        for item in services.actions
        if isinstance(item, ConfigureServerDhcpPool)
    )
    scope = derive_dhcp_cohort_scope(configuration, services, server_id)
    environment = EnvironmentFingerprint(backend_version=BUILD, bridge_transport="file")
    runtime = _RelayRuntime(contract.topology)
    for target in runtime.targets:
        target.runtime_identifier = f"fixture:{target.device_name}"
        target.runtime_identifier_stable = True
    manifest = build_deployment_manifest(
        contract.topology,
        runtime.targets,
        fingerprint=environment,
        deployment_id="offline-relay-binding",
    )
    return contract, server_id, scope, manifest, runtime


def _bind(compiled, **overrides):
    contract, server_id, scope, manifest, _runtime = compiled
    inputs = {
        "configuration": contract.configuration_plan,
        "services": contract.service_plan,
        "server_id": server_id,
        "expected_scope": scope,
        "manifest": manifest,
        "packet_tracer_version": BUILD,
    }
    return bind_dhcp_relay_effects(**(inputs | overrides))


def _apply(compiled, **overrides):
    contract, _server_id, _scope, manifest, runtime = compiled
    plan = overrides.pop("plan", contract.configuration_plan)
    inputs = {
        "actual_source_topology_hash": manifest.physical_topology_hash,
        "deployment_manifest": manifest,
        "runtime_context": ConfigurationRuntimeContext(
            environment_fingerprint=manifest.environment_fingerprint
        ),
        # Preserve the private fixture's other capabilities while exercising
        # the new relay seam with no device-wide permission.
        "capabilities": {
            model: profile.model_copy(
                update={"supports_dhcp_relay": CapabilityStatus.UNKNOWN}
            )
            for model, profile in contract.device_capabilities.items()
        },
    }
    return ConfigurationApplicator(runtime).apply(plan, **(inputs | overrides))


def _relays(compiled):
    return [
        action
        for action in compiled[0].configuration_plan.actions
        if isinstance(action, ConfigureDhcpRelay)
    ]


@pytest.mark.parametrize("compiled", [False, True], indirect=True)
def test_bound_pair_is_applied_and_read_back_with_default_relay_unknown(compiled):
    """The scoped pair passes the usual E5 effect and verification path."""
    runtime = compiled[-1]
    relay_ids = {item.id for item in _relays(compiled)}
    binding = _bind(compiled)
    assert binding.service_plan_hash == compiled[0].service_plan.semantic_hash
    result = _apply(compiled, dhcp_relay_binding=binding)
    assert result.preflight_errors == []
    assert {
        item.id
        for batch in runtime.action_batches
        for item in batch
        if isinstance(item, ConfigureDhcpRelay)
    } == relay_ids
    expectations = compiled[0].configuration_plan.verification_expectations
    assert {
        item.action_id
        for item in expectations
        if item.kind is VerificationKind.DHCP_RELAY
        and any(item.id in batch for batch in runtime.verify_calls)
    } == relay_ids


@pytest.mark.parametrize("compiled", [False, True], indirect=True)
def test_default_catalog_still_refuses_both_fixtures(compiled):
    """Offline test inputs confer no permission on public composition."""
    contract, _, _, manifest, _ = compiled
    result = compose_enterprise_reference(
        EnterpriseIntent.model_validate_json(contract.intent_json),
        packet_tracer_version=BUILD,
        deployment_manifest=manifest,
        services=True,
    )
    assert any(
        "requires an explicit effective-pool binding" in issue
        for issue in result.issues
    )
    assert any(
        "requires a recorded relay named-pool binding" in issue
        for issue in result.issues
    )


def test_composite_fingerprint_resolves_only_the_original_target(compiled):
    """Use the composite identity supplied by the Packet Tracer inventory."""
    contract, _, _, manifest, runtime = compiled
    for target in runtime.targets:
        target.runtime_identifier = ""
        target.runtime_identifier_stable = False
        target.runtime_fingerprint = runtime_target_fingerprint(
            target.device_name, target.model, target.interfaces
        )
    manifest = build_deployment_manifest(
        contract.topology, runtime.targets, fingerprint=manifest.environment_fingerprint
    )
    options = {
        "deployment_manifest": manifest,
        "dhcp_relay_binding": _bind(compiled, manifest=manifest),
    }
    name = manifest.binding_for(_relays(compiled)[0].device_id).deployed_name
    target = next(item for item in runtime.targets if item.device_name == name)
    fingerprint = target.runtime_fingerprint
    target.runtime_fingerprint = "replacement"
    assert _apply(compiled, **options).preflight_errors
    assert runtime.apply_calls == []

    target.runtime_fingerprint = fingerprint
    assert _apply(compiled, **options).preflight_errors == []
    assert runtime.apply_calls


def test_absent_binding_or_explicit_model_denial_refuses(compiled):
    """Unbound UNKNOWN and explicit UNSUPPORTED cannot reach dispatch."""
    assert _apply(compiled).preflight_errors
    denied = {
        model: DeviceCapabilities(
            model=model,
            category="router",
            supports_dhcp_relay=CapabilityStatus.UNSUPPORTED,
        )
        for model in ("1941", "2911")
    }
    capabilities = compiled[0].device_capabilities | denied
    result = _apply(
        compiled, dhcp_relay_binding=_bind(compiled), capabilities=capabilities
    )
    assert any(
        "supports_dhcp_relay is unsupported" in error
        for error in result.preflight_errors
    )
    assert compiled[-1].apply_calls == []


def test_missing_baseline_reader_blocks_only_the_scoped_path(compiled, monkeypatch):
    """An older runtime can still apply a plan under its existing model profile."""
    contract, _, _, _, runtime = compiled
    monkeypatch.setattr(runtime, "observe_dhcp_relay", None)
    result = _apply(compiled, dhcp_relay_binding=_bind(compiled))
    assert result.preflight_errors == [
        "Scoped DHCP relay baseline reader is unavailable."
    ]
    assert runtime.apply_calls == []
    result = _apply(compiled, capabilities=contract.device_capabilities)
    assert not result.preflight_errors
    assert runtime.apply_calls


def test_absent_retained_relay_blocks_the_bound_batch(compiled):
    """An earlier retained result cannot supersede a newly observed absence."""
    plan = compiled[0].configuration_plan
    first, _second = _relays(compiled)
    retained = {first.id, *first.depends_on, *first.apply_dependencies}
    result = _apply(
        compiled,
        dhcp_relay_binding=_bind(compiled),
        mutation_action_ids={item.id for item in plan.actions} - retained,
        retained_action_results=[
            ActionApplicationResult(
                action_id=identifier, status=ActionExecutionStatus.APPLIED
            )
            for identifier in retained
        ],
    )
    assert any(
        "retained DHCP helper is now absent" in error
        for error in result.preflight_errors
    )
    assert compiled[-1].apply_calls == []


@pytest.mark.parametrize(
    "changed", ["scope", "service_plan", "manifest_port", "build", "channel"]
)
def test_preparation_refuses_unmatched_inputs(compiled, changed):
    """A reference scope covers only its complete policy, plans and environment."""
    contract, _, scope, manifest, _ = compiled
    if changed == "scope":
        arguments = {"expected_scope": replace(scope, pools=scope.pools[:-1])}
    elif changed == "service_plan":
        altered = contract.service_plan.model_copy(
            update={"id": "changed-service-plan"}
        )
        arguments = {"services": altered}
    elif changed == "manifest_port":
        altered = manifest.model_copy(deep=True)
        altered.binding_for(_relays(compiled)[0].device_id).ports.clear()
        altered.semantic_hash = deployment_manifest_semantic_hash(altered)
        arguments = {"manifest": altered}
    elif changed == "build":
        arguments = {"packet_tracer_version": "9.0.1.0999"}
    else:
        altered = manifest.model_copy(deep=True)
        altered.environment_fingerprint.bridge_transport = "http"
        altered.semantic_hash = deployment_manifest_semantic_hash(altered)
        arguments = {"manifest": altered}

    with pytest.raises(ValueError):
        _bind(compiled, **arguments)


@pytest.mark.parametrize(
    "changed",
    [
        "payload",
        "dependency",
        "plan_hash",
        "manifest_id",
        "receiver_id",
        "build",
        "channel",
        "model",
        "interface",
        "identity_quality",
    ],
)
def test_applicator_refuses_drift_before_any_mutation(compiled, changed):
    """Fresh E5 inputs must still identify the same exact effects and targets."""
    contract, _, _, manifest, runtime = compiled
    bound = _bind(compiled)
    relay = _relays(compiled)[0]
    plan = contract.configuration_plan.model_copy(deep=True)
    altered = manifest.model_copy(deep=True)
    current = altered.environment_fingerprint
    target = next(
        item
        for item in runtime.targets
        if item.device_name == altered.binding_for(relay.device_id).deployed_name
    )
    current_relay = next(item for item in plan.actions if item.id == relay.id)
    if changed == "payload":
        current_relay.server_address = "10.80.1.11"
    elif changed == "dependency":
        current_relay.gateway_action_id = ""
    elif changed == "plan_hash":
        plan.semantic_hash = "a" * 64
    elif changed == "manifest_id":
        altered.deployment_id = "different-deployment"
    elif changed == "receiver_id":
        altered.binding_for(relay.device_id).runtime_identifier = "foreign-target"
        target.runtime_identifier = "foreign-target"
    elif changed == "build":
        current.backend_version = altered.backend_version = "9.0.1.0999"
    elif changed == "channel":
        current.bridge_transport = "http"
    elif changed == "model":
        target.model = "2811"
    elif changed == "identity_quality":
        target.runtime_identifier_stable = False
    else:
        target.interfaces.clear()

    result = _apply(
        compiled,
        plan=plan,
        dhcp_relay_binding=bound,
        deployment_manifest=altered,
        runtime_context=ConfigurationRuntimeContext(environment_fingerprint=current),
    )
    assert result.preflight_errors
    assert runtime.apply_calls == []


def test_applicator_refuses_one_relay_even_when_its_gateway_is_selected(compiled):
    """A partial effect scope cannot spend the authorization of a pair."""
    plan = compiled[0].configuration_plan
    first, _second = _relays(compiled)
    selected = {first.id}
    actions = {item.id: item for item in plan.actions}
    pending = [first.id]
    while pending:
        action = actions[pending.pop()]
        dependencies = set(action.depends_on + action.apply_dependencies) - selected
        selected.update(dependencies)
        pending.extend(dependencies)

    result = _apply(
        compiled,
        dhcp_relay_binding=_bind(compiled),
        mutation_action_ids=selected,
        excluded_action_ids=actions.keys() - selected,
    )
    assert result.preflight_errors
    assert compiled[-1].apply_calls == []


@pytest.mark.parametrize("changed", ["dependency", "model", "readback", "extra_helper"])
def test_preparation_refuses_rehashed_altered_effect(compiled, changed):
    """Rehashing the plans cannot turn a changed configuration into a match."""
    contract, *_ = compiled
    plan = contract.configuration_plan
    relay = _relays(compiled)[0]
    if changed == "dependency":
        relay.apply_dependencies.clear()
    elif changed == "model":
        device = next(
            item for item in plan.devices if item.device_id == relay.device_id
        )
        device.model = "2811"
    elif changed == "readback":
        expectation = next(
            item
            for item in plan.verification_expectations
            if item.action_id == relay.id
        )
        expectation.expected["server_address"] = "10.80.1.11"
    else:
        plan.actions.append(
            relay.model_copy(
                update={"id": "extra-relay", "server_address": "10.80.1.11"}
            )
        )
    plan.semantic_hash = configuration_plan_semantic_hash(plan)
    services = contract.service_plan.model_copy(
        update={"source_configuration_hash": plan.semantic_hash}
    )
    services.semantic_hash = service_plan_semantic_hash(services)
    with pytest.raises(ValueError):
        _bind(compiled, services=services)
