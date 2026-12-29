"""P0-C offline rules. Synthetic observations have no qualification authority."""

from dataclasses import fields, replace
from itertools import permutations, product

import pytest
from sp3_batch_research import (
    Binding,
    Envelope,
    Outcome,
    Trace,
    batches,
    evaluate,
)
from test_service_mail_compiler import _payload, _pc, _plan


def _bound(pairs):
    plan = _plan(_payload(4, pairs=pairs))
    return plan.with_message_nonces(
        {ref: f"runA-{i}" for i, ref in enumerate(plan.message_refs())}
    )


def test_classify_graphs_and_compile_three_isolated_workloads():
    """Enumerate all nonempty 3-PC graphs, counting the two constraints separately."""
    edges = list(product(range(3), repeat=2))
    counts = [0, 0, 0, 0]
    isolated = []
    for mask in range(1, 1 << len(edges)):
        selected = [edge for i, edge in enumerate(edges) if mask & (1 << i)]
        repeated_sender = len(set(a for a, _ in selected)) < len(selected)
        repeated_target = len(set(b for _, b in selected)) < len(selected)
        counts[2 * repeated_sender + repeated_target] += 1
        if (
            not repeated_sender
            and repeated_target
            and not ({a for a, _ in selected} & {b for _, b in selected})
        ):
            isolated.append([(a + 1, b + 1) for a, b in selected])
    assert counts == [33, 30, 30, 418]
    assert len(isolated) == 3
    for pairs in isolated:
        [group] = batches(_bound(pairs))
        assert group.pc == _pc(pairs[0][1])
        assert len(group.messages) == 2


def test_group_identity_and_plan_scope():
    """A fan-in is one fetch candidate. An independent group stays independent."""
    plan = _bound([(1, 4), (2, 4), (3, 3)])
    groups = batches(plan)
    assert sorted(len(g.messages) for g in groups) == [1, 2]
    assert {g.pc for g in groups} == {_pc(3), _pc(4)}
    assert {ref for g in groups for ref in g.messages} == set(plan.message_refs())
    for group in groups:
        assert {m.recipient for m in group.messages.values()} == {group.account}
        assert group.account == f"user{int(group.pc[-3:])}@lab.example"


def test_unsafe_plans_have_no_candidate_fetch():
    """The model never schedules through a repeated sender or missing identity."""
    for pairs in ([(1, 2), (1, 3)], [(1, 1), (1, 2), (2, 1)]):
        assert not batches(_bound(pairs))
    plan = _plan(_payload(3, pairs=[(1, 3), (2, 3)]))
    assert not batches(plan)
    assert not batches(
        plan.with_message_nonces(dict.fromkeys(plan.message_refs(), "x"))
    )
    clients = [
        {"client_device_id": _pc(i), "username": user}
        for i, user in enumerate(("user1", "user2", "USER2", "user4"), 1)
    ]
    shared = _plan(_payload(4, pairs=[(1, 2), (4, 3)], email_clients=clients))
    assert not batches(
        shared.with_message_nonces(
            dict(zip(shared.message_refs(), ("a", "b"), strict=True))
        )
    )


@pytest.fixture(scope="module")
def example():
    """One owned synthetic window, three distinct messages and a complete scan."""
    [group] = batches(_bound([(1, 4), (2, 4), (3, 4)]))
    owner = Binding(
        "session",
        "document",
        "deployment",
        "execution",
        "window",
        group.pc,
        group.account,
    )
    rows = tuple(group.messages.values())
    return (
        group,
        owner,
        Trace(
            owner,
            owner,
            group.server,
            group.account,
            tuple(group.messages),
            rows,
            rows,
            len(rows),
            len(rows),
        ),
    )


def test_every_order_of_one_multi_message_fetch(example):
    """Each independent ordering keeps each reference exactly once."""
    group, owner, trace = example
    for server, client in product(permutations(trace.server), repeat=2):
        result = evaluate(group, owner, replace(trace, server=server, after=client))
        assert result.fetches == 1
        assert set(result.matches) == set(group.messages)
        assert len(result.matches) == 3
        for row in server:
            assert row.subject not in repr(result)


def test_mirrored_subject_and_preview_cannot_stand_in_for_body(example):
    """Production marks both fields alike. Use a discriminating synthetic control."""
    group, owner, trace = example
    messages = {
        ref: replace(row, body=row.subject + " independent tail")
        for ref, row in group.messages.items()
    }
    group = replace(group, messages=messages)
    rows = tuple(messages.values())
    trace = replace(trace, server=rows, after=rows)
    assert evaluate(group, owner, trace).matches
    for body in (rows[0].subject, rows[0].body[:-1], rows[1].body):
        projection = (replace(rows[0], body=body), *rows[1:])
        assert not evaluate(group, owner, replace(trace, after=projection)).matches


@pytest.mark.parametrize("size", [99, 100, 101])
def test_bounded_census_does_not_claim_unseen_rows(example, size):
    """Isolate the model's census limit from any native capacity claim."""
    group, owner, trace = example
    messages = {
        str(i): replace(trace.server[0], subject=str(i), body=str(i))
        for i in range(size)
    }
    group = replace(group, messages=messages)
    rows = tuple(messages.values())
    trace = replace(
        trace,
        settled_refs=tuple(messages),
        server=rows,
        after=rows,
        server_total=size,
        after_total=size,
    )
    assert bool(evaluate(group, owner, trace).matches) == (size <= 100)
    assert not evaluate(group, owner, replace(trace, server_total=size + 1)).matches
    assert not evaluate(group, owner, replace(trace, after_total=size + 1)).matches


@pytest.mark.parametrize("stage", ["server", "after"])
def test_each_bad_row_invalidates_the_whole_group(stage, example):
    """No partial credit, even for equal count substitutions and hidden duplicates."""
    group, owner, trace = example
    rows = trace.server
    for i, row in enumerate(rows):
        rest = rows[:i] + rows[i + 1 :]
        faults = [rest, (*rows, row), (*rest, rest[0])]
        faults.extend(
            (*rest, replace(row, **{f.name: "foreign"})) for f in fields(Envelope)
        )
        for bad in faults:
            result = evaluate(group, owner, replace(trace, **{stage: bad}))
            assert not result.matches
            assert result.fetches == int(stage == "after")


def test_incomplete_or_stale_reads_and_identity_drift(example):
    """A stale handle or virtual list cannot prove a complete, fresh delta."""
    group, owner, trace = example
    for stage in ("before_owner", "after_owner"):
        observed = getattr(trace, stage)
        for field in fields(Binding):
            changed = replace(observed, **{field.name: "other"})
            assert not evaluate(
                group, owner, replace(trace, **{stage: changed})
            ).matches
    for changed in (
        {"settled_refs": trace.settled_refs[:-1]},
        {"before": trace.after[:1]},
        {"before": None},
        {"after_total": None},
        {"before_total": None},
        {"server_total": None},
        {"after_total": 4},
        {"server_total": 4},
        {"after_tick": trace.fetch_tick},
        {"server_tick": trace.fetch_tick},
        {"before_tick": trace.fetch_tick},
        {"server_id": "other"},
        {"account": "other"},
        {"fetch_count": 2},
        {"fetch_count": 0},
    ):
        assert not evaluate(group, owner, replace(trace, **changed)).matches


@pytest.mark.parametrize(
    "fault", ["not_cancelled", "within_budget", "structure_complete", "focus_stable"]
)
@pytest.mark.parametrize("value", [False, None, "unknown"])
def test_before_and_after_fetch_have_distinct_reservations(example, fault, value):
    """An interrupted response cannot make a fetch available again."""
    group, owner, trace = example
    before = replace(trace, fetch_count=0, **{"before_" + fault: value})
    after = replace(trace, fetch_count=1, **{fault: value})
    assert evaluate(group, owner, before) == Outcome(0)
    assert evaluate(group, owner, after) == Outcome(1)


def test_incomplete_baseline_and_post_fetch_faults(example):
    """Unknown preconditions stop the fetch. Unknown outcomes keep it reserved."""
    group, owner, trace = example
    for value in (False, None, "unknown"):
        assert evaluate(group, owner, replace(trace, baseline_clean=value)) == Outcome(
            0
        )
        for field in ("fetch_reply", "decoy_unchanged", "view_restored", "released"):
            result = evaluate(group, owner, replace(trace, **{field: value}))
            assert result == Outcome(1)


def test_one_pc_cannot_supply_two_mailbox_identities():
    """Reject a second account on a PC even if its address is distinct."""
    from packet_tracer_mcp.domain.enterprise.models.service_plan import (
        ConfigureEmailClient,
    )

    plan = _bound([(1, 4), (2, 4)])
    client = next(a for a in plan.actions if isinstance(a, ConfigureEmailClient))
    plan.actions.append(client.model_copy(update={"mail_id": "other@lab.example"}))
    assert not batches(plan)
