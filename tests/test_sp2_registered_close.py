"""Closing a registered SP-2 episode, and revalidating it before the next one.

The CLI closes each public profile against its own opening, grant, sealed
result, owned exit and census. The capacity episode may open only after the
mixed close is verified again from the indexed store. The records are
synthetic, and they grant no native claim.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli import server_pt_commissioning as commissioning
from packet_tracer_mcp.adapters.cli import sp2_registered_authority as authority
from packet_tracer_mcp.application.use_cases import sp2_registered_acceptance as policy
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    stage_definition,
)
from packet_tracer_mcp.infrastructure.persistence.server_pt_commissioning_store import (
    ServerPtCommissioningStore,
)
from tests.test_sp2_registered_verification import verification

REPOSITORY = Path(__file__).resolve().parents[1]
CHARTER = (
    REPOSITORY
    / "docs/reference/server-pt/assignments/Prompt_SP2_Registered_Acceptance_07.md"
)
PRIOR = (
    REPOSITORY / "docs/reference/server-pt/evidence/sp2-generalized-dhcp-relay-01"
    "/e10/store/cc423f961af6c86f4917687541af4133"
)

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
SOURCE = {"source_sha": "a" * 40, "source_tree": "b" * 40}


def _at(seconds: float) -> str:
    return (NOW + timedelta(seconds=seconds)).isoformat()


class _Campaign:
    """A root holding everything the CLI would have indexed for one episode."""

    def __init__(self, root: Path, monkeypatch, episode: int) -> None:
        monkeypatch.setattr(policy, "CAPACITY_MANIFEST_SHA256", "e" * 64)
        self.root, self.episode = root, episode
        self.profile = policy.episode_for(episode)
        self.attempt = policy.attempt_id_for(episode)
        self.store = ServerPtCommissioningStore(root, policy.CAMPAIGN_ID)
        self.identity = {
            "campaign_id": policy.CAMPAIGN_ID,
            "charter_sha256": policy.CHARTER_SHA256,
            "execution_purpose": "experimental",
            **SOURCE,
        }
        mailbox = root / "mailbox"
        mailbox.mkdir()
        monkeypatch.setattr(commissioning, "_MAILBOX_DIR", lambda: mailbox)
        monkeypatch.setattr(authority, "capacity_parent_refusal", lambda _: "")
        monkeypatch.setattr(authority, "accepted_capacity_refusal", lambda *_: "")

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW + timedelta(seconds=225)

        monkeypatch.setattr(commissioning, "datetime", Clock)
        self._ledger()
        self._qualification()
        self._retirement()
        self.closing = {
            **SOURCE,
            "attempt_id": self.attempt,
            "stage": self.profile.stage.value,
            "cleanup_state": "verified_clean",
            "qualification_exit": 0,
            "retirement_exit": 0,
            "exit_disposition": "exited",
            **self._census(),
        }
        self.store.refresh_index()

    def _ledger(self) -> None:
        stem = f"episode-{self.episode:04d}"
        phase = {
            "episode": self.episode,
            "attempt_id": self.attempt,
            "phase": "qualification",
        }
        definition = stage_definition(self.profile.stage.value)
        self.store.save_ledger_record(
            stem + "-opening",
            {
                "kind": "episode_opening",
                "episode": self.episode,
                "opened_at_utc": _at(0),
                **self.identity,
                "parent_manifest_sha256s": list(policy.pins()),
                "profile_id": self.profile.stage.value,
                "profile_version": policy.PROFILE_VERSION,
                "build": policy.BUILD,
                "channel": policy.CHANNEL,
                "lifecycle_limits": {"before_seconds": 600, "after_seconds": 600},
                "ci_run_id": 0,
                "source_upstream_head": SOURCE["source_sha"],
                "launch_reservation_sha256": "c" * 64,
                "tests_run": [verification(*SOURCE.values())],
                "attempt_ids": [self.attempt],
                "targets": list(definition.fixture_names),
                "permitted_effects": [f"qualification:{self.profile.stage.value}"],
                "allocated_operations": self.profile.operations,
                "allocated_seconds": self.profile.allocated_seconds,
            },
        )
        base = f"{stem}-{self.attempt}-qualification"
        self.store.save_ledger_record(
            base + "-admission",
            {
                **phase,
                **SOURCE,
                "kind": "phase_admission",
                "admitted_at_utc": _at(100),
                "granted_operations": self.profile.operations,
                "granted_seconds": self.profile.seconds,
                "draws_protected": False,
                "before_qualification_seconds": 100,
                "before_limit_seconds": 600,
            },
        )
        self.store.save_ledger_record(
            base + "-result",
            {
                **phase,
                "kind": "phase_result",
                "recorded_at_utc": _at(210),
                "used_operations": 300,
                "active_seconds": 105,
                "outcome": "completed",
            },
        )

    def _qualification(self) -> None:
        artifacts = self.root / "data/services/synthetic"
        artifacts.mkdir(parents=True)
        for label in ("qualification-record", "product-record"):
            path = artifacts / f"{label}.json"
            path.write_bytes(b'{"fixture":true}')
            self.store.register_external_source(self.attempt, label, path)
        self.store.save_phase_status(
            self.attempt,
            "qualification",
            {
                "episode": self.episode,
                "attempt_id": self.attempt,
                "phase": "qualification",
                "campaign_id": policy.CAMPAIGN_ID,
                "outcome": "completed",
                "ledger_result": "recorded",
                "stage": self.profile.stage.value,
                "run_id": "synthetic-public",
                "record_path": str(artifacts / "qualification-record.json"),
                "operations_used": 300,
                "active_seconds": 105,
                "restoration_proven": True,
                "workspace_baseline_observed": True,
                "workspace_baseline_empty": True,
                "effects_dispatched": True,
            },
        )
        self.store.save_archive_admission(self.attempt, "qualification")

    def _retirement(self) -> None:
        launch = json.loads((PRIOR / "process-launch.json").read_bytes())
        exit_record = json.loads((PRIOR / "process-exit.json").read_bytes())
        claim = exit_record["retirement_claim"] | {"attempt_id": self.attempt}
        self.store.save_process_launch(self.attempt, launch | self.identity)
        path = self.store.save_process_exit(
            self.attempt,
            exit_record
            | self.identity
            | {"observed_at_utc": _at(220), "retirement_claim": claim},
        )
        self.store.save_retirement_claim_release(
            self.attempt,
            claim["holder"],
            {
                "campaign_id": policy.CAMPAIGN_ID,
                "attempt_id": self.attempt,
                "claim_holder": claim["holder"],
                "released": True,
                "release_findings": [],
                "retirement_result_before_release": 0,
                "observed_at_utc": _at(221),
            },
        )
        self.store.update_current_status(
            {
                "phase": "retirement",
                "outcome": "exited",
                "attempt_id": self.attempt,
                "process_id": exit_record["pid"],
                "ownership_basis": exit_record["ownership_basis"],
                "exit_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )

    @property
    def census_path(self) -> Path:
        return (
            self.root / "data/services/sp2-governed" / self.attempt / "exit-census.json"
        )

    def _census(self) -> dict[str, str]:
        self.census_path.parent.mkdir(parents=True)
        self.census_path.write_text(
            json.dumps(
                {
                    "campaign_lock_present": False,
                    "error": "",
                    "pending": [],
                    "processes": [],
                    "attempt_id": self.attempt,
                    "source_sha": SOURCE["source_sha"],
                    "observed_at_utc": _at(222),
                }
            ),
            encoding="utf-8",
        )
        return {
            "exit_census_path": self.census_path.relative_to(self.root).as_posix(),
            "exit_census_sha256": hashlib.sha256(
                self.census_path.read_bytes()
            ).hexdigest(),
        }

    def close(self) -> int:
        document = self.root / "closing.json"
        document.write_text(json.dumps(self.closing), encoding="utf-8")
        return commissioning.main(
            [
                "--close-episode",
                "--campaign",
                policy.ALIAS,
                "--charter",
                str(CHARTER),
                "--episode",
                str(self.episode),
                "--episode-closing",
                str(document),
            ],
            environ={"PT_MCP_GOVERNED_ROOT": str(self.root)},
        )

    @property
    def closed(self) -> dict[str, object]:
        return self.store.ledger_records()[f"episode-{self.episode:04d}-closing"]

    def rewrite_closing(self, **change) -> None:
        """Replace the close and rebuild its index, as a consistent forgery."""
        path = self.store.ledger_path_for("episode-0001-closing")
        path.write_text(json.dumps(self.closed | change), encoding="utf-8")
        # The store never re-indexes changed bytes, so a forger starts over.
        (path.parent.parent / "index.json").unlink()
        self.store.refresh_index()


@pytest.mark.parametrize("episode", [1, 2])
def test_each_public_profile_closes_against_its_own_grant(
    tmp_path, monkeypatch, episode
):
    """A complete episode settles as completed and keeps its exact evidence."""
    campaign = _Campaign(tmp_path, monkeypatch, episode)

    assert campaign.close() == 0

    assert campaign.closed["outcome"] == "completed"
    assert campaign.closed["lifecycle"]["findings"] == []
    assert campaign.closed["exit_census_raw"] == campaign.census_path.read_text(
        encoding="utf-8"
    )
    assert campaign.store.verify_index() == ()


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        ({"qualification_exit": 1}, "qualification_exit_unverified"),
        ({"retirement_exit": 2}, "retirement_unverified"),
        ({"exit_census_sha256": "f" * 64}, "exit_census_unverified"),
        ({"stage": "SP2-CAPACITY-PRODUCT"}, "closing_identity_unverified"),
    ],
)
def test_contradicted_public_close_is_recorded_as_stopped(
    tmp_path, monkeypatch, change, finding
):
    """Bad evidence still closes the episode, but never as an acceptance."""
    campaign = _Campaign(tmp_path, monkeypatch, 1)
    campaign.closing |= change

    assert campaign.close() == 1

    assert campaign.closed["outcome"] == "stopped"
    assert finding in campaign.closed["lifecycle"]["findings"]
    assert authority.previous_episode_refusal(tmp_path, 2) == (
        "sp2_public_previous_episode_unverified"
    )


def test_capacity_waits_for_a_verified_mixed_close(tmp_path, monkeypatch):
    """No close refuses, a complete one admits, and later status is irrelevant."""
    campaign = _Campaign(tmp_path, monkeypatch, 1)
    refused = "sp2_public_previous_episode_unverified"
    assert authority.previous_episode_refusal(tmp_path, 1) == ""
    assert authority.previous_episode_refusal(tmp_path, 2) == refused

    assert campaign.close() == 0

    assert authority.previous_episode_refusal(tmp_path, 2) == ""
    # The second launch replaces the projection; the sealed close still stands.
    campaign.store.update_current_status({"phase": "launch", "outcome": "recorded"})
    campaign.store.refresh_index()
    assert authority.previous_episode_refusal(tmp_path, 2) == ""


@pytest.mark.parametrize(
    "change",
    [
        {"process_exit_sha256": "0" * 64},
        {"exit_census_raw": "{}"},
        {"mailbox_at_close": {"pending_count": 1, "error": ""}},
        {"unsettled_phases": ["qualification"]},
        {"qualification_outcome": "stopped"},
        {"outcome": "stopped"},
        {"closed_at_utc": _at(9_000)},
    ],
)
def test_a_reindexed_forged_close_does_not_admit_capacity(
    tmp_path, monkeypatch, change
):
    """A valid index over an altered close is not evidence of a valid close."""
    campaign = _Campaign(tmp_path, monkeypatch, 1)
    assert campaign.close() == 0
    campaign.rewrite_closing(**change)
    assert campaign.store.verify_index() == ()

    assert authority.previous_episode_refusal(tmp_path, 2) == (
        "sp2_public_previous_episode_unverified"
    )


def test_a_changed_original_does_not_admit_capacity(tmp_path, monkeypatch):
    """The census file and the index must still hold their closing bytes."""
    campaign = _Campaign(tmp_path, monkeypatch, 1)
    assert campaign.close() == 0
    campaign.census_path.write_text("{}", encoding="utf-8")

    assert authority.previous_episode_refusal(tmp_path, 2) == (
        "sp2_public_previous_episode_unverified"
    )
