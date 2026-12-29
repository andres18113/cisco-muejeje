"""Distinguish missing service evidence from records for other operations."""

import pytest
from sp2_mixed_fixture import (
    NATIVE_BINDING_KEY,
    RELAY_BINDING_KEY,
    compose_mixed,
    mixed_dhcp_payload,
    mixed_records,
)

from packet_tracer_mcp.application.use_cases.compile_services import (
    compile_enterprise_services,
)
from packet_tracer_mcp.domain.enterprise.models.capabilities import CapabilityStatus
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationIssueCode,
    ConfigurationIssueSeverity,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceType,
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.services.service_capability_resolution import (
    resolve_action_capability,
    resolve_verification_capability,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)
from tests.test_apply_enterprise_services import _harness
from tests.test_enterprise_services import _fixture
from tests.test_service_dhcp_integration import _candidate_catalog, _candidate_harness


def test_an_operation_cannot_supply_a_service_profile():
    """Refuse a mismatched record with the affected service key in the issue."""
    enterprise, topology, configuration, records = _fixture()
    records["Server-PT:dns"] = records["PC-PT:dns_resolution"]
    result = compile_enterprise_services(
        enterprise, topology, configuration, capabilities=records
    )
    assert not result.is_valid and result.plan is None
    assert any(
        issue.code is ConfigurationIssueCode.CAPABILITY_UNVERIFIED
        and issue.severity is ConfigurationIssueSeverity.ERROR
        and "Server-PT:dns" in issue.message
        for issue in result.issues
    )


def test_absent_profile_still_leaves_unverified_support():
    """Keep the warning-only compilation path for missing evidence."""
    enterprise, topology, configuration, records = _fixture()
    del records["Server-PT:dns"]
    result = compile_enterprise_services(
        enterprise, topology, configuration, capabilities=records
    )
    assert result.is_valid and result.plan is not None
    assert any(
        issue.code is ConfigurationIssueCode.CAPABILITY_UNVERIFIED
        and issue.severity is ConfigurationIssueSeverity.WARNING
        and "Server-PT:dns" in issue.message
        for issue in result.issues
    )


def test_legitimate_operation_records_preserve_the_previously_compiled_plan():
    """Match the pre-change semantic hash with both service and client records."""
    enterprise, topology, configuration, records = _fixture()
    assert "PC-PT:dns_resolution" in records
    result = compile_enterprise_services(
        enterprise, topology, configuration, capabilities=records
    )
    assert result.is_valid
    assert result.semantic_hash == (
        "308a64baca53528fb5bf44bc41fb54777c71019884e6905ae5529191b75c586e"
    )


def test_product_refuses_a_misplaced_operation_before_dispatch(tmp_path):
    """Surface the composition refusal before E5 or E6 can mutate anything."""
    harness = _harness(tmp_path)
    records = packet_tracer_service_capabilities(harness.version)
    records["Server-PT:dns"] = records["PC-PT:dns_resolution"]
    result = harness.run(capability_catalog=lambda _build: records)
    assert result.status is ServiceRunStatus.REFUSED
    assert result.refusal_code is ServiceEntryRefusal.COMPOSITION_FAILED
    assert "Server-PT:dns" in result.blocked_reason
    assert not harness.mutating_calls


def test_profile_for_another_family_cannot_authorize_http(tmp_path):
    """Refuse a DNS profile even if both services have the same support levels."""
    harness = _harness(tmp_path)
    records = packet_tracer_service_capabilities(harness.version)
    records["Server-PT:http"] = records["Server-PT:dns"]
    result = harness.run(capability_catalog=lambda _build: records)
    assert result.refusal_code is ServiceEntryRefusal.COMPOSITION_FAILED
    assert "Server-PT:http" in result.blocked_reason
    assert not harness.mutating_calls


@pytest.mark.parametrize(
    "key",
    [
        "PC-PT:http_fetch",
        "Server-PT:enable_http_service",
        "Server-PT:direct_service_state",
    ],
)
@pytest.mark.parametrize("fault", ["record", "key", "model", "operation", "type"])
def test_foreign_operation_never_inherits_a_supported_profile(tmp_path, key, fault):
    """Refuse any mismatched identity component before the first E5 batch."""
    harness = _harness(tmp_path)
    records = packet_tracer_service_capabilities(harness.version)
    model, operation = key.split(":")
    foreign = records["PC-PT:dns_resolution"]
    if fault == "record":
        records[key] = foreign
    elif fault == "type":
        records[key] = records["Server-PT:http"]
    else:
        identity = {"key": key, "model": model, "operation": operation}
        identity[fault] = "foreign"
        records[key] = foreign.model_copy(update=identity)
    result = harness.run(capability_catalog=lambda _build: records)
    assert result.refusal_code is ServiceEntryRefusal.SERVICE_INELIGIBLE
    assert f"{key}=unknown" in result.blocked_reason
    assert not harness.mutating_calls


def test_an_exact_operation_overrides_the_service_profile_only_when_present():
    """The profile remains the fallback for an absent server action."""
    enterprise, topology, configuration, records = _fixture()
    plan = compile_enterprise_services(
        enterprise, topology, configuration, capabilities=records
    ).plan
    action = next(
        item for item in plan.actions if item.action_type.value == "enable_http_service"
    )
    assert resolve_action_capability(records, action).is_supported
    key = "Server-PT:enable_http_service"
    records[key] = records["PC-PT:dns_resolution"].model_copy(
        update={
            "key": key,
            "model": "Server-PT",
            "operation": "enable_http_service",
            "support": CapabilityStatus.UNSUPPORTED,
        }
    )
    result = resolve_action_capability(records, action)
    assert result.key == key and result.support is CapabilityStatus.UNSUPPORTED


@pytest.mark.parametrize(
    "kind",
    [ServiceVerificationKind.HTTPS_FETCH, ServiceVerificationKind.HTTPS_BY_HOSTNAME],
)
def test_named_https_uses_the_measured_client_operation(kind):
    """Both named checks resolve their explicit SP-4 client evidence."""
    enterprise, topology, configuration, records = _fixture()
    plan = compile_enterprise_services(
        enterprise, topology, configuration, capabilities=records
    ).plan
    service = next(s for s in plan.services if s.service_type is ServiceType.HTTP)
    fetch = next(
        v
        for v in plan.verification_expectations
        if v.kind is ServiceVerificationKind.HTTP_FETCH
    )
    measured = packet_tracer_service_capabilities(named_services=True)
    result = resolve_verification_capability(
        measured,
        fetch.model_copy(update={"kind": kind, "expected": {"verify_by_name": True}}),
        service.model_copy(update={"service_type": ServiceType.HTTPS}),
    )
    assert result.key == "PC-PT:sp4_https_client" and result.is_supported


def test_dhcp_mode_requires_its_own_client_evidence(tmp_path):
    """A client DNS operation never admits the DHCP foundation."""
    harness = _candidate_harness(tmp_path)
    records = _candidate_catalog()
    records["PC-PT:endpoint_dhcp_mode"] = records["PC-PT:dns_resolution"]
    result = harness.run(capability_catalog=lambda _build: records)
    assert result.refusal_code is ServiceEntryRefusal.SERVICE_INELIGIBLE
    assert "PC-PT:endpoint_dhcp_mode=unknown" in result.blocked_reason
    assert not harness.mutating_calls


@pytest.mark.parametrize("key", [NATIVE_BINDING_KEY, RELAY_BINDING_KEY])
def test_dhcp_pool_selection_rejects_an_unrelated_recorded_operation(key):
    """A recorded build and channel cannot authorize another binding."""
    payload, _ = mixed_dhcp_payload()
    records = mixed_records()
    records[key] = records[key].model_copy(update={"operation": "dns_resolution"})
    plans = compose_mixed(payload, records)
    assert plans.services is None
    assert plans.composition.issues
