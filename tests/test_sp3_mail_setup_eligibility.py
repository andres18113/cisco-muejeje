"""Pin setup and grant membership independently of execution or replay rights."""

from dataclasses import replace
from itertools import product

import pytest
from test_sp3b5_authority import setup_record as setup_record
from test_sp3b6_integration import _approved

from packet_tracer_mcp.adapters.cli import mail_setup_authority as cli
from packet_tracer_mcp.application.use_cases import mail_setup
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ConfigurationApplicationStatus as Application,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceRunStatus as Run,
)


def test_public_writer_requires_both_partial_statuses(setup_record, monkeypatch):
    """An independently completed state-only setup remains partial on both axes."""
    store, fixture, manifest, pins = setup_record
    record, path, digest = store.load_evidence(manifest.deployment_id, pins["run_id"])
    assert (
        record.status is Run.PARTIAL
        and record.service_result.status is Application.PARTIAL
    )
    monkeypatch.setattr(store, "load_evidence", lambda *_: (record, path, digest))
    for run, service in product(Run, Application):
        record.status = run
        record.service_result.status = service
        expected = run is Run.PARTIAL and service is Application.PARTIAL
        assert cli.verify_mail_setup(store, fixture, manifest, **pins) is expected, (
            run,
            service,
        )


@pytest.mark.parametrize(
    "field,reads",
    [
        ("ok", 1),
        ("session", 0),
        ("manifest", 0),
        ("deployment_id", 0),
        ("source_shape", 0),
        ("source_tree", 1),
        ("source_sha", 1),
        ("sender_name", 1),
        ("sender_account", 1),
        ("recipient_account", 1),
        ("record", 1),
        ("configuration_run_id", 1),
        ("provider", 1),
    ],
)
def test_grant_identity_and_read_order(setup_record, monkeypatch, field, reads):
    """Do not read evidence until local pins pass or cache a previous decision."""
    store, fixture, manifest, pins = setup_record
    grant = _approved(setup_record)
    original = store.load_evidence
    observed = []

    def read(deployment, run):
        observed.append((deployment, run))
        if field == "provider":
            raise OSError("private provider details")
        return original(deployment, run)

    monkeypatch.setattr(store, "load_evidence", read)
    source = {key: pins[key] for key in ("source_sha", "source_tree")}
    if field == "source_shape":
        source["source_sha"] = "x"
    elif field in source:
        source[field] = "f" * 40
    elif field in ("deployment_id", "configuration_run_id"):
        grant = replace(grant, request=replace(grant.request, **{field: "other"}))
    elif field not in ("ok", "provider"):
        grant = replace(grant, **{field: "c" * 64})
    for count in (1, 2):
        assert cli.verify_mail_grant(
            grant, store, fixture, manifest, session_digest="a" * 64, **source
        ) is (field == "ok")
        assert observed == [
            (manifest.deployment_id, grant.request.configuration_run_id)
        ] * (reads * count)


def test_application_checks_the_same_pair_and_pinned_bytes(setup_record):
    """The application can decide membership using independent in-memory providers."""
    store, fixture, manifest, pins = setup_record
    grant = _approved(setup_record)
    record, path, digest = store.load_evidence(manifest.deployment_id, pins["run_id"])
    catalog = record.capability_snapshot.catalog_hash
    calls = []

    def rebuild(episode, scope, private_a1, pair):
        calls.append(("fixture", episode, scope, private_a1, pair))
        return fixture

    def load(deployment, run):
        calls.append(("evidence", deployment, run))
        return record, path, digest

    authority = mail_setup.MailSetupAuthority(
        rebuild=rebuild, read_setup=load, catalog_hash=lambda _: catalog
    )

    def eligible(candidate):
        return authority.verify_grant(
            candidate,
            fixture,
            manifest,
            session_digest=grant.session,
            source_sha=pins["source_sha"],
            source_tree=pins["source_tree"],
        )

    assert eligible(grant)
    assert calls == [
        ("fixture", 1, record.run_label.lower(), False, None),
        ("evidence", manifest.deployment_id, pins["run_id"]),
    ]
    sender, recipient = mail_setup.mail_clients(fixture, grant.request)
    assert mail_setup.account_binding(sender, recipient) == (
        grant.sender_name,
        grant.sender_account,
        grant.recipient_account,
    )
    swapped = replace(
        grant.request,
        sender_device_id=grant.request.recipient_device_id,
        recipient_device_id=grant.request.sender_device_id,
    )
    assert mail_setup.mail_clients(fixture, swapped) == (recipient, sender)
    assert not eligible(replace(grant, request=swapped))
    digest = "0" * 64
    assert not eligible(grant)
