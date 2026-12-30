"""Check full-profile placement against independently compiled CP-SCALE devices."""

from copy import deepcopy
from itertools import combinations

import pytest

from packet_tracer_mcp.domain.catalog.agent_devices import agent_device_type
from packet_tracer_mcp.domain.catalog.devices import resolve_model
from scripts.closed_layout import project_layout
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)


@pytest.fixture(scope="module")
def original() -> list[dict]:
    """Use the logical design before any deployment projection."""
    data = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version="9.0.1.0858"
    )
    assert data.valid
    devices = []
    for d in data.topology.devices:
        model = resolve_model(d.model)
        assert model
        devices.append(
            dict(
                name=d.name, model=d.model, type=agent_device_type(model), x=d.x, y=d.y
            )
        )
    return devices


def test_only_centers_change(original: list[dict]) -> None:
    """Retain identity, order and the original inventory, even on repeat calls."""
    before = deepcopy(original)
    rows = project_layout(original)
    assert before == original
    assert rows == project_layout(rows) == project_layout(original[::-1])[::-1]
    assert len({(r["x"], r["y"]) for r in rows}) == 314
    for row, old in zip(rows, original, strict=True):
        assert row is not old and row == dict(old, x=row["x"], y=row["y"])
        assert 120 <= row["x"] <= 3780 and 100 <= row["y"] <= 3200


def _boxes(row: dict) -> tuple[tuple[int, ...], tuple[int, ...]]:
    # Observed center offsets, with conservative estimates for laptops,
    # printers and the uncentered Things. Reserve 8 px per character.
    x, y = row["x"], row["y"]
    if row["type"] == 27:
        icon = (x, y, x + 54, y + 52)
    else:
        w, h = {
            0: (23, 15),
            1: (36, 18),
            7: (51, 11),
            8: (23, 18),
            12: (26, 20),
            16: (36, 18),
            17: (30, 21),
        }[row["type"]]
        icon = (x - w, y - h, x + w, y + h)
    center = (icon[0] + icon[2]) // 2
    half = 4 * len(row["name"])
    return icon, (center - half, icon[3] + 2, center + half, icon[3] + 20)


def test_icon_and_label_clearance(original: list[dict]) -> None:
    """Keep all 628 estimated rectangles on the canvas and mutually disjoint."""
    boxes = [box for row in project_layout(original) for box in _boxes(row)]
    assert len(boxes) == 628
    for x, y, right, bottom in boxes:
        assert 0 < x < right < 3900 and 0 < y < bottom < 3300
    for (x, y, r, b), (u, v, s, t) in combinations(boxes, 2):
        assert r <= u or s <= x or b <= v or t <= y


def test_campus_hierarchy(original: list[dict]) -> None:
    """Preserve WAN ordering, layer order and zone-specific access cohorts."""
    rows = project_layout(original)
    x = {d["name"]: d["x"] for d in rows}
    y = {d["name"]: d["y"] for d in rows}
    assert x["Router3"] < x["Router4"] < x["Router0"]
    assert y["Router4"] == y["Router0"] < y["Router3"]
    assert y["Router3"] < y["Switch3"] < min(y[n] for n in y if n.startswith("SMALL-"))
    for i in range(3, 7):
        switch = f"MLS{i}"
        assert (
            y["Router0"]
            < y["MLS7"]
            < y[switch]
            < min(y[n] for n in y if f"-{switch}-" in n)
        )
    previous = 0
    for zone, pair in zip("ABCD", ((4, 5), (6, 7), (8, 9), (0, 1)), strict=True):
        clients = [n for n in x if f"-ZONE-{zone}-" in n]
        first, second = (f"Switch{i}" for i in pair)
        assert (
            y["Router4"]
            < y["Switch10"]
            < y[first]
            == y[second]
            < min(y[n] for n in clients)
        )
        left, right = sorted({x[n] for n in clients})
        assert previous < left < x[first] < right < x[second]
        assert all(x[n] == left for n in clients if "-PC-" in n)
        assert all(x[n] == right for n in clients if "-PHONE-" in n)
        previous = x[second]


def test_closed_inventory_only(original: list[dict]) -> None:
    """Do not project a sample, a duplicate or an unrelated topology."""
    for rows in (
        original[:14],
        [original[0]] * 314,
        [*original[:-1], dict(original[-1], name="unknown")],
    ):
        with pytest.raises(ValueError):
            project_layout(rows)
