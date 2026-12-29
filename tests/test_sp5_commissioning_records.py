"""Pin the pre-extraction commissioning bytes using synthetic inputs only."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import pytest

from packet_tracer_mcp.adapters.enterprise import prepare_server_pt_commissioning
from packet_tracer_mcp.application.ports import server_pt_commissioning as records
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    ServerPtCommissioningBundle,
)
from packet_tracer_mcp.application.use_cases.prequalify_server_pt import (
    ServerPtPrequalificationResult,
)
from packet_tracer_mcp.application.use_cases.qualify_port_inventories import (
    PortInventoryMeasurement,
    PortInventoryQualificationResult,
    PortInventoryTarget,
)
from packet_tracer_mcp.application.use_cases.server_pt_phase_grant import (
    ServerPtPhaseGrant,
)
from packet_tracer_mcp.infrastructure.persistence.server_pt_commissioning_store import (
    ServerPtCommissioningStore,
)

_Record = TypeVar("_Record")
_ATTEMPT = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
_MARKER = "COLD_HTTP_" + _ATTEMPT


def _grant() -> ServerPtPhaseGrant:
    return ServerPtPhaseGrant(
        phase="setup",
        authorization_id="synthetic",
        attempt_id=_ATTEMPT,
        marker=_MARKER,
        deployment_id="server-pt-c31-" + _ATTEMPT,
        source_sha="a" * 40,
        source_tree="b" * 40,
        ci_run_id=1,
        ci_url="https://example.test/1",
        process_id=1,
        process_path="test",
        process_incarnation="test",
        max_operations=1,
        max_seconds=1,
    )


def _preliminary() -> ServerPtPrequalificationResult:
    sample = PortInventoryMeasurement(
        PortInventoryTarget("Server-PT"), True, True, "Server-PT", ("FastEthernet0",)
    )
    return ServerPtPrequalificationResult(
        port_qualification=PortInventoryQualificationResult(
            measurements=(sample,), restored=True
        ),
        errors=["trunk_probe_error:ValueError"],
    )


def test_use_cases_export_the_same_types_the_store_consumes():
    """Keep public imports bound to the shared record types."""
    assert records.ServerPtCommissioningBundle is ServerPtCommissioningBundle
    assert records.ServerPtPrequalificationResult is ServerPtPrequalificationResult
    assert records.ServerPtPhaseGrant is ServerPtPhaseGrant


def test_bundle_keeps_exact_bytes_and_refuses_damage(tmp_path):
    """Preserve the original setup input bytes."""
    store = ServerPtCommissioningStore(tmp_path)
    _check_round_trip(
        prepare_server_pt_commissioning(30, _MARKER),
        store.save_bundle,
        store.load_bundle,
        "b5dc946ab78cdb8158622f2dbcbdae40ad3100d2a6f7856f8b21aab4c8043981",
    )


def test_prequalification_keeps_exact_bytes_and_refuses_damage(tmp_path):
    """Preserve the original measurement and error bytes."""
    store = ServerPtCommissioningStore(tmp_path)
    _check_round_trip(
        _preliminary(),
        store.save_prequalification,
        store.load_prequalification,
        "315b9899f89a8e6c4441c59c7935dfbf95fed29f1c8c1b22e69d08ace522b0c4",
    )


def test_setup_grant_keeps_exact_bytes_and_refuses_damage(tmp_path):
    """Preserve field order and defaults of the setup grant."""
    store = ServerPtCommissioningStore(tmp_path)
    _check_round_trip(
        _grant(),
        store.save_phase_grant,
        lambda attempt: store.load_phase_grant(attempt, "setup"),
        "8027257ae3f844e07494fa5fc6a758a2ade360ec007b9ae5dc3071994e749e22",
    )


def _check_round_trip(
    value: _Record,
    save: Callable[[str, _Record], Path],
    load: Callable[[str], _Record],
    digest: str,
) -> None:
    """Reject overwrites and corrupted records even with a previously valid digest."""
    path = save(_ATTEMPT, value)
    observed = path.read_bytes()
    assert hashlib.sha256(observed).hexdigest() == digest
    assert path.with_suffix(".sha256").read_bytes() == (digest + "\n").encode("ascii")
    assert load(_ATTEMPT) == value
    with pytest.raises(ValueError, match="already exists"):
        save(_ATTEMPT, value)
    assert path.read_bytes() == observed
    path.write_bytes(observed + b" ")
    with pytest.raises(ValueError, match="bytes changed"):
        load(_ATTEMPT)


def test_phase_grant_attempt_mismatch_cannot_create_a_record(tmp_path):
    """Reject another attempt's grant before opening the campaign directory."""
    store = ServerPtCommissioningStore(tmp_path)
    with pytest.raises(ValueError, match="attempt mismatch"):
        store.save_phase_grant("a" * 32, _grant())
    assert not list(tmp_path.iterdir())


def test_invalid_predecessor_path_cannot_write_a_copy(tmp_path, monkeypatch):
    """Reject an invalid predecessor path without creating index history."""
    store = ServerPtCommissioningStore(tmp_path)
    store.save_prequalification(_ATTEMPT, _preliminary())
    index = store.refresh_index()
    original = index.read_bytes()
    predecessor = store.index_predecessor()
    predecessor["path"] = None
    monkeypatch.setattr(store, "index_predecessor", lambda: predecessor)
    with pytest.raises(ValueError, match="invalid archive predecessor path"):
        store.preserve_index()
    assert index.read_bytes() == original
    assert not (index.parent / "index-history").exists()
