"""A prior protected hold must precede any setup observation for a new operation."""

from dataclasses import replace

import pytest
from test_sp3b5_submission import _grant, _service
from test_sp3b6_authorization import BLOCKED, VERIFIED, _Harness, _Ledger
from test_sp3b6_store import IDENTITY, REQUEST

from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailResult,
    mail_operation_keys,
)
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailOperationStore,
    MailReportStore,
)


@pytest.mark.parametrize("kind", [MailOperationStore, MailReportStore])
@pytest.mark.parametrize("timing", ["prior", "during_setup"])
def test_foreign_hold_blocks_submission_even_if_setup_already_started(
    tmp_path, kind, timing
):
    """An early hold prevents observation and a late hold still prevents execution."""
    local, remote = tmp_path / "local", tmp_path / "remote"
    local.mkdir()
    remote.mkdir()
    owner = _Harness(local)
    first = kind.create_guarded(local, IDENTITY, SQLiteMailWitness(remote))
    second = kind.open_guarded(local, IDENTITY, SQLiteMailWitness(remote))
    if timing == "prior":
        assert first.reserve(*REQUEST)
    else:

        def race(_):
            owner.steps.append("setup")
            return first.reserve(*REQUEST)

        owner.setup = race
    assert owner.open(second).execute(owner.request) == BLOCKED
    assert owner.steps == ([] if timing == "prior" else ["setup"])
    assert first.has_unresolved()
    assert second.lookup(*mail_operation_keys(owner.grant)[:2]) is None


@pytest.mark.parametrize("state", [None, 0, 1, "clear", OSError()])
def test_uncertain_ledger_read_denies_setup(tmp_path, state):
    """Only an explicit False can admit a new request on the guarded path."""

    class Fault(_Ledger):
        def has_unresolved(self):
            if isinstance(state, Exception):
                raise state
            return state

    h = _Harness(tmp_path)
    ledger = Fault()
    assert h.open(ledger).execute(h.request) == BLOCKED
    assert h.steps == [] and ledger.row is None


@pytest.mark.parametrize("visible", [False, True])
def test_reservation_appearing_at_admission_is_history(tmp_path, visible):
    """The losing process still needs its current status permission."""
    h = _Harness(tmp_path)
    binding = mail_operation_keys(h.grant)[2]

    class Race(_Ledger):
        def has_unresolved(self):
            self.row = (binding, "UNKNOWN", "UNKNOWN", "UNKNOWN")
            h.policy = replace(h.policy, status=visible)
            return True

    assert h.open(Race()).execute(h.request) == (
        MailResult("UNKNOWN", "UNKNOWN", "UNKNOWN") if visible else BLOCKED
    )
    assert h.steps == []


def test_prior_result_never_probes_admission(tmp_path):
    """Historical reads and duplicates make no further setup or admission call."""
    h = _Harness(tmp_path)
    ledger = _Ledger()
    assert h.open(ledger).execute(h.request) == VERIFIED
    h.steps.clear()

    def unexpected():
        pytest.fail("History used the admission path")

    ledger.has_unresolved = unexpected
    assert h.open(ledger).status(*h.keys) == VERIFIED
    assert h.open(ledger).execute(h.request) == VERIFIED
    assert h.steps == []


def test_private_ledger_is_still_independent_of_session_holds(tmp_path):
    """The private unguarded ledger keeps its original unique-key rules."""
    ledger = MailOperationStore.create(tmp_path, IDENTITY)
    assert ledger.reserve(*REQUEST) and ledger.has_unresolved()
    grant, calls = _grant(), []
    service = _service(ledger, grant, calls)
    assert service.execute(grant.request) == VERIFIED
    assert service.execute(grant.request) == VERIFIED
    assert calls == ["send"]


@pytest.mark.parametrize("invalid", [None, 0, 1, "off"])
def test_missing_guard_mode_cannot_downgrade_to_private(invalid):
    """A malformed mode is not explicit private storage."""
    ledger = _Ledger()
    ledger.guarded = invalid
    grant, calls = _grant(), []
    service = _service(ledger, grant, calls)
    assert service.execute(grant.request) == BLOCKED
    assert calls == [] and ledger.row is None
