"""Characterize the Git observations consumed by CP-SCALE checkpoint policy."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from packet_tracer_mcp.application.cp_scale_live.checkpoint import (
    CPScaleCheckpoint,
    CPScaleCheckpointDecision,
    CPScaleCheckpointRepository,
)
from packet_tracer_mcp.application.cp_scale_live.errors import (
    CanonicalLiveFailure,
    CPScaleStageFailure,
)
from packet_tracer_mcp.application.use_cases.qualify_cp_scale_live import (
    CPScaleRepositoryState,
)
from packet_tracer_mcp.infrastructure.execution import cp_scale_live_backend as backend

_HEAD = "b" * 40
_SOURCE = "a" * 40
_OBSERVATIONS = (
    (["branch", "--show-current"], "feature/runtime-ripv2"),
    (["rev-parse", "--abbrev-ref", "@{upstream}"], "cisco/feature/runtime-ripv2"),
    (["rev-parse", "HEAD"], _HEAD),
    (["rev-parse", "@{upstream}"], _HEAD),
    (["status", "--porcelain"], ""),
    (
        [
            "diff",
            "--quiet",
            _SOURCE,
            "--",
            "src",
            "tests",
            "tools/cp_scale_canonical_live.py",
            "docs/reference/cp-scale/diseno_logico_IMP.md",
            "docs/reference/cp-scale/topologia_completa_IMP.md",
        ],
        "",
    ),
)


def _reader(monkeypatch, root: Path, *, diff: int = 0, fail: int | None = None):
    calls: list[list[str]] = []

    def run(command, *, cwd, check, capture_output, text):
        index = len(calls)
        args, output = _OBSERVATIONS[index]
        calls.append(command)
        assert cwd == root
        assert command == ["git", *args]
        assert capture_output and text
        assert check is (index != 5)
        if index == fail:
            raise subprocess.CalledProcessError(128, command)
        return subprocess.CompletedProcess(
            command,
            diff if index == 5 else 0,
            stdout=output + "\n",
            stderr="comparison error\n",
        )

    monkeypatch.setattr(backend.subprocess, "run", run)
    reader = backend.CPScaleCheckpointRepositoryReader(root)
    assert not calls
    return reader, calls


@pytest.mark.parametrize("diff", [0, 1])
def test_resume_compares_original_source_and_preserves_scope(
    tmp_path, monkeypatch, diff
):
    """Only a clean repository with unchanged governed files may advance."""
    reader, calls = _reader(monkeypatch, tmp_path, diff=diff)
    persistence = Mock()
    checkpoint = CPScaleCheckpoint(
        repository=reader, console=Mock(), persistence=persistence
    )
    resumed = checkpoint.resume(_SOURCE)
    assert len(calls) == 6
    assert resumed.repository == CPScaleCheckpointRepository(
        CPScaleRepositoryState(
            branch="feature/runtime-ripv2",
            upstream="cisco/feature/runtime-ripv2",
            head=_HEAD,
        ),
        _HEAD,
        False,
        bool(diff),
    )
    assert resumed.error == (
        "Checkpoint may not advance: Governed source changed after the LIVE process started."
        if diff
        else ""
    )
    assert not persistence.mock_calls


@pytest.mark.parametrize("fail", [0, 1, 2])
def test_incomplete_git_identity_cannot_leave_partial_evidence(
    tmp_path, monkeypatch, fail
):
    """Drop all three identity fields when any required observation fails."""
    reader, calls = _reader(monkeypatch, tmp_path, fail=fail)
    state = reader.read()
    assert len(calls) == fail + 1
    assert state.error
    assert state == CPScaleRepositoryState(
        error=str(subprocess.CalledProcessError(128, calls[-1]))
    )


@pytest.mark.parametrize("fail", [3, 4, 5])
def test_checkpoint_command_failure_preserves_cause(tmp_path, monkeypatch, fail):
    """Stop after the first unreadable checkpoint comparison."""
    reader, calls = _reader(monkeypatch, tmp_path, fail=fail)
    with pytest.raises(
        CanonicalLiveFailure, match=r"^Checkpoint repository revalidation failed:"
    ) as exc:
        reader.resumed(_SOURCE)
    assert len(calls) == fail + 1
    assert isinstance(exc.value.__cause__, subprocess.CalledProcessError)
    assert exc.value.partial_stage is None


def test_failed_diff_is_distinct_from_changed_source(tmp_path, monkeypatch):
    """Keep an indeterminate diff separate from either accepted diff status."""
    reader, calls = _reader(monkeypatch, tmp_path, diff=128)
    with pytest.raises(
        CanonicalLiveFailure,
        match=r"^Governed source comparison failed: comparison error$",
    ):
        reader.resumed(_SOURCE)
    assert len(calls) == 6


def test_checkpoint_decision_and_failure_keep_their_wire_values():
    """Keep existing string representations and the original stage failure."""
    decision = CPScaleCheckpointDecision.RETAIN
    assert str(decision) == f"{decision}" == "CPScaleCheckpointDecision.RETAIN"
    assert decision.value == "retain"
    stage = CPScaleStageFailure("sample", "failed")
    assert CanonicalLiveFailure("failure", partial_stage=stage).partial_stage is stage


def test_application_and_reader_share_the_same_checkpoint_and_failure_types():
    """Preserve every existing import of the repository and failure types."""
    from packet_tracer_mcp.application.ports import cp_scale_failure as failures
    from packet_tracer_mcp.application.ports import cp_scale_repository as repositories

    assert repositories.CPScaleRepositoryState is CPScaleRepositoryState
    assert repositories.CPScaleCheckpointRepository is CPScaleCheckpointRepository
    assert failures.CanonicalLiveFailure is CanonicalLiveFailure
    assert failures.CPScaleStageFailure is CPScaleStageFailure
