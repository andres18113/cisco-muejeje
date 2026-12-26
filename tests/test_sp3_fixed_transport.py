"""Separate channel identity from service eligibility and credential admission."""

import json
from unittest.mock import Mock

import pytest
from service_entry_fixture import BACKEND_VERSION, DEPLOYMENT_ID, deployed_topology
from test_service_mail_integration import (
    SECRETS,
    _candidate_catalog,
    _mail_payload,
    _rows,
    _Run,
)
from test_service_mail_script_harness import _needs_node

from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    TransportSelection,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal as Refusal,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceRunStatus,
    ServiceStage,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind as Kind,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)
from packet_tracer_mcp.infrastructure.execution.secret_resolver import (
    EnvironmentSecretResolver,
)
from packet_tracer_mcp.infrastructure.execution.service_environment import (
    parse_service_environment,
)


def _catalog(version):
    # Only S2's candidate actions and reads are supported. Events stay unknown.
    return packet_tracer_service_capabilities(
        version, named_services=True
    ) | _candidate_catalog(version)


def _fingerprint(channel):
    return parse_service_environment(
        json.dumps(
            dict(
                found=True,
                backend_version=BACKEND_VERSION,
                runtime_mode="logical-workspace",
            )
        ),
        channel=channel,
    )


def _intent(family):
    payload = _mail_payload()
    site = payload["sites"][0]
    dns, _, smtp, pop = site["services"]
    dns["nslookup"] = True
    site["services"] = {
        "lookup": [dns],
        "mail": [smtp, pop],
        "mixed": [dns, smtp, pop],
    }[family]
    return payload


def _deploy(path, family, channel):
    run = _Run(path, _intent(family))
    topology, inventory = deployed_topology(run.payload)
    run.manifest = build_deployment_manifest(
        topology,
        inventory,
        fingerprint=_fingerprint(channel),
        deployment_id=DEPLOYMENT_ID,
    )
    return run


def _invoke(run, selected, observed, resolver):
    return run.run(
        capability_catalog=_catalog,
        environment_fingerprint=_fingerprint(observed),
        transport_selection=TransportSelection(channel=selected),
        secret_resolver=resolver,
    )


def _assert_stop(run, result, resolver, step, code):
    assert result.refusal_code is code
    assert result.status is ServiceRunStatus.REFUSED
    assert result.admission.refusals[-1].step == step
    resolver.resolve.assert_not_called()
    assert not result.e5_effect_scope.mutated and not result.e5_effect_scope.retained
    assert result.configuration_result is result.service_result is None
    stored = run.record_store.load(DEPLOYMENT_ID, result.run_id)
    assert stored.refusal_code is code and stored.transport == result.transport
    assert not stored.nonces


@pytest.mark.parametrize("family,channel", [("lookup", "file"), ("mail", "http")])
def test_the_fixed_channel_preserves_each_standalone_path(tmp_path, family, channel):
    """File lookup and candidate HTTP mail retain their separate evidence limits."""
    if family == "mail":
        _needs_node()
    run = _deploy(tmp_path, family, channel)
    resolver = Mock(wraps=EnvironmentSecretResolver(SECRETS))
    result = _invoke(run, channel, channel, resolver)
    assert result.stage is ServiceStage.COMPLETED
    assert run.configuration.applied and run.services.applied
    stored = run.record_store.load(DEPLOYMENT_ID, result.run_id)
    assert stored.transport == channel
    assert stored.environment_fingerprint_hash == _fingerprint(channel).semantic_hash
    if family == "lookup":
        assert result.status is ServiceRunStatus.VERIFIED
        rows = _rows(result, Kind.NSLOOKUP)
        assert len(rows) == 4 and all(
            r.status is ActionExecutionStatus.VERIFIED for r in rows
        )
        assert sum("verify-nslookup-negative/" in r.expectation_id for r in rows) == 2
        resolver.resolve.assert_not_called()
    else:
        assert resolver.resolve.call_count == 2
        assert len(run.engine.state["sends"]) == 2
        assert result.status is not ServiceRunStatus.VERIFIED
        rows = _rows(result, Kind.EMAIL_END_TO_END)
        assert len(rows) == 2 and all(
            r.status is not ActionExecutionStatus.VERIFIED for r in rows
        )


@pytest.mark.parametrize(
    "channel,reason",
    [
        ("file", Refusal.SECRET_TRANSPORT_UNAVAILABLE),
        ("http", Refusal.SERVICE_PATH_UNSUPPORTED),
    ],
)
def test_no_admissible_channel_for_combined_lookup_and_mail(tmp_path, channel, reason):
    """Both families individually qualify, so the selected route must stop the run."""
    run = _deploy(tmp_path, "mixed", channel)
    resolver = Mock()
    result = _invoke(run, channel, channel, resolver)
    _assert_stop(run, result, resolver, "A9", reason)
    assert not run.configuration.applied and not run.services.applied
    assert not run.engine.scripts


@pytest.mark.parametrize(
    "family,observed,selected", [("lookup", "http", "file"), ("mail", "file", "http")]
)
def test_selection_cannot_contradict_an_observed_and_deployed_channel(
    tmp_path, family, observed, selected
):
    """A matched manifest and observation still need the same fixed selection."""
    run = _deploy(tmp_path, family, observed)
    resolver = Mock()
    result = _invoke(run, selected, observed, resolver)
    _assert_stop(run, result, resolver, "A8", Refusal.ENVIRONMENT_FINGERPRINT_MISMATCH)
    assert not run.configuration.applied and not run.services.applied
    assert not run.engine.scripts


def test_a_second_invocation_cannot_move_a_file_deployment_to_http(
    tmp_path, monkeypatch
):
    """A channel change on the same physical deployment stops before reuse or secrets."""
    run = _deploy(tmp_path, "lookup", "file")
    resolver = Mock()
    first = _invoke(run, "file", "file", resolver)
    assert first.status is ServiceRunStatus.VERIFIED
    proof = run.record_store.load_evidence(DEPLOYMENT_ID, first.run_id)

    def effects():
        return (
            len(run.configuration.applied),
            len(run.configuration.verified),
            len(run.services.applied),
            len(run.services.recording.verified),
        )

    completed = effects()
    retain = Mock(wraps=run.record_store.retained_result_for)
    monkeypatch.setattr(run.record_store, "retained_result_for", retain)
    run.payload = _intent("mail")
    second = _invoke(run, "http", "http", resolver)
    _assert_stop(run, second, resolver, "A8", Refusal.ENVIRONMENT_FINGERPRINT_MISMATCH)
    retain.assert_not_called()
    assert second.run_id != first.run_id and first.deployment_id == second.deployment_id
    assert run.record_store.load_evidence(DEPLOYMENT_ID, first.run_id) == proof
    assert completed == effects()
    assert not run.engine.scripts


def test_matching_http_fingerprint_never_promotes_unqualified_mail(tmp_path):
    """A channel match cannot replace missing capability evidence."""
    run = _deploy(tmp_path, "mail", "http")
    resolver = Mock()
    result = run.run(
        environment_fingerprint=_fingerprint("http"),
        transport_selection=TransportSelection(channel="http"),
        secret_resolver=resolver,
    )
    _assert_stop(run, result, resolver, "A9", Refusal.SERVICE_INELIGIBLE)
    assert not run.configuration.applied and not run.services.applied
    assert not run.engine.scripts
