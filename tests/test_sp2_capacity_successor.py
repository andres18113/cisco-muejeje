"""Offline checks for the single private capacity campaign's authority."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli import (
    server_pt_campaign_archive,
    server_pt_commissioning,
    service_qualification,
)
from packet_tracer_mcp.application.ports import sp2_capacity_campaign as contract
from packet_tracer_mcp.application.server_service_qualification import contracts
from packet_tracer_mcp.application.use_cases import sp2_capacity_successor as successor
from packet_tracer_mcp.application.use_cases.server_pt_campaign import (
    CAMPAIGNS,
    SP2_CAPACITY_CONSOLE_CAMPAIGN,
    SP2_CAPACITY_CONTINUITY_CAMPAIGN,
    SP2_CAPACITY_ENABLE_CAMPAIGN,
    SP2_CAPACITY_ENTRY_CAMPAIGN,
    SP2_CAPACITY_RECOVERY_CAMPAIGN,
    SP2_CAPACITY_SUCCESSOR_CAMPAIGN,
    source_authority_findings,
)
from packet_tracer_mcp.application.use_cases.server_pt_campaign_ledger import (
    SP2_ALLOWANCE,
    allowance_for,
    ledger_totals,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    QualificationAuthorization,
    QualificationRequest,
    QualificationStage,
    RepositoryIdentity,
    stage_definition,
)
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    CampaignCoordinationError,
    FileCampaignCoordinator,
)
from packet_tracer_mcp.infrastructure.persistence.server_pt_commissioning_store import (
    ServerPtCommissioningStore,
)
from packet_tracer_mcp.infrastructure.persistence.sp2_capacity_history import (
    PUBLIC_HISTORY,
)

_NOW = datetime(2026, 12, 12, 15, tzinfo=UTC)
_ATTEMPT = "915df2672db5ab218bc1a621cd34b13f"
_TEST_CHARTER = "b" * 64
_SOURCE = RepositoryIdentity(head="b" * 40, tree="e" * 40, clean=True)
_TEST_PIN = "a" * 64


def _opening():
    return {
        "kind": "episode_opening",
        "episode": 1,
        "source_sha": _SOURCE.head,
        "source_tree": _SOURCE.tree,
        "opened_at_utc": _NOW.isoformat(),
        "campaign_id": successor.SUCCESSOR_CAMPAIGN_ID,
        "charter_sha256": _TEST_CHARTER,
        "parent_manifest_sha256": _TEST_PIN,
        "profile_id": "SP2-CAPACITY-PRODUCT",
        "profile_version": "2",
        "build": successor.BUILD,
        "channel": "file",
        "allocated_operations": 6_000,
        "allocated_seconds": 12_000,
        "attempt_ids": [_ATTEMPT],
        "targets": list(stage_definition("SP2-CAPACITY-PRODUCT").fixture_names),
    }


#: Every capacity campaign with its CLI alias, in the order they succeeded.
_CAPACITY_CAMPAIGNS = {
    successor.SUCCESSOR_ALIAS: SP2_CAPACITY_SUCCESSOR_CAMPAIGN,
    successor.RECOVERY_ALIAS: SP2_CAPACITY_RECOVERY_CAMPAIGN,
    successor.CONTINUITY_ALIAS: SP2_CAPACITY_CONTINUITY_CAMPAIGN,
    successor.ENABLE_ALIAS: SP2_CAPACITY_ENABLE_CAMPAIGN,
    successor.CONSOLE_ALIAS: SP2_CAPACITY_CONSOLE_CAMPAIGN,
    successor.ENTRY_ALIAS: SP2_CAPACITY_ENTRY_CAMPAIGN,
}


@pytest.fixture(params=list(_CAPACITY_CAMPAIGNS))
def private_close(tmp_path, monkeypatch, request):
    """Assemble indexed CLI results and an independent final census offline."""
    alias = request.param
    charter = tmp_path / "charter.txt"
    charter.write_bytes(b"test-only private close")
    campaign = replace(
        _CAPACITY_CAMPAIGNS[alias],
        charter_sha256=hashlib.sha256(charter.read_bytes()).hexdigest(),
    )
    monkeypatch.setitem(server_pt_commissioning._CAMPAIGNS, alias, campaign)
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _TEST_PIN)
    attempt = successor.attempt_id_for(
        campaign.charter_sha256, campaign_id=campaign.campaign_id
    )
    source = {"source_sha": _SOURCE.head, "source_tree": _SOURCE.tree}
    identity = {
        "campaign_id": campaign.campaign_id,
        "charter_sha256": campaign.charter_sha256,
        "execution_purpose": campaign.purpose.value,
        **source,
    }
    store = ServerPtCommissioningStore(tmp_path, campaign.campaign_id)
    opening = _opening() | identity | {"attempt_ids": [attempt]}
    if stopped_parent := successor.stopped_parent_pin(campaign.campaign_id):
        opening["stopped_parent_manifest_sha256"] = stopped_parent
    store.save_ledger_record("episode-0001-opening", opening)
    admission = _NOW + timedelta(seconds=100)
    result = _NOW + timedelta(seconds=210)
    exit_at = _NOW + timedelta(seconds=220)
    closed = _NOW + timedelta(seconds=225)
    phase = {"episode": 1, "attempt_id": attempt, "phase": "qualification"}
    base = f"episode-0001-{attempt}-qualification"
    store.save_ledger_record(
        base + "-admission",
        phase
        | source
        | {
            "kind": "phase_admission",
            "admitted_at_utc": admission.isoformat(),
            "granted_operations": 6000,
            "granted_seconds": 10800,
            "draws_protected": False,
            "before_qualification_seconds": 100,
            "before_limit_seconds": 600,
        },
    )
    store.save_ledger_record(
        base + "-result",
        phase
        | {
            "kind": "phase_result",
            "recorded_at_utc": result.isoformat(),
            "used_operations": 300,
            "active_seconds": 105,
            "outcome": "completed",
        },
    )
    artifacts = tmp_path / "data/services/synthetic"
    artifacts.mkdir(parents=True)
    qualification = artifacts / "qualification.json"
    for label, path in (
        ("qualification-record", qualification),
        ("product-record", artifacts / "product.json"),
    ):
        path.write_bytes(b'{"fixture":true}')
        store.register_external_source(attempt, label, path)
    status = phase | {
        "campaign_id": campaign.campaign_id,
        "outcome": "completed",
        "ledger_result": "recorded",
        "stage": successor.PROFILE_ID,
        "run_id": "synthetic-capacity",
        "record_path": str(qualification),
        "operations_used": 300,
        "active_seconds": 105,
        "restoration_proven": True,
        "workspace_baseline_observed": True,
        "workspace_baseline_empty": True,
        "effects_dispatched": True,
    }
    store.save_phase_status(attempt, "qualification", status)
    store.save_archive_admission(attempt, "qualification")
    prior = Path.cwd() / PUBLIC_HISTORY / "e10/store/cc423f961af6c86f4917687541af4133"
    launch = json.loads((prior / "process-launch.json").read_bytes()) | identity
    exit_record = (
        json.loads((prior / "process-exit.json").read_bytes())
        | identity
        | {
            "observed_at_utc": exit_at.isoformat(),
        }
    )
    claim = exit_record["retirement_claim"] | {"attempt_id": attempt}
    exit_record["retirement_claim"] = claim
    store.save_process_launch(attempt, launch)
    store.save_retirement_claim_release(
        attempt,
        claim["holder"],
        {
            "campaign_id": campaign.campaign_id,
            "attempt_id": attempt,
            "claim_holder": claim["holder"],
            "released": True,
            "release_findings": [],
            "retirement_result_before_release": 0,
            "observed_at_utc": (_NOW + timedelta(seconds=221)).isoformat(),
        },
    )
    census = tmp_path / "data/services/sp2-governed" / attempt / "exit-census.json"
    census.parent.mkdir(parents=True)
    census.write_bytes(
        json.dumps(
            {
                "campaign_lock_present": False,
                "error": "",
                "pending": [],
                "processes": [],
                "attempt_id": attempt,
                "source_sha": _SOURCE.head,
                "observed_at_utc": (_NOW + timedelta(seconds=222)).isoformat(),
            }
        ).encode()
        + b"\r\n"
    )
    closing = {
        **source,
        "attempt_id": attempt,
        "stage": successor.PROFILE_ID,
        "cleanup_state": "verified_clean",
        "qualification_exit": 0,
        "retirement_exit": 0,
        "exit_disposition": "exited",
        "exit_census_path": census.relative_to(tmp_path).as_posix(),
        "exit_census_sha256": hashlib.sha256(census.read_bytes()).hexdigest(),
    }
    mailbox = tmp_path / "mailbox"
    mailbox.mkdir()
    monkeypatch.setattr(server_pt_commissioning, "_MAILBOX_DIR", lambda: mailbox)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return closed

    monkeypatch.setattr(server_pt_commissioning, "datetime", Clock)
    args = [
        "--campaign",
        alias,
        "--charter",
        str(charter),
        "--close-episode",
        "--episode",
        "1",
        "--episode-closing",
        str(tmp_path / "closing.json"),
    ]
    return store, attempt, exit_record, closing, census, args


@pytest.mark.parametrize(
    "bad_evidence",
    [
        "",
        "qualification_exit",
        "missing_census",
        "exit_mailbox",
        "census_sha",
        "phase_status",
        "phase_seal_missing",
        "current_mailbox",
        "pending_census",
        "foreign_path",
        "foreign_attempt",
        "foreign_source",
        "before_exit",
        "after_close",
        "late_close_check",
        "late_admission",
        "unsettled_qualification",
    ],
)
def test_successor_close_requires_consistent_evidence(
    tmp_path, private_close, capsys, monkeypatch, bad_evidence
):
    """Seal a complete close or record a stopped close with its actual charge."""
    store, attempt, exit_record, closing, census, args = private_close
    if bad_evidence == "qualification_exit":
        closing["qualification_exit"] = 1
    elif bad_evidence == "missing_census":
        del closing["exit_census_sha256"]
    elif bad_evidence == "exit_mailbox":
        exit_record["mailbox_after_exit"] = {
            "pending_count": None,
            "error": "unreadable",
        }
    elif bad_evidence == "census_sha":
        closing["exit_census_sha256"] = "f" * 64
    elif bad_evidence in {
        "pending_census",
        "foreign_attempt",
        "foreign_source",
        "before_exit",
        "after_close",
    }:
        census_fields = {
            "pending_census": {"pending": ["req_1"]},
            "foreign_attempt": {"attempt_id": "f" * 32},
            "foreign_source": {"source_sha": "f" * 40},
            "before_exit": {
                "observed_at_utc": (_NOW + timedelta(seconds=219)).isoformat()
            },
            "after_close": {
                "observed_at_utc": (_NOW + timedelta(seconds=226)).isoformat()
            },
        }
        census.write_bytes(
            json.dumps(
                json.loads(census.read_bytes()) | census_fields[bad_evidence]
            ).encode()
        )
        closing["exit_census_sha256"] = hashlib.sha256(census.read_bytes()).hexdigest()
    elif bad_evidence == "foreign_path":
        alternative = tmp_path / "wrong-census.json"
        alternative.write_bytes(
            b'{"campaign_lock_present":false,"error":"","pending":[],"processes":[]}'
        )
        closing["exit_census_path"] = alternative.name
        closing["exit_census_sha256"] = hashlib.sha256(
            alternative.read_bytes()
        ).hexdigest()
    elif bad_evidence == "current_mailbox":
        mailbox = tmp_path / "mailbox"
        mailbox.rmdir()
        mailbox.write_bytes(b"not a directory")
    elif bad_evidence == "phase_status":
        path = store.record_path_for(attempt, "qualification-status")
        altered = json.loads(path.read_bytes()) | {"operations_used": 301}
        for record in (
            path,
            store.record_path_for(attempt, "qualification-archive-admission"),
        ):
            record.unlink()
            record.with_suffix(".sha256").unlink()
        store.save_phase_status(attempt, "qualification", altered)
        store.save_archive_admission(attempt, "qualification")
    elif bad_evidence == "phase_seal_missing":
        seal = store.record_path_for(attempt, "qualification-archive-admission")
        seal.unlink()
        seal.with_suffix(".sha256").unlink()
    elif bad_evidence == "late_close_check":
        times = iter((_NOW + timedelta(seconds=810), _NOW + timedelta(seconds=811)))

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return next(times)

        monkeypatch.setattr(server_pt_commissioning, "datetime", Clock)
    elif bad_evidence == "late_admission":
        opening = store.ledger_path_for("episode-0001-opening")
        earlier = (_NOW - timedelta(seconds=501)).isoformat()
        opening.write_bytes(
            json.dumps(
                json.loads(opening.read_bytes()) | {"opened_at_utc": earlier}
            ).encode()
        )
        admission = store.ledger_path_for(
            f"episode-0001-{attempt}-qualification-admission"
        )
        admission.write_bytes(
            json.dumps(
                json.loads(admission.read_bytes())
                | {"before_qualification_seconds": 601}
            ).encode()
        )
    elif bad_evidence == "unsettled_qualification":
        store.ledger_path_for(f"episode-0001-{attempt}-qualification-result").unlink()
    path = store.save_process_exit(attempt, exit_record)
    store.update_current_status(
        {
            "phase": "retirement",
            "outcome": "exited",
            "attempt_id": attempt,
            "process_id": exit_record["pid"],
            "ownership_basis": exit_record["ownership_basis"],
            "exit_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    )
    store.refresh_index()
    (tmp_path / "closing.json").write_bytes(json.dumps(closing).encode())
    result = server_pt_commissioning.main(
        args, environ={"PT_MCP_GOVERNED_ROOT": str(tmp_path)}
    )
    report = json.loads(capsys.readouterr().out)
    recorded = store.ledger_records()["episode-0001-closing"]
    assert result == (1 if bad_evidence else 0)
    assert recorded["outcome"] == ("stopped" if bad_evidence else "completed")
    assert report["ledger"]["committed_operations"] == (
        6000 if bad_evidence == "unsettled_qualification" else 300
    )
    assert report["ledger"]["committed_seconds"] == {
        "late_close_check": 811,
        "late_admission": 726,
    }.get(bad_evidence, 225)
    assert store.verify_index() == ()
    expected_finding = {
        "qualification_exit": "qualification_exit_unverified",
        "phase_status": "qualification_archive_unverified",
        "phase_seal_missing": "qualification_archive_unverified",
        "exit_mailbox": "retirement_unverified",
        "current_mailbox": "closing_mailbox_unverified",
        "late_close_check": "post_lifecycle_exceeded",
        "late_admission": "pre_lifecycle_exceeded",
        "unsettled_qualification": "qualification_not_completed",
    }.get(bad_evidence, "exit_census_unverified")
    if bad_evidence:
        assert expected_finding in recorded["lifecycle"]["findings"]
    if not bad_evidence:
        assert recorded["exit_census_raw"].encode() == census.read_bytes()
        assert (
            recorded["process_exit_sha256"]
            == hashlib.sha256(path.read_bytes()).hexdigest()
        )


def test_capacity_profile_and_campaign_resources_are_independently_bounded():
    """Keep the v2 fixture and both reserves at their fixed limits."""
    profile = stage_definition(QualificationStage.SP2_CAPACITY_PRODUCT.value)
    assert successor.is_capacity_profile(profile)
    assert len(profile.selected_clients) == 54
    assert not successor.is_capacity_profile(replace(profile, profile_version="1"))
    assert not successor.is_capacity_profile(
        replace(profile, selected_clients=profile.selected_clients[:-1])
    )
    mixed = stage_definition(QualificationStage.SP2_MIXED_PRODUCT.value)
    assert not successor.is_capacity_profile(mixed)
    assert not SP2_CAPACITY_SUCCESSOR_CAMPAIGN.forced_retirement_authorized
    parent = allowance_for("SERVER-PT-SP2-GENERALIZED-DHCP-RELAY-01")
    child = allowance_for(successor.SUCCESSOR_CAMPAIGN_ID)
    assert parent is SP2_ALLOWANCE
    assert (parent.total_operations, parent.total_seconds) == (20_000, 21_600)
    assert (child.total_operations, child.total_seconds) == (7_000, 12_600)
    assert (child.protected_operations, child.protected_seconds) == (
        parent.protected_operations,
        parent.protected_seconds,
    )


def test_an_unpinned_capacity_campaign_grants_nothing(tmp_path, monkeypatch, capsys):
    """Without a reviewed charter digest no attempt exists and opening refuses."""
    campaign = replace(SP2_CAPACITY_CONTINUITY_CAMPAIGN, charter_sha256="")
    monkeypatch.setitem(
        server_pt_commissioning._CAMPAIGNS, successor.CONTINUITY_ALIAS, campaign
    )
    assert successor.attempt_id_for("", campaign_id=campaign.campaign_id) is None
    charter = tmp_path / "empty"
    charter.write_bytes(b"")
    assert (
        server_pt_commissioning.main(
            [
                "--open-episode",
                "--campaign",
                successor.CONTINUITY_ALIAS,
                "--charter",
                str(charter),
                "--episode-plan",
                str(tmp_path / "absent-plan.json"),
            ],
            environ={"PT_MCP_GOVERNED_ROOT": str(tmp_path)},
        )
        == 2
    )
    assert json.loads(capsys.readouterr().out)["outcome"] == "refused"
    assert not (tmp_path / "data").exists()


def test_every_capacity_attempt_has_its_own_identity():
    """One charter digest never yields the same attempt for two campaigns."""
    digest = "d" * 64
    attempts = {
        successor.attempt_id_for(digest, campaign_id=item.campaign_id)
        for item in _CAPACITY_CAMPAIGNS.values()
    }
    assert None not in attempts
    assert len(attempts) == len(_CAPACITY_CAMPAIGNS)


@pytest.mark.parametrize(
    ("campaign", "name"),
    [
        (SP2_CAPACITY_RECOVERY_CAMPAIGN, "Windows"),
        (SP2_CAPACITY_CONTINUITY_CAMPAIGN, "Continuity"),
        (SP2_CAPACITY_ENABLE_CAMPAIGN, "Enable"),
        (SP2_CAPACITY_CONSOLE_CAMPAIGN, "Console"),
        (SP2_CAPACITY_ENTRY_CAMPAIGN, "Entry"),
    ],
)
def test_recovery_charter_admits_clean_experimental_source_without_hosted_ci(
    campaign, name
):
    """Bind the active charter and keep exact source checks on experimental LIVE."""
    charter = (
        Path(__file__).resolve().parents[1]
        / "docs/reference/server-pt/assignments"
        / f"Prompt_SP2_Capacity_{name}_Recovery.md"
    )
    assert hashlib.sha256(charter.read_bytes()).hexdigest() == campaign.charter_sha256
    published = replace(_SOURCE, upstream_head=_SOURCE.head)
    assert source_authority_findings(campaign, published, None) == ()
    assert source_authority_findings(
        campaign, replace(published, clean=False), None
    ) == ("source_not_clean_committed",)
    # Only the fifth recovery's charter asks for a published commit.
    unpublished = replace(_SOURCE, upstream_head="0" * 40)
    assert source_authority_findings(campaign, unpublished, None) == (
        ("source_not_published",) if campaign.publication_required else ()
    )
    assert campaign.publication_required is (campaign is SP2_CAPACITY_ENTRY_CAMPAIGN)


def test_commissioning_refuses_open_and_launch_before_contact(
    tmp_path, capsys, monkeypatch
):
    """Refuse the disabled campaign at the real commissioning entry point."""
    monkeypatch.setattr(contract, "PARENT_MANIFEST_SHA256", None)
    env = {"PT_MCP_GOVERNED_ROOT": str(tmp_path)}
    for mode in ("--open-episode", "--record-launch"):
        assert (
            server_pt_commissioning.main(
                [mode, "--campaign", successor.SUCCESSOR_ALIAS, "--attempt", _ATTEMPT],
                environ=env,
            )
            == 2
        )
        assert "capacity_successor_parent_unpinned" in capsys.readouterr().out
    assert not (tmp_path / "data").exists()
    assert (
        server_pt_commissioning.main(
            ["--accept", "--campaign", successor.SUCCESSOR_ALIAS], environ=env
        )
        == 2
    )
    assert "mode_not_part_of_the_dhcp_campaign" in capsys.readouterr().out


def test_qualification_refuses_before_building_boundaries(
    tmp_path, capsys, monkeypatch
):
    """Withhold even boundary construction while E12 has no reviewed seal."""
    monkeypatch.setattr(contract, "PARENT_MANIFEST_SHA256", None)

    def no_contact(_root):
        pytest.fail("qualification composed boundaries without the parent")

    assert (
        service_qualification.main(
            [
                "--execute",
                "--campaign",
                successor.SUCCESSOR_ALIAS,
                "--stage",
                "SP2-CAPACITY-PRODUCT",
            ],
            environ={"PT_MCP_GOVERNED_ROOT": str(tmp_path)},
            boundaries_factory=no_contact,
        )
        == 2
    )
    assert "capacity_successor_parent_unpinned" in capsys.readouterr().out
    assert not (tmp_path / "data").exists()


def test_scope_denies_manual_authority_and_checks_the_exact_profile(monkeypatch):
    """Require the dedicated campaign pins along with the capacity request."""
    stage = "SP2-CAPACITY-PRODUCT"
    auth_id = SP2_CAPACITY_SUCCESSOR_CAMPAIGN.authorization_prefix + _ATTEMPT
    authorization = QualificationAuthorization(
        auth_id,
        stage,
        _SOURCE.head,
        (),
        "file",
        successor.BUILD,
        6_000,
        10_800,
        profile_id=stage,
        profile_version="2",
        tree=_SOURCE.tree,
        attempt_id=_ATTEMPT,
    )
    request = QualificationRequest(
        True, stage, _SOURCE.head, (), "file", successor.BUILD, authorization
    )
    authority = contracts.CampaignQualificationAuthority(
        successor.SUCCESSOR_CAMPAIGN_ID,
        1,
        f"episode-0001-{_ATTEMPT}-qualification-admission",
        _ATTEMPT,
        auth_id,
        _SOURCE.head,
        _SOURCE.tree,
        "test-incarnation",
        capacity_parent_manifest_sha256=_TEST_PIN,
    )
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _TEST_PIN)
    assert not authority.permits(request, _SOURCE)
    assert successor.attempt_id_for(_TEST_CHARTER) == _ATTEMPT
    monkeypatch.setitem(
        contracts.CAMPAIGNS,
        successor.SUCCESSOR_CAMPAIGN_ID,
        replace(SP2_CAPACITY_SUCCESSOR_CAMPAIGN, charter_sha256=_TEST_CHARTER),
    )
    assert authority.permits(request, _SOURCE)
    assert not replace(authority, capacity_parent_manifest_sha256=None).permits(
        request, _SOURCE
    )
    assert not authority.permits(replace(request, stage="SP2-MIXED-PRODUCT"), _SOURCE)
    assert not authority.permits(replace(request, channel="http"), _SOURCE)
    assert not authority.permits(
        replace(request, authorization=replace(authorization, max_seconds=10_799)),
        _SOURCE,
    )


def test_one_grant_is_write_ahead_and_keeps_campaign_reserve(tmp_path, monkeypatch):
    """Charge one exact grant and keep the post-qualification lifecycle window."""
    campaign = replace(SP2_CAPACITY_SUCCESSOR_CAMPAIGN, charter_sha256=_TEST_CHARTER)
    store = ServerPtCommissioningStore(tmp_path, campaign.campaign_id)
    store.save_ledger_record("episode-0001-opening", _opening())
    store.refresh_index()
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _TEST_PIN)

    class Clock(datetime):
        now_at = _NOW + timedelta(seconds=600)

        @classmethod
        def now(cls, tz=None):
            return cls.now_at

    monkeypatch.setattr(server_pt_campaign_archive, "datetime", Clock)

    def admit(*, episode=1, attempt=_ATTEMPT, phase="qualification", seconds=10_800):
        return server_pt_campaign_archive.ledger_admit(
            store, campaign, episode, attempt, phase, 6_000, seconds, source=_SOURCE
        )

    assert admit(seconds=10_799) == ("capacity_successor_grant_out_of_scope",)
    assert admit(phase="acceptance") == ("capacity_successor_grant_out_of_scope",)
    assert admit(phase="cleanup") == ("capacity_successor_grant_out_of_scope",)
    assert admit(episode=2) == ("capacity_successor_grant_out_of_scope",)
    assert admit(attempt="b" * 32) == ("capacity_successor_grant_out_of_scope",)
    Clock.now_at += timedelta(microseconds=1)
    assert admit() == ("capacity_successor_pre_lifecycle_exceeded",)
    assert len(store.ledger_records()) == 1
    Clock.now_at -= timedelta(microseconds=1)
    assert admit() == ()
    assert admit() == ("phase_already_admitted",)
    records = store.ledger_records()
    grant = records[f"episode-0001-{_ATTEMPT}-qualification-admission"]
    assert grant["draws_protected"] is False
    assert grant["before_qualification_seconds"] == grant["before_limit_seconds"] == 600
    assert (
        ledger_totals(
            records, allowance_for(campaign.campaign_id), Clock.now_at
        ).committed_operations
        == 6_000
    )
    store.save_ledger_record(
        "episode-0001-closing",
        {
            "kind": "episode_closing",
            "episode": 1,
            "closed_at_utc": Clock.now_at.isoformat(),
        },
    )
    assert admit() == ("capacity_successor_grant_out_of_scope",)


def test_derived_attempt_reservation_is_shared_across_checkouts(tmp_path, monkeypatch):
    """A new checkout cannot allocate a second usable attempt of this authority."""
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _TEST_PIN)
    attempt = successor.attempt_id_for(_TEST_CHARTER)
    first = FileCampaignCoordinator(tmp_path / "shared")
    second = FileCampaignCoordinator(tmp_path / "shared")
    claim = first.claim(attempt_id=attempt)
    assert first.release(claim) == ()
    with pytest.raises(CampaignCoordinationError, match="attempt_already_reserved"):
        second.claim(attempt_id=attempt)


def test_lifecycle_launch_has_a_separate_permanent_reservation(tmp_path):
    """A second launcher cannot benefit from a fresh checkout or final release."""
    first = FileCampaignCoordinator(tmp_path / "mailbox")
    second = FileCampaignCoordinator(tmp_path / "mailbox")

    lifecycle_claim = first.claim_lifecycle(attempt_id=_ATTEMPT)
    launch_path = first.reserve_launch(lifecycle_claim)
    assert launch_path.is_file()
    original = launch_path.read_bytes()
    assert not first.release(lifecycle_claim)
    with pytest.raises(CampaignCoordinationError, match="claim_unverified"):
        first.reserve_launch(lifecycle_claim)

    another_lifecycle_claim = second.claim_lifecycle(attempt_id=_ATTEMPT)
    with pytest.raises(CampaignCoordinationError, match="launch_already_reserved"):
        second.reserve_launch(another_lifecycle_claim)
    assert not second.release(another_lifecycle_claim)
    assert launch_path.read_bytes() == original

    qualification_claim = first.claim(attempt_id=_ATTEMPT)
    assert not first.release(qualification_claim)
    retirement_claim = second.claim_lifecycle(attempt_id=_ATTEMPT)
    with pytest.raises(CampaignCoordinationError, match="attempt_already_reserved"):
        second.reserve_launch(retirement_claim)
    assert not second.release(retirement_claim)


@pytest.mark.parametrize("alias", list(_CAPACITY_CAMPAIGNS))
def test_successor_cli_freezes_one_separate_episode(
    tmp_path, monkeypatch, capsys, alias
):
    """The opening consumes only its own ledger and rejects a second envelope."""
    campaign = _CAPACITY_CAMPAIGNS[alias]
    stopped_parent = successor.stopped_parent_pin(campaign.campaign_id)
    charter = tmp_path / "test-charter.txt"
    charter.write_bytes(b"synthetic charter for offline tests")
    digest = hashlib.sha256(charter.read_bytes()).hexdigest()
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _TEST_PIN)
    monkeypatch.setattr(
        server_pt_commissioning, "capacity_parent_refusal", lambda _: ""
    )
    stopped_parent_findings = ["stopped_parent_unverified" if stopped_parent else ""]

    def read_stopped_parent(root, campaign_id):
        assert (root, campaign_id) == (tmp_path, campaign.campaign_id)
        return stopped_parent_findings[0]

    monkeypatch.setattr(
        server_pt_commissioning, "capacity_predecessor_refusal", read_stopped_parent
    )
    monkeypatch.setattr(
        server_pt_commissioning,
        "repository_identity",
        lambda _: replace(
            _SOURCE,
            branch=server_pt_commissioning.FEATURE_BRANCH,
            upstream_head=_SOURCE.head,
        ),
    )
    monkeypatch.setitem(
        server_pt_commissioning._CAMPAIGNS,
        alias,
        replace(campaign, charter_sha256=digest),
    )
    parent = ServerPtCommissioningStore(
        tmp_path, "SERVER-PT-SP2-GENERALIZED-DHCP-RELAY-01"
    )
    closed = parent.save_ledger_record(
        "episode-0011-closing",
        {
            "kind": "episode_closing",
            "episode": 11,
            "closed_at_utc": _NOW.isoformat(),
        },
    )
    before = closed.read_bytes()
    plan = tmp_path / "plan.json"
    plan_contents = _opening() | {
        "attempt_ids": [
            successor.attempt_id_for(digest, campaign_id=campaign.campaign_id)
        ],
        "parent_manifest_sha256": "caller value",
        "stopped_parent_manifest_sha256": "caller value",
        "profile_version": "caller value",
        "question": "Check the complete private capacity fixture",
        "stop_rule": "Stop when required evidence is absent",
        "tests_run": ["offline fixture tests"],
        "permitted_effects": ["bounded qualification"],
    }
    argv = [
        "--open-episode",
        "--campaign",
        alias,
        "--charter",
        str(charter),
        "--episode-plan",
        str(plan),
    ]
    env = {"PT_MCP_GOVERNED_ROOT": str(tmp_path)}
    if stopped_parent:
        assert server_pt_commissioning.main(argv, environ=env) == 2
        assert "stopped_parent_unverified" in capsys.readouterr().out
        stopped_parent_findings[0] = ""

        plan.write_text(
            json.dumps(
                plan_contents | {"attempt_ids": [successor.attempt_id_for(digest)]}
            ),
            encoding="utf-8",
        )
        assert server_pt_commissioning.main(argv, environ=env) == 2
        assert "capacity_successor_episode_out_of_scope" in capsys.readouterr().out
    plan.write_text(
        json.dumps(plan_contents | {"allocated_seconds": 11_999}), encoding="utf-8"
    )
    assert server_pt_commissioning.main(argv, environ=env) == 2
    assert "capacity_successor_episode_out_of_scope" in capsys.readouterr().out

    plan.write_text(json.dumps(plan_contents), encoding="utf-8")
    assert server_pt_commissioning.main(argv, environ=env) == 0
    store = ServerPtCommissioningStore(tmp_path, campaign.campaign_id)
    opening = store.ledger_records()["episode-0001-opening"]
    assert (opening["profile_version"], opening["parent_manifest_sha256"]) == (
        "2",
        _TEST_PIN,
    )
    attempt = opening["attempt_ids"][0]
    assert (
        successor.bound_opening(
            store.ledger_records(), attempt, digest, campaign_id=campaign.campaign_id
        )
        == opening
    )
    if stopped_parent:
        assert opening["stopped_parent_manifest_sha256"] == stopped_parent
        assert successor.bound_opening(store.ledger_records(), attempt, digest) is None
    else:
        assert "stopped_parent_manifest_sha256" not in opening
    capsys.readouterr()
    assert server_pt_commissioning.main(argv, environ=env) == 2
    assert "capacity_successor_episode_out_of_scope" in capsys.readouterr().out
    assert closed.read_bytes() == before
    assert not parent.index_exists()


def test_original_sp2_cannot_reach_capacity_store(tmp_path, capsys):
    """Refuse capacity with the genuine parent charter before looking for a store."""
    charter = (
        "docs/reference/server-pt/assignments/Prompt_SP2_Generalized_DHCP_Relay.md"
    )
    args = [
        "--execute",
        "--campaign",
        "sp2",
        "--charter",
        charter,
        "--stage",
        "SP2-CAPACITY-PRODUCT",
        "--episode",
        "1",
        "--attempt-id",
        _ATTEMPT,
    ]
    env = {"PT_MCP_GOVERNED_ROOT": str(tmp_path)}
    assert service_qualification.main(args, environ=env) == 2
    assert (
        json.loads(capsys.readouterr().out)["reason"]
        == "stage_not_part_of_the_dhcp_campaign"
    )
    assert not (tmp_path / "data").exists()


def test_original_authority_cannot_permit_capacity():
    """An assembled legacy authority cannot bypass the CLI exclusion."""
    stage = "SP2-CAPACITY-PRODUCT"
    authorization = QualificationAuthorization(
        "parent-auth",
        stage,
        _SOURCE.head,
        (),
        "file",
        successor.BUILD,
        6000,
        10800,
        profile_id=stage,
        profile_version="2",
        tree=_SOURCE.tree,
        attempt_id=_ATTEMPT,
    )
    request = QualificationRequest(
        True,
        stage,
        _SOURCE.head,
        (),
        "file",
        successor.BUILD,
        authorization,
    )
    authority = contracts.CampaignQualificationAuthority(
        "SERVER-PT-SP2-GENERALIZED-DHCP-RELAY-01",
        1,
        f"episode-0001-{_ATTEMPT}-qualification-admission",
        _ATTEMPT,
        authorization.authorization_id,
        _SOURCE.head,
        _SOURCE.tree,
        "test-process",
    )
    assert not authority.permits(request, _SOURCE)
    assert authority.permits(replace(request, stage="SP2-MIXED-PRODUCT"), _SOURCE)


def test_late_successor_close_retains_charge_and_stops(tmp_path, monkeypatch, capsys):
    """A completed stage can miss its exit window and must still settle the ledger."""
    charter = tmp_path / "test-charter"
    charter.write_bytes(b"offline lifecycle test")
    campaign = replace(
        SP2_CAPACITY_SUCCESSOR_CAMPAIGN,
        charter_sha256=hashlib.sha256(charter.read_bytes()).hexdigest(),
    )
    monkeypatch.setitem(
        server_pt_commissioning._CAMPAIGNS, successor.SUCCESSOR_ALIAS, campaign
    )
    store = ServerPtCommissioningStore(tmp_path, campaign.campaign_id)
    store.save_ledger_record("episode-0001-opening", _opening())
    admission = _NOW + timedelta(seconds=599)
    result = admission + timedelta(seconds=100)
    closed = result + timedelta(seconds=601)
    base = f"episode-0001-{_ATTEMPT}-qualification"
    phase = {"episode": 1, "attempt_id": _ATTEMPT, "phase": "qualification"}
    store.save_ledger_record(
        base + "-admission",
        {
            **phase,
            "kind": "phase_admission",
            "admitted_at_utc": admission.isoformat(),
            "granted_operations": 6000,
            "granted_seconds": 10800,
        },
    )
    store.save_ledger_record(
        base + "-result",
        {
            **phase,
            "kind": "phase_result",
            "recorded_at_utc": result.isoformat(),
            "used_operations": 300,
            "active_seconds": 100,
            "outcome": "completed",
        },
    )
    store.refresh_index()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return closed

    monkeypatch.setattr(server_pt_commissioning, "datetime", Clock)
    retirement_calls = []
    monkeypatch.setattr(
        server_pt_commissioning,
        "_retire",
        lambda *args: retirement_calls.append(args) or 0,
    )
    env = {"PT_MCP_GOVERNED_ROOT": str(tmp_path)}
    cli = ["--campaign", successor.SUCCESSOR_ALIAS, "--charter", str(charter)]
    assert (
        server_pt_commissioning.main(
            [*cli, "--retire", "--attempt", _ATTEMPT], environ=env
        )
        == 0
    )
    assert len(retirement_calls) == 1

    close_input = tmp_path / "close.json"
    close_input.write_text(
        json.dumps(
            {
                "outcome": "accepted",
                "cleanup_state": "verified_clean",
                "retirement_exit": 0,
            }
        ),
        encoding="utf-8",
    )
    assert (
        server_pt_commissioning.main(
            [
                *cli,
                "--close-episode",
                "--episode",
                "1",
                "--episode-closing",
                str(close_input),
            ],
            environ=env,
        )
        == 1
    )
    report = json.loads(capsys.readouterr().out)
    assert report["outcome"] == "stopped"
    assert report["ledger"]["committed_seconds"] == 1300
    persisted = store.ledger_records()["episode-0001-closing"]
    assert persisted["outcome"] == "stopped"
    assert persisted["qualification_outcome"] == "completed"
    assert persisted["lifecycle"]["after_qualification_seconds"] == 601
    assert persisted["cleanup_state"] == "verified_clean"


def test_lifecycle_reports_both_exact_boundaries_and_a_missing_result():
    """Use observed times rather than a closing author's success flag."""
    phase = f"episode-0001-{_ATTEMPT}-qualification"
    admitted = _NOW + timedelta(seconds=600)
    settled = admitted + timedelta(seconds=10800)
    closed = settled + timedelta(seconds=600)
    records = {
        "episode-0001-opening": _opening(),
        phase + "-admission": {"admitted_at_utc": admitted.isoformat()},
        phase + "-result": {
            "recorded_at_utc": settled.isoformat(),
            "outcome": "completed",
            "active_seconds": 10800,
            "used_operations": 6000,
        },
    }
    observed = successor.lifecycle_report(records, closed)
    assert observed["findings"] == []
    assert (
        observed["before_qualification_seconds"]
        == observed["after_qualification_seconds"]
        == 600
    )
    assert observed["episode_elapsed_seconds"] == 12000

    records.pop(phase + "-result")
    missing = successor.lifecycle_report(records, closed)
    assert missing["after_qualification_seconds"] is None
    assert missing["qualification_outcome"] == "unobserved"
    assert "post_lifecycle_unobserved" in missing["findings"]


def test_both_publication_rules_agree_for_every_experimental_campaign():
    """The product authority and the campaign policy never drift apart."""
    for campaign in CAMPAIGNS.values():
        if campaign.experimental:
            authority = contracts.CampaignQualificationAuthority(
                campaign.campaign_id, 1, "", "", "", "", "", ""
            )
            assert authority.waives_publication is not campaign.publication_required
