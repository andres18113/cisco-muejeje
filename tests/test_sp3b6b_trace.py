"""Exercise durable, bounded and replayable evidence with no simulator."""

from dataclasses import replace

import pytest
from test_sp3b6_store import IDENTITY, REQUEST
from test_sp3b6_store import roots as roots

from packet_tracer_mcp.domain.enterprise.models.mail_trace import MailSample, MailTrace
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    SQLiteMailWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailOperationStore,
    MailReportStore,
)

EMPTY = MailSample(0, 0, (0, 0), (0, 0))
MATCH = MailSample(1, 800, (0, 1), (0, 1))
LAST = replace(MATCH, sequence=2, elapsed_ms=1700)
TRACE = MailTrace(
    "VERIFIED", "native_return", "VERIFIED", "two_exact_samples", (EMPTY, MATCH, LAST)
)


def test_reject_false_positive_trace():
    """All accepted samples must be consistent with the bounded reader."""
    assert TRACE.valid("dispatch_and_observe")
    assert not TRACE.valid("dispatch_only")
    assert not TRACE.valid("other")
    for change in (
        dict(dispatch_reason="anything"),
        dict(dispatch="UNKNOWN"),
        dict(copy="FAILED"),
        dict(copy_reason="other"),
        dict(samples=()),
        dict(samples=(EMPTY, MATCH)),
        dict(samples=(EMPTY, MATCH, LAST, LAST)),
    ):
        assert not replace(TRACE, **change).valid("dispatch_and_observe")
    for index, sample in enumerate(TRACE.samples):
        for change in (
            dict(sequence=True),
            dict(elapsed_ms=40000),
            dict(elapsed_ms=40001),
            dict(counts=(True, 0)),
            dict(matches=(1, 0)),
            dict(counts=(0, 2)),
            dict(elapsed_ms=-1),
        ):
            rows = list(TRACE.samples)
            rows[index] = replace(sample, **change)
            assert not replace(TRACE, samples=tuple(rows)).valid("dispatch_and_observe")


@pytest.mark.parametrize("loss", [False, True])
def test_store_seals_evidence_and_outcome_in_one_transition(roots, loss):
    """A visible copy cannot settle unknown transport work or free a sender."""
    root, independent = roots
    witness = SQLiteMailWitness(independent)
    ledger = MailReportStore.create_guarded(root, IDENTITY, witness)
    assert ledger.reserve(*REQUEST)
    assert ledger.lookup(*REQUEST[:2]) == (
        REQUEST[2],
        "UNKNOWN",
        "UNKNOWN",
        "UNKNOWN",
        None,
    )
    with pytest.raises(ValueError):
        ledger.finish(*REQUEST[:3], "VERIFIED", "VERIFIED", "VERIFIED")
    trace = (
        replace(TRACE, dispatch="UNKNOWN", dispatch_reason="response_unavailable")
        if loss
        else TRACE
    )
    outcomes = (trace.dispatch, trace.copy, trace.dispatch)
    with pytest.raises(ValueError):
        ledger.finish(
            *REQUEST[:3], *outcomes, trace=replace(trace, copy_reason="private-canary")
        )
    assert ledger.finish(*REQUEST[:3], *outcomes, trace=trace)
    ledger = MailReportStore.open_guarded(root, IDENTITY, witness)
    assert ledger.has_unresolved() is loss
    assert ledger.lookup(*REQUEST[:2]) == (REQUEST[2], *outcomes, trace)
    assert not ledger.finish(*REQUEST[:3], *outcomes, trace=trace)
    with pytest.raises(OSError):
        MailOperationStore.open_guarded(root, IDENTITY, witness)
    assert all(b"private-canary" not in f.read_bytes() for f in root.iterdir())
