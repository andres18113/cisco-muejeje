"""One isolated CP-SCALE repeat under the SP-4 launch and source authority."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

from ...application.cp_scale_live import CPScaleLiveRequest, CPScaleProcessObservation
from ...application.cp_scale_live.checkpoint import (
    CPScaleCheckpoint,
    CPScaleCheckpointDecision,
    CPScaleCheckpointPrompt,
    CPScaleCheckpointResumption,
)
from ...application.cp_scale_live.errors import CanonicalLiveFailure
from ...application.use_cases.compose_cp_scale_canonical import (
    CPScaleCanonicalTarget,
    canonical_cp_scale_target_contract,
)
from ...application.use_cases.server_pt_process_evidence import (
    SERVER_PT_BUILD,
    observed_process_findings,
)
from ...application.use_cases.sp4_acceptance import attempt_id_for
from ...infrastructure.execution.cp_scale_live_preflight import (
    GitCPScaleRepositoryReader,
    PowerShellPacketTracerProcessReader,
)
from ...infrastructure.execution.server_pt_process_control import (
    PowerShellOwnedProcessControl,
)
from ...infrastructure.persistence.campaign_coordination import (
    LOCK_NAME,
    FileCampaignCoordinator,
)
from ...shared.utils import resolve_within
from .sp2_registered_authority import launch_reservation_matches

BRANCH = "feature/server-pt-sp4-https-dns"
UPSTREAM = "cisco/feature/server-pt-sp4-https-dns"
ATTEMPT = hashlib.sha256(b"SP4-CP-SCALE-04").hexdigest()[:32]
TARGET = CPScaleCanonicalTarget.FULL_QUALIFICATION
CHECKPOINTS = tuple(
    stage.value
    for stage in canonical_cp_scale_target_contract(TARGET).execution_stages[:-1]
)
ACTIVE_SECONDS = 6000


def _record(folder: Path, name: str, limit: int = 16384) -> dict[str, Any]:
    path = resolve_within(folder, name)
    if path != folder / name or not path.is_file():
        raise ValueError("Missing or redirected CP-SCALE evidence.")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Oversized CP-SCALE evidence.")
    record = json.loads(data)
    if not isinstance(record, dict):
        raise ValueError("Malformed CP-SCALE evidence.")
    return record


def _hex(value: object, length: int) -> bool:
    return (
        isinstance(value, str)
        and len(value) == length
        and re.fullmatch(r"[a-f0-9]+", value) is not None
    )


def _check_grant(root: Path, folder: Path, opening: dict[str, Any]) -> None:
    proof = _record(folder, "verification.json")
    seal = _record(folder, "e2-seal.json", 4 * 1024 * 1024)
    charter = resolve_within(
        root, "docs", "engineering", "change-briefs", "server-pt-sp4-cp-scale.md"
    )
    if (
        proof.get("scope") != "SP4-CP-SCALE-04"
        or proof.get("approved_target") != TARGET.value
        or proof.get("sha") != opening["source_sha"]
        or proof.get("tree") != opening["source_tree"]
        or proof.get("review_closed") is not True
        or not _hex(proof.get("review_sha256"), 64)
        or proof["review_sha256"] != opening.get("review_sha256")
        or not _hex(proof.get("launcher"), 64)
        or proof["launcher"] != opening.get("launcher_sha256")
        or proof.get("charter_sha256")
        != hashlib.sha256(charter.read_bytes()).hexdigest()
        or proof["charter_sha256"] != opening.get("charter_sha256")
        or type(opening.get("max_seconds")) is not int
        or opening["max_seconds"] != 7200
        or type(opening.get("reserve_seconds")) is not int
        or opening["reserve_seconds"] != 1200
    ):
        raise ValueError("SP-4 repeat grant, duration or review mismatch.")
    if (
        seal.get("attempt") != attempt_id_for(2)
        or not _hex(seal.get("sha"), 40)
        or not _hex(seal.get("tree"), 40)
        or seal["sha"] == opening["source_sha"]
        or seal["sha"] != proof.get("e2_sha")
        or seal["tree"] != proof.get("e2_tree")
        or not isinstance(seal.get("manifest"), str)
        or not seal["manifest"]
        or seal.get("digest") != hashlib.sha256(seal["manifest"].encode()).hexdigest()
        or seal["digest"] != proof.get("e2_manifest_sha256")
        or seal["digest"] != opening["e2_manifest_sha256"]
    ):
        raise ValueError("SP-4 E2 receipt is missing or inconsistent.")
    checks = proof.get("local_checks")
    if (
        not isinstance(checks, dict)
        or set(checks) != {"linux_affected", "windows_affected", "quality_gate"}
        or any(
            not isinstance(row, dict)
            or type(row.get("exit")) is not int
            or row["exit"] != 0
            or not _hex(row.get("log_sha256"), 64)
            for row in checks.values()
        )
    ):
        raise ValueError("Missing or unsuccessful SP-4 local checks.")


@dataclass
class SP4Repeat:
    """Hold one reservation and the next permitted canonical checkpoint."""

    root: Path
    run_dir: Path
    opening: dict[str, Any]
    launch: dict[str, Any]
    deadline: float
    next_checkpoint: int = 0

    @classmethod
    def claim(cls, root: Path, request: CPScaleLiveRequest) -> SP4Repeat:
        """Bind the exact SP-4 grant and exclusively create its output directory."""
        auth = request.live_authorization
        sha = request.expected_head
        if (
            not re.fullmatch(r"[a-f0-9]{40}", sha)
            or request.packet_tracer_version != SERVER_PT_BUILD
            or request.target_stage != TARGET
            or request.retain_on_full_verification is not False
            or auth is None
            or auth.target != TARGET
            or auth.authorized_sha != sha
        ):
            raise ValueError("This request does not authorize the SP-4 full repeat.")
        root = root.resolve(strict=True)
        folder = resolve_within(root, "data", "sp4-cp-scale-04")
        if folder != root / "data" / "sp4-cp-scale-04":
            raise ValueError("Redirected SP-4 evidence root.")
        opening = _record(folder, "opening.json")
        launch = _record(folder, "launch.json")
        shared = (
            "review_sha256",
            "launcher_sha256",
            "charter_sha256",
            "max_seconds",
            "reserve_seconds",
            "source_sha",
            "source_tree",
            "authorization",
            "attempt_id",
            "opened_at_utc",
            "launch_reservation_sha256",
            "e2_manifest_sha256",
        )
        if (
            opening.get("source_sha") != sha
            or opening.get("attempt_id") != ATTEMPT
            or opening.get("authorization")
            != f"SP4-CP-SCALE-04/full-qualification/{sha}"
            or not _hex(opening.get("source_tree"), 40)
            or not _hex(opening.get("e2_manifest_sha256"), 64)
            or any(
                key not in opening or opening[key] != launch.get(key) for key in shared
            )
            or not all(
                isinstance(launch.get(key), str) and launch[key]
                for key in (
                    "process_path",
                    "process_incarnation",
                    "command_line",
                    "main_window_title",
                )
            )
            or type(launch.get("pid")) is not int
            or launch["pid"] <= 0
            or launch.get("created_by_campaign") is not True
            or launch.get("workspace_kind") != "disposable_declared"
            or launch.get("launch_method") != "Start-Process"
        ):
            raise ValueError("The SP-4 launch does not match the opening.")
        if not isinstance(opening["opened_at_utc"], str):
            raise ValueError("Missing SP-4 opening time.")
        opened = datetime.fromisoformat(opening["opened_at_utc"])
        if opened.tzinfo is None:
            raise ValueError("Unqualified opening time.")
        spent = (datetime.now(UTC) - opened).total_seconds()
        instance = cls(
            root, folder / "run", opening, launch, monotonic() + ACTIVE_SECONDS - spent
        )
        instance.verify_scope()
        instance.run_dir.mkdir(exist_ok=False)
        return instance

    def verify_scope(self) -> None:
        """Recheck the published source, exclusive claim, launch and time budget."""
        if monotonic() >= self.deadline:
            raise ValueError("Only the CP-SCALE cleanup reserve remains.")
        source = GitCPScaleRepositoryReader().read(self.root)
        if (
            source.error
            or source.dirty is not False
            or source.dirty_error
            or source.upstream_head_error
            or source.source_tree_error
            or source.head != self.opening["source_sha"]
            or source.upstream_head != source.head
            or source.branch != BRANCH
            or source.upstream != UPSTREAM
            or source.source_tree != self.opening["source_tree"]
        ):
            raise ValueError("The published SP-4 source changed.")
        _check_grant(self.root, self.run_dir.parent, self.opening)
        coordinator = FileCampaignCoordinator()
        scope = coordinator.scope.resolve(strict=True)
        launch_name = f"launch-{ATTEMPT}.json"
        reservation = _record(scope, launch_name)
        lock = _record(scope, LOCK_NAME)
        if (
            not launch_reservation_matches(
                coordinator, self.opening, ATTEMPT, self.launch
            )
            or any(
                lock.get(k) != reservation.get(k)
                for k in ("holder", "attempt_id", "pid")
            )
            or self.opening != _record(self.run_dir.parent, "opening.json")
            or self.launch != _record(self.run_dir.parent, "launch.json")
        ):
            raise ValueError("The SP-4 reservation or launch evidence changed.")

    def read(self) -> CPScaleProcessObservation:
        """Preserve canonical process checks and additionally bind the owned PID."""
        self.verify_scope()
        process = PowerShellPacketTracerProcessReader().read()
        if process.error or len(process.processes) != 1:
            raise ValueError("CP-SCALE requires exactly one observable Packet Tracer.")
        row = process.processes[0]
        observed = PowerShellOwnedProcessControl().observe(self.launch["pid"])
        evidence = {
            **self.launch,
            "observed_command_line": observed.command_line,
            "observed_main_window_title": observed.main_window_title,
        }
        if (
            row.pid != self.launch["pid"]
            or row.executable_path != self.launch["process_path"]
            or SERVER_PT_BUILD not in (row.product_version, row.file_version)
            or self.launch["command_line"] != observed.command_line
            or observed_process_findings(evidence, observed)
            or monotonic() >= self.deadline
        ):
            raise ValueError("CP-SCALE lacks the owned blank launch identity.")
        return process

    def decide(self, prompt: CPScaleCheckpointPrompt) -> CPScaleCheckpointDecision:
        """Admit only the next checkpoint of the authorized full sequence."""
        if (
            self.next_checkpoint >= len(CHECKPOINTS)
            or prompt.stage != CHECKPOINTS[self.next_checkpoint]
        ):
            raise CanonicalLiveFailure("Unexpected SP-4 CP-SCALE checkpoint.")
        try:
            self.read()
        except (KeyError, ValueError, OSError) as exc:
            raise CanonicalLiveFailure(
                "SP-4 checkpoint ownership or authority lost."
            ) from exc
        self.next_checkpoint += 1
        print(
            json.dumps({"event": "SP4_CHECKPOINT_CONTINUE", "stage": prompt.stage}),
            flush=True,
        )
        return CPScaleCheckpointDecision.CONTINUE


class SP4Checkpoint(CPScaleCheckpoint):
    """Keep canonical publication while binding resume to the SP-4 source."""

    def resume(self, session_source_head: str) -> CPScaleCheckpointResumption:
        """Refuse any changed source, branch, upstream or unobservable checkpoint."""
        result = self.repository.resumed(session_source_head)
        source = result.repository
        invalid = (
            source.error
            or source.branch != BRANCH
            or source.upstream != UPSTREAM
            or source.head != session_source_head
            or result.upstream_head != session_source_head
            or result.dirty is not False
            or result.governed_source_changed is not False
        )
        return CPScaleCheckpointResumption(
            result, "SP-4 checkpoint source changed." if invalid else ""
        )
