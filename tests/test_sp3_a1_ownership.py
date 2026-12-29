"""A1 synthetic ownership control. No desktop access or launch authority."""

from dataclasses import dataclass, replace
from itertools import permutations

import pytest

# Freeze synthetic assignments before the challenge. Handle identities are
# opaque generations, independent of titles, focus and observed list counts.
_TARGET, _DECOY = "pc2", "pc1"
_ORDER = (_TARGET, _DECOY, _DECOY, _TARGET)
_ACCOUNTS = {_TARGET: "recipient", _DECOY: "decoy"}
_WINDOWS = {_TARGET: "handle-a", _DECOY: "handle-b"}
_BOTH = frozenset(_WINDOWS.values())


@dataclass(frozen=True)
class _Observation:
    """One hide, restore and focus observation of a previously bound PC."""

    device: str
    before_account: str
    after_account: str
    visible_before: frozenset[str]
    visible_hidden: frozenset[str]
    visible_restored: frozenset[str]
    focused: str
    same_session: bool
    visible_rows: int


def _matches(trace):
    """Check only the assignment control within a synthetic session."""
    return len(trace) == len(_ORDER) and all(
        row.same_session is True
        and row.device == row.focused == device
        and row.before_account == row.after_account == _ACCOUNTS[device]
        and row.visible_before == row.visible_restored == _BOTH
        and row.visible_hidden == _BOTH - {_WINDOWS[device]}
        for device, row in zip(_ORDER, trace, strict=True)
    )


def _trace(handles, accounts):
    return [
        _Observation(
            pc,
            accounts[pc],
            accounts[pc],
            _BOTH,
            _BOTH - {handles[pc]},
            _BOTH,
            pc,
            True,
            0,
        )
        for pc in _ORDER
    ]


def test_indistinguishable_empty_views_require_both_independent_bindings():
    """All swaps preserve distinct windows and zero counts. Only one is correct."""
    for windows in permutations(_WINDOWS.values()):
        for users in permutations(_ACCOUNTS.values()):
            handles = dict(zip(_WINDOWS, windows, strict=True))
            accounts = dict(zip(_ACCOUNTS, users, strict=True))
            rows = _trace(handles, accounts)
            assert len(set(handles.values())) == 2
            assert all(row.visible_rows == 0 for row in rows)
            assert _matches(rows) == (handles == _WINDOWS and accounts == _ACCOUNTS)


@pytest.mark.parametrize("index", range(len(_ORDER)))
def test_each_visibility_challenge_must_be_attributed_and_restored(index):
    """Reject a decoy substitution, focus drift, missing edges and stale handles."""
    trace = _trace(_WINDOWS, _ACCOUNTS)
    assert _matches(trace)
    assert not _matches(trace[:index] + trace[index + 1 :])
    original = trace[index]
    other = _TARGET if original.device == _DECOY else _DECOY
    for change in (
        {"device": other},
        {"focused": other},
        {"same_session": False},
        {"before_account": _ACCOUNTS[other]},
        {"after_account": _ACCOUNTS[other]},
        {"visible_before": frozenset()},
        {"visible_hidden": _BOTH},
        {"visible_hidden": frozenset()},
        {"visible_hidden": _BOTH - {_WINDOWS[other]}},
        {"visible_restored": _BOTH | {"foreign"}},
        {"visible_restored": _BOTH - {_WINDOWS[original.device]}},
    ):
        trace[index] = replace(original, **change)
        assert not _matches(trace)
