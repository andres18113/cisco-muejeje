"""Offline checks for the single private capacity campaign's authority."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from packet_tracer_mcp.adapters.cli import (
    server_pt_campaign_archive,
    server_pt_commissioning,
    service_qualification,
)
from packet_tracer_mcp.application.server_service_qualification import contracts
from packet_tracer_mcp.application.use_cases import sp2_capacity_successor as successor
from packet_tracer_mcp.application.use_cases.server_pt_campaign import (
    SP2_CAPACITY_SUCCESSOR_CAMPAIGN,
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


def test_commissioning_refuses_open_and_launch_before_contact(
    tmp_path, capsys, monkeypatch
):
    """Refuse the disabled campaign at the real commissioning entry point."""
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", None)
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
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", None)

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
    monkeypatch.setattr(
        contracts,
        "SP2_CAPACITY_SUCCESSOR_CAMPAIGN",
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


def test_successor_cli_freezes_one_separate_episode(tmp_path, monkeypatch, capsys):
    """The opening consumes only its own ledger and rejects a second envelope."""
    charter = tmp_path / "test-charter.txt"
    charter.write_bytes(b"synthetic charter for offline tests")
    digest = hashlib.sha256(charter.read_bytes()).hexdigest()
    monkeypatch.setattr(successor, "PARENT_MANIFEST_SHA256", _TEST_PIN)
    monkeypatch.setattr(
        server_pt_commissioning, "capacity_parent_refusal", lambda _: ""
    )
    monkeypatch.setattr(
        server_pt_commissioning,
        "repository_identity",
        lambda _: replace(_SOURCE, branch=server_pt_commissioning.FEATURE_BRANCH),
    )
    monkeypatch.setitem(
        server_pt_commissioning._CAMPAIGNS,
        successor.SUCCESSOR_ALIAS,
        replace(SP2_CAPACITY_SUCCESSOR_CAMPAIGN, charter_sha256=digest),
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
        "attempt_ids": [successor.attempt_id_for(digest)],
        "parent_manifest_sha256": "caller value",
        "profile_version": "caller value",
        "question": "Check the complete private capacity fixture",
        "stop_rule": "Stop when required evidence is absent",
        "tests_run": ["offline fixture tests"],
        "permitted_effects": ["bounded qualification"],
    }
    argv = [
        "--open-episode",
        "--campaign",
        successor.SUCCESSOR_ALIAS,
        "--charter",
        str(charter),
        "--episode-plan",
        str(plan),
    ]
    env = {"PT_MCP_GOVERNED_ROOT": str(tmp_path)}
    plan.write_text(
        json.dumps(plan_contents | {"allocated_seconds": 11_999}), encoding="utf-8"
    )
    assert server_pt_commissioning.main(argv, environ=env) == 2
    assert "capacity_successor_episode_out_of_scope" in capsys.readouterr().out

    plan.write_text(json.dumps(plan_contents), encoding="utf-8")
    assert server_pt_commissioning.main(argv, environ=env) == 0
    store = ServerPtCommissioningStore(tmp_path, successor.SUCCESSOR_CAMPAIGN_ID)
    opening = store.ledger_records()["episode-0001-opening"]
    assert (opening["profile_version"], opening["parent_manifest_sha256"]) == (
        "2",
        _TEST_PIN,
    )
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
