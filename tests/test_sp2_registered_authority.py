"""Offline controls for the prospective registered SP-2 campaign authority."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters import service_session
from packet_tracer_mcp.adapters.cli import (
    server_pt_commissioning as commissioning,
)
from packet_tracer_mcp.adapters.cli import service_qualification as qualification
from packet_tracer_mcp.adapters.cli import sp2_registered_authority as evidence
from packet_tracer_mcp.adapters.cli.server_pt_live_phase import PhasePreflight
from packet_tracer_mcp.application.server_service_qualification.contracts import (
    CampaignQualificationAuthority,
    QualificationResult,
    campaign_admits_stage,
)
from packet_tracer_mcp.application.use_cases import sp2_registered_acceptance as policy
from packet_tracer_mcp.application.use_cases.server_pt_campaign import (
    CAMPAIGNS,
    SP2_CAPACITY_RECOVERY_CAMPAIGN,
    SP2_REGISTERED_CAMPAIGN,
    source_authority_findings,
)
from packet_tracer_mcp.application.use_cases.server_pt_campaign_ledger import (
    allowance_for,
    ledger_totals,
    phase_record_name,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    DiagnosticLifecycleObservation,
    QualificationOutcome,
    QualificationStage,
    RepositoryIdentity,
    stage_definition,
)
from packet_tracer_mcp.infrastructure.execution.server_pt_campaign_authority import (
    ExactCiEvidence,
)
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    FileCampaignCoordinator,
)
from packet_tracer_mcp.infrastructure.persistence.server_pt_commissioning_store import (
    ServerPtCommissioningStore,
)
from tests.service_qualification_engine import (
    SIM_PROCESS_INCARNATION,
    SIM_SHA,
    SIM_TREE,
    authorization_args,
    request_args,
    simulated_boundaries,
)
from tests.test_sp2_registered_verification import verification

CHARTERS = Path(__file__).resolve().parents[1] / "docs/reference/server-pt/assignments"
CHARTER = CHARTERS / "Prompt_SP2_Registered_Acceptance_08.md"
TEST_CAPACITY = "e" * 64
SOURCE = RepositoryIdentity(
    branch="feature/server-pt-goal-foundations",
    head=SIM_SHA,
    tree=SIM_TREE,
    clean=True,
    upstream="cisco/feature/server-pt-goal-foundations",
    upstream_head=SIM_SHA,
)
CI = ExactCiEvidence(42, SIM_SHA, "https://example.test/actions/42", ("stub",))


def test_tracked_charter_campaign_and_fixed_profiles():
    """Only the two public profiles belong to this normal-retirement work order."""
    assert hashlib.sha256(CHARTER.read_bytes()).hexdigest() == policy.CHARTER_SHA256
    assert SP2_REGISTERED_CAMPAIGN.charter_sha256 == policy.CHARTER_SHA256
    assert not SP2_REGISTERED_CAMPAIGN.forced_retirement_authorized
    assert SP2_REGISTERED_CAMPAIGN.experimental
    limits = allowance_for(policy.CAMPAIGN_ID)
    assert (
        limits.total_operations,
        limits.total_seconds,
        limits.protected_operations,
        limits.protected_seconds,
    ) == (10_200, 17_400, 1_000, 600)
    for episode, stage, ceiling in (
        (1, QualificationStage.SP2_PUBLIC_MIXED, (3200, 4800)),
        (2, QualificationStage.SP2_PUBLIC_CAPACITY, (6000, 12000)),
    ):
        profile = policy.episode_for(episode)
        definition = stage_definition(stage.value)
        assert (profile.operations, profile.allocated_seconds) == ceiling
        assert campaign_admits_stage(policy.CAMPAIGN_ID, definition)
        assert not campaign_admits_stage(
            SP2_CAPACITY_RECOVERY_CAMPAIGN.campaign_id, definition
        )
        assert not campaign_admits_stage(
            policy.CAMPAIGN_ID, replace(definition, selected_clients=())
        )
    assert policy.episode_for(3) is None
    e12, e18 = policy.pins()
    assert (e12, e18) == (policy.E12_MANIFEST_SHA256, policy.CAPACITY_MANIFEST_SHA256)
    assert e18 in CHARTER.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("number", "charter", "prefix", "alias", "spent_attempts"),
    [
        # The attempts are the ones the sealed E19 to E28 manifests name.
        (
            "01",
            "Prompt_SP2_Registered_Acceptance.md",
            "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-",
            "sp2-registered-acceptance",
            ("2e1ab18960e4cdce9694f1bd9ec466b7",),
        ),
        (
            "02",
            "Prompt_SP2_Registered_Acceptance_02.md",
            "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-02-",
            "sp2-registered-acceptance-02",
            ("59d9c269fd947d61a494afb8a06417b9",),
        ),
        (
            "03",
            "Prompt_SP2_Registered_Acceptance_03.md",
            "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-03-",
            "sp2-registered-acceptance-03",
            (
                "485ced654473113e06ca73f5f5891820",
                "8c223c25f5902d9fc0164af751027f47",
            ),
        ),
        (
            "04",
            "Prompt_SP2_Registered_Acceptance_04.md",
            "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-04-",
            "sp2-registered-acceptance-04",
            ("7342714312681270c23b11c82a2f5dbd",),
        ),
        (
            "05",
            "Prompt_SP2_Registered_Acceptance_05.md",
            "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-05-",
            "sp2-registered-acceptance-05",
            (
                "1bccef02a9a3e043ce7f1e5295ae50b7",
                "b3af9988d9dc4caef682495edfcc521b",
            ),
        ),
        (
            "06",
            "Prompt_SP2_Registered_Acceptance_06.md",
            "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-06-",
            "sp2-registered-acceptance-06",
            (
                "a414cbe1e9bca7765412b7d4c1747be0",
                "b952ff91d5d169bc2df230f68e4976e2",
            ),
        ),
        (
            "07",
            "Prompt_SP2_Registered_Acceptance_07.md",
            "SERVER-PT-SP2-REGISTERED-ACCEPTANCE-07-",
            "sp2-registered-acceptance-07",
            ("59bf86dec8baf8e863600bd8f96bbc2e",),
        ),
    ],
)
def test_a_spent_campaign_keeps_its_records_and_opens_nothing(
    capsys, number, charter, prefix, alias, spent_attempts
):
    """Its charter, prefix and charge hold; its alias is gone."""
    campaign_id = f"SERVER-PT-SP2-REGISTERED-ACCEPTANCE-{number}"
    stopped = CAMPAIGNS[campaign_id]
    assert stopped.charter_sha256 == policy.STOPPED_CHARTERS[campaign_id]
    assert (
        hashlib.sha256((CHARTERS / charter).read_bytes()).hexdigest()
        == stopped.charter_sha256
    )
    assert stopped.authorization_prefix == prefix
    assert stopped.deployment_prefix == prefix.lower()
    assert allowance_for(campaign_id) == allowance_for(policy.CAMPAIGN_ID)
    assert {policy.attempt_id_for(1), policy.attempt_id_for(2)}.isdisjoint(
        spent_attempts
    )
    assert stopped.authorization_prefix != SP2_REGISTERED_CAMPAIGN.authorization_prefix
    for episode in (1, 2):
        definition = stage_definition(policy.episode_for(episode).stage.value)
        assert not campaign_admits_stage(campaign_id, definition)
    assert stopped not in commissioning._CAMPAIGNS.values()
    for main in (commissioning.main, qualification.main):
        with pytest.raises(SystemExit):
            main(["--campaign", alias], environ={})
        assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize("campaign_id", sorted(policy.CAMPAIGN_IDS))
def test_a_stopped_registered_episode_keeps_its_full_charge(campaign_id):
    """Neither campaign may fund later work from a spent attempt."""
    opened = datetime(2026, 12, 23, 22, 40, tzinfo=UTC)
    records = {
        "episode-0001-opening": {
            "kind": "episode_opening",
            "campaign_id": campaign_id,
            "episode": 1,
            "opened_at_utc": opened.isoformat(),
            "allocated_operations": 3200,
            "allocated_seconds": 4800,
        },
        "episode-0001-closing": {
            "kind": "episode_closing",
            "episode": 1,
            "closed_at_utc": (opened + timedelta(seconds=300)).isoformat(),
            "outcome": "stopped",
        },
    }
    totals = ledger_totals(
        records, allowance_for(campaign_id), opened + timedelta(seconds=400)
    )
    assert totals.ordinary_operations_left == 9_200 - 3_200
    assert totals.ordinary_seconds_left == 16_800 - 4_800


def test_public_experiment_admits_local_verification_and_refuses_ci_claims():
    """Source authority follows the charter for local experimental verification."""
    assert policy.source_checkpoint_matches(
        SOURCE, {"source_sha": SIM_SHA, "source_tree": SIM_TREE}
    )
    local = SOURCE
    assert source_authority_findings(SP2_REGISTERED_CAMPAIGN, local, None) == ()
    assert source_authority_findings(SP2_REGISTERED_CAMPAIGN, local, CI) == (
        "experimental_ci_claim_refused",
    )
    assert source_authority_findings(
        SP2_REGISTERED_CAMPAIGN, replace(local, clean=False), None
    ) == ("source_not_clean_committed",)


def test_both_archives_are_required_before_activation(tmp_path, monkeypatch):
    """A pin alone opens nothing: each sealed archive must be present and verified."""
    monkeypatch.setattr(policy, "CAPACITY_MANIFEST_SHA256", None)
    assert evidence.parent_refusal(tmp_path) == "sp2_public_capacity_parent_unpinned"
    monkeypatch.setattr(policy, "CAPACITY_MANIFEST_SHA256", TEST_CAPACITY)
    monkeypatch.setattr(evidence, "capacity_parent_refusal", lambda _: "missing")
    assert evidence.parent_refusal(tmp_path) == "sp2_public_e12_parent_unverified"
    monkeypatch.setattr(evidence, "capacity_parent_refusal", lambda _: "")
    assert evidence.parent_refusal(tmp_path) == "sp2_public_capacity_parent_unverified"


def test_activation_needs_a_default_grant_for_each_archive(tmp_path, monkeypatch):
    """The shipped grants cite both seals; without one, activation refuses."""
    monkeypatch.setattr(evidence, "capacity_parent_refusal", lambda _: "")
    monkeypatch.setattr(evidence, "accepted_capacity_refusal", lambda *_: "")
    assert evidence.activation_refusal(tmp_path) == ""
    monkeypatch.setattr(policy, "CAPACITY_MANIFEST_SHA256", TEST_CAPACITY)
    unverified = "sp2_public_parent_projection_unverified"
    assert evidence.activation_refusal(tmp_path) == unverified
    monkeypatch.undo()
    monkeypatch.setattr(evidence, "capacity_parent_refusal", lambda _: "")
    monkeypatch.setattr(evidence, "accepted_capacity_refusal", lambda *_: "")
    mixed = service_session.server_pt_dhcp_cohort_grants()[:1]
    monkeypatch.setattr(service_session, "server_pt_dhcp_cohort_grants", lambda: mixed)
    assert evidence.activation_refusal(tmp_path) == unverified


def _request_args(episode, *, attempt=None):
    profile = policy.episode_for(episode)
    stage = profile.stage.value
    chosen = attempt or policy.attempt_id_for(episode)
    args = request_args(stage) + authorization_args(stage, attempt_id=chosen)
    args[args.index("--authorization-id") + 1] = (
        SP2_REGISTERED_CAMPAIGN.authorization_prefix + chosen
    )
    return [
        *args,
        "--campaign",
        policy.ALIAS,
        "--charter",
        str(CHARTER),
        "--episode",
        str(episode),
    ]


@pytest.mark.parametrize("mode", ["--open-episode", "--record-launch", "--retire"])
def test_inactive_commissioning_refuses_before_access(
    tmp_path, monkeypatch, capsys, mode
):
    """The alias alone cannot create a launch or touch a receiver."""
    monkeypatch.setattr(commissioning, "repository_identity", lambda _: pytest.fail())
    monkeypatch.setattr(commissioning, "FileCampaignCoordinator", lambda: pytest.fail())
    assert (
        commissioning.main(
            [
                mode,
                "--campaign",
                policy.ALIAS,
                "--attempt",
                "a" * 32,
                "--charter",
                str(CHARTER),
            ],
            environ={"PT_MCP_GOVERNED_ROOT": str(tmp_path)},
        )
        == 2
    )
    assert (
        json.loads(capsys.readouterr().out)["reason"]
        == "sp2_public_e12_parent_unverified"
    )


@pytest.mark.parametrize("episode", [1, 2])
def test_inactive_qualification_refuses_before_boundary_construction(
    tmp_path, capsys, episode
):
    """An absent parent archive rejects either profile before composition."""
    assert (
        qualification.main(
            _request_args(episode, attempt="a" * 32),
            environ={"PT_MCP_GOVERNED_ROOT": str(tmp_path)},
            boundaries_factory=lambda _: pytest.fail(
                "Inactive campaign resolved live boundaries"
            ),
        )
        == 2
    )
    assert (
        json.loads(capsys.readouterr().out)["reason"]
        == "sp2_public_e12_parent_unverified"
    )


@pytest.fixture
def future_review(tmp_path, monkeypatch):
    """Substitute archive and CI observations without using operator records."""
    monkeypatch.setattr(policy, "CAPACITY_MANIFEST_SHA256", TEST_CAPACITY)
    monkeypatch.setattr(evidence, "capacity_parent_refusal", lambda _: "")
    monkeypatch.setattr(
        evidence,
        "accepted_capacity_refusal",
        lambda _root, digest: "" if digest == TEST_CAPACITY else "wrong",
    )
    monkeypatch.setattr(
        evidence,
        "sp2_public_contract",
        lambda _build, _run, capacity: SimpleNamespace(
            grant_seal=TEST_CAPACITY if capacity else policy.E12_MANIFEST_SHA256
        ),
    )
    coordinator = FileCampaignCoordinator(tmp_path / "shared")
    for module in (commissioning, qualification):
        monkeypatch.setattr(module, "FileCampaignCoordinator", lambda: coordinator)
        monkeypatch.setattr(module, "repository_identity", lambda _: SOURCE)
    return coordinator


def _open(root, episode, *, charter=CHARTER, change=None):
    scope = policy.episode_for(episode)
    definition = stage_definition(scope.stage.value)
    opening = {
        "question": "Does the complete fixture verify?",
        "stop_rule": "Stop on the first uncertain effect.",
        "attempt_ids": [policy.attempt_id_for(episode)],
        "targets": list(definition.fixture_names),
        "permitted_effects": [f"qualification:{scope.stage.value}"],
        "allocated_operations": scope.operations,
        "allocated_seconds": scope.allocated_seconds,
        "tests_run": [verification(SOURCE.head, SOURCE.tree)],
    }
    opening.update(change or {})
    plan = root / "episode-plan.json"
    plan.write_text(json.dumps(opening), encoding="utf-8")
    return commissioning.main(
        [
            "--open-episode",
            "--campaign",
            policy.ALIAS,
            "--charter",
            str(charter),
            "--episode",
            str(episode),
            "--episode-plan",
            str(plan),
        ],
        environ={"PT_MCP_GOVERNED_ROOT": str(root)},
    )


@pytest.mark.parametrize(
    "change",
    [
        {"allocated_seconds": 4801},
        {"allocated_operations": 3201},
        {"permitted_effects": ["cleanup"]},
    ],
)
def test_opening_rejects_unapproved_scope_before_reservation(
    tmp_path, future_review, change
):
    """Refuse an allocation or effect outside the exact work order."""
    assert _open(tmp_path, 1, change=change) == 2
    assert not future_review.scope.exists()


def test_opening_requires_the_exact_charter_bytes(tmp_path, future_review, capsys):
    """A change to the tracked charter bytes cannot authorize an opening."""
    modified = tmp_path / "changed.md"
    modified.write_bytes(CHARTER.read_bytes() + b"\n")
    assert _open(tmp_path, 1, charter=modified) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "charter_digest_mismatch"
    assert not future_review.scope.exists()


@pytest.mark.parametrize("changed", [{"clean": False}, {"upstream_head": ""}])
def test_unverified_source_refuses_before_reservation(
    tmp_path, future_review, monkeypatch, changed
):
    """Refuse a dirty or unpublished checkpoint before reserving launch."""
    monkeypatch.setattr(
        commissioning,
        "repository_identity",
        lambda _: replace(SOURCE, **changed),
    )
    assert _open(tmp_path, 1) == 2
    assert not future_review.scope.exists()


def test_unbound_default_grant_refuses_before_mailbox(tmp_path, future_review):
    """Only the verified episode's parent seal authorizes the fixture."""
    request = qualification._request(_request_args(1))
    attempt = policy.attempt_id_for(1)
    authority = CampaignQualificationAuthority(
        policy.CAMPAIGN_ID,
        1,
        phase_record_name(1, attempt, "qualification", "admission"),
        attempt,
        request.authorization.authorization_id,
        SIM_SHA,
        SIM_TREE,
        SIM_PROCESS_INCARNATION,
        public_parent_manifest_sha256s=policy.pins(),
    )
    boundaries = simulated_boundaries(
        tmp_path,
        None,
        repository=lambda: SOURCE,
        open_transport=lambda _: pytest.fail("A foreign grant reached the mailbox"),
        campaign_source_authority=authority,
    )
    prepare = boundaries.sp2_public_contract
    result = qualification.qualify_server_services(
        request,
        replace(
            boundaries,
            sp2_public_contract=lambda *args: replace(
                prepare(*args), grant_seal=TEST_CAPACITY
            ),
        ),
        experimental_capabilities=frozenset(),
    )
    assert result.outcome is QualificationOutcome.REFUSED
    assert "verified episode parent" in result.refusals[0].detail


def _record_launch(root, episode, coordinator, monkeypatch, *, born_late=True):
    attempt = policy.attempt_id_for(episode)
    _, timestamp = evidence.launch_reservation(coordinator, attempt)
    birth = datetime.fromisoformat(timestamp) + timedelta(
        microseconds=1 if born_late else -1
    )
    process = DiagnosticLifecycleObservation(
        process_id=123,
        process_path=str(root / "PacketTracer.exe"),
        process_incarnation=birth.isoformat(),
        product_version=policy.BUILD,
    )
    monkeypatch.setattr(
        commissioning,
        "phase_preflight",
        lambda *_args, **_kwargs: PhasePreflight(SOURCE, None, process),
    )
    reading = SimpleNamespace(
        present=True,
        error="",
        process_path=process.process_path,
        process_incarnation=process.process_incarnation,
        command_line=process.process_path,
        main_window_title="Packet Tracer",
    )
    monkeypatch.setattr(
        commissioning,
        "_PROCESS_CONTROL",
        lambda: SimpleNamespace(observe=lambda _: reading, windows=lambda _: None),
    )
    monkeypatch.setattr(commissioning, "_census_record", lambda _: {})
    capture = root / "simulated-launch.json"
    capture.write_text(
        json.dumps(
            {
                "pid": process.process_id,
                "process_path": process.process_path,
                "process_incarnation": process.process_incarnation,
                "created_by_campaign": True,
                "workspace_kind": "disposable_declared",
                "launch_method": "Start-Process",
                "command_line": reading.command_line,
                "main_window_title": reading.main_window_title,
            }
        ),
        encoding="utf-8",
    )
    return commissioning.main(
        [
            "--record-launch",
            "--campaign",
            policy.ALIAS,
            "--charter",
            str(CHARTER),
            "--episode",
            str(episode),
            "--attempt",
            attempt,
            "--launch-evidence",
            str(capture),
        ],
        environ={"PT_MCP_GOVERNED_ROOT": str(root)},
    )


def test_launch_cannot_adopt_a_process_born_before_reservation(
    tmp_path, future_review, monkeypatch
):
    """A prior process cannot be adopted for a reserved launch."""
    assert _open(tmp_path, 1) == 0
    assert _record_launch(tmp_path, 1, future_review, monkeypatch, born_late=False) == 2
    store = ServerPtCommissioningStore(tmp_path, policy.CAMPAIGN_ID)
    with pytest.raises(ValueError):
        store.load_process_launch(policy.attempt_id_for(1))


@pytest.mark.parametrize("episode", [1, 2])
def test_exact_open_launch_and_qualification_use_one_ledger_grant(
    tmp_path, future_review, monkeypatch, capsys, episode
):
    """Admit each exact stage through the write-once ledger just once."""
    store = ServerPtCommissioningStore(tmp_path, policy.CAMPAIGN_ID)
    if episode == 2:
        assert _open(tmp_path, 2) == 2
        assert _open(tmp_path, 1) == 0
        assert _open(tmp_path, 2) == 2
        # Exercise the next episode from a synthetic settled close. The
        # CLI's real public close is intentionally delegated.
        store.save_ledger_record(
            "episode-0001-closing",
            {
                "kind": "episode_closing",
                "episode": 1,
                "outcome": "stopped",
                "closed_at_utc": datetime.now(UTC).isoformat(),
            },
        )
        store.refresh_index()
        assert _open(tmp_path, 2) == 2
        for adapter in (commissioning, qualification):
            monkeypatch.setattr(adapter, "previous_episode_refusal", lambda *_: "")
    assert _open(tmp_path, episode) == 0
    attempt = policy.attempt_id_for(episode)
    opening = policy.bound_opening(store.ledger_records(), episode, attempt)
    digest, _time = evidence.launch_reservation(future_review, attempt)
    assert opening["launch_reservation_sha256"] == digest
    assert _record_launch(tmp_path, episode, future_review, monkeypatch) == 0
    launch = store.load_process_launch(attempt)
    assert launch["launch_reservation_sha256"] == digest

    authorities = []

    def execute(request, boundaries, **_):
        authority = boundaries.campaign_source_authority
        assert authority.permits(request, SOURCE)
        assert not authority.permits(request, replace(SOURCE, upstream_head=""))
        assert not authority.permits(request, replace(SOURCE, tree="9" * 40))
        assert not replace(authority, public_parent_manifest_sha256s=None).permits(
            request, SOURCE
        )
        assert not replace(authority, episode=3 - episode).permits(request, SOURCE)
        authorities.append(authority)
        return QualificationResult(QualificationOutcome.REFUSED)

    monkeypatch.setattr(qualification, "qualify_server_services", execute)
    args = _request_args(episode)
    args[args.index("--authorized-process-id") + 1] = str(launch["pid"])
    args[args.index("--authorized-process-path") + 1] = launch["process_path"]
    for _ in (0, 1):
        assert (
            qualification.main(
                args,
                environ={"PT_MCP_GOVERNED_ROOT": str(tmp_path)},
                boundaries_factory=lambda root: simulated_boundaries(root, None),
            )
            == 2
        )
    assert len(authorities) == 1
    records = store.ledger_records()
    name = phase_record_name(episode, attempt, "qualification", "admission")
    profile = policy.episode_for(episode)
    assert (records[name]["granted_operations"], records[name]["granted_seconds"]) == (
        profile.operations,
        profile.seconds,
    )
    assert records[name]["draws_protected"] is False
    assert store.verify_index() == ()
    status = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert "phase_already_admitted" in status["reasons"]


def test_postflight_limit_and_incomplete_episode_charge(tmp_path, future_review):
    """Keep the lifecycle bounds and charge incomplete allocations."""
    assert _open(tmp_path, 1) == 0
    store = ServerPtCommissioningStore(tmp_path, policy.CAMPAIGN_ID)
    records = store.ledger_records()
    now = datetime.fromisoformat(records["episode-0001-opening"]["opened_at_utc"])
    attempt = policy.attempt_id_for(1)
    profile = policy.episode_for(1)
    scope = dict(
        episode=1,
        attempt_id=attempt,
        phase="qualification",
        operations=profile.operations,
        seconds=profile.seconds,
    )
    assert policy.grant_observation(
        records, **scope, now=now + timedelta(seconds=600)
    ) == ("", 600)
    assert policy.grant_observation(records, **scope, now=now + timedelta(seconds=601))[
        0
    ] == ("sp2_public_pre_lifecycle_exceeded")
    assert policy.grant_observation(records, **{**scope, "phase": "cleanup"}, now=now)[
        0
    ] == ("sp2_public_grant_out_of_scope")
    stem = f"episode-0001-{attempt}-qualification"
    records[stem + "-admission"] = {
        "kind": "phase_admission",
        "episode": 1,
        "attempt_id": attempt,
        "phase": "qualification",
        "admitted_at_utc": now.isoformat(),
    }
    records[stem + "-result"] = {
        "kind": "phase_result",
        "episode": 1,
        "attempt_id": attempt,
        "phase": "qualification",
        "used_operations": 1,
        "active_seconds": 1,
        "outcome": "stopped",
        "recorded_at_utc": (now + timedelta(seconds=1)).isoformat(),
    }
    closing_time = now + timedelta(seconds=602)
    assert (
        "post_lifecycle_exceeded"
        in policy.lifecycle_report(records, 1, closing_time)["findings"]
    )
    records["episode-0001-closing"] = {
        "kind": "episode_closing",
        "episode": 1,
        "outcome": "stopped",
        "closed_at_utc": closing_time.isoformat(),
    }
    totals = ledger_totals(records, allowance_for(policy.CAMPAIGN_ID), closing_time)
    assert (totals.committed_operations, totals.committed_seconds) == (3200, 4800)
