"""Keep sealed capacity reads apart from the rules that judge their contents."""

import hashlib
import json
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from test_module_boundaries import _edges
from test_sp2_capacity_restored_parent import CENSUS, CLOSING, RESULT, _records

from packet_tracer_mcp.application.ports import packet_tracer_windows as windows
from packet_tracer_mcp.application.use_cases import (
    server_pt_campaign,
    server_pt_campaign_ledger,
    server_pt_process_evidence,
    sp2_capacity_successor,
)
from packet_tracer_mcp.domain.enterprise.services import (
    server_pt_campaign_ledger as rules,
)
from packet_tracer_mcp.domain.enterprise.services import server_pt_process_exit
from packet_tracer_mcp.domain.enterprise.services.sp2_capacity_parent_evidence import (
    settled_parent_totals,
    successful_parent_attempt,
    verify_parent_settlement,
)
from packet_tracer_mcp.domain.enterprise.services.sp2_capacity_stopped_evidence import (
    verify_restored_stop,
)
from packet_tracer_mcp.infrastructure.persistence.sp2_capacity_history import (
    SealedArchive,
)
from packet_tracer_mcp.measurements import sp2_capacity_campaign as contract

REQUIRED = contract.PARENT_REQUIREMENT
ATTEMPT = "a" * 32
SOURCE = {"source_sha": "b" * 40, "source_tree": "c" * 40}
LAST = "episode-0012"
ADMISSION = f"{LAST}-{ATTEMPT}-qualification-admission"
RESULT_12 = f"{LAST}-{ATTEMPT}-qualification-result"


def _ledger():
    """Return twelve closed episodes, the last one a successful attempt."""
    records = {}
    for episode in range(1, 13):
        name = f"episode-{episode:04d}"
        attempt = ATTEMPT if episode == 12 else f"{episode:032x}"
        day = f"2026-12-{episode:02d}T14"
        phase = {"phase": "qualification", "episode": episode, "attempt_id": attempt}
        records |= {
            f"{name}-opening": {
                "kind": "episode_opening",
                "campaign_id": REQUIRED.campaign.campaign_id,
                "charter_sha256": REQUIRED.campaign.charter_sha256,
                "execution_purpose": "experimental",
                "episode": episode,
                "attempt_ids": [attempt],
                "allocated_operations": 3_200,
                "allocated_seconds": 4_800,
                "opened_at_utc": f"{day}:00:00+00:00",
                **SOURCE,
            },
            f"{name}-{attempt}-qualification-admission": {
                "kind": "phase_admission",
                **phase,
                **SOURCE,
                "draws_protected": False,
                "granted_operations": 3_200,
                "granted_seconds": 3_600,
                "admitted_at_utc": f"{day}:01:00+00:00",
            },
            f"{name}-{attempt}-qualification-result": {
                "kind": "phase_result",
                **phase,
                "outcome": "completed" if episode == 12 else "stopped",
                "used_operations": 600,
                "active_seconds": 240,
            },
            f"{name}-closing": {
                "kind": "episode_closing",
                "episode": episode,
                "outcome": "completed" if episode == 12 else "stopped",
                "closed_at_utc": f"{day}:10:00+00:00",
                "qualification_exit": 0,
                "cleanup_state": "verified_clean",
                "unsettled_phases": [],
                **SOURCE,
            },
        }
    return records


def _status():
    return {
        "outcome": "completed",
        "ledger_result": "recorded",
        "campaign_id": REQUIRED.campaign.campaign_id,
        "attempt_id": ATTEMPT,
        "episode": 12,
        "stage": "SP2-MIXED-PRODUCT",
        "restoration_proven": True,
        "operations_used": 600,
        "active_seconds": 240,
    }


def _seal():
    return {
        "phase": "qualification",
        "attempt_id": ATTEMPT,
        "status_sha256": "d" * 64,
    }


def test_the_readers_reach_no_application_code_except_contracts():
    """Follow every import, so a relay cannot hide a use case."""
    graph = defaultdict(set)
    for importer, imported, _eager in _edges():
        graph[importer].add(imported)
    readers = {
        f"infrastructure.persistence.sp2_capacity_{name}"
        for name in ("history", "parent", "stopped_parent")
    }
    reached, pending = set(), list(readers)
    while pending:
        module = pending.pop()
        if module not in reached:
            reached.add(module)
            pending.extend(graph[module])
    assert {name for name in reached if name.startswith("application")} == {
        "application.ports.packet_tracer_windows",
    }
    assert {name for name in reached if name.startswith("measurements")} == {
        "measurements.sp2_capacity_campaign",
    }
    assert {n for n in reached if n.startswith("infrastructure")} == {
        *readers,
        "infrastructure.persistence.sp2_capacity_product_evidence",
    }


def test_application_and_readers_share_one_set_of_facts():
    """Application and archive readers share the original campaign records."""
    for name in vars(contract):
        if name.isupper() and hasattr(sp2_capacity_successor, name):
            assert getattr(sp2_capacity_successor, name) is getattr(contract, name)
    assert sp2_capacity_successor.stopped_parent_pin is contract.stopped_parent_pin
    assert server_pt_campaign.SP2_CAMPAIGN is REQUIRED.campaign is contract.SP2_CAMPAIGN
    assert server_pt_campaign_ledger.SP2_ALLOWANCE is REQUIRED.allowance
    assert (
        server_pt_process_evidence.PT_WINDOW_SIGNATURES is windows.PT_WINDOW_SIGNATURES
    )
    assert (
        windows.OBSERVED_WINDOW_BUILD
        == contract.BUILD
        == server_pt_process_evidence.SERVER_PT_BUILD
    )


def test_the_parent_totals_equal_the_campaign_ledgers():
    """The archive rule and live admission charge one history identically."""
    records = _ledger()
    closed = datetime(2026, 12, 12, 14, 10, tzinfo=UTC)
    totals = settled_parent_totals(records, REQUIRED)
    assert totals == server_pt_campaign_ledger.ledger_totals(
        records, contract.SP2_ALLOWANCE, closed
    )
    assert (totals.committed_operations, totals.committed_seconds) == (7_200, 7_200.0)


@pytest.mark.parametrize(
    ("name", "change", "message"),
    [
        ("episode-0003-closing", None, "missing its closed episode"),
        ("episode-0003-opening", {"charter_sha256": "0" * 64}, "another campaign"),
        ("episode-0003-closing", {"unsettled_phases": ["x"]}, "contradicts"),
        ("episode-0003-closing", {"closed_at_utc": "2026-12-03"}, "invalid ledger"),
        (RESULT_12, None, "contradicts"),
    ],
)
def test_an_unsettled_or_foreign_history_is_refused(name, change, message):
    """Each contradiction is named by the rule that found it."""
    records = _ledger()
    if change is None:
        del records[name]
    else:
        records[name] = records[name] | change
    with pytest.raises(ValueError, match=message):
        settled_parent_totals(records, REQUIRED)


@pytest.mark.parametrize(
    ("name", "change", "members", "message"),
    [
        (f"{LAST}-opening", {"attempt_ids": [ATTEMPT] * 2}, [], "exactly one"),
        (f"{LAST}-closing", {"qualification_exit": False}, [], "not a successful"),
        (f"{LAST}-closing", {"source_tree": "e" * 40}, [], "not a successful"),
        (f"{LAST}-closing", {}, ["store/other/x.json"], "own attempt"),
        (f"{LAST}-extra", {}, [], "one qualification"),
    ],
)
def test_only_one_successful_attempt_is_the_parent(name, change, members, message):
    """Types, identity, archive scope and record inventory all bind."""
    ledger = _ledger()
    ledger[name] = ledger.get(name, {}) | change
    with pytest.raises(ValueError, match=message):
        successful_parent_attempt(ledger, members, REQUIRED)


def test_settlement_is_judged_against_the_injected_requirement():
    """The archive's own claims never choose the campaign they are held to."""
    parent = successful_parent_attempt(_ledger(), ["store/index.json"], REQUIRED)
    verify_parent_settlement(parent, _status(), "d" * 64, _seal())
    foreign = replace(
        parent,
        required=replace(
            REQUIRED, campaign=replace(REQUIRED.campaign, campaign_id="OTHER")
        ),
    )
    for subject, status, sha in (
        (parent, _status(), "e" * 64),
        (parent, _status() | {"restoration_proven": 1}, "d" * 64),
        (parent, _status() | {"operations_used": 601}, "d" * 64),
        (foreign, _status(), "d" * 64),
    ):
        with pytest.raises(ValueError, match="granted authority"):
            verify_parent_settlement(subject, status, sha, _seal())


def test_the_application_keeps_the_full_charge_of_later_campaigns():
    """An incomplete SP-4 close costs its allocation; the rule needs that policy."""
    campaign_id = next(iter(server_pt_campaign_ledger._FULLY_CHARGED_CAMPAIGNS))
    records = {
        name: record | {"campaign_id": campaign_id}
        for name, record in _ledger().items()
        if name.startswith("episode-0001")
    }
    now = datetime(2026, 12, 2, tzinfo=UTC)
    args = (records, contract.SP2_ALLOWANCE, now)
    charged = server_pt_campaign_ledger.ledger_totals(*args)
    used = rules.ledger_totals(*args, fully_charged_campaigns=frozenset())
    assert (charged.committed_operations, charged.committed_seconds) == (3_200, 4_800)
    assert (used.committed_operations, used.committed_seconds) == (600, 600)


def test_a_window_close_needs_a_signature_the_caller_supplies():
    """The exit rule accepts no build of its own."""
    launch = {
        "pid": 7,
        "process_path": "C:/pt.exe",
        "process_incarnation": "2026-12-12T14:00:00Z",
        "observed_product_version": windows.OBSERVED_WINDOW_BUILD,
    }
    target = {
        "handle": 1,
        "identity_digest": "f" * 64,
        "title": windows.BLANK_DOCUMENT_TITLE,
        "class_name": "Qt687QWindowIcon",
        "owner_handle": 0,
        "owner_pid": 7,
        "visible": True,
        "enabled": True,
    }
    close = {
        **launch,
        "method": "WM_CLOSE",
        "close_target": target,
        "requested": True,
        "actual_exit_observed": True,
    }

    def findings(close, signatures):
        return server_pt_process_exit.exit_evidence_findings(
            launch, close, process_count=0, signatures=signatures
        )

    known = windows.PT_WINDOW_SIGNATURES
    log = target | {"title": windows.EXTENSION_LOG_WINDOW_TITLE}
    assert findings(close, known) == ()
    assert findings(close, {}) == ("graceful_close_identity_unproven",)
    assert findings(close | {"close_target": log}, known) == (
        "graceful_close_identity_unproven",
    )
    assert (
        server_pt_process_evidence.exit_evidence_findings(
            launch, close, process_count=0
        )
        == ()
    )


def test_the_restored_stop_rule_needs_no_archive():
    """Decoded members alone decide; the census stays bound by its digest."""
    members = {name: json.dumps(row).encode() for name, row in _records().items()}
    closing = _records()[CLOSING] | {
        "exit_census_sha256": hashlib.sha256(members[CENSUS]).hexdigest()
    }
    members[CLOSING] = json.dumps(closing).encode()
    verify_restored_stop(members, contract.RECOVERY_CAMPAIGN_ID)
    with pytest.raises(KeyError):
        verify_restored_stop(members, contract.CONTINUITY_CAMPAIGN_ID)
    duplicated = members[RESULT].replace(b"{", b'{"outcome": "completed", ', 1)
    with pytest.raises(ValueError, match="Duplicate"):
        verify_restored_stop(
            members | {RESULT: duplicated}, contract.RECOVERY_CAMPAIGN_ID
        )
    with pytest.raises(ValueError, match="disagrees"):
        verify_restored_stop(
            members | {CENSUS: members[CENSUS] + b" "}, contract.RECOVERY_CAMPAIGN_ID
        )


@pytest.fixture
def sealed(tmp_path):
    """Seal two members and return the archive root and its pin."""
    root = tmp_path / "archive"
    (root / "store").mkdir(parents=True)
    (root / "store/a.json").write_bytes(b'{"a": 1}')
    (root / "b.json").write_bytes(b"[]")
    lines = [
        f"{hashlib.sha256((root / name).read_bytes()).hexdigest()}  {name}\n"
        for name in ("b.json", "store/a.json")
    ]
    manifest = "".join(lines).encode()
    (root / "MANIFEST.sha256").write_bytes(manifest)
    return root, hashlib.sha256(manifest).hexdigest()


def test_sealed_bytes_are_rechecked_at_every_read(sealed):
    """Opening the archive does not excuse a later change."""
    root, pin = sealed
    archive = SealedArchive(root, pin)
    assert archive.read("store/a.json") == b'{"a": 1}'
    assert archive.mapping("store/a.json") == {"a": 1}
    with pytest.raises(ValueError, match="not a JSON object"):
        archive.mapping("b.json")
    with pytest.raises(KeyError):
        archive.read("MANIFEST.sha256")
    (root / "store/a.json").write_bytes(b'{"a": 2}')
    with pytest.raises(ValueError, match="differs from its seal"):
        archive.read("store/a.json")


def test_the_reviewed_pin_is_checked_before_any_member(sealed):
    """A foreign manifest is refused for itself, whatever else is wrong."""
    root, pin = sealed
    (root / "store/a.json").unlink()
    with pytest.raises(ValueError, match="reviewed pin"):
        SealedArchive(root, "0" * 64)
    with pytest.raises(ValueError, match="inventory differs"):
        SealedArchive(root, pin)


@pytest.mark.parametrize(
    "name", ["../b.json", "/b.json", "store\\a.json", "C:b.json", "./b.json", "b.json"]
)
def test_a_resealed_manifest_cannot_name_an_unsafe_or_repeated_member(sealed, name):
    """A matching pin does not make an entry acceptable."""
    root, _pin = sealed
    manifest = root / "MANIFEST.sha256"
    raw = manifest.read_bytes() + f"{'0' * 64}  {name}\n".encode()
    manifest.write_bytes(raw)
    with pytest.raises(ValueError, match="Invalid parent manifest entry"):
        SealedArchive(root, hashlib.sha256(raw).hexdigest())


def test_an_unlisted_or_redirected_member_is_refused(sealed):
    """Equal bytes behind a link are still not the sealed file."""
    root, pin = sealed
    extra = root / "extra.json"
    extra.write_bytes(b"{}")
    with pytest.raises(ValueError, match="inventory differs"):
        SealedArchive(root, pin)
    extra.unlink()
    member = root / "store/a.json"
    outside = root.parent / "a.json"
    member.rename(outside)
    try:
        member.symlink_to(outside)
    except OSError:
        pytest.skip("symbolic links are unavailable")
    with pytest.raises(ValueError):
        SealedArchive(root, pin)
