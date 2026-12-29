"""Exercise complete mailbox histories without a client, transport or credentials."""

from dataclasses import replace
from hashlib import sha256
from itertools import permutations, product
from uuid import UUID

import pytest
from test_service_mail_compiler import SERVER, _payload, _pc, _plan, _sends

from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.services.mail_receipt import (
    Mailbox,
    ReceiptScope,
    ReceiptSnapshot,
    compare_receipt,
)

_PHASES = ("baseline", "delivered", "before_receive", "received", "released")
_KEYS = tuple(f"{n:032x}" for n in range(10, 15))
_OLD = ("old@lab.example", "user3@lab.example", "old subject", "old body")


def _grant(sender, recipient, number):
    request = MailRequest(
        "deployment",
        "setup",
        str(UUID(int=number, version=4)),
        sender.host_device_id,
        recipient.host_device_id,
        "dispatch_and_observe",
    )
    return AccountGrant(
        request,
        "1" * 64,
        "2" * 64,
        "3" * 64,
        "4" * 64,
        sender.host_device_name,
        f"msg/{number:032x}",
        sha256(sender.mail_id.encode()).hexdigest(),
        sha256(recipient.mail_id.encode()).hexdigest(),
    )


def _lab(count, pairs, *, shared=False, repeat=False, old=False):
    """Drive a synthetic mail drop from a real compiled plan and its planned PCs."""
    clients = None
    if shared:
        clients = [
            {"client_device_id": _pc(i), "username": f"user{min(i, 3)}"}
            for i in range(1, count + 1)
        ]
    plan = _plan(_payload(count, pairs=pairs, email_clients=clients))
    pcs = {
        client.host_device_id: client
        for client in plan.actions
        if isinstance(client, ConfigureEmailClient)
    }
    targets = {
        v.action_id: v.client_device_id
        for v in plan.verification_expectations
        if v.kind is ServiceVerificationKind.POP3_RETRIEVE
    }
    sends = _sends(plan)
    assert len(sends) == len(targets) == len(set(plan.message_refs()))
    if pairs:
        assert {(s.host_device_id, targets[s.id]) for s in sends} == {
            (_pc(a), _pc(b)) for a, b in pairs
        }
    if repeat:
        # A separate operation on an existing pair keeps the compiler identity.
        sends.append(sends[0])
    before = {
        (device, c.mail_id): []
        for c in pcs.values()
        for device in (SERVER, c.host_device_id)
    }
    if old:
        before[_pc(3), pcs[_pc(3)].mail_id].extend([_OLD, _OLD])
        before[SERVER, pcs[_pc(1)].mail_id].append(
            (_OLD[0], "user1@lab.example", *_OLD[2:])
        )
    pending = {k: rows.copy() for k, rows in before.items()}
    after = {k: rows.copy() for k, rows in before.items()}
    grants = []
    for i, send in enumerate(sends, 1):
        recipient = targets[send.id]
        grants.append(_grant(pcs[send.host_device_id], pcs[recipient], i))
        marker = f"MCP-E6-MAIL-{i:032x}"
        row = (send.sender_mail_id, send.recipient_mail_id, marker, marker)
        pending[SERVER, send.recipient_mail_id].append(row)
        after[recipient, send.recipient_mail_id].append(row)

    scope = ReceiptScope(SERVER, tuple(pcs.values()), tuple(grants))
    states = before, pending, pending, after, after
    snapshots = tuple(
        ReceiptSnapshot(
            scope.binding(phase, key),
            tuple(Mailbox(*k, len(rows), tuple(rows)) for k, rows in state.items()),
        )
        for phase, key, state in zip(_PHASES, _KEYS, states, strict=True)
    )
    return scope, snapshots


def _change(snapshots, step, device, index=3, **fields):
    sample = snapshots[step]
    boxes = tuple(
        replace(box, **fields)
        if box.device_id == device and box.mail_id == f"user{index}@lab.example"
        else box
        for box in sample.boxes
    )
    assert sum(a is not b for a, b in zip(boxes, sample.boxes, strict=True)) == 1
    return (*snapshots[:step], replace(sample, boxes=boxes), *snapshots[step + 1 :])


def _matches(scope, samples):
    result = compare_receipt(scope, _KEYS, samples)
    assert result.reason == "matched"
    assert result.operations == tuple(
        sorted(g.request.operation_id for g in scope.grants)
    )


@pytest.fixture(scope="module")
def fan_in():
    """Two senders and three fresh messages, two of them on the same pair."""
    return _lab(3, [(1, 3), (2, 3)], repeat=True, old=True)


def _rows(snapshots, step, device):
    return next(
        b.messages
        for b in snapshots[step].boxes
        if b.device_id == device and b.mail_id == "user3@lab.example"
    )


def test_repeated_pairs_and_prior_copies_survive_independent_orderings(fan_in):
    """A prior duplicate is counted twice, and row order carries no identity."""
    scope, snapshots = fan_in
    _matches(scope, snapshots)
    _matches(
        replace(scope, grants=scope.grants[::-1], clients=scope.clients[::-1]),
        snapshots,
    )
    pending = _rows(snapshots, 1, SERVER)
    received = _rows(snapshots, 3, _pc(3))
    for server, pc in product(permutations(pending), set(permutations(received))):
        samples = snapshots
        if server != pending:
            samples = _change(samples, 1, SERVER, messages=server)
        if pc != received:
            samples = _change(samples, 3, _pc(3), messages=pc)
        _matches(scope, tuple(replace(s, boxes=s.boxes[::-1]) for s in samples))


@pytest.mark.parametrize("step", [1, 2, 3, 4])
def test_one_missing_extra_misplaced_or_changed_copy_invalidates_the_group(
    fan_in, step
):
    """Substitutions at fixed cardinality and marker collisions are visible."""
    scope, snapshots = fan_in
    device = SERVER if step < 3 else _pc(3)
    rows = _rows(snapshots, step, device)
    for i, row in enumerate(rows):
        for replacement in (
            (),
            (row, row),
            *(((*row[:k], "bad", *row[k + 1 :]),) for k in range(4)),
        ):
            changed = (*rows[:i], *replacement, *rows[i + 1 :])
            bad = _change(snapshots, step, device, messages=changed, total=len(changed))
            result = compare_receipt(scope, _KEYS, bad)
            assert not result.operations
            assert result.reason == "mismatch_" + _PHASES[step]
    # A server disappearance cannot substitute for client receipt.
    decoy = _change(snapshots, step, _pc(1), 1, messages=(rows[-1],), total=1)
    assert not compare_receipt(scope, _KEYS, decoy).operations


@pytest.mark.parametrize("step", [1, 2, 3, 4])
@pytest.mark.parametrize("column", [0, 2, 3], ids=["sender", "subject", "body"])
def test_message_fields_must_belong_to_the_same_copy(fan_in, step, column):
    """Keep every field count intact while breaking two envelopes in one inbox."""
    scope, samples = fan_in
    device = SERVER if step < 3 else _pc(3)
    original = _rows(samples, step, device)
    rows = [list(row) for row in original]
    left, right = (
        next(row for row in rows if row[0] == f"user{n}@lab.example") for n in (1, 2)
    )
    assert left[column] != right[column]
    left[column], right[column] = right[column], left[column]
    for index in range(4):
        assert sorted(row[index] for row in rows) == sorted(
            row[index] for row in original
        )
    bad = _change(samples, step, device, messages=tuple(tuple(row) for row in rows))
    result = compare_receipt(scope, _KEYS, bad)
    assert result.reason == "mismatch_" + _PHASES[step]
    assert not result.operations


@pytest.mark.parametrize("step", range(5))
def test_incomplete_or_uncorrelated_censuses(fan_in, step):
    """Every box and challenge is mandatory, including after the UI closes."""
    scope, samples = fan_in
    sample = samples[step]
    for broken in (None, sample.boxes[:-1], (*sample.boxes, sample.boxes[0])):
        bad = (*samples[:step], replace(sample, boxes=broken), *samples[step + 1 :])
        assert compare_receipt(scope, _KEYS, bad).reason == "incomplete_census"
    for total in (-1, 1, False, 101, None):
        bad = _change(samples, step, _pc(1), 1, total=total)
        assert compare_receipt(scope, _KEYS, bad).reason == "incomplete_census"
    stale = (*samples[:step], samples[step - 1], *samples[step + 1 :])
    assert compare_receipt(scope, _KEYS, stale).reason == "invalid_sequence"
    for key in ("bad", _KEYS[step - 1], "e" * 32):
        keys = (*_KEYS[:step], key, *_KEYS[step + 1 :])
        assert compare_receipt(scope, keys, samples).reason == "invalid_sequence"
    assert not compare_receipt(scope, _KEYS, samples[:step]).operations


def test_cannot_reuse_an_old_marker_or_drain_unrelated_server_mail(fan_in):
    """A marker in either field taints freshness even in another mailbox."""
    scope, snapshots = fan_in
    a, b, marker, _ = _rows(snapshots, 1, SERVER)[0]
    for row in ((a, b, marker, marker), (a, b, "x", marker), (a, b, marker, "x")):
        bad = _change(snapshots, 0, _pc(2), 2, total=1, messages=(row,))
        assert compare_receipt(scope, _KEYS, bad).reason == "stale_marker"
    bad = _change(snapshots, 0, SERVER, total=1, messages=(_OLD,))
    assert compare_receipt(scope, _KEYS, bad).reason == "mixed_inbox"


def test_shared_inbox_is_bound_to_one_explicit_pc():
    """A shared decoy must stay unchanged. Two intended consumers are ambiguous."""
    scope, snapshots = _lab(4, [(1, 3), (2, 3)], shared=True)
    _matches(scope, snapshots)
    rows = _rows(snapshots, 3, _pc(3))
    wrong = _change(snapshots, 3, _pc(4), messages=rows, total=2)
    assert not compare_receipt(scope, _KEYS, wrong).operations
    split, snapshots = _lab(4, [(1, 3), (2, 4)], shared=True)
    assert compare_receipt(split, _KEYS, snapshots).reason == "ambiguous_inbox"


def test_setup_and_operation_substitutions(fan_in):
    """A self-consistent reading from another operation cannot satisfy this one."""
    scope, samples = fan_in
    a, b, c = scope.grants
    for change in (
        dict(request=replace(b.request, operation_id=a.request.operation_id)),
        dict(message_ref=a.message_ref),
        dict(message_ref="msg/no-nonce"),
        dict(session="e" * 64),
        dict(record="e" * 64),
        dict(manifest="e" * 64),
        dict(sender_account="e" * 64),
        dict(recipient_account="e" * 64),
        dict(sender_name="unplanned"),
        dict(request=replace(b.request, deployment_id="another")),
        dict(request=replace(b.request, configuration_run_id="another")),
        dict(request=replace(b.request, mode="dispatch_only")),
        dict(request=replace(b.request, recipient_device_id="missing")),
    ):
        changed = replace(scope, grants=(a, replace(b, **change), c))
        assert compare_receipt(changed, _KEYS, samples).reason == "invalid_scope"
    valid = replace(
        b, request=replace(b.request, operation_id=str(UUID(int=999, version=4)))
    )
    other = replace(scope, grants=(a, valid, c))
    assert compare_receipt(other, _KEYS, samples).reason == "invalid_sequence"
    for changed in (
        replace(scope, grants=()),
        replace(scope, clients=scope.clients + scope.clients[:1]),
        replace(scope, clients=scope.clients[1:]),
        replace(scope, server_id=scope.clients[0].host_device_id),
    ):
        assert compare_receipt(changed, _KEYS, samples).reason == "invalid_scope"


@pytest.mark.parametrize("count", [20, 200])
def test_only_planned_messages_at_scale(count):
    """Exercise both directions, simultaneous disjoint pairs and fan-in and out."""
    for pairs in (
        None,
        [(count, i) for i in range(1, count)],
        [(i, i + 1) for i in range(1, count, 2)],
        [(1, 2), (2, 1)],
    ):
        scope, samples = _lab(count, pairs)
        assert len(scope.grants) == (len(pairs) if pairs else count)
        _matches(scope, samples)
    scope, samples = _lab(count, [(i, count) for i in range(1, count)])
    if count == 20:
        _matches(scope, samples)
    else:
        assert compare_receipt(scope, _KEYS, samples).reason == "capacity"


@pytest.mark.parametrize("size", [99, 100, 101])
def test_capacity_includes_old_copies(size):
    """One baseline row beyond the remaining room prevents a complete read."""
    scope, snapshots = _lab(3, [(1, 3)])
    incoming = _rows(snapshots, 3, _pc(3))
    for step in range(5):
        rows = (_OLD,) * (size - 1) + (incoming if step >= 3 else ())
        snapshots = _change(snapshots, step, _pc(3), messages=rows, total=len(rows))
    if size <= 100:
        _matches(scope, snapshots)
    else:
        assert compare_receipt(scope, _KEYS, snapshots).reason == "capacity"


def test_each_setup_observation_belongs_to_the_pinned_client_profiles(fan_in):
    """A different setup cannot borrow the PCs' names and unchanged addresses."""
    scope, samples = fan_in
    for field in (
        "id",
        "site_id",
        "service_id",
        "display_name",
        "secret_ref",
        "required_capability",
    ):
        clients = tuple(
            c.model_copy(update={field: "substituted"}) for c in scope.clients
        )
        altered = replace(scope, clients=clients)
        assert not compare_receipt(altered, _KEYS, samples).operations, field


def test_missing_scope_and_malformed_readings_cannot_be_credited(fan_in):
    """Reject invalid observations without unpacking untrusted nested values."""
    scope, samples = fan_in
    assert compare_receipt(None, _KEYS, samples).reason == "invalid_scope"
    for bad_row in ((1, "x", "y", "z"), ("x", "y", "z"), ["x", "y", "z", "v"], None):
        invalid = _change(samples, 0, _pc(1), 1, total=1, messages=(bad_row,))
        assert compare_receipt(scope, _KEYS, invalid).reason == "incomplete_census"


def test_only_one_observed_setup_is_admissible(fan_in):
    """Reject incomplete profiles and ambiguous device identity before comparison."""
    scope, samples = fan_in
    first, *rest = scope.clients
    for clients in (
        (),
        (None, *rest),
        *(
            (first.model_copy(update=change), *rest)
            for change in (
                {"host_device_name": " "},
                {"pop3_server": "unexpected"},
                {"host_model": "Server-PT"},
                {"username": "unknown"},
                {"host_device_name": rest[0].host_device_name.lower()},
            )
        ),
    ):
        bad = replace(scope, clients=clients)
        assert compare_receipt(bad, _KEYS, samples).reason == "invalid_scope"
