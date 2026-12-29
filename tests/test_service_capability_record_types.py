"""Distinguish missing service profiles from records for other operations."""

from packet_tracer_mcp.application.use_cases.compile_services import (
    compile_enterprise_services,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationIssueCode,
    ConfigurationIssueSeverity,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)
from tests.test_apply_enterprise_services import _harness
from tests.test_enterprise_services import _fixture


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
