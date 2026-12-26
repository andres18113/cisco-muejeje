"""Authorization time is part of the server evidence deadline."""

import pytest
from test_sp3b4_monitor import _run, _sample


@pytest.mark.parametrize("phase", ["before_read", "after_read"])
def test_expiry_during_authorization(phase):
    """A slow approval cannot admit a late read or its returning evidence."""
    reads = []
    now = 0
    waiting = False

    def wait(_):
        nonlocal waiting
        waiting = True

    def guard():
        nonlocal now
        if (phase == "before_read" and waiting) or len(reads) == 2:
            now = 30
        return False

    def read(i, _):
        reads.append(i)
        return _sample(i, "exact")

    result = _run(read, clock=lambda: now, cancelled=guard, wait=wait)
    assert result.status == "INCONCLUSIVE"
    assert reads == ([] if phase == "before_read" else [1, 2])
    assert len(result.samples) == (1 if phase == "before_read" else 2)


def test_authorize_each_read_without_repeating_the_post_read_check():
    """One initial check, then a fresh guard before and after each read."""
    events = []

    def read(i, _):
        events.append("read")
        return _sample(i)

    result = _run(
        read,
        cancelled=lambda: events.append("guard") or False,
        wait=lambda _: events.append("wait"),
    )
    assert result.status == "INCONCLUSIVE"
    assert events == ["guard"] + ["wait", "guard", "read", "guard"] * 16
