"""Check timestamp rules on captured process evidence without a running host."""

import pytest

from packet_tracer_mcp.domain.enterprise.services.server_pt_process_exit import (
    _retirement_census_proven,
)


class _Index(int):
    """An integer subclass is not a recorded JSON number."""


@pytest.mark.parametrize(
    ("started", "answered", "expected"),
    [
        (0, 0, True),
        (0, 0.5, True),
        (0.5, 1, True),
        (1.5, 1.5, True),
        (10**340, 10**340, True),
        (-1, 1, False),
        (3, 2.99, False),
        (None, 1, False),
        (1, None, False),
        (False, 1, False),
        (1, True, False),
        (_Index(1), 2, False),
        (1, _Index(2), False),
        ("1", 2, False),
        (1, "2", False),
        (float("nan"), 1, False),
        (1, float("nan"), False),
        (float("-inf"), 1, False),
        (1, float("inf"), False),
    ],
)
def test_terminal_census_needs_ordered_monotonic_readings(started, answered, expected):
    """Keep the boundary at JSON numeric values without coercion."""
    reading = {
        "started_monotonic_s": started,
        "answered_monotonic_s": answered,
        "count": 0,
        "error": "",
        "processes": [],
        "findings": [],
    }
    assert (
        _retirement_census_proven(
            {"process_incarnation": "2026-12-29T12:00:00Z"},
            {"process_census_readings": [reading], "process_count": 0},
        )
        is expected
    )
