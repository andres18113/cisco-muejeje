"""Resolve observed model/type contradictions without treating request aliases as evidence."""

import shutil

import pytest

from packet_tracer_mcp.domain.catalog.agent_devices import (
    QUALIFIED_AGENT_TYPES,
    agent_device_type,
)
from packet_tracer_mcp.domain.catalog.aliases import MODEL_ALIASES
from packet_tracer_mcp.domain.catalog.devices import ALL_MODELS, resolve_model
from packet_tracer_mcp.shared.constants import PT_DEVICE_TYPE
from tests.agent_deviceplan import _probe
from tests.test_agent_enterprise import _audit, _Engine, _fixture
from tests.test_agent_enterprise import bundle as bundle
from tests.test_agent_enterprise import canonical as canonical


@pytest.mark.parametrize(
    ("category", "variant", "count"),
    [
        ("pc", "printer", 8),
        ("laptop", "pc", 3),
        ("accesspoint", "wireless_end_device", 17),
        ("iot", "wireless_end_device", 95),
    ],
)
def test_unqualified_categories_do_not_override_exact_models(
    canonical, bundle, category, variant, count
):
    """Exercise plausible alternative enum values without claiming a native observation."""
    data = _fixture(canonical)
    changed = 0
    for d in data["devices"].values():
        model = resolve_model(d["model"])
        if model.category != category or model.pt_type == "PC-PT":
            continue
        assert d["type"] == PT_DEVICE_TYPE[category]
        d["type"] = PT_DEVICE_TYPE[variant]
        changed += 1
    assert changed == count
    if category == "pc":
        assert {
            d["type"] for d in data["devices"].values() if d["model"] == "Printer-PT"
        } == {10}
    agent = _Engine(bundle, data)
    report = _audit(agent, canonical)
    assert report["code"] == "MATCH" and report["verified"] is False
    assert len(agent.requests) == 3


@pytest.mark.parametrize(
    ("model", "enum", "code"),
    [
        ("printer", 10, "DRIFT"),
        ("Printer-PT", 45, "INVALID_DEVICE"),
    ],
)
def test_unsupported_model_still_requires_exact_name_and_valid_type(
    canonical, bundle, model, enum, code
):
    """A valid request alias is not an observed model, and reserved types remain guarded."""
    data = _fixture(canonical)
    row = next(d for d in data["devices"].values() if d["model"] == "Printer-PT")
    row.update(model=model, type=enum)
    agent = _Engine(bundle, data)
    report = _audit(agent, canonical)
    assert report["code"] == code and report["verified"] is False
    assert len(agent.requests) == 1


@pytest.mark.skipif(not shutil.which("node"), reason="Requires synthetic IPC in Node")
def test_observed_type_table_matches_exact_assembled_guard():
    """Exercise every enum on stock names and raw aliases without calling addDevice."""
    names = sorted(set(ALL_MODELS) | set(MODEL_ALIASES))
    devices = [
        dict(name="probe", model=m, type=k, x=0, y=0) for m in names for k in range(41)
    ]
    results = _probe(dict(pt="9.0.1.0858", devices=devices, modules=[], links=[]))[
        "creation"
    ]
    assert set(results) == {"MODEL_UNAVAILABLE", "REACHED_ENTRY"}
    admitted = {
        (d["model"], d["type"])
        for d, code in zip(devices, results, strict=True)
        if code == "REACHED_ENTRY"
    }
    assert admitted == set(QUALIFIED_AGENT_TYPES.items())
    assert len(admitted) == 8
    for alias, target_model in MODEL_ALIASES.items():
        if alias != target_model:
            assert alias not in QUALIFIED_AGENT_TYPES
        if target_model in QUALIFIED_AGENT_TYPES:
            resolved = resolve_model(alias)
            assert resolved.pt_type == target_model
            assert agent_device_type(resolved) == QUALIFIED_AGENT_TYPES[target_model]


@pytest.mark.parametrize("kind", [41, 2000])
def test_unknown_radio_type_is_observable_only(canonical, bundle, kind):
    """Keep unqualified wireless types outside the creation rules during a read."""
    data = _fixture(canonical)
    webcam = next(d for d in data["devices"].values() if d["model"] == "Webcam")
    webcam.update(type=kind, x=100001.5)
    result = _audit(_Engine(bundle, data), canonical)
    assert result["code"] == "MATCH" and result["verified"] is False
