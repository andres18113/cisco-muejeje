"""Replay synthetic Overview text without a browser or a running simulator."""

import hashlib
import json

import pytest

from tests.agent_panel_fixtures import BUILD, FIXTURE, panel_html
from tests.agent_panel_visible import compare_visible

_DATA = json.loads(FIXTURE.read_bytes())
_CASES = _DATA["cases"]


def _check(visible, **changes):
    clock = dict(checkpoint_ms=100, captured_ms=110, now_ms=120, max_age_ms=20)
    args = dict(clock, build=BUILD, after_two=True)
    return compare_visible(visible, **(args | changes))


@pytest.mark.parametrize("resource", [False, True])
def test_fixture_tracks_both_assembled_pages(tmp_path, resource):
    """Stale fixtures fail CI even if the optional browser is absent."""
    page = panel_html(tmp_path, resource)
    assert _DATA["scope"] == "SYNTHETIC_CHROMIUM"
    assert hashlib.sha256(page.encode()).hexdigest() == _DATA["html_sha256"]


@pytest.mark.parametrize("channel", ["dom", "ax"])
@pytest.mark.parametrize(
    "key,initial,after",
    [
        ("idle", "READY_IDLE", "STALE"),
        ("hello", "INCORRECT", "STALE"),
        ("two", "INCORRECT", "READY_TWO"),
        ("unavailable", "UNAVAILABLE", "UNAVAILABLE"),
        ("mobile", "INCONCLUSIVE", "INCONCLUSIVE"),
    ],
)
def test_capture_at_both_boundaries(key, initial, after, channel):
    """Only the appropriate complete view may pass at either checkpoint."""
    sample = _CASES[key][channel]
    assert _check(sample, after_two=False) == initial
    assert _check(sample) == after
    if channel == "ax":
        assert _check(sample[1:]) == after  # Descendant names without the root.
        assert _check(["", *sample, " "]) == after


@pytest.mark.parametrize(
    "before,after",
    [
        ("2 total", "1 total"),
        ("2 total", "12 total"),
        ("2 total", "02 total"),
        ("2 total", "2 total 2 total"),
        ("Ready", "Working"),
        ("Ready", "Not Ready"),
        ("9.0.1.0858", "9.0.1.0859"),
        ("0\nDevices", "1\nDevices"),
        ("0\nLinks", "false\nLinks"),
        ("0\nPorts", "—\nPorts"),
        ("2\ttopology.observe", "1\ttopology.observe"),
        ("topology.observe", "topologyXobserve"),
        ("hello", "hello2"),
        ("Completed", "Refused"),
        ("Completed", "Completed Completed"),
        ("14 ms", "-1 ms"),
        ("14 ms", "NaN ms"),
        ("14 ms", "14 seconds"),
    ],
)
def test_wrong_values_never_pass(before, after):
    """Check exact counts, identity, outcome and receipt order."""
    text = _CASES["two"]["dom"]
    assert before in text
    assert _check(text.replace(before, after, 1)) == "INCORRECT"


def test_match_rows_in_order_with_variable_nonnegative_duration():
    """Timings can vary, but repeated or reordered operations cannot pass."""
    text = _CASES["two"]["dom"].replace("14 ms", "125000 ms")
    assert _check(text.replace("\n", "\r\n")) == "READY_TWO"
    lines = text.splitlines()
    first, second = lines[-3:-1]
    for rows in ([second, first], [first, first], [first, second, second]):
        assert _check("\n".join(lines[:-3] + rows + lines[-1:])) == "INCORRECT"


@pytest.mark.parametrize("token", ["Ready", "2 total", "hello", "Completed", "14 ms"])
def test_repeated_accessibility_names_are_not_deduplicated(token):
    """Preserve the known parent/text pairs and reject extra or divergent names."""
    names = _CASES["two"]["ax"]
    i = names.index(token)
    assert _check([*names[:i], token, *names[i:]]) == "INCORRECT"
    assert _check([*names[:i], "invalid", *names[i + 1 :]]) == "INCORRECT"


@pytest.mark.parametrize(
    "changes,expected",
    [
        ({"captured_ms": 99}, "STALE"),
        ({"now_ms": 131}, "STALE"),
        ({"now_ms": 130}, "READY_TWO"),
        ({"checkpoint_ms": True}, "INCONCLUSIVE"),
        ({"captured_ms": 121}, "INCONCLUSIVE"),
        ({"max_age_ms": 0}, "INCONCLUSIVE"),
        ({"build": BUILD[:10]}, "INCONCLUSIVE"),
        ({"build": "f" * 64}, "INCORRECT"),
        ({"after_two": 1}, "INCONCLUSIVE"),
    ],
)
def test_identity_and_freshness_are_caller_bound(changes, expected):
    """A matching view cannot lend freshness or identity to another capture."""
    assert _check(_CASES["two"]["dom"], **changes) == expected


def test_absent_partial_or_invalid_names_are_inconclusive(capsys):
    """Never echo unknown UI text, coerce invalid types or infer missing evidence."""
    for sample in (None, [], False, ["Ready"], ["2 total"], [""] * 257, "x" * 16385):
        assert _check(sample) == "INCONCLUSIVE"
    names = _CASES["two"]["ax"]
    assert _check([*names, False]) == "INCONCLUSIVE"
    assert _check([*names, "private-fixture"]) == "INCORRECT"
    assert capsys.readouterr() == ("", "")
