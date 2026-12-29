"""Observable ordering at the public service admission boundaries."""

from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.enterprise import apply_enterprise_services
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    ServiceInvocationBinding,
    ServiceStageRuntimes,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEffectClosure,
    ServiceEntryRefusal,
    ServiceRunStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)
from tests.service_entry_fixture import FINGERPRINT
from tests.test_apply_enterprise_services import _harness


@pytest.mark.parametrize(
    ("stop", "code", "expected"),
    [
        ("parse", ServiceEntryRefusal.INTENT_INVALID, ""),
        ("manifest", ServiceEntryRefusal.DEPLOYMENT_MANIFEST_UNREADABLE, "manifest"),
        ("version", ServiceEntryRefusal.VERSION_MISMATCH, "manifest early"),
        ("session", ServiceEntryRefusal.TRANSPORT_UNAVAILABLE, "manifest session"),
        (
            "catalog",
            ServiceEntryRefusal.SERVICE_INELIGIBLE,
            "manifest session begin catalog",
        ),
        (
            "closure",
            ServiceEntryRefusal.EFFECT_SCOPE_NOT_ADMITTED,
            "manifest session begin catalog inventory retained closure",
        ),
    ],
)
def test_late_collaborators_are_never_acquired_after_a_refusal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stop: str,
    code: ServiceEntryRefusal,
    expected: str,
) -> None:
    """A factory failure must not open a different session or dispatch any batch."""
    harness = _harness(tmp_path)
    events: list[str] = []
    store = harness.record_store
    assert isinstance(store, ServiceRunRecordStore)
    begin, retained = store.begin, store.retained_result_for

    def manifest():
        events.append("manifest")
        if stop == "manifest":
            raise OSError("unavailable")
        return harness.manifest_store

    def early():
        events.append("early")
        raise OSError("unavailable")

    def start(record):
        events.append("begin")
        return begin(record)

    def read_prior(*args, **kwargs):
        events.append("retained")
        return retained(*args, **kwargs)

    def catalog(version):
        events.append("catalog")
        return {} if stop == "catalog" else packet_tracer_service_capabilities(version)

    def inventory(names):
        events.append("inventory")
        return harness.configuration.inventory()

    def refuse(closure):
        events.append("closure")
        raise ValueError("unadmitted")

    def session():
        events.append("session")
        if stop == "session":
            raise RuntimeError("offline")
        return ServiceInvocationBinding(
            runtimes=ServiceStageRuntimes(harness.configuration, harness.services),
            record_store=store,
            environment_fingerprint=FINGERPRINT,
            transport_selection=harness.transport,
            source_tree=SourceTreeIdentity(sha="test-source"),
            inventory_reader=inventory,
            endpoint_observer=harness.observer,
            effect_admission=refuse,
        )

    monkeypatch.setattr(store, "begin", start)
    monkeypatch.setattr(store, "retained_result_for", read_prior)
    result = apply_enterprise_services(
        "{" if stop == "parse" else harness.intent,
        deployment_id=harness.deployment_id,
        packet_tracer_version="foreign" if stop == "version" else harness.version,
        import_preflight=harness.preflight,
        manifest_store_factory=manifest,
        record_store_factory=early,
        session_factory=session,
        capability_catalog=catalog,
    )

    assert result.refusal_code is code
    assert events == expected.split()
    assert harness.preflight.calls == int("session" in events)
    assert harness.mutating_calls == []
    if stop == "version":
        assert result.persist_error
        assert result.limitations == ["persist_error:early_refusal"]
    if stop == "closure":
        assert result.blocked_reason.startswith("effect_admission_failed:")
        assert result.admission.reads[-1].outcome == "refused"


def test_once_admitted_effects_match_both_runtimes_and_the_journal(
    tmp_path: Path,
) -> None:
    """Tie the single authority decision to the work actually sent and persisted."""
    harness = _harness(tmp_path)
    decisions: list[ServiceEffectClosure] = []

    def admit(closure: ServiceEffectClosure) -> str:
        assert harness.mutating_calls == []
        decisions.append(closure)
        return ""

    result = harness.run(effect_admission=admit)

    assert result.status is ServiceRunStatus.VERIFIED
    (closure,) = decisions
    assert [item.step for item in result.admission.reads] == [
        "A2",
        "A4",
        "A8",
        "A8",
        "A10",
        "A10",
        "A10",
        "A11",
    ]
    assert isinstance(harness.record_store, ServiceRunRecordStore)
    record = harness.record_store.load(harness.deployment_id, result.run_id)
    assert record.manifest_hash == closure.manifest_hash
    assert record.configuration_semantic_hash == closure.configuration_semantic_hash
    assert record.service_semantic_hash == closure.service_semantic_hash
    assert record.environment_fingerprint_hash == closure.environment_fingerprint_hash
    assert record.capability_snapshot == result.capability_snapshot
    configured = [item for batch in harness.configuration.applied for item in batch]
    serviced = [item for batch in harness.services.applied for item in batch]
    assert sorted(configured) == closure.mutated
    assert (
        configured == record.e5_effect_scope.mutated == result.e5_effect_scope.mutated
    )
    assert record.selected_service_ids == closure.selected_service_ids
    assert serviced == [action.action_id for action in closure.service_actions]
    assert serviced == record.selected_action_ids
