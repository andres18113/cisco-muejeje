"""Qualification for the native request boundary, independent of delivery."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

import pytest
import test_service_mail_script_harness as harness


@pytest.mark.parametrize("returned", [True, False, 1, "true", None, {}])
def test_native_return_is_never_inferred_from_truthiness(returned):
    """Keep a native boolean only and never classify delivery from it."""
    harness._needs_node()
    engine = harness._MailEngine(smtp_return=returned)
    (row,) = harness._runtime(engine).apply_actions([harness._send()])
    assert len(engine.state["sends"]) == 1
    expected = {"smtp_request_return": returned} if type(returned) is bool else {}
    assert row.observation_details == expected
    assert row.cause == "no_qualified_observation"
    assert harness.decide_mutation(row).sticky
    reply = json.loads(engine.reports[0])["results"][0]["call_result"]
    assert reply is (returned if type(returned) is bool else None)


def _bound(nonce="a" * 32):
    return harness._send(nonce=nonce).model_copy(
        update={"id": "sp3b-" + nonce, "message_ref": "msg/" + nonce}
    )


def _reserve_and_send(directory, engine, action, **kwargs):
    from packet_tracer_mcp.adapters.cli.sp3b_dispatch import dispatch_once
    from packet_tracer_mcp.infrastructure.execution.mail_census import read_mail_census

    def fake(js, timeout):
        scope = json.loads(js.split("var c=", 1)[1].split(";", 1)[0])
        return json.dumps(
            dict(binding=scope["binding"], reason="", counts=[0, 0], matches=[0, 0])
        )

    baseline = read_mail_census(
        fake, action, harness.SERVER, ("user1", "user2"), sequence=0
    )
    opts = dict(
        channel="http",
        build="9.0.1.0858",
        deployment_id="qualification/ep1",
        baseline=baseline,
    )
    opts.update(kwargs)
    return dispatch_once(
        directory, action, lambda a: harness._runtime(engine).apply_actions([a]), **opts
    )


@pytest.mark.parametrize("loss,throws", [(True, False), (False, True), (False, False)])
def test_restart_cannot_repeat_a_spent_operation(tmp_path, loss, throws):
    """Even losing the engine claim cannot authorize a second submission."""
    harness._needs_node()
    engine = harness._MailEngine(send_throws_after_effect=throws)
    engine.lose_answers = loss
    action = _bound()
    result = _reserve_and_send(tmp_path, engine, action)
    assert result.status == ("UNKNOWN" if loss or throws else "VERIFIED")
    assert len(engine.state["sends"]) == 1
    engine.state["globals"] = {}
    for replay in [
        action,
        _bound("b" * 32),
        action.model_copy(update={"host_device_name": harness.PC2}),
    ]:
        assert _reserve_and_send(tmp_path, engine, replay).status == "BLOCKED"
    assert len(engine.scripts) == 1
    text = json.dumps(asdict(result)) + "".join(
        p.read_text() for p in tmp_path.iterdir()
    )
    if harness.PASSWORD in text:
        pytest.fail("credential in dispatch evidence")


def test_concurrent_reservation_has_one_owner(tmp_path):
    """Exactly one competing caller obtains a durable sender reservation."""
    harness._needs_node()
    engine = harness._MailEngine()
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(
            pool.map(
                lambda n: _reserve_and_send(tmp_path, engine, _bound(str(n) * 32)),
                range(5),
            )
        )
    assert sorted(r.status for r in results) == ["BLOCKED"] * 4 + ["VERIFIED"]
    assert len(engine.state["sends"]) == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(channel="file"),
        dict(build="other"),
        dict(deployment_id=""),
        dict(baseline=None),
    ],
)
def test_unbound_dispatch_is_blocked_before_reservation(tmp_path, kwargs):
    """A deployment, HTTP build and fresh complete census are prerequisites."""
    engine = harness._MailEngine()
    assert _reserve_and_send(tmp_path, engine, _bound(), **kwargs).status == "BLOCKED"
    assert not list(tmp_path.iterdir()) and not engine.scripts


@pytest.mark.parametrize("extra", [None, {}, {"id": "foreign"}, {"id": 123}])
def test_surplus_reply_cannot_confirm_a_send(tmp_path, extra):
    """A valid row mixed with debris cannot prove an unambiguous response."""
    harness._needs_node()
    engine = harness._MailEngine()
    dispatch = engine.dispatch_and_wait

    def corrupt(js, timeout):
        response = dispatch(js, timeout)
        data = json.loads(response.body)
        data["results"].append(extra)
        return harness.BridgeDispatchOutcome(
            dispatch=response.dispatch, result=response.result, body=json.dumps(data)
        )

    engine.dispatch_and_wait = corrupt
    assert _reserve_and_send(tmp_path, engine, _bound()).status == "UNKNOWN"
    assert _reserve_and_send(tmp_path, engine, _bound()).status == "BLOCKED"
    assert len(engine.state["sends"]) == 1


def test_interrupted_flush_cannot_arm_sender(tmp_path, monkeypatch):
    """A partial reservation survives storage errors and blocks replay."""
    import os

    engine = harness._MailEngine()

    def interrupted(_):
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", interrupted)
        assert _reserve_and_send(tmp_path, engine, _bound()).status == "BLOCKED"
    assert _reserve_and_send(tmp_path, engine, _bound()).status == "BLOCKED"
    assert not engine.scripts
