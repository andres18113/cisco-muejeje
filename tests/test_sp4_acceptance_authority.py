"""SP-4 public acceptance spends one bounded grant per reviewed episode."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from test_sp2_registered_verification import SHA, TREE, verification

from packet_tracer_mcp.adapters.cli import server_pt_commissioning as cli
from packet_tracer_mcp.application.use_cases import sp4_acceptance as live
from packet_tracer_mcp.application.use_cases import sp4_measurement as probe
from packet_tracer_mcp.application.use_cases.server_pt_campaign import (
    CAMPAIGNS,
    SP4_LIVE_CAMPAIGN,
)
from packet_tracer_mcp.application.use_cases.server_pt_campaign_ledger import (
    CampaignAllowance,
    allowance_for,
)
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    FileCampaignCoordinator,
)
from packet_tracer_mcp.infrastructure.persistence.server_pt_commissioning_store import (
    ServerPtCommissioningStore,
)
from tests import test_sp2_registered_authority as helpers

NOW = datetime(2026, 12, 25, tzinfo=UTC)


def _opening(episode, sha=SHA, tree=TREE):
    proof = dict(
        verification(sha, tree),
        review_closed=True,
        review_sha256="7" * 64,
        scope=live.ID,
        launcher="8" * 64,
        wrapper="9" * 64,
    )
    return dict(
        live.scope(episode),
        kind="episode_opening",
        campaign_id=live.ID,
        episode=episode,
        charter_sha256=live.CHARTER,
        source_sha=sha,
        source_tree=tree,
        source_upstream_head=sha,
        execution_purpose="experimental",
        tests_run=[proof],
        instance_token="a" * 32,
        ci_run_id=0,
        launch_reservation_sha256="b" * 64,
        launcher_sha256=proof["launcher"],
        awake_wrapper_sha256=proof["wrapper"],
        opened_at_utc=NOW.isoformat(),
        question="Public web access",
        stop_rule="Stop on uncertainty",
    )


@pytest.mark.parametrize(
    "number,operations,seconds", [(1, 3000, 2400), (2, 4500, 3900)]
)
def test_fixed_allocations(number, operations, seconds):
    """Later episodes cannot use earlier savings or commissioned probe grants."""
    assert CAMPAIGNS[live.ID] is SP4_LIVE_CAMPAIGN
    assert SP4_LIVE_CAMPAIGN.publication_required
    assert allowance_for(live.ID) == CampaignAllowance(8000, 9000, 500, 1500)
    assert len({probe.ATTEMPT, live.attempt_id_for(1), live.attempt_id_for(2)}) == 3
    opening = _opening(number)
    assert live.valid_opening(opening, number)
    assert opening["allocated_operations"] == operations
    assert opening["allocated_seconds"] == seconds + 600
    for field in (
        *live.scope(number),
        "episode",
        "source_sha",
        "source_tree",
        "charter_sha256",
        "launcher_sha256",
        "awake_wrapper_sha256",
        "instance_token",
        "source_upstream_head",
        "campaign_id",
        "ci_run_id",
    ):
        assert not live.valid_opening({**opening, field: None}, number), field
    for field in (
        "scope",
        "review_closed",
        "review_sha256",
        "local_checks",
        "launcher",
        "wrapper",
    ):
        proof = {**opening["tests_run"][0], field: None}
        assert not live.valid_opening({**opening, "tests_run": [proof]}, number), field
    assert live.attempt_id_for(True) is None
    assert live.attempt_id_for(3) is None


def test_single_qualification_grant():
    """An open attempt admits only its fixed grant in the setup window."""
    records = {"episode-0001-opening": _opening(1)}
    attempt = live.attempt_id_for(1)
    args = dict(
        episode=1,
        attempt_id=attempt,
        phase="qualification",
        operations=3000,
        seconds=2400,
        now=NOW + timedelta(seconds=300),
    )
    assert live.grant_observation(records, **args) == ("", 300)
    for key, value in dict(
        phase="cleanup",
        operations=3001,
        seconds=2401,
        episode=2,
        attempt_id=probe.ATTEMPT,
        now=NOW + timedelta(seconds=301),
    ).items():
        assert live.grant_observation(records, **{**args, key: value})[0], key
    records["episode-0001-closing"] = {}
    assert live.bound_opening(records, 1, attempt) is None


def test_e2_needs_successful_same_source_first_episode():
    """A cleanly retired stop or a different commit cannot authorize E2."""
    first = _opening(1)
    second = _opening(2)
    attempt = live.attempt_id_for(2)
    records = {"episode-0001-opening": first, "episode-0002-opening": second}
    assert live.bound_opening(records, 2, attempt) is None
    close = dict(
        kind="episode_closing",
        episode=1,
        attempt_id=live.attempt_id_for(1),
        stage="SP4-E1",
        cleanup_state="verified_clean",
        outcome="completed",
        qualification_outcome="completed",
        source_sha=SHA,
        source_tree=TREE,
        unsettled_phases=[],
        exit_disposition="exited",
        qualification_exit=0,
        retirement_exit=0,
    )
    records["episode-0001-closing"] = close
    assert live.bound_opening(records, 2, attempt) == second
    for key in close:
        records["episode-0001-closing"] = {**close, key: None}
        assert live.bound_opening(records, 2, attempt) is None, key
    records["episode-0001-closing"] = close
    for mismatch in [_opening(2, "c" * 40), _opening(2, tree="c" * 40)]:
        records["episode-0002-opening"] = mismatch
        assert live.bound_opening(records, 2, attempt) is None


def test_activation_and_single_use_reservation(tmp_path, monkeypatch):
    """Only a verified P4 predecessor admits E1, even across checkout roots."""
    source = replace(
        helpers.SOURCE, branch=live.BRANCH, upstream="cisco/" + live.BRANCH
    )
    monkeypatch.setattr(cli, "repository_identity", lambda _: source)
    coordinator = FileCampaignCoordinator(tmp_path / "shared")
    monkeypatch.setattr(cli, "FileCampaignCoordinator", lambda: coordinator)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_opening(1, source.head, source.tree)), encoding="utf-8")
    args = [
        "--campaign",
        "sp4-live",
        "--charter",
        "docs/engineering/change-briefs/server-pt-sp4-acceptance.md",
        "--episode",
        "1",
        "--open-episode",
        "--episode-plan",
        str(plan),
    ]
    for name, expected in [("first", 0), ("second", 2)]:
        root = tmp_path / name
        root.mkdir()
        env = {"PT_MCP_GOVERNED_ROOT": str(root)}
        assert cli.main(args, environ=env) == 2
        prior = ServerPtCommissioningStore(root, probe.ID)
        prior.save_ledger_record(
            "episode-0001-closing",
            dict(
                attempt_id=probe.ATTEMPT,
                stage="SP4-P",
                cleanup_state="verified_clean",
                exit_disposition="exited",
                qualification_exit=0,
                retirement_exit=0,
                unsettled_phases=[],
            ),
        )
        prior.save_ledger_record(
            f"episode-0001-{probe.ATTEMPT}-qualification-result",
            dict(outcome="completed"),
        )
        prior.refresh_index()
        monkeypatch.setattr(
            live, "PRIOR_INDEX", hashlib.sha256(prior.index_bytes()).hexdigest()
        )
        assert cli.main(args, environ=env) == 2
        stopped = ServerPtCommissioningStore(root, live.STOPPED_ID)
        stopped.save_ledger_record("episode-0001-closing", dict(outcome="stopped"))
        stopped.refresh_index()
        assert cli.main(args, environ=env) == 2
        monkeypatch.setattr(
            live, "STOPPED_INDEX", hashlib.sha256(stopped.index_bytes()).hexdigest()
        )
        assert cli.main(args, environ=env) == expected
        assert cli.main(args, environ=env) == 2
        assert cli.main([*args[:5], "2", *args[6:]], environ=env) == 2
