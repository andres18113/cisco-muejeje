"""One indexed lease contract for native reads and SP-2 evidence replay."""

from copy import deepcopy
from itertools import product
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.application.use_cases import (
    sp2_public_acceptance as acceptance,
)
from packet_tracer_mcp.application.use_cases import (
    sp2_public_dhcp_evidence as replay,
)
from packet_tracer_mcp.infrastructure.execution import dhcp_lease_reader as reader


def test_reader_and_public_acceptance_share_the_domain_objects():
    """Keep imports compatible without parallel implementations or subclasses."""
    from packet_tracer_mcp.domain.enterprise.services import dhcp_lease_scan as scan

    assert reader.LeaseReaderContext is scan.LeaseReaderContext
    assert (
        acceptance.LeaseReaderContext
        is replay.LeaseReaderContext
        is scan.LeaseReaderContext
    )
    assert reader.reader_context is scan.reader_context
    assert replay.decode_scan is reader.decode_scan is scan.decode_scan
    assert reader.INDEX_END_SEMANTICS == scan.INDEX_END_SEMANTICS
    assert reader.READER_CONTRACT == scan.READER_CONTRACT
    assert not hasattr(scan, "LEASE_SCAN_SCRIPT")


def _entry(index, kind):
    return {
        "index": index,
        "return_kind": kind,
        "error": "invalid vector subscript" if kind.endswith("throw") else "",
        "row": None,
        "end_semantics": "untrusted",
    }


@pytest.mark.parametrize("first", [0, 13])
@pytest.mark.parametrize("channel", ["file", "http"])
def test_generated_tails_keep_raw_errors_separate_from_a_scoped_end(first, channel):
    """A field error or inconsistent index end cannot complete a finite prefix."""
    context = reader.LeaseReaderContext("a" * 40, "b" * 40, "9.0.1.0858", channel)
    for kinds in product(("null", "throw", "field_throw", "undefined"), repeat=2):
        entries = [_entry(i, kind) for i, kind in enumerate(kinds, first)]
        scan = {"window": 2, "entries": entries}
        original = deepcopy(scan)
        decoded = reader.decode_scan(scan, context, first=first)
        assert scan == original
        native = channel == "file" and kinds == ("throw", "throw")
        expected = (
            "end_throw" if native else "null" if kinds == ("null", "null") else "error"
        )
        assert decoded["termination"] == expected
        assert bool(decoded["scan_error"]) == (expected == "error")
        assert decoded["first_end_index"] == first
        assert decoded["confirming_index"] == first + 1
        for entry in decoded["entries"]:
            assert entry.get("end_semantics") == (
                reader.INDEX_END_SEMANTICS if native else None
            )


@pytest.mark.parametrize("fault", ["index", "field_throw", "summary", "identity"])
def test_public_replay_rechecks_each_claim_against_the_entries(fault):
    """Keep the indexed evidence decisive even when the recorded summary agrees."""
    context = reader.LeaseReaderContext("a" * 40, "b" * 40, "9.0.1.0858", "file")
    pool = SimpleNamespace(max_users=2)
    row = {
        "ipAddress": "192.0.2.1",
        "macAddress": "02:00:00:00:00:01",
        "port": "Fa0",
        "leaseTime": 60,
    }
    row.update(
        {key + "_type": "number" if key == "leaseTime" else "string" for key in row}
    )
    entry = dict(_entry(0, "object"), row=row)
    entries = [entry, *(_entry(i, "throw") for i in range(1, 4))]
    scan = reader.decode_scan({"window": 4, "entries": entries}, context)
    assert replay._scan_rows(scan, None, "", pool, context) == {
        "192.0.2.1": ("020000000001", "Fa0")
    }
    if fault == "index":
        scan["entries"][1]["index"] = True
    elif fault == "field_throw":
        scan["entries"][1]["return_kind"] = "field_throw"
    elif fault == "summary":
        scan["confirming_index"] = 1
    else:
        scan["entries"][1] = dict(entry, index=1)
        scan.update(row_indices=[0, 1], first_end_index=2, confirming_index=3)
    with pytest.raises(ValueError, match="recorded lease rows"):
        replay._scan_rows(scan, None, "", pool, context)
