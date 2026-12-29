"""Exercise loss of a send reservation only in the offline Script Engine double."""

from copy import deepcopy

import pytest
from test_service_mail_script_harness import (
    PASSWORD,
    _runtime,
    _text_of,
    decide_mutation,
)
from test_sp3_batch_runtime import Kind, _fixture


@pytest.mark.parametrize("lost", [False, True])
@pytest.mark.parametrize("throw", [False, True])
def test_a_matching_mailbox_cannot_replace_a_replay_guard(lost, throw):
    """Force an old script after a matching read, with and without its guard."""
    (first, second), rows, engine, runtime, server = _fixture([(1, 2), (1, 3)])
    engine.lose_answers = lost
    engine.state["send_throws_after_effect"] = throw
    [sent] = runtime.apply_actions([first])
    [old_script] = engine.scripts
    key = f"email_client:{first.host_device_name}"
    claim = deepcopy(engine.claims()[key])
    assert claim["state"] == ("unknown" if throw else "completed")
    assert PASSWORD not in _text_of(sent)
    if lost:
        assert decide_mutation(sent).cause == "result_not_observed"
    engine.lose_answers = False
    engine.state["send_throws_after_effect"] = False
    check = next(
        v for v in rows if v.action_id == first.id and v.kind == Kind.SMTP_DELIVERED
    )
    # Recreating the Python runtime does not end an engine-side reservation.
    fresh = _runtime(engine)
    assert fresh.verify(check).observed["matches"] == 1
    [blocked] = fresh.apply_actions([second])
    assert decide_mutation(blocked).cause == "not_attempted:refused:subject_claimed"
    engine.evaluate(old_script)
    assert engine.claims()[key] == claim
    assert len(engine.state["sends"]) == 1

    # Counterfactual fault in the test double, never a product release operation.
    del engine.claims()[key]
    engine.evaluate(old_script)
    assert len(engine.state["sends"]) == 2
    assert fresh.verify(check).observed["matches"] == 2
    assert engine.claims()[key]["seq"] > claim["seq"]
    assert (
        len(
            engine.state["devices"][server]["accounts"][first.recipient_username][
                "mails"
            ]
        )
        == 2
    )


def test_reserving_a_successor_only_protects_until_that_claim_disappears():
    """The newer slot temporarily shields the older operation, not permanently."""
    (first, second), _, engine, runtime, _ = _fixture([(1, 2), (1, 3)])
    runtime.apply_actions([first])
    [old_script] = engine.scripts
    key = f"email_client:{first.host_device_name}"
    del engine.claims()[key]
    runtime.apply_actions([second])
    successor = deepcopy(engine.claims()[key])
    assert successor["op_id"] == second.id
    engine.evaluate(old_script)
    assert engine.claims()[key] == successor
    assert len(engine.state["sends"]) == 2
    del engine.claims()[key]
    engine.evaluate(old_script)
    assert [item["to"] for item in engine.state["sends"]] == [
        first.recipient_mail_id,
        second.recipient_mail_id,
        first.recipient_mail_id,
    ]
