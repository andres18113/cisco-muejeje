"""Delay a previously handed-off generated send and change the active PC identity."""

import pytest
import test_service_mail_script_harness as stub

from packet_tracer_mcp.infrastructure.execution.mail_command import guard_mail_command


@pytest.mark.parametrize("clock", [999, 1000, 1001, 1999, 2000, 2100, None])
@pytest.mark.parametrize("profile", ["same", "foreign", "moved"])
def test_sender_and_time_are_checked_at_execution(clock, profile):
    """An out-of-window or foreign script can neither claim nor send."""
    stub._needs_node()
    source = stub._MailEngine()
    action = stub._send()
    stub._runtime(source).apply_actions([action])
    engine = stub._MailEngine()
    user = engine.state["devices"][stub.PC1]["email"]
    user.update(user="user1", mailId=action.sender_mail_id, smtp=action.smtp_server)
    if profile == "foreign":
        user["mailId"] = "other@example.org"
    if profile == "moved":
        user["smtp"] = "10.0.0.99"
    script = guard_mail_command(
        source.scripts[0], action, issued_ms=1000, lifetime_ms=1000
    )
    stamp = str(clock) if clock is not None else "NaN"
    guarded = "Date.now=function(){return " + stamp + ";};" + script
    engine.evaluate(guarded)
    engine.evaluate(guarded)
    expected = profile == "same" and clock is not None and 1000 <= clock < 2000
    assert len(engine.state["sends"]) == int(expected)
    assert bool(engine.state["globals"].get("__mcpE6Claims")) == expected
    assert not engine.state["forbidden_calls"]
