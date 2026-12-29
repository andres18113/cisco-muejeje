"""Counterexamples using compiled SP-3 actions and the real script generator."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from test_service_mail_compiler import ServiceVerificationKind as Kind
from test_service_mail_compiler import _payload, _plan, _sends
from test_service_mail_script_harness import (
    MAILBOX_SCAN_LIMIT,
    PASSWORD,
    SERVER,
    ActionExecutionStatus,
    _client,
    _mail,
    _MailEngine,
    _needs_node,
    _runtime,
    _seed_account,
    _text_of,
    decide_mutation,
)


def _fixture(pairs):
    _needs_node()
    plan = _plan(_payload(3, pairs=pairs))
    plan = plan.with_message_nonces(
        {ref: f"run{i}" for i, ref in enumerate(plan.message_refs())}
    )
    engine = _MailEngine()
    for name in ("user1", "user2", "user3"):
        _seed_account(engine, name)
    rows = plan.verification_expectations
    for send in _sends(plan):
        engine.state["devices"][send.host_device_name] = _client()
    server = next(v.host_device_name for v in rows if v.kind == Kind.SMTP_DELIVERED)
    engine.state["devices"][server] = engine.state["devices"].pop(SERVER)
    return _sends(plan), rows, engine, _runtime(engine), server


@pytest.mark.parametrize("lost", [True, False])
@pytest.mark.parametrize("mode", ["batch", "serial", "parallel"])
def test_repeated_sender_keeps_one_dispatch(mode, lost):
    """Force re-delivery by the harness. The product must never resubmit on loss."""
    sends, _, engine, runtime, _ = _fixture([(1, 2), (1, 3)])
    engine.lose_answers = lost
    if mode == "batch":
        result = runtime.apply_actions(sends)
    elif mode == "serial":
        result = [runtime.apply_actions([s])[0] for s in sends]
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = [
                one for [one] in pool.map(runtime.apply_actions, ([s] for s in sends))
            ]
    assert len(engine.state["sends"]) == engine.max_active == 1
    assert {r.action_id for r in result} == {s.id for s in sends}
    causes = {decide_mutation(r).cause for r in result}
    if lost:
        assert causes == {"result_not_observed"}
    else:
        assert "not_attempted:refused:subject_claimed" in causes
    engine.lose_answers = False
    replay = runtime.apply_actions(sends)
    assert len(engine.state["sends"]) == 1
    assert {decide_mutation(r).cause for r in replay} == {
        "effect_unobservable:own_claim_replayed",
        "not_attempted:refused:subject_claimed",
    }
    assert all(PASSWORD not in _text_of(r) for r in result + replay)


def test_individual_mailbox_matches_do_not_prove_a_joint_snapshot():
    """Identical counters can describe two histories with different contents."""
    sends, rows, engine, runtime, server = _fixture([(1, 3), (2, 3)])
    for send in sends:
        runtime.apply_actions([send])
    assert len(engine.state["sends"]) == 2
    account = engine.state["devices"][server]["accounts"]["user3"]
    a, b = account["mails"]
    checks = [v for v in rows if v.kind == Kind.SMTP_DELIVERED]
    assert len(checks) == 2
    together = [runtime.verify(v) for v in checks]
    for check, reference in zip(checks, together, strict=True):
        own = next(m for m in (a, b) if m["from"] == check.expected["sender_mail_id"])
        account = engine.state["devices"][server]["accounts"]["user3"]
        account["mails"] = [own, _mail("other")]
        split = runtime.verify(check)
        assert split.observed == reference.observed
        assert split.status == reference.status == ActionExecutionStatus.PARTIAL
        assert split.observed["matches"] == 1

    account = engine.state["devices"][server]["accounts"]["user3"]
    account["mails"] = [a, b] + [_mail("other")] * (MAILBOX_SCAN_LIMIT - 2) + [a]
    for check in checks:
        result = runtime.verify(check)
        assert result.observed["truncated"] and result.observed["matches"] == 1
        assert result.status != ActionExecutionStatus.VERIFIED
    before = len(engine.scripts)
    gated = [runtime.verify(v) for v in rows if v.kind == Kind.POP3_RETRIEVE]
    assert len(gated) == 2
    assert all(r.status == ActionExecutionStatus.UNOBSERVABLE for r in gated)
    assert len(engine.scripts) == before
