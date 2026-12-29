"""Preserve qualification evidence bytes, failure order and confinement."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters import enterprise as writers
from packet_tracer_mcp.application import use_cases
from packet_tracer_mcp.application.use_cases.qualify_cp_scale_live import (
    CPScaleLivePointResult,
    CPScaleLiveQualification,
    CPScalePointStatus,
)
from packet_tracer_mcp.application.use_cases.qualify_cp_scale_offline import (
    CPScaleOfflineQualification,
)
from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.scenarios.cp_scale import CPScalePoint


def _offline() -> CPScaleOfflineQualification:
    return CPScaleOfflineQualification(
        EnterpriseIntent(name="Málaga"), blocking_issues=["sin conexión"]
    )


def _point() -> CPScaleLivePointResult:
    return CPScaleLivePointResult(
        CPScalePoint.A, 2, 0, CPScalePointStatus.BLOCKED, errors=["sin conexión"]
    )


def _digest(path: Path) -> str:
    data = path.read_bytes()
    # Path.write_text uses the host's native line separator.
    normalized = data.replace(b"\r\n", b"\n")
    assert data == normalized.replace(b"\n", os.linesep.encode())
    return hashlib.sha256(normalized).hexdigest()


def test_report_bytes_and_fallback_directories(tmp_path: Path) -> None:
    """Keep the original JSON bytes, including different Unicode policies."""
    live = CPScaleLiveQualification([_point()], 0, "cerró")
    assert writers.write_cp_scale_offline_artifacts(_offline(), tmp_path) == (
        tmp_path / "offline"
    )
    assert (
        writers.write_cp_scale_live_artifacts(
            qualification=live, base_dir=tmp_path, run_name=".."
        )
        == tmp_path / "live"
    )
    # Captured with the original writers at 535751ba, before separating storage.
    assert {
        path.relative_to(tmp_path).as_posix(): _digest(path)
        for path in tmp_path.rglob("*.json")
    } == {
        "offline/intent.json": "e6e0d6d67b94386565a0c7e06c84c1ba1d47b1e316244a61e8921787396bb68b",
        "offline/summary.json": "ff2cd9737d5912f5643da7f75570b266da58e34e527dc7b10514a04b42d2ce9d",
        "live/point-a.json": "54661a656f0c0b448104c27605e7a57752c5ba8d6d7c60273060aec298ed02b9",
        "live/summary.json": "851ab140086ab5cf89c307e946de73eb8609dd6eab331b26ac78f9a69a213f58",
    }


class _BrokenSummary(CPScaleOfflineQualification):
    def compact_summary(self) -> dict[str, object]:
        raise ValueError("summary unavailable")


def test_offline_summary_failure_precedes_first_payload(tmp_path: Path) -> None:
    """Create the run directory, then gather all inputs before rendering any."""
    broken = _BrokenSummary(_offline().intent)
    with pytest.raises(ValueError, match="summary unavailable"):
        writers.write_cp_scale_offline_artifacts(broken, tmp_path, "run")
    assert list((tmp_path / "run").iterdir()) == []
    (tmp_path / "blocked").touch()
    with pytest.raises(FileExistsError):
        writers.write_cp_scale_offline_artifacts(broken, tmp_path, "blocked")


@dataclass(frozen=True)
class _BrokenPoint(CPScaleLivePointResult):
    unencodable: object = field(default_factory=object)


def _broken_live() -> CPScaleLiveQualification:
    second = _BrokenPoint(CPScalePoint.B, 3, 0, CPScalePointStatus.BLOCKED)
    return CPScaleLiveQualification([_point(), second], 0, "stopped")


def test_live_serialization_failure_preserves_only_prior_files(tmp_path: Path) -> None:
    """Keep the summary and previous point if a later point cannot be rendered."""
    with pytest.raises(TypeError, match="not JSON serializable"):
        writers.write_cp_scale_live_artifacts(_broken_live(), tmp_path, "run")
    assert {path.name for path in (tmp_path / "run").iterdir()} == {
        "summary.json",
        "point-a.json",
    }


def test_live_path_refusal_precedes_point_serialization(tmp_path: Path) -> None:
    """Reject a redirected file before trying to render the invalid second point."""
    run = tmp_path / "run"
    run.mkdir()
    external = tmp_path / "outside.json"
    try:
        (run / "point-b.json").symlink_to(external)
    except OSError as error:
        pytest.skip(f"Symbolic links unavailable: {error}")
    with pytest.raises(ValueError, match="fuera del directorio base"):
        writers.write_cp_scale_live_artifacts(_broken_live(), tmp_path, "run")
    assert (run / "point-a.json").is_file()
    assert not external.exists()


def test_injected_storage_owns_every_path_effect(tmp_path: Path) -> None:
    """Return storage's result without touching disk or consuming inputs twice."""
    projected: list[tuple[str, str, str]] = []
    destination = tmp_path / "in-memory"

    def collect(base_dir, run_name, *, fallback, artifacts):
        for item in artifacts:
            projected.append((fallback, item.filename, item.render()))
        return destination

    live = CPScaleLiveQualification([_point()], 0, "cerró")
    assert (
        use_cases.write_cp_scale_offline_artifacts(collect, _offline(), tmp_path)
        == destination
    )
    assert (
        use_cases.write_cp_scale_live_artifacts(collect, live, tmp_path, "run")
        == destination
    )
    assert [(kind, filename) for kind, filename, _ in projected] == [
        ("offline", "intent.json"),
        ("offline", "summary.json"),
        ("live", "summary.json"),
        ("live", "point-a.json"),
    ]
    assert "Málaga" in projected[0][2]
    assert "cerr\\u00f3" in projected[2][2]
    assert "sin conexión" in projected[3][2]
    assert list(tmp_path.iterdir()) == []
