"""Replay the two published CP-SCALE PSE measurements through the normal catalog."""

from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli.cp_scale_poe_history import restore_cp_scale_poe
from packet_tracer_mcp.infrastructure.execution.cp_scale_live_backend import (
    CPScaleCapabilityAdapters,
)

ROOT = Path(__file__).resolve().parents[1]
BUILD = "9.0.1.0858"
HASHES = (
    "0cf67146a9d171336697831bf164babcdeed419988389cd3ad26ad3638cf14d1",
    "db9dcff4aea13d0209a360056733eba52465c4308a80d9fb3a34fd82260c784c",
)


def test_poe_replay_restores_only_published_model_scopes(tmp_path):
    """A fresh runtime catalog admits canonical composition with both historical pins."""
    adapter = CPScaleCapabilityAdapters(tmp_path)
    assert restore_cp_scale_poe(ROOT, adapter.store, BUILD) == HASHES
    observed = adapter.store.list_runtime(BUILD)
    assert {s.stable_hash() for s in observed} == set(HASHES)
    assert {
        (r.model, r.observed_value) for s in observed for r in s.session.results
    } == {("3560-24PS", 21), ("3650-24PS", 11)}
    assert all(s.reusable and s.inventory_restored for s in observed)
    composed = adapter.compose(packet_tracer_version=BUILD)
    assert composed.valid, composed.issues
    assert (len(composed.topology.devices), len(composed.topology.links)) == (314, 219)
    with pytest.raises(ValueError):
        restore_cp_scale_poe(ROOT, adapter.store, BUILD)


@pytest.mark.parametrize("defect", ["version", "first", "second", "promotion"])
def test_wrong_build_or_changed_archive_prevents_any_publication(
    tmp_path, monkeypatch, defect
):
    """A dropped or modified record cannot yield even one partial grant."""
    source = (
        "poe3b-router0-a-3560-21-20260910T115410Z-c1f8b38d",
        "poe3b-router0-b-3650-11-poe3i-r2-20260912T163446Z-454b0dda",
    )
    target = source[defect != "first"]
    name = "promotion.json" if defect == "promotion" else "evidence.json"
    read = Path.read_bytes

    def damaged(path):
        raw = read(path)
        return raw + b" " if path.parent.name == target and path.name == name else raw

    monkeypatch.setattr(Path, "read_bytes", damaged)
    adapter = CPScaleCapabilityAdapters(tmp_path)
    with pytest.raises(ValueError):
        restore_cp_scale_poe(
            ROOT, adapter.store, "9.0.1" if defect == "version" else BUILD
        )
    assert not adapter.store.base_dir.exists()


def test_windows_checkout_of_pinned_artifacts(tmp_path, monkeypatch):
    """The same Git inputs can be materialized with CRLF in Windows."""
    read = Path.read_bytes

    def windows_bytes(path):
        raw = read(path)
        if path.name in {"evidence.json", "promotion.json"}:
            return raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        return raw

    monkeypatch.setattr(Path, "read_bytes", windows_bytes)
    assert (
        restore_cp_scale_poe(ROOT, CPScaleCapabilityAdapters(tmp_path).store, BUILD)
        == HASHES
    )
