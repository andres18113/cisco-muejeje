"""Check the one SP-4 measurement allocation before opening a channel."""

import hashlib
from pathlib import Path

from service_qualification_engine import authorization_args, request_args
from test_sp2_registered_verification import verification

from packet_tracer_mcp.adapters.cli import service_qualification as cli
from packet_tracer_mcp.application.server_service_qualification.contracts import (
    campaign_admits_stage,
)
from packet_tracer_mcp.application.use_cases import sp4_measurement as probe
from packet_tracer_mcp.application.use_cases.server_pt_campaign import CAMPAIGNS
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    QualificationStage,
    stage_definition,
)


def test_probe_scope_and_published_source(tmp_path):
    """No other executable stage, campaign, channel or standalone invocation."""
    charter = Path("docs/engineering/change-briefs/server-pt-sp4-https-dns.md")
    assert hashlib.sha256(charter.read_bytes()).hexdigest() == probe.CHARTER
    campaign = CAMPAIGNS[probe.ID]
    assert campaign.publication_required and not campaign.forced_retirement_authorized
    for stage in QualificationStage:
        definition = stage_definition(stage.value)
        assert campaign_admits_stage(probe.ID, definition) == (stage.value == "SP4-P")
    for key in CAMPAIGNS:
        assert campaign_admits_stage(key, stage_definition("SP4-P")) == (
            key == probe.ID
        )
    args = request_args("SP4-P") + authorization_args("SP4-P")
    assert (
        cli.main(
            args,
            environ={"PT_MCP_GOVERNED_ROOT": str(tmp_path)},
            boundaries_factory=lambda _: 1 / 0,
        )
        == 2
    )


def test_immutable_attempt_and_local_checks():
    """One changed input must invalidate the indexed admission."""
    record = verification()
    opening = dict(
        probe.scope(),
        kind="episode_opening",
        episode=1,
        source_sha=record["sha"],
        source_tree=record["tree"],
        source_upstream_head=record["sha"],
        tests_run=[record],
        campaign_id=probe.ID,
        charter_sha256=probe.CHARTER,
        execution_purpose="experimental",
        instance_token="a" * 32,
        ci_run_id=0,
        launch_reservation_sha256="c" * 64,
    )
    records = {"episode-0001-opening": opening}
    assert probe.bound_opening(records, 1, probe.ATTEMPT) == opening
    for key in opening:
        altered = {"episode-0001-opening": {**opening, key: None}}
        assert probe.bound_opening(altered, 1, probe.ATTEMPT) is None, key
    assert probe.bound_opening(records, 2, probe.ATTEMPT) is None
    assert probe.bound_opening(records, 1, "a" * 32) is None
    assert (
        probe.bound_opening({**records, "episode-0001-closing": {}}, 1, probe.ATTEMPT)
        is None
    )


def test_probe_grant_cannot_be_replayed(tmp_path, monkeypatch, capsys):
    """Open through both adapters, record a simulated blank launch and spend once."""
    import json
    from dataclasses import replace

    from service_qualification_engine import simulated_boundaries

    from packet_tracer_mcp.adapters.cli import server_pt_commissioning as commission
    from packet_tracer_mcp.application.server_service_qualification.contracts import (
        QualificationResult,
    )
    from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
        QualificationOutcome,
    )
    from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
        FileCampaignCoordinator,
    )
    from tests import test_sp2_registered_authority as helpers

    coordinator = FileCampaignCoordinator(tmp_path / "shared")
    source = replace(
        helpers.SOURCE, branch=probe.BRANCH, upstream="cisco/" + probe.BRANCH
    )
    for module in (commission, cli):
        monkeypatch.setattr(module, "FileCampaignCoordinator", lambda: coordinator)
        monkeypatch.setattr(module, "repository_identity", lambda _: source)
    charter = Path("docs/engineering/change-briefs/server-pt-sp4-https-dns.md")
    plan = tmp_path / "probe.json"
    plan.write_text(
        json.dumps(
            dict(
                probe.scope(),
                question="Probe",
                stop_rule="Stop on uncertainty",
                instance_token="1" * 32,
                tests_run=[verification(source.head, source.tree)],
            )
        ),
        encoding="utf-8",
    )
    common = ["--campaign", "sp4", "--charter", str(charter), "--episode", "1"]
    env = {"PT_MCP_GOVERNED_ROOT": str(tmp_path)}
    args = [*common, "--open-episode", "--episode-plan", str(plan)]
    previous = commission.ServerPtCommissioningStore(tmp_path, "SERVER-PT-SP4-03")
    dirty = commission.ServerPtCommissioningStore(
        tmp_path / "dirty", previous.campaign_id
    )
    assert commission.main(args, environ=env) == 2

    def pin(store):
        monkeypatch.setattr(
            probe, "PRIOR_INDEX", hashlib.sha256(store.index_bytes()).hexdigest()
        )

    dirty.save_ledger_record("episode-0001-closing", {"cleanup_state": "unverified"})
    dirty.refresh_index()
    pin(dirty)
    assert not commission.sp4_predecessor_verified(dirty.root)
    dirty.ledger_path_for("episode-0001-closing").write_text(
        json.dumps({"cleanup_state": "verified_clean"}), encoding="utf-8"
    )
    assert not commission.sp4_predecessor_verified(dirty.root)
    previous.save_ledger_record(
        "episode-0001-closing", {"cleanup_state": "verified_clean"}
    )
    previous.refresh_index()
    assert commission.main(args, environ=env) == 2
    pin(previous)
    assert probe.ID != previous.campaign_id
    for expected in (0, 2):
        assert commission.main(args, environ=env) == expected
    monkeypatch.setattr(helpers, "SOURCE", source)
    monkeypatch.setattr(helpers, "CHARTER", charter)
    monkeypatch.setattr(helpers.policy, "ALIAS", "sp4")
    monkeypatch.setattr(helpers.policy, "attempt_id_for", lambda _: probe.ATTEMPT)
    assert helpers._record_launch(tmp_path, 1, coordinator, monkeypatch) == 0
    grants = []

    def qualify(request, boundaries, **kwargs):
        authority = boundaries.campaign_source_authority
        assert authority.permits(request, source)
        assert not authority.permits(request, replace(source, upstream_head=""))
        grants.append(authority)
        return QualificationResult(QualificationOutcome.REFUSED)

    monkeypatch.setattr(cli, "qualify_server_services", qualify)
    args = (
        common
        + request_args("SP4-P")
        + authorization_args("SP4-P", attempt_id=probe.ATTEMPT)
    )
    for flag, value in (
        ("--authorized-process-path", str(tmp_path / "PacketTracer.exe")),
        ("--authorized-process-id", "123"),
        ("--authorization-id", f"{probe.ID}-{probe.ATTEMPT}"),
    ):
        args[args.index(flag) + 1] = value
    for _ in range(2):
        assert (
            cli.main(
                args,
                environ=env,
                boundaries_factory=lambda root: simulated_boundaries(root, None),
            )
            == 2
        )
    assert len(grants) == 1
    lines = capsys.readouterr().out.strip().splitlines()
    assert "phase_already_admitted" in lines[-1]
    assert (
        json.loads(lines[-2])["campaign"]["publication_waived_for_this_attempt_only"]
        is False
    )
