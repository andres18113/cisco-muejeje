"""Paired qualification and the run 27 decision, without a native transmission."""

import hashlib
from dataclasses import replace
from uuid import uuid4

import pytest
from test_sp3b5_authority import BUILD, write_setup
from test_sp3b5_authority import setup_record as setup_record

from packet_tracer_mcp.adapters.cli.mail_setup_authority import (
    verify_mail_grant,
    verify_mail_setup,
)
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    _overall_status,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus as Action,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationApplicationStatus as Application,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationFailureCode as Failure,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceRunStatus as Run,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import ConfigureEmailClient

SCOPE = "sp3c-a1-28"


@pytest.mark.parametrize(
    "uncertain,service,checks,expected",
    [
        (True, Application.PARTIAL, [], Run.UNKNOWN),
        (False, None, [], Run.FAILED),
        (False, Application.FAILED, [], Run.FAILED),
        (False, Application.PARTIAL, [Action.VERIFIED] * 2, Run.PARTIAL),
        (False, Application.PARTIAL, [Action.FAILED, Action.VERIFIED], Run.FAILED),
        (False, Application.APPLIED, [], Run.PARTIAL),
        (False, Application.APPLIED, [Action.UNKNOWN] * 2, Run.UNKNOWN),
        (False, Application.APPLIED, [Action.VERIFIED, Action.UNKNOWN], Run.PARTIAL),
        (False, Application.APPLIED, [Action.VERIFIED] * 2, Run.VERIFIED),
    ],
)
def test_run_decision(setup_record, uncertain, service, checks, expected):
    """The partial service result precedes otherwise verified required checks."""
    store, _, manifest, pins = setup_record
    record = store.load(manifest.deployment_id, pins["run_id"])
    srv = record.service_result
    assert srv.failure_code is Failure.NONE
    srv.status = service
    for i, client in enumerate(record.clients):
        (outcome,) = client.results.values()
        outcome.required = i < len(checks)
        outcome.status = checks[i] if outcome.required else Action.FAILED
    assert (
        _overall_status(
            record.clients, srv if service else None, e5_effect_uncertain=uncertain
        )
        is expected
    )


@pytest.mark.parametrize(
    "fault",
    [
        "optional_client",
        "model",
        "selection",
        "optional_service",
        "failed_e5",
        "incomplete_e5",
        "catalog_build",
        "plan",
        "residual",
        "footprint",
        "disabled",
        "missing_snapshot",
        "e5_context",
        "run_status",
        "service_status",
        "missing_e5_read",
        "pc_read",
        "optional_check",
        "false_observation",
    ],
)
def test_inconsistent_record_never_authorizes(setup_record, monkeypatch, fault):
    """Reject each contradictory fact even with a matching outer digest."""
    store, fixture, manifest, params = setup_record
    record, path, digest = store.load_evidence(manifest.deployment_id, params["run_id"])
    srv = record.service_result
    client = record.clients[0]
    (result,) = client.results.values()
    smtp = next(x for x in record.services if x.service_type.value == "smtp")
    account = next(
        a for a in srv.action_results if a.cause.endswith("account_credential")
    )
    direct = next(v for v in srv.verification_results if "enabled" in v.observed)
    cfg = record.configuration_result
    if fault == "optional_client":
        result.required = False
    elif fault == "model":
        client.model = "Server-PT"
    elif fault == "selection":
        smtp.selected_clients.clear()
    elif fault == "optional_service":
        smtp.required = False
    elif fault == "failed_e5":
        cfg.status = Application.FAILED
    elif fault == "incomplete_e5":
        record.foundational_statuses.popitem()
    elif fault == "catalog_build":
        record.capability_snapshot.packet_tracer_version = "other"
    elif fault == "plan":
        srv.service_plan_id = "other"
    elif fault == "residual":
        account.residual_change = True
    elif fault == "footprint":
        account.footprint = type(account.footprint).COVERED
    elif fault == "disabled":
        direct.observed["enabled"] = False
    elif fault == "missing_snapshot":
        account.received_mutation = None
    elif fault == "e5_context":
        cfg.runtime_context.backend_version = "other"
    elif fault == "run_status":
        record.status = Run.VERIFIED
    elif fault == "service_status":
        srv.status = Application.VERIFIED
    elif fault == "missing_e5_read":
        cfg.verification_results.clear()
    elif fault == "pc_read":
        result.checks[0].fresh_evidence = False
    elif fault == "optional_check":
        result.checks[0].required = False
    elif fault == "false_observation":
        direct.observed["enabled"] = 1
    else:
        pytest.fail(fault)
    parsed = type(record).model_validate_json(record.model_dump_json())
    monkeypatch.setattr(store, "load_evidence", lambda *_: (parsed, path, digest))
    assert not verify_mail_setup(store, fixture, manifest, **params)


def test_private_a1_domain_and_grant(tmp_path_factory):
    """Pin the measured domain transformation and both account digests."""
    old = sp3a_fixture(1, BUILD, SCOPE)
    gui = sp3a_fixture(1, BUILD, SCOPE, private_a1=True)
    assert gui.domain == "xlebafnmimikb.com"
    assert old.domain == "sp3a-a1-b4105dc8c8a1.lab.example"
    assert (
        gui.configuration_plan == old.configuration_plan
        and gui.topology == old.topology
    )
    assert gui.secret_refs == old.secret_refs
    assert gui.service_plan.semantic_hash != old.service_plan.semantic_hash
    store, _, manifest, pins = write_setup(tmp_path_factory, gui, SCOPE)
    assert verify_mail_setup(store, gui, manifest, **pins)
    for other in (
        old,
        replace(gui, domain="other.com"),
        replace(gui, secret_refs=gui.secret_refs[::-1]),
    ):
        assert not verify_mail_setup(store, other, manifest, **pins)
    sender, recipient = [
        a for a in gui.service_plan.actions if isinstance(a, ConfigureEmailClient)
    ]
    request = MailRequest(
        manifest.deployment_id,
        pins["run_id"],
        str(uuid4()),
        sender.host_device_id,
        recipient.host_device_id,
        "dispatch_and_observe",
    )
    grant = AccountGrant(
        request,
        "a" * 64,
        "b" * 64,
        pins["record_sha256"],
        manifest.semantic_hash,
        sender.host_device_name,
        "msg/" + "f" * 32,
        hashlib.sha256(sender.mail_id.encode()).hexdigest(),
        hashlib.sha256(recipient.mail_id.encode()).hexdigest(),
    )

    def verify(candidate):
        return verify_mail_grant(
            candidate,
            store,
            gui,
            manifest,
            source_sha=pins["source_sha"],
            source_tree=pins["source_tree"],
            session_digest=grant.session,
        )

    assert verify(grant)
    for key in ("sender_account", "recipient_account", "session", "manifest", "record"):
        assert not verify(replace(grant, **{key: "e" * 64}))
    assert not verify(
        replace(grant, request=replace(request, recipient_device_id="other"))
    )


@pytest.mark.parametrize(
    "episode,scope",
    [
        (1, "sp3b6c-a1-01"),
        (1, "sp3-discovery-27"),
        (1, "sp3c-a1-28x"),
        (2, SCOPE),
        (3, SCOPE),
    ],
)
def test_restrict_private_fixture(episode, scope):
    """Keep previous experiments and routed fixtures outside this profile."""
    with pytest.raises(ValueError):
        sp3a_fixture(episode, BUILD, scope, private_a1=True)


@pytest.mark.parametrize(
    "fault",
    [
        "failed_action",
        "ip",
        "mask",
        "device",
        "interface",
        "expectation",
        "account_transition",
        "credential_limits",
        "run_limits",
        "foreign_field",
        "claim",
        "method",
        "extra_effect",
        "journal_deployment",
        "journal_plan",
        "missing_effect",
        "client_limits",
        "wrong_action",
    ],
)
def test_setup_matches_the_plan_and_the_journals(setup_record, monkeypatch, fault):
    """Contradict the plan, the retained observations or the ordered actions."""
    store, fixture, manifest, pins = setup_record
    r, path, digest = store.load_evidence(manifest.deployment_id, pins["run_id"])
    cfg, srv = r.configuration_result, r.service_result
    read = next(
        v for v in cfg.verification_results if v.action_id in r.foundational_statuses
    )
    details = read.convergence.details
    row = next(a for a in cfg.action_results if a.action_id == read.action_id)
    account = next(
        a for a in srv.action_results if a.cause.endswith("account_credential")
    )
    journal = srv.execution_journal
    first = srv.verification_results[0]
    if fault == "failed_action":
        row.status, row.failure_code = Action.FAILED, Failure.APPLICATION_FAILED
    elif fault == "ip":
        details["last_observation"]["ipv4"] = "203.0.113.9"
    elif fault == "mask":
        details["last_observation"]["netmask"] = "255.0.255.0"
    elif fault == "device":
        details["device_name"] = "other"
    elif fault == "interface":
        details["interface"] = details["last_observation"]["interface"] = "other"
    elif fault == "expectation":
        read.expectation_id = "foreign"
    elif fault == "account_transition":
        account.transition = account.received_mutation.transition = type(
            account.transition
        ).UNCHANGED
    elif fault == "credential_limits":
        for v in srv.verification_results:
            v.limitations.clear()
    elif fault == "run_limits":
        r.limitations.clear()
    elif fault == "foreign_field":
        first.observed["domain"] = "other.com"
    elif fault == "claim":
        first.claim_level = "authenticated"
    elif fault == "method":
        first.evidence_method = "foreign"
    elif fault == "extra_effect":
        journal.entries.append(
            journal.entries[-1].model_copy(
                update={"ordinal": len(journal.entries) + 1, "action_id": "send"}
            )
        )
    elif fault == "journal_deployment":
        cfg.execution_journal.deployment_id = "foreign"
    elif fault == "journal_plan":
        journal.plan_id = "foreign"
    elif fault == "missing_effect":
        journal.entries.pop()
    elif fault == "wrong_action":
        journal.entries[0].action_id = "other"
    elif fault == "client_limits":
        (client,) = r.clients[0].results.values()
        client.checks[0].limitations.clear()
    else:
        pytest.fail(fault)
    parsed = type(r).model_validate_json(r.model_dump_json())
    monkeypatch.setattr(store, "load_evidence", lambda *_: (parsed, path, digest))
    assert not verify_mail_setup(store, fixture, manifest, **pins)


def test_no_legacy_profile_in_private_namespace(tmp_path_factory):
    """A fully consistent old plan still cannot authorize this UI operation."""
    old = sp3a_fixture(1, BUILD, SCOPE)
    store, _, manifest, pins = write_setup(tmp_path_factory, old, SCOPE)
    assert not verify_mail_setup(store, old, manifest, **pins)
