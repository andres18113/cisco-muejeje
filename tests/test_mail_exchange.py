"""Exercise public exchange plans and exact, independently counted mailboxes."""

from collections import Counter
from dataclasses import replace
from itertools import islice, permutations

import pytest

from packet_tracer_mcp.domain.enterprise.services.mail_census import MAX_MESSAGES
from packet_tracer_mcp.domain.enterprise.services.mail_exchange import (
    ExchangePlan,
    Mailbox,
    compare_mailboxes,
)

_BATCH = "a1" * 16


@pytest.mark.parametrize("size", [2, 3, 4, 6, 20, 200, 1000])
def test_every_directed_message_reaches_only_its_recipient_in_bounded_pages(size):
    """Check every row against a separate oracle, retaining one mailbox at a time."""
    plan = ExchangePlan(("HQ",) * size, _BATCH)
    assert plan.validate().is_valid
    addresses = tuple(f"pc{i}@lab.example" for i in range(size))
    messages = plan.messages()
    offset = 0
    for recipient in (1, 0, *range(2, size)):
        target = addresses[recipient]
        inbox = (f"pc-{recipient}", target)
        senders = (address for address in addresses if address != target)
        while page := tuple(islice(senders, MAX_MESSAGES)):
            expected = []
            for index, sender in enumerate(page, start=offset):
                number = f"{index + 1:06d}"
                subject = f"SP3 Mail {number}"
                if index == 0:
                    subject = "Connectivity Test." if size == 2 else "Connectivity Test"
                expected.append((sender, target, subject, f"SP3-{_BATCH}-{number}"))
            observed = tuple(islice(messages, len(page)))
            assert [m.index for m in observed] == list(
                range(offset, offset + len(page))
            )
            result = compare_mailboxes(
                (inbox,),
                (Mailbox(*inbox, 0, ()),),
                (Mailbox(*inbox, len(page), tuple(expected)),),
                (m.envelope(addresses) for m in observed),
            )
            assert result.is_valid, result.error_messages()
            offset += len(page)
    assert next(messages, None) is None
    assert offset == plan.count == size * (size - 1)


@pytest.mark.parametrize("size", [9, 20])
@pytest.mark.parametrize("grouped", [True, False])
def test_bidirectional_local_and_routed_traffic_for_every_pc(size, grouped):
    """Keep the first pair and exact coverage even across interleaved sites."""
    sites = tuple(("HQ", "BR1", "BR2")[i % 3] for i in range(size))
    if grouped:
        sites = tuple(sorted(sites))
    plan = ExchangePlan(sites, _BATCH, "representative")
    messages = tuple(plan.messages())
    pairs = [(m.sender, m.recipient) for m in messages]
    assert pairs[0] == (0, 1)
    assert len(set(pairs)) == plan.count == len(messages) == 2 * size
    assert set(pairs) == {(b, a) for a, b in pairs if a != b}
    assert Counter(a for a, _ in pairs) == dict.fromkeys(range(size), 2)
    assert Counter(b for _, b in pairs) == dict.fromkeys(range(size), 2)
    directions = Counter((sites[a], sites[b]) for a, b in pairs)
    assert all(directions[pair] == 1 for pair in permutations(set(sites), 2))
    assert all(directions[site, site] > 0 for site in set(sites))
    assert (
        len({m.subject for m in messages})
        == len({m.body for m in messages})
        == 2 * size
    )
    assert all(m.subject.isascii() and len(m.subject) <= 17 for m in messages)
    assert tuple(plan.messages()) == messages
    other = replace(plan, batch_id="b2" * 16)
    assert {m.body for m in messages}.isdisjoint(m.body for m in other.messages())


def test_one_site_representative_ring():
    """Send and receive once per participant in a single-site sample."""
    plan = ExchangePlan(("HQ",) * 20, _BATCH, "representative")
    assert plan.count == 20
    assert [(m.sender, m.recipient) for m in plan.messages()] == [
        (i, (i + 1) % 20) for i in range(20)
    ]


@pytest.mark.parametrize(
    "arguments",
    [
        (("HQ",), _BATCH),
        (("HQ",) * 1001, _BATCH),
        (("HQ", " HQ"), _BATCH),
        (("HQ", "hq"), _BATCH),
        (("HQ", ""), _BATCH),
        (("HQ", None), _BATCH),
        (["HQ", "HQ"], _BATCH),
        (("HQ", "HQ"), "x" * 32),
        (("HQ", "HQ"), "1" * 31),
        (("HQ", "HQ"), _BATCH, "unknown"),
        (("A", "B", "C", "D"), _BATCH, "representative"),
    ],
)
def test_ambiguous_or_unbounded_input_emits_no_traffic(arguments):
    """Reject invalid plans before any message can be selected."""
    plan = ExchangePlan(*arguments)
    assert not plan.validate().is_valid
    with pytest.raises(ValueError, match="Invalid"):
        next(plan.messages())
    with pytest.raises(ValueError, match="Invalid"):
        _ = plan.count


_A, _B, _C = _ADDRESSES = ("a@lab.test", "b@lab.test", "c@lab.test")
_CLIENTS = tuple(zip(("PC01", "PC02", "PC03"), _ADDRESSES, strict=True))
_SERVER = tuple(("Server", address) for address in _ADDRESSES)
_OLD = ("legacy@lab.test", _B, "Connectivity Test", "unrelated")
_ONE = (_A, _B, "Connectivity Test", "fresh body")
_TWO = (_A, _B, "Another send", "another body")
_THREE = (_C, _B, "Fan in", "third body")
_FOUR = (_A, _C, "Fan out", "fourth body")
_CHANGES = (_ONE, _TWO, _THREE, _FOUR)


def _boxes(identities, rows):
    boxes = []
    for device, address in identities:
        local = tuple(row for row in rows if row[1] == address)
        boxes.append(Mailbox(device, address, len(local), local))
    return tuple(boxes)


def test_server_and_clients_preserve_prior_copies_and_match_repeated_sends():
    """Compare both stages separately, retaining duplicate unrelated copies."""
    for identities in (_CLIENTS, _SERVER):
        before = _boxes(identities, (_OLD, _OLD))
        after = _boxes(identities, (_OLD, _THREE, _ONE, _OLD, _FOUR, _TWO))[::-1]
        assert compare_mailboxes(identities, before, after, _CHANGES).is_valid
        assert compare_mailboxes(
            identities, after, before, (), removals=iter(_CHANGES)
        ).is_valid
        assert compare_mailboxes(identities, after, after[::-1], ()).is_valid


@pytest.mark.parametrize(
    "rows",
    [
        (_OLD, _OLD, _ONE, _ONE, _THREE, _FOUR),
        (_OLD, _OLD, _ONE, _TWO, _FOUR),
        (_OLD, _OLD, _ONE, _TWO, _THREE, _FOUR, _FOUR),
        (_OLD, *_CHANGES),
        (_OLD, _OLD, _OLD, *_CHANGES),
        (_OLD, _OLD, _TWO, _THREE, _FOUR, (_C, _B, _ONE[2], _ONE[3])),
        (_OLD, _OLD, _TWO, _THREE, _FOUR, (_A, _C, _ONE[2], _ONE[3])),
        (_OLD, _OLD, _TWO, _THREE, _FOUR, (_A, _B, _ONE[2] + " ", _ONE[3])),
        (_OLD, _OLD, _TWO, _THREE, _FOUR, (_A, _B, _ONE[2], _ONE[3] + "\n")),
        (_OLD, _OLD, _ONE, _FOUR, (*_TWO[:3], _THREE[3]), (*_THREE[:3], _TWO[3])),
    ],
)
def test_duplicates_losses_reassignment_and_pooled_column_matches_fail(rows):
    """Bind the fields to the very same copy, even when totals match."""
    before = _boxes(_CLIENTS, (_OLD, _OLD))
    after = _boxes(_CLIENTS, rows)
    result = compare_mailboxes(_CLIENTS, before, after, _CHANGES)
    assert not result.is_valid
    assert "fresh body" not in str(result.to_dict())
    assert _A not in str(result.to_dict())
    assert not compare_mailboxes(
        _CLIENTS, after, before, (), removals=_CHANGES
    ).is_valid


@pytest.mark.parametrize(
    "identities",
    [
        (),
        (("PC01", _A), ("PC02", _A)),
        (("PC01", _A), ("PC02", _A.upper())),
        (("PC01", _A), ("pc01", _B)),
        (("PC01", _A), ("PC01", _B), ("PC03", _C)),
        (("PC01", "not-a-mail-id"),),
        (("PC01", "a\x00@lab.test"),),
        (("", _B),),
        ((None, _A),),
    ],
)
def test_malformed_or_ambiguous_identities_never_pass_even_at_rest(identities):
    """Reject an unsafe scope even when both samples agree exactly."""
    unchanged = _boxes(identities, ())
    assert not compare_mailboxes(identities, unchanged, unchanged, ()).is_valid


@pytest.mark.parametrize(
    "fields",
    [
        ("PC01", _B, 1, (_OLD,)),
        ("PC02", _B.upper(), 1, (_OLD,)),
        ("PC02", _B, 0, (_OLD,)),
        ("PC02", _B, True, (_OLD,)),
        ("PC02", _B, 1, ()),
        ("PC02", _B, 1, [_OLD]),
        ("PC02", _B, 1, (_FOUR,)),
        ("PC02", _B, 1, (_OLD[:3],)),
        ("PC02", _B, 1, ((*_OLD[:3], None),)),
        ("PC02", _B, MAX_MESSAGES + 1, (_OLD,) * (MAX_MESSAGES + 1)),
    ],
)
def test_incomplete_or_misidentified_readings_fail_in_both_phases(fields):
    """Never credit the other account or a partially enumerated mailbox."""
    scope = (_CLIENTS[1],)
    box = Mailbox(*fields)
    original = _boxes(scope, (_OLD,))
    for bad in ((box,), (), (box, box)):
        assert not compare_mailboxes(scope, bad, original, ()).is_valid
        assert not compare_mailboxes(scope, original, bad, ()).is_valid
        assert not compare_mailboxes(scope, bad, bad, ()).is_valid


@pytest.mark.parametrize(
    "changes",
    [
        (_ONE, _ONE),
        (_ONE, (*_TWO[:3], _ONE[3])),
        (_ONE, (*_TWO[:2], _ONE[2], _TWO[3])),
        ((_B, _B, "self", "self"),),
        ((_A, _B, "bad", "non-ASCII body é"),),
        ((_A, _B, "", "body"),),
    ],
)
def test_invalid_planned_rows_cannot_authorize_their_own_copies(changes):
    """Even a matching delta cannot justify duplicate or corrupt plans."""
    empty = _boxes(_CLIENTS, ())
    populated = _boxes(_CLIENTS, changes)
    assert not compare_mailboxes(_CLIENTS, empty, populated, changes).is_valid


def test_no_replay_cancellation_or_ambiguous_pop():
    """Reject stale markers anywhere in the selected census."""
    empty = _boxes(_CLIENTS, ())
    collision = (*_FOUR[:3], _ONE[3])
    before = _boxes(_CLIENTS, (collision,))
    after = _boxes(_CLIENTS, (collision, _ONE))
    assert not compare_mailboxes(_CLIENTS, before, after, (_ONE,)).is_valid
    assert not compare_mailboxes(_CLIENTS, after, before, (), removals=(_ONE,)).is_valid
    assert not compare_mailboxes(
        _CLIENTS, empty, empty, (_ONE,), removals=(_ONE,)
    ).is_valid
    assert not compare_mailboxes(_CLIENTS, empty, empty, (), removals=(_ONE,)).is_valid


def test_capacity_accounts_for_exact_copies_and_authorized_removals():
    """Permit replacing a single planned copy in an otherwise full mailbox."""
    scope = (_CLIENTS[1],)
    prior = tuple((_C, _B, f"Old {n}", str(n)) for n in range(MAX_MESSAGES - 1))
    before = _boxes(scope, (*prior, _ONE))
    after = _boxes(scope, (*prior, _TWO))
    assert compare_mailboxes(scope, before, after, (_TWO,), removals=(_ONE,)).is_valid
    assert not compare_mailboxes(scope, before, after, (_TWO,)).is_valid


@pytest.mark.parametrize("addresses", [(_A,), (_A, _A.upper()), ("invalid", _B)])
def test_unbound_addresses_are_refused_before_dispatch(addresses):
    """Avoid sending a selected edge to itself or without both accounts."""
    message = next(ExchangePlan(("HQ", "HQ"), _BATCH).messages())
    with pytest.raises(ValueError, match="Invalid exchange"):
        message.envelope(addresses)


@pytest.mark.parametrize(
    ("size", "mode"),
    [(3, "all_pairs"), (6, "all_pairs"), (9, "representative"), (20, "all_pairs")],
)
def test_full_exchange_moves_only_the_planned_copies_from_server_to_clients(size, mode):
    """Confirm every inbox including unrelated mail, before and after retrieval."""
    sites = tuple(("HQ", "BR1", "BR2")[i % 3] for i in range(size))
    addresses = tuple(f"pc{i}@lab.example" for i in range(size))
    server = tuple(("Server", email) for email in addresses)
    clients = tuple((f"PC{i}", email) for i, email in enumerate(addresses))
    plan = ExchangePlan(sites, _BATCH, mode)
    traffic = tuple(m.envelope(addresses) for m in plan.messages())
    previous = (("old@lab.example", addresses[0], "Connectivity Test", "old"),)
    start = _boxes(server, ())
    delivered = _boxes(server, traffic)
    before = _boxes(clients, previous)
    received = _boxes(clients, (*traffic[::-1], *previous))
    assert compare_mailboxes(server, start, delivered, traffic).is_valid
    assert compare_mailboxes(server, delivered, start, (), removals=traffic).is_valid
    assert compare_mailboxes(clients, before, received, traffic).is_valid
    assert not compare_mailboxes(clients, before, delivered, traffic).is_valid
