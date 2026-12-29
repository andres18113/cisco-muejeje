"""Authorization and evidence boundaries for the isolated SP-4 CP-SCALE repeat."""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters.cli import cp_scale_live as cli
from packet_tracer_mcp.adapters.cli import cp_scale_sp4 as sp4
from packet_tracer_mcp.application.cp_scale_live import (
    CPScaleLiveAuthorizationRequest,
    CPScaleLiveRequest,
    CPScaleProcessObservation,
    CPScaleProcessRecord,
)
from packet_tracer_mcp.application.cp_scale_live.checkpoint import (
    CPScaleCheckpointDecision,
    CPScaleCheckpointPrompt,
    CPScaleCheckpointRepository,
)
from packet_tracer_mcp.application.cp_scale_live.errors import CanonicalLiveFailure
from packet_tracer_mcp.application.use_cases.qualify_cp_scale_live import (
    CPScaleRepositoryState,
)
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    FileCampaignCoordinator,
)

SHA = "a" * 40
TREE = "b" * 40
BUILD = "9.0.1.0858"
TARGET = "full-qualification"
REQUEST = CPScaleLiveRequest(
    BUILD, SHA, False, TARGET, CPScaleLiveAuthorizationRequest(TARGET, SHA)
)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """Reserve a fake process identity inside a private coordinator scope."""
    # Bind the real published input records to the disposable output store.
    restore = cli.restore_cp_scale_poe
    monkeypatch.setattr(
        cli,
        "restore_cp_scale_poe",
        lambda _root, store, build: restore(
            Path(__file__).resolve().parents[1], store, build
        ),
    )
    folder = tmp_path / "data" / "sp4-cp-scale-04"
    folder.mkdir(parents=True)
    coordinator = FileCampaignCoordinator(tmp_path / "machine")
    monkeypatch.setattr(sp4, "FileCampaignCoordinator", lambda: coordinator)
    attempt = hashlib.sha256(b"SP4-CP-SCALE-04").hexdigest()[:32]
    opened = datetime.now(UTC) - timedelta(minutes=1)
    claim = coordinator.claim_lifecycle(attempt_id=attempt)
    reservation = coordinator.reserve_launch(claim)
    # Synthetic chronology also works on hosts with coarse timer resolution.
    stamp = json.loads(reservation.read_bytes())
    stamp["reserved_at"] = (opened + timedelta(seconds=1)).isoformat()
    reservation.write_text(json.dumps(stamp))
    charter = tmp_path / "docs/engineering/change-briefs/server-pt-sp4-cp-scale.md"
    charter.parent.mkdir(parents=True)
    charter.write_bytes(b"fixture")
    seal = dict(
        attempt=sp4.attempt_id_for(2),
        sha="c" * 40,
        tree="d" * 40,
        manifest="fixture-e2",
        digest=hashlib.sha256(b"fixture-e2").hexdigest(),
    )
    (folder / "e2-seal.json").write_text(json.dumps(seal))
    proof = dict(
        source_sha=SHA,
        source_tree=TREE,
        e2_manifest_sha256=seal["digest"],
        charter_sha256=hashlib.sha256(b"fixture").hexdigest(),
        max_seconds=7200,
        reserve_seconds=1200,
        review_sha256="d" * 64,
        launcher_sha256="e" * 64,
        authorization=f"SP4-CP-SCALE-04/full-qualification/{SHA}",
        attempt_id=attempt,
        launch_reservation_sha256=hashlib.sha256(reservation.read_bytes()).hexdigest(),
        opened_at_utc=opened.isoformat(),
    )
    verification = dict(
        sha=SHA,
        tree=TREE,
        scope="SP4-CP-SCALE-04",
        approved_target=TARGET,
        review_closed=True,
        review_sha256=proof["review_sha256"],
        launcher=proof["launcher_sha256"],
        charter_sha256=proof["charter_sha256"],
        e2_manifest_sha256=proof["e2_manifest_sha256"],
        e2_sha=seal["sha"],
        e2_tree=seal["tree"],
        local_checks={
            name: dict(exit=0, log_sha256="f" * 64)
            for name in ("linux_affected", "windows_affected", "quality_gate")
        },
    )
    (folder / "verification.json").write_text(json.dumps(verification))
    launch = dict(
        proof,
        pid=51,
        process_path="PacketTracer.exe",
        process_incarnation=(opened + timedelta(seconds=2)).isoformat(),
        command_line="PacketTracer.exe",
        main_window_title="Cisco Packet Tracer",
        created_by_campaign=True,
        workspace_kind="disposable_declared",
        launch_method="Start-Process",
    )
    (folder / "opening.json").write_text(json.dumps(proof))
    (folder / "launch.json").write_text(json.dumps(launch))
    monkeypatch.setattr(
        sp4.GitCPScaleRepositoryReader,
        "read",
        lambda *_: SimpleNamespace(
            source_tree=TREE,
            head=SHA,
            upstream_head=SHA,
            branch=sp4.BRANCH,
            upstream=sp4.UPSTREAM,
            dirty=False,
            error="",
            dirty_error="",
            upstream_head_error="",
            source_tree_error="",
        ),
    )
    row = CPScaleProcessRecord(51, "PacketTracer", 1, BUILD, BUILD, "PacketTracer.exe")
    monkeypatch.setattr(
        sp4.PowerShellPacketTracerProcessReader,
        "read",
        lambda *_: CPScaleProcessObservation((row,)),
    )
    observed = SimpleNamespace(
        process_id=51,
        present=True,
        process_path=launch["process_path"],
        process_incarnation=launch["process_incarnation"],
        command_line="PacketTracer.exe",
        main_window_title="Cisco Packet Tracer",
        error="",
    )
    monkeypatch.setattr(
        sp4.PowerShellOwnedProcessControl, "observe", lambda *_: observed
    )
    return SimpleNamespace(
        root=tmp_path,
        folder=folder,
        launch=launch,
        observed=observed,
        coordinator=coordinator,
        claim=claim,
    )


@pytest.mark.parametrize(
    "changes",
    [
        dict(live_authorization=None),
        dict(packet_tracer_version="9.0.1"),
        dict(expected_head="e" * 40),
        dict(target_stage="router0-branch"),
        dict(retain_on_full_verification=True),
        dict(live_authorization=CPScaleLiveAuthorizationRequest("router3-branch", SHA)),
        dict(live_authorization=CPScaleLiveAuthorizationRequest(TARGET, "e" * 40)),
    ],
)
def test_scope_mismatch_cannot_start_a_repeat(lab, changes):
    """No other stage, build or source can spend the repeat grant."""
    with pytest.raises(ValueError):
        sp4.SP4Repeat.claim(lab.root, replace(REQUEST, **changes))
    assert not (lab.folder / "run").exists()


@pytest.mark.parametrize(
    "field",
    [
        "source_sha",
        "source_tree",
        "opened_at_utc",
        "e2_manifest_sha256",
        "authorization",
        "attempt_id",
        "launch_reservation_sha256",
    ],
)
def test_launch_must_match_every_pinned_opening_field(lab, field):
    """Losing one provenance fact prevents admission."""
    lab.launch.pop(field)
    (lab.folder / "launch.json").write_text(json.dumps(lab.launch))
    with pytest.raises(ValueError):
        sp4.SP4Repeat.claim(lab.root, REQUEST)


def test_repeat_is_exclusive_and_cannot_replace_evidence(lab):
    """All outputs live under one fresh root, including the final checkpoint."""
    historical = lab.root / "docs/reference/cp-scale/live_canonical_checkpoint.json"
    historical.parent.mkdir(parents=True)
    historical.write_bytes(b"immutable")
    profile = sp4.SP4Repeat.claim(lab.root, REQUEST)
    coordinator = cli.build_coordinator(REQUEST, governed_root=lab.root, repeat=profile)
    assert coordinator.backend.compose(packet_tracer_version=BUILD).valid
    persistence = coordinator.persistence
    for output in (
        persistence.final_checkpoint_path,
        persistence.archive_dir,
        persistence.evidence_path,
        persistence.checkpoint_path,
    ):
        assert output.is_relative_to(lab.folder / "run")
    persistence.write_evidence({"checkpoint": "test"})
    persistence.write_checkpoint_summary(
        "test", {}, destination=persistence.final_checkpoint_path
    )
    assert historical.read_bytes() == b"immutable"
    with pytest.raises(FileExistsError):
        sp4.SP4Repeat.claim(lab.root, REQUEST)
    assert (
        cli.build_coordinator(
            REQUEST, governed_root=lab.root
        ).persistence.final_checkpoint_path
        == historical
    )


@pytest.mark.parametrize(
    "fault", ["incarnation", "path", "launch", "lock", "title", "unobservable"]
)
def test_owned_process_is_required_before_contact_and_at_checkpoints(lab, fault):
    """A PID alone never identifies the disposable lab."""
    profile = sp4.SP4Repeat.claim(lab.root, REQUEST)
    assert profile.read().processes[0].pid == 51
    if fault == "incarnation":
        lab.observed.process_incarnation = "reused"
    elif fault == "path":
        lab.observed.process_path = "elsewhere"
    elif fault == "launch":
        lab.observed.command_line = "PacketTracer.exe user.pkt"
    elif fault == "title":
        lab.observed.main_window_title = "Cisco Packet Tracer - user.pkt"
    elif fault == "lock":
        assert not lab.coordinator.release(lab.claim)
    else:
        lab.observed.error = "unobservable"
    with pytest.raises(CanonicalLiveFailure):
        profile.decide(CPScaleCheckpointPrompt("routing-core", 3, 3))


def test_checkpoint_order_and_exact_source_are_revalidated(lab, monkeypatch):
    """Automatic continuation cannot skip a stage or resume another commit."""
    profile = sp4.SP4Repeat.claim(lab.root, REQUEST)
    cp = cli.build_coordinator(
        REQUEST, governed_root=lab.root, repeat=profile
    ).checkpoint
    prompt = CPScaleCheckpointPrompt("routing-core", 3, 3)
    assert profile.decide(prompt) is CPScaleCheckpointDecision.CONTINUE
    with pytest.raises(CanonicalLiveFailure):
        profile.decide(prompt)
    repo = CPScaleRepositoryState(branch=sp4.BRANCH, upstream=sp4.UPSTREAM, head=SHA)
    state = CPScaleCheckpointRepository(repo, SHA, False, False)
    monkeypatch.setattr(cp.repository, "resumed", lambda _: state)
    assert cp.resume(SHA).error == ""
    for changes in [
        dict(dirty=True),
        dict(governed_source_changed=True),
        dict(upstream_head="e" * 40),
        dict(repository=repo.model_copy(update={"branch": "main"})),
        dict(repository=repo.model_copy(update={"upstream": "cisco/main"})),
        dict(
            repository=repo.model_copy(update={"head": "e" * 40}),
            upstream_head="e" * 40,
        ),
    ]:
        monkeypatch.setattr(
            cp.repository,
            "resumed",
            lambda _, changes=changes: replace(state, **changes),
        )
        assert cp.resume(SHA).error


def test_sp4_repeat_is_a_separate_cli_opt_in(monkeypatch):
    """Only the new flag selects the isolated branch and evidence scope."""
    argv = [
        "cp-scale",
        "--execute",
        "--expected-head",
        SHA,
        "--packet-tracer-version",
        BUILD,
        "--target-stage",
        TARGET,
        "--authorized-live-target",
        TARGET,
        "--authorized-live-sha",
        SHA,
    ]
    selected = []
    monkeypatch.setattr(
        cli, "run", lambda *_, **kw: selected.append(kw.get("sp4_repeat", False)) or 0
    )
    monkeypatch.setattr(sys, "argv", argv)
    assert cli.main() == 0
    monkeypatch.setattr(sys, "argv", [*argv, "--sp4-repeat"])
    assert cli.main() == 0
    assert selected == [False, True]


@pytest.mark.parametrize(
    "fault", ["review", "log", "exit", "manifest", "attempt", "charter", "expired"]
)
def test_receipt_or_budget_damage_never_advances(lab, fault, monkeypatch):
    """Every claim binds its E2 source, local checks, authorization and work order."""
    path = lab.folder / "verification.json"
    record = json.loads(path.read_bytes())
    if fault == "review":
        record["review_closed"] = False
    elif fault == "log":
        del record["local_checks"]["quality_gate"]
    elif fault == "exit":
        record["local_checks"]["windows_affected"]["exit"] = False
    elif fault == "charter":
        record["charter_sha256"] = "f" * 64
    elif fault in ("manifest", "attempt"):
        path = lab.folder / "e2-seal.json"
        record = json.loads(path.read_bytes())
        record[fault] = "replaced"
    else:
        monkeypatch.setattr(sp4, "ACTIVE_SECONDS", 1)
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError):
        sp4.SP4Repeat.claim(lab.root, REQUEST)


def test_all_seven_checkpoint_consents_exclude_an_eighth(lab):
    """Preauthorization is consumed in the fixed order before remaining."""
    profile = sp4.SP4Repeat.claim(lab.root, REQUEST)
    sequence = (
        "routing-core",
        "router4-switch10",
        "floor1",
        "floor2",
        "floor3",
        "router0-branch",
        "router3-branch",
    )
    for stage in sequence:
        assert (
            profile.decide(CPScaleCheckpointPrompt(stage, 3, 3))
            is CPScaleCheckpointDecision.CONTINUE
        )
    with pytest.raises(CanonicalLiveFailure):
        profile.decide(CPScaleCheckpointPrompt("remaining", 3, 3))
