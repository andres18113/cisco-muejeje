"""R-ENTRY-*: the product entry point, driven through its real components.

These run the actual composition, both real applicators, the real foundation
derivation and the real record store in a temporary directory. Only the two
runtimes and the endpoint observer are injected, because those are the external
boundaries; everything between them is the production path.

The single most important assertion in the module is the negative one, repeated
for every refusal class: **no mutating runtime call happened**. A product that
refuses after touching the operator's devices has not refused.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from service_entry_fixture import (
    BACKEND_VERSION,
    DEPLOYMENT_ID,
    FINGERPRINT,
    SERVER_ADDRESS,
    EndpointObserver,
    IsolationPreflight,
    ManifestStore,
    RecordingConfigurationRuntime,
    RecordingServiceRuntime,
    deployment_manifest,
    intent_payload,
)

from packet_tracer_mcp.adapters.enterprise import apply_enterprise_services
from packet_tracer_mcp.application.ports.service_run_record import (
    RunRecordPersistenceError,
)
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    MAX_INTENT_JSON_BYTES,
    ServiceInvocationBinding,
    ServiceStageRuntimes,
    TransportSelection,
    _e5_contradiction,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointStaticAddress,
    VerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
    FieldVerificationStatus,
    RuntimeConfigurationTarget,
    VerificationResult,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DirtyState,
    DispatchFact,
    FootprintFact,
    PostconditionFact,
    ResultFact,
    TransitionFact,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
    ServiceRunStatus,
    ServiceStage,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.infrastructure.execution.endpoint_address_observer import (
    PacketTracerEndpointAddressObserver,
)
from packet_tracer_mcp.infrastructure.execution.import_isolation_preflight import (
    ImportIsolationState,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)


@dataclass
class _Harness:
    """Everything one invocation needs, with the recorded calls kept."""

    configuration: RecordingConfigurationRuntime
    services: RecordingServiceRuntime
    manifest_store: ManifestStore
    record_store: object
    preflight: IsolationPreflight
    observer: EndpointObserver
    transport: TransportSelection
    fingerprint: object = field(default_factory=lambda: FINGERPRINT)
    intent: str = ""
    deployment_id: str = DEPLOYMENT_ID
    version: str = BACKEND_VERSION
    calls: list[str] = field(default_factory=list)

    @property
    def mutating_calls(self) -> list[list[str]]:
        """Every batch either runtime was asked to dispatch."""
        return [*self.configuration.applied, *self.services.applied]

    def run(self, **overrides: object):
        """Invoke the product entry point through its real components."""
        return apply_enterprise_services(
            overrides.pop("intent_json", self.intent),
            deployment_id=overrides.pop("deployment_id", self.deployment_id),
            packet_tracer_version=overrides.pop("packet_tracer_version", self.version),
            runtimes=ServiceStageRuntimes(
                configuration=self.configuration, services=self.services
            ),
            manifest_store=self.manifest_store,
            record_store=self.record_store,
            import_preflight=self.preflight,
            environment_fingerprint=overrides.pop(
                "environment_fingerprint", self.fingerprint
            ),
            transport_selection=overrides.pop("transport_selection", self.transport),
            endpoint_observer=overrides.pop("endpoint_observer", self.observer),
            source_tree=overrides.pop(
                "source_tree", SourceTreeIdentity(sha="test-source", dirty=True)
            ),
            **overrides,
        )


def _harness(tmp_path: Path, payload: dict | None = None, **kwargs) -> _Harness:
    manifest, inventory = deployment_manifest(payload)
    return _Harness(
        configuration=RecordingConfigurationRuntime(targets=inventory),
        services=RecordingServiceRuntime(targets=inventory),
        manifest_store=ManifestStore(manifest=manifest),
        record_store=ServiceRunRecordStore(tmp_path),
        preflight=IsolationPreflight(),
        observer=EndpointObserver(address=""),
        transport=TransportSelection(channel="http"),
        intent=json.dumps(payload or intent_payload()),
        **kwargs,
    )


# -- admission: every refusal happens before any effect --------------------


def test_invalid_json_refuses_without_touching_a_runtime(tmp_path: Path):
    """R-ENTRY-01: not merely no mutation - no bridge contact at all."""
    harness = _harness(tmp_path)

    result = harness.run(intent_json="{not json")

    assert result.refusal_code is ServiceEntryRefusal.INTENT_INVALID
    assert result.status is ServiceRunStatus.REFUSED
    assert harness.mutating_calls == []
    assert harness.configuration.verified == []
    assert harness.services.verified == []
    assert harness.manifest_store.reads == []
    assert harness.preflight.calls == 0
    assert result.record_path == ""
    assert not list(tmp_path.rglob("*.json"))


def test_oversized_intent_refuses_before_manifest_or_process_reads(tmp_path: Path):
    """The MCP input budget is enforced before parsing collaborators exist."""
    harness = _harness(tmp_path)

    result = harness.run(intent_json="x" * (MAX_INTENT_JSON_BYTES + 1))

    assert result.refusal_code is ServiceEntryRefusal.INTENT_INVALID
    assert harness.manifest_store.reads == []
    assert harness.preflight.calls == 0
    assert harness.mutating_calls == []
    assert not list(tmp_path.rglob("*.json"))


def test_a_missing_manifest_refuses_with_no_record(tmp_path: Path):
    """A1 and A2 bind no identity, so there is nothing to file a record under."""
    harness = _harness(tmp_path)
    harness.manifest_store.manifest = None

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.DEPLOYMENT_MANIFEST_MISSING
    assert harness.mutating_calls == []
    assert not list(tmp_path.rglob("*.json"))


def test_an_unreadable_manifest_store_is_a_typed_refusal(tmp_path: Path):
    """A store that raises is a refusal a caller can branch on."""
    harness = _harness(tmp_path)
    harness.manifest_store.error = RunRecordPersistenceError("corrupt")

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.DEPLOYMENT_MANIFEST_UNREADABLE
    assert harness.mutating_calls == []


def test_a_version_mismatch_refuses_and_leaves_an_unbound_record(tmp_path: Path):
    """R-CAP-02: the refusal record claims no executed source or transport."""
    harness = _harness(tmp_path)

    result = harness.run(packet_tracer_version="9.9.9.9999")

    assert result.refusal_code is ServiceEntryRefusal.VERSION_MISMATCH
    assert harness.mutating_calls == []
    paths = list((tmp_path / "_admission").glob("*.json"))
    assert len(paths) == 1
    stored = ServiceRunRecordStore(tmp_path).load("", result.run_id)
    assert stored.source_tree.sha == ""
    assert stored.transport == ""


def test_a_test_process_is_refused_before_any_effect(tmp_path: Path):
    """A pytest process never establishes live isolation, by design."""
    harness = _harness(tmp_path)
    harness.preflight.state = ImportIsolationState.TEST_PROCESS

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.IMPORT_ISOLATION_REFUSED
    assert "TEST_PROCESS" in result.blocked_reason
    assert harness.mutating_calls == []


def test_a_foreign_tree_is_refused_before_any_effect(tmp_path: Path):
    """A package loaded from outside the governed tree is not this product."""
    harness = _harness(tmp_path)
    harness.preflight.state = ImportIsolationState.FOREIGN_TREE

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.IMPORT_ISOLATION_REFUSED
    assert harness.mutating_calls == []


def test_an_unavailable_transport_refuses_before_any_effect(tmp_path: Path):
    """A5 fixes one channel; no channel means no run."""
    harness = _harness(tmp_path)

    result = harness.run(
        transport_selection=TransportSelection(
            channel="", ready=False, detail="no channel"
        )
    )

    assert result.refusal_code is ServiceEntryRefusal.TRANSPORT_UNAVAILABLE
    assert harness.mutating_calls == []


def test_an_unwritable_record_store_refuses_the_run(tmp_path: Path):
    """R-ENTRY-06: without the write-ahead record, the run does not start."""

    class RefusingStore(ServiceRunRecordStore):
        def begin(self, record):
            raise RunRecordPersistenceError("read-only volume")

    harness = _harness(tmp_path)
    harness.record_store = RefusingStore(tmp_path)

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.RECORD_STORE_UNWRITABLE
    assert harness.mutating_calls == []


def test_an_admission_record_collision_preserves_the_first_run(tmp_path: Path):
    """A refusal after a colliding begin cannot seal over the first run."""
    harness = _harness(tmp_path)
    first = harness.run(run_id="shared-record", run_label="first")
    path = Path(first.record_path)
    original = path.read_bytes()
    effect_count = len(harness.mutating_calls)

    second = harness.run(run_id="shared-record", run_label="collision")

    assert second.refusal_code is ServiceEntryRefusal.RECORD_STORE_UNWRITABLE
    assert second.record_path == ""
    assert path.read_bytes() == original
    assert len(harness.mutating_calls) == effect_count


def test_a_changed_environment_fingerprint_refuses_before_any_effect(
    tmp_path: Path,
):
    """R-ENTRY-03: the CURRENT environment is validated, not a stored string."""
    from packet_tracer_mcp.domain.enterprise.models.deployment import (
        EnvironmentFingerprint,
    )

    harness = _harness(tmp_path)

    result = harness.run(
        environment_fingerprint=EnvironmentFingerprint(
            backend="packet_tracer",
            backend_version=BACKEND_VERSION,
            platform="a-different-host",
        )
    )

    assert result.refusal_code is ServiceEntryRefusal.ENVIRONMENT_FINGERPRINT_MISMATCH
    assert harness.mutating_calls == []


def test_a_dns_service_without_an_address_refuses_before_any_effect(
    tmp_path: Path,
):
    """R-NET-02: the client resolver is derived or the run refuses."""
    payload = intent_payload(dns_address="")
    harness = _harness(tmp_path, payload)

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.DNS_SERVER_ADDRESS_REQUIRED
    assert harness.mutating_calls == []


def test_two_dns_authorities_refuse_before_any_effect(tmp_path: Path):
    """Choosing one arbitrarily would configure every client wrongly."""
    payload = intent_payload(second_dns_address="198.18.160.9")
    harness = _harness(tmp_path, payload)

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.DNS_AUTHORITY_CONFLICT
    assert harness.mutating_calls == []


def test_a_conflicting_endpoint_address_refuses_with_zero_effects(tmp_path: Path):
    """R-ENTRY-09: somebody else's addressing is never overwritten silently."""
    harness = _harness(tmp_path)
    harness.observer = EndpointObserver(address="10.10.10.10")

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.EXISTING_CONFIGURATION_CONFLICT
    assert "10.10.10.10" in result.blocked_reason
    assert harness.mutating_calls == []


def test_live_native_unassigned_readback_enters_static_configuration(tmp_path: Path):
    """A10 accepts the first C31 attempt's fresh zero-address/zero-mask answer."""
    # C31 attempt 5b09a9c3, raw-acceptance.jsonl answer sequence 3.
    raw = (
        '{"found":true,"port_found":true,"interface":"FastEthernet0",'
        '"address_channel":true,"ipv4":"0.0.0.0","netmask":"0.0.0.0"}'
    )
    assert hashlib.sha256(raw.encode()).hexdigest() == (
        "4b48bbba911730a056f395f9ad02e1477d16c113d09bfc9f49934eccd4529997"
    )
    harness = _harness(tmp_path)
    harness.observer = PacketTracerEndpointAddressObserver(lambda *_: raw)

    result = harness.run()
    stored, _path, _digest = ServiceRunRecordStore(tmp_path).load_evidence(
        DEPLOYMENT_ID, result.run_id
    )

    assert (
        result.refusal_code is not ServiceEntryRefusal.EXISTING_CONFIGURATION_CONFLICT
    )
    assert stored.e5_effect_scope.conflicts == []
    assert harness.configuration.applied


def test_zero_address_with_nonzero_mask_remains_a_conflict(tmp_path: Path):
    """Only the exact observed native pair can be considered unassigned."""
    raw = (
        '{"found":true,"port_found":true,"interface":"FastEthernet0",'
        '"address_channel":true,"ipv4":"0.0.0.0",'
        '"netmask":"255.255.255.0"}'
    )
    harness = _harness(tmp_path)
    harness.observer = PacketTracerEndpointAddressObserver(lambda *_: raw)

    result = harness.run()
    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result.run_id)

    assert result.refusal_code is ServiceEntryRefusal.EXISTING_CONFIGURATION_CONFLICT
    assert stored.e5_effect_scope.conflicts
    assert harness.mutating_calls == []


@pytest.mark.parametrize(
    "raw",
    [
        '{"found":true,"port_found":true,"address_channel":true,'
        '"ipv4":"0.0.0.0","netmask":"0.0.0.0"}',
        '{"found":true,"port_found":true,"interface":"FastEthernet1",'
        '"address_channel":true,"ipv4":"0.0.0.0","netmask":"0.0.0.0"}',
        '{"found":true,"port_found":true,"interface":"FastEthernet0",'
        '"address_channel":true,"netmask":"0.0.0.0"}',
        '{"found":true,"port_found":true,"interface":"FastEthernet0",'
        '"address_channel":true,"ipv4":"0.0.0.0"}',
        '{"found":true,"port_found":true,"interface":"FastEthernet0",'
        '"address_channel":true,"ipv4":"","netmask":"255.255.255.0"}',
    ],
)
def test_incomplete_native_address_answer_refuses_before_e5(tmp_path: Path, raw: str):
    """Missing or incoherent getter fields cannot license a static setter."""
    harness = _harness(tmp_path)
    harness.observer = PacketTracerEndpointAddressObserver(lambda *_: raw)

    result = harness.run()
    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result.run_id)

    assert result.refusal_code is ServiceEntryRefusal.DRIFT_UNREADABLE
    assert stored.refusal_code is ServiceEntryRefusal.DRIFT_UNREADABLE
    assert harness.mutating_calls == []


def test_an_unreadable_endpoint_is_unknown_and_not_empty(tmp_path: Path):
    """An endpoint nobody could read is exactly the one not to write over."""
    harness = _harness(tmp_path)
    harness.observer = EndpointObserver(readable=False)

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.DRIFT_UNREADABLE
    assert harness.mutating_calls == []


def test_admission_records_the_reads_it_performed(tmp_path: Path):
    """R-ENTRY-02: the directed reads are auditable, in order."""
    harness = _harness(tmp_path)

    result = harness.run()

    steps = [item.step for item in result.admission.reads]
    assert steps[0] == "A2"
    assert "A4" in steps
    assert "A8" in steps
    assert "A10" in steps
    assert steps == sorted(steps, key=lambda item: int(item[1:]))


# -- eligibility -----------------------------------------------------------


def test_a_required_ineligible_service_refuses_the_run_before_e5(tmp_path: Path):
    """R-ENTRY-11: required means the run does not proceed without it."""
    payload = intent_payload(include_https=True, https_required=True)
    harness = _harness(tmp_path, payload)

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.SERVICE_INELIGIBLE
    assert "https" in result.blocked_reason
    assert harness.mutating_calls == []


def test_an_optional_ineligible_service_is_excluded_and_reported(tmp_path: Path):
    """The same plan, optional: excluded before E5, and still reported."""
    payload = intent_payload(include_https=True, https_required=False)
    harness = _harness(tmp_path, payload)

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.NONE
    skipped = [
        item for item in result.services if item.service_id.endswith("lab-web-tls")
    ]
    assert len(skipped) == 1
    assert skipped[0].usability_status is ActionExecutionStatus.SKIPPED
    assert any("service_ineligible" in item for item in skipped[0].limitations)
    assert any("https_fetch" in item for item in skipped[0].limitations)
    for client in result.clients:
        optional = client.results[skipped[0].service_id]
        assert optional.status is ActionExecutionStatus.SKIPPED
        assert optional.required is False
    dispatched = {item for batch in harness.services.applied for item in batch}
    assert not any("https" in item for item in dispatched)


# -- the two-client acceptance --------------------------------------------


def test_two_clients_get_separate_verified_results(tmp_path: Path):
    """R-COV-01 and R-HTTP-02: one row per client per service, not a summary."""
    harness = _harness(tmp_path)

    result = harness.run()

    assert result.stage is ServiceStage.COMPLETED
    assert result.status is ServiceRunStatus.VERIFIED
    assert len(result.clients) == 2
    for client in result.clients:
        assert set(client.results) == {
            "service/hq/lab-dns",
            "service/hq/lab-web",
        }
        for outcome in client.results.values():
            assert outcome.status is ActionExecutionStatus.VERIFIED
            assert outcome.checks
    identifiers = {item.client_device_id for item in result.clients}
    assert len(identifiers) == 2


def test_complete_e5_prerequisite_inventory_is_requested_before_it_is_frozen(
    tmp_path: Path,
):
    """The target-directed snapshot includes switch-owned closure actions."""
    harness = _harness(tmp_path)
    _manifest, inventory = deployment_manifest()
    by_name = {item.device_name: item for item in inventory}
    requested: list[tuple[str, ...]] = []

    def exact_inventory(names):
        normalized = tuple(names)
        requested.append(normalized)
        return [by_name[name] for name in normalized if name in by_name]

    result = apply_enterprise_services(
        harness.intent,
        deployment_id=harness.deployment_id,
        packet_tracer_version=harness.version,
        manifest_store=harness.manifest_store,
        import_preflight=harness.preflight,
        session_factory=lambda: ServiceInvocationBinding(
            runtimes=ServiceStageRuntimes(
                configuration=harness.configuration,
                services=harness.services,
            ),
            record_store=harness.record_store,
            environment_fingerprint=FINGERPRINT,
            transport_selection=harness.transport,
            source_tree=SourceTreeIdentity(sha="test-source", dirty=True),
            endpoint_observer=harness.observer,
            inventory_reader=exact_inventory,
        ),
    )

    assert result.status is ServiceRunStatus.VERIFIED
    assert len(requested) == 1
    assert set(requested[0]) == set(by_name)
    assert any(name.endswith("ACCESS-SW-01") for name in requested[0])


@pytest.mark.parametrize("defect", ["missing", "duplicate"])
def test_public_entry_refuses_missing_or_duplicate_prerequisite_switch(
    tmp_path: Path,
    defect: str,
):
    """Switch identity defects stop the complete governed closure pre-effect."""
    harness = _harness(tmp_path)
    _manifest, inventory = deployment_manifest()
    by_name = {item.device_name: item for item in inventory}

    def defective_inventory(names):
        rows = [by_name[name] for name in names if name in by_name]
        switch = next(
            item for item in rows if item.device_name.endswith("ACCESS-SW-01")
        )
        if defect == "missing":
            return [item for item in rows if item is not switch]
        return [*rows, switch.model_copy(deep=True)]

    result = apply_enterprise_services(
        harness.intent,
        deployment_id=harness.deployment_id,
        packet_tracer_version=harness.version,
        manifest_store=harness.manifest_store,
        import_preflight=harness.preflight,
        session_factory=lambda: ServiceInvocationBinding(
            runtimes=ServiceStageRuntimes(
                configuration=harness.configuration,
                services=harness.services,
            ),
            record_store=harness.record_store,
            environment_fingerprint=FINGERPRINT,
            transport_selection=harness.transport,
            source_tree=SourceTreeIdentity(sha="test-source", dirty=True),
            endpoint_observer=harness.observer,
            inventory_reader=defective_inventory,
        ),
    )

    assert result.refusal_code is ServiceEntryRefusal.TARGET_IDENTITY_MISMATCH
    assert harness.mutating_calls == []
    assert harness.configuration.verified == []
    assert harness.services.verified == []


def test_one_client_contradiction_does_not_promote_the_other(tmp_path: Path):
    """A per-client result means the clients are decided separately."""
    harness = _harness(tmp_path)
    manifest, _inventory = deployment_manifest()
    failing = sorted(
        item.semantic_device_id
        for item in manifest.bindings
        if "user_pc" in item.semantic_device_id
    )[0]
    harness.services.failing_clients = frozenset({failing})

    result = harness.run()

    by_client = {item.client_device_id: item for item in result.clients}
    assert by_client[failing].results["service/hq/lab-dns"].status is (
        ActionExecutionStatus.FAILED
    )
    other = next(key for key in by_client if key != failing)
    assert by_client[other].results["service/hq/lab-web"].status is (
        ActionExecutionStatus.VERIFIED
    )
    assert result.status is ServiceRunStatus.FAILED


def test_e6_uncertain_dispatch_caps_successful_client_reads_at_unknown(
    tmp_path: Path,
):
    """Typed E6 effect uncertainty is sticky at the public aggregate."""
    harness = _harness(tmp_path)
    harness.services.dispatch = DispatchFact.ACCEPTANCE_UNKNOWN
    harness.services.result = ResultFact.NOT_OBSERVED
    harness.services.postcondition = PostconditionFact.UNOBSERVED
    harness.services.transition = TransitionFact.UNOBSERVED
    harness.services.footprint = FootprintFact.PARTIAL

    result = harness.run()

    assert result.service_result is not None
    assert (
        result.service_result.failure_code is ConfigurationFailureCode.OUTCOME_UNKNOWN
    )
    assert all(
        outcome.status is ActionExecutionStatus.VERIFIED
        for client in result.clients
        for outcome in client.results.values()
        if outcome.required
    )
    assert result.status is ServiceRunStatus.UNKNOWN


def test_e6_critical_unsatisfied_state_cannot_be_promoted_by_behavior(
    tmp_path: Path,
):
    """A fresh required-state contradiction remains FAILED product-wide."""
    harness = _harness(tmp_path)
    harness.services.dispatch = DispatchFact.ACCEPTED
    harness.services.result = ResultFact.CORRELATED
    harness.services.postcondition = PostconditionFact.UNSATISFIED
    harness.services.transition = TransitionFact.UNCHANGED
    harness.services.footprint = FootprintFact.COVERED
    harness.services.attempted = True

    result = harness.run()

    assert result.service_result is not None
    assert result.service_result.failure_code is (
        ConfigurationFailureCode.POSTCONDITION_UNSATISFIED
    )
    assert result.status is ServiceRunStatus.FAILED


def test_dns_success_with_residue_only_unknown_remains_verified(tmp_path: Path):
    """Residue uncertainty is disclosed without becoming effect uncertainty."""
    harness = _harness(tmp_path)
    harness.services.dispatch = DispatchFact.ACCEPTED
    harness.services.result = ResultFact.CORRELATED
    harness.services.postcondition = PostconditionFact.SATISFIED
    harness.services.transition = TransitionFact.CHANGED
    harness.services.footprint = FootprintFact.PARTIAL
    harness.services.attempted = True

    result = harness.run()

    assert result.service_result is not None
    assert result.service_result.status.value == "verified"
    assert result.status is ServiceRunStatus.VERIFIED
    assert result.dirty_state is DirtyState.UNKNOWN
    assert any("residue_unknown" in item for item in result.limitations)


def test_legitimate_partial_e5_without_governed_contradiction_advances(
    tmp_path: Path,
):
    """Endpoint PARTIAL with a verified fresh core still permits E6."""
    harness = _harness(tmp_path)

    result = harness.run()

    assert result.configuration_result is not None
    assert result.configuration_result.status.value == "partial"
    assert harness.services.applied
    assert result.status is ServiceRunStatus.VERIFIED


def test_excluded_e5_contradiction_does_not_block_selected_services(
    tmp_path: Path,
):
    """A failed row outside the governed closure cannot contaminate S1."""
    harness = _harness(tmp_path)
    result = harness.run()
    assert result.configuration_result is not None
    governed = {
        *result.configuration_result.mutation_action_ids,
        *result.configuration_result.retained_action_ids,
    }
    unrelated = VerificationResult(
        expectation_id="verify/unrelated",
        action_id="action/unrelated",
        status=ActionExecutionStatus.FAILED,
        fresh_evidence=True,
    )
    contaminated = result.configuration_result.model_copy(
        update={
            "status": ConfigurationApplicationStatus.FAILED,
            "verification_results": [
                *result.configuration_result.verification_results,
                unrelated,
            ],
        }
    )

    assert _e5_contradiction(contaminated, governed) == ""
    assert result.status is ServiceRunStatus.VERIFIED


def test_the_client_dns_reader_gates_its_own_client_dns(tmp_path: Path):
    """SP1-04: the resolver read is required and gates only DNS queries.

    Named deltas (SP-1): recorded by Q1 M-DNS-3 at 0850de3, the reader was
    first optional; it now is a required prerequisite of the same client's
    DNS resolutions and of nothing else.
    """
    harness = _harness(tmp_path)

    result = harness.run()

    advisory = [
        row
        for client in result.clients
        for outcome in client.results.values()
        for row in outcome.checks
        if row.kind is ServiceVerificationKind.CLIENT_DNS_SERVER
    ]
    assert advisory
    for row in advisory:
        assert row.required is True
        assert row.status is ActionExecutionStatus.VERIFIED
    assert result.status is ServiceRunStatus.VERIFIED


# -- the bounded E5 scope, through the real applicator ---------------------


def test_exactly_the_closure_reaches_the_e5_runtime(tmp_path: Path):
    """R-ENTRY-09: nothing outside the closure is rendered or dispatched."""
    harness = _harness(tmp_path)

    result = harness.run()

    dispatched = {item for batch in harness.configuration.applied for item in batch}
    assert dispatched == set(result.e5_effect_scope.mutated)
    assert dispatched.isdisjoint(result.e5_effect_scope.excluded)
    assert result.e5_effect_scope.excluded
    rendered = {item.id for item in harness.configuration.rendered}
    assert rendered.isdisjoint(result.e5_effect_scope.excluded)
    rows = {item.action_id: item for item in result.configuration_result.action_results}
    for identifier in result.e5_effect_scope.excluded:
        assert rows[identifier].status is ActionExecutionStatus.SKIPPED
        assert rows[identifier].failure_code is ConfigurationFailureCode.OUT_OF_SCOPE


def test_the_derived_dns_address_reaches_the_runtime_call_arguments(
    tmp_path: Path,
):
    """R-NET-02, all the way through: intent to policy to action to call.

    The initially unset policy is the point. Nothing in the composition knows
    the client resolver until the requested DNS service supplies it, so an
    endpoint action that reaches the runtime with dns_server unset is a client
    that will never resolve anything the run then claims to have verified.
    """
    harness = _harness(tmp_path)

    harness.run()

    endpoints = [
        item
        for item in harness.configuration.rendered
        if isinstance(item, SetEndpointStaticAddress)
    ]
    assert endpoints
    assert all(item.dns_server == SERVER_ADDRESS for item in endpoints)


def test_a_second_identical_product_run_freshly_verifies_and_retains_e5(
    tmp_path: Path,
):
    """R-RET-01 is connected to the coordinator, not only to store units."""
    harness = _harness(tmp_path)
    first = harness.run(run_id="run-first")
    first_batches = [list(batch) for batch in harness.configuration.applied]
    first_reads = len(harness.observer.reads)
    harness.observer.addresses = {
        action.device_name: action.ipv4
        for action in harness.configuration.rendered
        if isinstance(action, SetEndpointStaticAddress)
    }

    second = harness.run(run_id="run-second")

    assert first.status is ServiceRunStatus.VERIFIED
    assert second.status is ServiceRunStatus.VERIFIED
    assert second.e5_effect_scope.retained
    assert second.e5_effect_scope.mutated == []
    assert harness.configuration.applied == first_batches
    assert len(harness.observer.reads) > first_reads
    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, "run-second")
    assert stored.e5_effect_scope == second.e5_effect_scope


def test_a_newer_uncertain_product_run_blocks_automatic_replay(tmp_path: Path):
    """An uncertain attempt cannot be hidden by an older reusable success."""
    harness = _harness(tmp_path)
    harness.run(run_id="run-success")
    harness.configuration.raise_after_dispatch = True
    uncertain = harness.run(run_id="run-uncertain")
    calls_after_uncertain = len(harness.configuration.applied)
    harness.configuration.raise_after_dispatch = False

    blocked = harness.run(run_id="run-blocked")

    assert uncertain.e5_effect_uncertain is True
    assert blocked.refusal_code is ServiceEntryRefusal.RETAINED_RESULT_INVALID
    assert len(harness.configuration.applied) == calls_after_uncertain


def test_a_routed_client_is_refused_rather_than_routed_for(tmp_path: Path):
    """R-NET-01: same-subnet is what this slice supports, and it says so."""
    payload = intent_payload()
    payload["sites"][0]["endpoints"][1]["segment_role"] = "servers"
    harness = _harness(tmp_path, payload)

    result = harness.run()

    assert result.refusal_code in {
        ServiceEntryRefusal.SERVICE_PATH_UNSUPPORTED,
        ServiceEntryRefusal.COMPOSITION_FAILED,
    }
    assert harness.mutating_calls == []


def test_an_unobservable_required_extension_version_is_distinct(
    tmp_path: Path,
):
    """A stored extension version is not copied into the current observation."""
    harness = _harness(tmp_path)
    manifest = harness.manifest_store.manifest
    harness.manifest_store.manifest = manifest.model_copy(
        update={
            "environment_fingerprint": manifest.environment_fingerprint.model_copy(
                update={"extension_version": "control-center-5"}
            )
        }
    )

    result = harness.run()

    assert result.refusal_code is (ServiceEntryRefusal.RUNTIME_PROVENANCE_UNAVAILABLE)
    assert harness.mutating_calls == []


def test_an_unobservable_source_tree_refuses_before_session_effects(
    tmp_path: Path,
):
    """An attempted execution needs an observed source SHA."""
    harness = _harness(tmp_path)

    result = harness.run(source_tree=SourceTreeIdentity())

    assert result.refusal_code is ServiceEntryRefusal.SOURCE_TREE_UNAVAILABLE
    assert harness.mutating_calls == []


def test_a_dhcp_selected_client_is_refused_before_e5(tmp_path: Path):
    """S1 supports static clients only; DHCP is a later slice."""
    payload = intent_payload()
    payload["sites"][0]["endpoints"][0]["addressing_preference"] = "dhcp"
    harness = _harness(tmp_path, payload)

    result = harness.run()

    assert result.refusal_code in {
        ServiceEntryRefusal.SERVICE_PATH_UNSUPPORTED,
        ServiceEntryRefusal.COMPOSITION_FAILED,
    }
    assert harness.mutating_calls == []


@pytest.mark.parametrize("unrelated_count", [2, 20, 200, 1000])
def test_large_unrelated_inventory_does_not_expand_the_service_effect_scope(
    tmp_path: Path,
    unrelated_count: int,
):
    """Synthetic inventory scale proves bounded noninterference, not LIVE size."""
    harness = _harness(tmp_path)
    unrelated = [
        RuntimeConfigurationTarget(
            device_name=f"UNRELATED-{index:04d}",
            model="PC-PT",
            interfaces=["FastEthernet0"],
        )
        for index in range(unrelated_count)
    ]
    harness.configuration.targets.extend(unrelated)
    harness.services.targets.extend(unrelated)

    result = harness.run()

    dispatched = {item for batch in harness.configuration.applied for item in batch}
    assert result.status is ServiceRunStatus.VERIFIED
    assert dispatched == set(result.e5_effect_scope.mutated)
    assert len(dispatched) == 7
    rendered = {item.device_name for item in harness.configuration.rendered}
    assert not any(name.startswith("UNRELATED-") for name in rendered)


# -- containment -----------------------------------------------------------


def test_an_e5_runtime_that_raises_after_dispatch_stops_before_e6(
    tmp_path: Path,
):
    """R-RET-02 and D-9 containment.

    The channel dropped after the request was sent, so whether the mutation
    happened is unknown. That is not a clean run and not a failed one, and it
    is certainly not a state to dispatch E6 effects on top of.
    """
    harness = _harness(tmp_path)
    harness.configuration.raise_after_dispatch = True

    result = harness.run()

    assert result.e5_effect_uncertain is True
    assert result.status is ServiceRunStatus.UNKNOWN
    assert result.dirty_state is DirtyState.UNKNOWN
    assert harness.services.applied == []
    assert any("e5_effect_uncertain" in item for item in result.limitations)


def test_required_e5_contradiction_stops_e6_and_survives_round_trip(
    tmp_path: Path,
):
    """A fresh switch contradiction is distinct from endpoint core PARTIAL."""

    class ContradictingSwitchRuntime(RecordingConfigurationRuntime):
        def verify(self, expectations):
            observed = super().verify(expectations)
            for index, expectation in enumerate(expectations):
                if expectation.kind is VerificationKind.VLAN:
                    observed[index] = observed[index].model_copy(
                        update={
                            "status": ActionExecutionStatus.FAILED,
                            "fields": {"vlan": FieldVerificationStatus.FAILED},
                            "message": "fresh switch VLAN contradiction",
                        }
                    )
                    break
            return observed

    harness = _harness(tmp_path)
    harness.configuration = ContradictingSwitchRuntime(
        targets=list(harness.configuration.targets)
    )

    result = harness.run(run_id="run-e5-contradiction")

    assert result.refusal_code.value == "e5_contradiction"
    assert result.status is not ServiceRunStatus.VERIFIED
    assert result.e5_effect_uncertain is False
    assert result.configuration_result is not None
    failed = [
        item
        for item in result.configuration_result.verification_results
        if item.status is ActionExecutionStatus.FAILED
    ]
    assert failed
    assert all(item.fresh_evidence for item in failed)
    assert result.service_result is None
    assert harness.services.applied == []
    assert len(result.clients) == 2
    assert all(
        check.status is ActionExecutionStatus.SKIPPED and check.cause == "not_executed"
        for client in result.clients
        for outcome in client.results.values()
        for check in outcome.checks
    )
    assert all(
        "run_refused:e5_contradiction" in outcome.limitations
        for client in result.clients
        for outcome in client.results.values()
    )
    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result.run_id)
    assert stored.configuration_result is not None
    assert any(
        item.status is ActionExecutionStatus.FAILED
        and item.message == "fresh switch VLAN contradiction"
        for item in stored.configuration_result.verification_results
    )
    assert stored.service_result is None


def test_a_store_failure_after_the_first_effect_dispatches_nothing_more(
    tmp_path: Path,
):
    """R-ENTRY-06, asserted on the calls rather than on the response text.

    The response saying `persist_error` proves the run noticed. What has to be
    proven is that nothing else was dispatched afterwards, while there was
    still work available to dispatch.
    """

    class FailAfterFirstAdvance(ServiceRunRecordStore):
        def __init__(self, base):
            super().__init__(base)
            self.advances = 0

        def advance(self, record):
            self.advances += 1
            if self.advances > 1:
                raise RunRecordPersistenceError("volume went read-only")
            return super().advance(record)

    harness = _harness(tmp_path)
    harness.record_store = FailAfterFirstAdvance(tmp_path)

    result = harness.run()

    assert harness.configuration.applied, "E5 must have run before the failure"
    assert harness.services.applied == [], "no E6 effect may follow the failure"
    assert result.persist_error
    assert result.refusal_code is ServiceEntryRefusal.EFFECT_HALTED
    assert result.status is ServiceRunStatus.UNKNOWN
    assert result.persisted_stage is not ServiceStage.COMPLETED
    assert len(result.clients) == 2
    assert all(
        set(client.results) == {"service/hq/lab-dns", "service/hq/lab-web"}
        for client in result.clients
    )
    assert result.services
    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result.run_id)
    assert stored.clients == result.clients
    assert stored.persisted_stage is result.persisted_stage


def test_terminal_persistence_failure_preserves_the_observed_runtime_facts(
    tmp_path: Path,
):
    """The terminal write may fail without erasing the last durable stage."""

    class FailCompletion(ServiceRunRecordStore):
        def complete(self, record):
            raise RunRecordPersistenceError("terminal volume failure")

    harness = _harness(tmp_path)
    harness.record_store = FailCompletion(tmp_path)

    result = harness.run()

    assert result.configuration_result is not None
    assert result.service_result is not None
    assert result.persist_error
    assert result.status is ServiceRunStatus.UNKNOWN
    assert "persist_error:complete" in result.limitations
    durable = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result.run_id)
    assert durable.service_result is not None
    assert durable.persisted_stage is ServiceStage.RELEASE


def test_primary_effect_uncertainty_survives_a_secondary_completion_failure(
    tmp_path: Path,
):
    """Persistence failure is secondary; it cannot rename the primary fact."""

    class FailCompletion(ServiceRunRecordStore):
        def complete(self, record):
            raise RunRecordPersistenceError("terminal volume failure")

    harness = _harness(tmp_path)
    harness.record_store = FailCompletion(tmp_path)
    harness.configuration.raise_after_dispatch = True

    result = harness.run()

    assert result.refusal_code is ServiceEntryRefusal.E5_EFFECT_UNCERTAIN
    assert result.e5_effect_uncertain is True
    assert result.status is ServiceRunStatus.UNKNOWN
    assert result.persist_error
    assert "persist_error:complete" in result.limitations


# -- evidence --------------------------------------------------------------


def test_the_response_and_the_record_agree_and_survive_json(tmp_path: Path):
    """R-QUAL-04: the record is the durable form of the same facts."""
    harness = _harness(tmp_path)

    result = harness.run()

    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result.run_id)
    assert stored.status is result.status
    assert stored.e5_effect_scope.mutated == result.e5_effect_scope.mutated
    assert [item.client_device_id for item in stored.clients] == [
        item.client_device_id for item in result.clients
    ]
    assert stored.configuration_result is not None
    assert stored.service_result is not None
    assert stored.capability_snapshot.catalog_hash
    assert stored.source_tree.sha == "test-source"
    assert stored.source_tree.dirty is True
    round_trip = json.loads(result.model_dump_json())
    assert round_trip["run_id"] == result.run_id


def test_capability_provenance_is_disclosed_in_every_response(tmp_path: Path):
    """RD-8: documentary DNS/HTTP and scoped native evidence stay distinct."""
    harness = _harness(tmp_path)

    result = harness.run()

    assert "provenance:documentary_baseline" in result.limitations
    levels = result.capability_snapshot.provenance_by_key
    assert levels["Server-PT:dns"] == "documentary_baseline"
    assert levels["Server-PT:http"] == "documentary_baseline"
    assert levels["Server-PT:dhcp_native_default_binding"] == "recorded_run"


def test_an_unresolved_client_release_stays_visible(tmp_path: Path):
    """No topology cleanup never meant skipping the owned-client release."""
    harness = _harness(tmp_path)
    harness.services.release_outcome = "client_still_registered"
    harness.services.release_cause = "release_failed"

    result = harness.run()

    assert result.releases
    assert any(item.outcome == "client_still_registered" for item in result.releases)
    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result.run_id)
    assert stored.releases


def test_a_successful_s0_release_is_first_class(tmp_path: Path):
    """The real `observed.released` field survives response and storage."""
    harness = _harness(tmp_path)
    harness.services.release_outcome = "released"

    result = harness.run()

    assert result.releases
    assert all(item.outcome == "released" for item in result.releases)
    stored = ServiceRunRecordStore(tmp_path).load(DEPLOYMENT_ID, result.run_id)
    assert stored.releases == result.releases


def test_no_secret_or_script_reaches_the_public_response(tmp_path: Path):
    """R-ENTRY-05: bounded typed diagnostics, in every encoded form."""
    sentinel = "S3CR3T-SENTINEL-VALUE"
    harness = _harness(tmp_path)
    harness.manifest_store.error = RuntimeError(f"token={sentinel}")

    result = harness.run()

    rendered = result.model_dump_json()
    assert sentinel not in rendered
    assert json.dumps(sentinel)[1:-1] not in rendered
    assert sentinel.replace("-", "%2D") not in rendered


def test_the_record_is_written_before_the_first_effect(tmp_path: Path):
    """The write-ahead ordering, observed rather than assumed."""
    order: list[str] = []

    class OrderedStore(ServiceRunRecordStore):
        def begin(self, record):
            order.append("record.begin")
            return super().begin(record)

    class OrderedRuntime(RecordingConfigurationRuntime):
        def apply_actions(self, actions):
            order.append("e5.apply")
            return super().apply_actions(actions)

    _topology, inventory = deployment_manifest()
    harness = _harness(tmp_path)
    harness.record_store = OrderedStore(tmp_path)
    harness.configuration = OrderedRuntime(targets=inventory)

    harness.run()

    assert order[0] == "record.begin"
    assert "e5.apply" in order


@pytest.mark.parametrize(
    "refusal",
    [
        ServiceEntryRefusal.INTENT_INVALID,
        ServiceEntryRefusal.DEPLOYMENT_MANIFEST_MISSING,
        ServiceEntryRefusal.VERSION_MISMATCH,
        ServiceEntryRefusal.IMPORT_ISOLATION_REFUSED,
        ServiceEntryRefusal.TRANSPORT_UNAVAILABLE,
        ServiceEntryRefusal.EXISTING_CONFIGURATION_CONFLICT,
    ],
)
def test_every_refusal_code_is_typed_and_distinct(refusal):
    """A refusal a caller cannot branch on is a message, not a contract."""
    assert refusal is not ServiceEntryRefusal.NONE
    assert refusal.value == refusal.value.lower()


def test_the_product_path_contains_no_destructive_vendor_call():
    """R-ENTRY-07: the product removes nothing of the operator.

    A corpus check rather than a behavioural one, because the guarantee is
    about what CANNOT be reached: a destructive call that is never written
    cannot be dispatched by any branch. The owned-client release lives in the
    S0 runtime and is unaffected; what may not appear here is the removal of a
    device, a pool, a user or a message.
    """
    from packet_tracer_mcp.adapters import enterprise, service_session
    from packet_tracer_mcp.adapters.mcp import service_tools
    from packet_tracer_mcp.application.use_cases import (
        apply_enterprise_services as entry,
    )

    corpus = "\n".join(
        Path(module.__file__).read_text(encoding="utf-8")
        for module in (service_tools, service_session, enterprise, entry)
    )
    for forbidden in (
        "removeDevice",
        "removePool",
        "deleteUser",
        "deleteMailAt",
        "removeLink",
    ):
        assert forbidden not in corpus, forbidden
