"""Exercise SP-4 measurement scripts on a simulated engine only."""

from dataclasses import replace

import pytest
from service_qualification_engine import FakeClock, NodeEngine, NodeEngineTransport

from packet_tracer_mcp.application.server_service_qualification.ledgered_transport import (
    LedgeredTransport,
)
from packet_tracer_mcp.application.server_service_qualification.operation_budget import (
    OperationLedger,
    OperationRefused,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    Q1_PC1,
    Q1_PC2,
)
from packet_tracer_mcp.infrastructure.execution.sp4_probe import (
    Lookup,
    capture_lookup,
    window_refusal,
)


@pytest.fixture
def terminal(tmp_path):
    """Create disposable terminals, without opening a Packet Tracer channel."""
    engine = NodeEngine(tmp_path, terminals=True, lookup_body="opaque native text")
    try:
        for pc in (Q1_PC1, Q1_PC2):
            engine.seed_device(pc, "PC-PT")
        clock = FakeClock()
        ledger = OperationLedger(max_operations=600, max_seconds=1800, clock=clock)
        ledger.reserve(60, 300)
        wire = NodeEngineTransport(engine)
        yield engine, ledger, wire, LedgeredTransport(ledger, wire, clock.sleep, clock)
    finally:
        engine.close()


def test_guard_is_required_before_typing(terminal):
    """An absent guard or a lost grant must not reach either PC."""
    engine, ledger, wire, bound = terminal
    with pytest.raises(OperationRefused, match="effect_guard_not_bound"):
        capture_lookup(Lookup.GOOD, bound)
    ledger.bind_effect_guard(lambda *_: "foreign_process")
    with pytest.raises(OperationRefused, match="foreign_process"):
        capture_lookup(Lookup.GOOD, bound)
    assert not wire.calls and not engine.snapshot()["terminal_commands"]


@pytest.mark.parametrize("delay", [0, 3, 99])
def test_one_command_per_case_and_no_fallback(terminal, delay):
    """Exercise both PCs with delayed or absent output and exact command counts."""
    engine, ledger, wire, bound = terminal
    ledger.bind_effect_guard(lambda *_: "")
    engine.configure(terminal_response_delay_reads=delay)
    for case in Lookup:
        reading = capture_lookup(case, bound)
        assert reading.before and reading.polls
        if delay == 99:
            assert reading.reason and len(reading.polls) == 12
            break
        assert not reading.reason
        assert "opaque native text" in reading.polls[-1]["output"]
    commands = [
        {"device": Q1_PC1, "command": "nslookup web.sp4.test"},
        {"device": Q1_PC1, "command": "nslookup missing.sp4.test"},
        {"device": Q1_PC2, "command": "nslookup web.sp4.test"},
    ]
    assert engine.snapshot()["terminal_commands"] == commands[: 1 if delay == 99 else 3]
    assert ledger.used == len(wire.calls)
    assert all("\n" not in js and "//" not in js for _, js in wire.calls)


@pytest.mark.parametrize("lost", [1, 2, 3])
def test_lost_reply_preserves_prefix_and_never_retypes(terminal, lost):
    """Lose the start or either read even though the stub executes the script."""
    engine, ledger, wire, bound = terminal
    ledger.bind_effect_guard(lambda *_: "")
    engine.configure(terminal_response_delay_reads=2)
    wire.lose.add(lost)
    result = capture_lookup(Lookup.GOOD, bound)
    assert result.reason and len(wire.calls) == lost
    assert len(engine.snapshot()["terminal_commands"]) == 1
    assert len(result.polls) == max(0, lost - 2)


def test_window_faults_never_produce_a_complete_capture(terminal):
    """Reject stale, cut, repeated and misattributed windows without interpreting DNS."""
    _, ledger, _, bound = terminal
    ledger.bind_effect_guard(lambda *_: "")
    result = capture_lookup(Lookup.GOOD, bound)
    last = result.polls[-1]
    raw = last["output"]
    assert not window_refusal(result)
    for fault in (
        {"owner_name": Q1_PC2},
        {"owner_name": "", "owner_candidates": 2},
        {"owner_evidence": ""},
        {"output": result.before},
        {"output": raw[:-1]},
        {"output": raw.replace("web.sp4.test", "other.sp4.test")},
        {"output": raw.replace("opaque native text", " ")},
        {"output": raw + raw},
    ):
        assert window_refusal(replace(result, polls=({**last, **fault},)))


@pytest.mark.parametrize("index", [1, 2, 11, 12])
@pytest.mark.parametrize("prefix", ["", "nsl", "nslookup web.sp4.tes"])
def test_wait_for_late_echo_without_typing_twice(terminal, monkeypatch, index, prefix):
    """Inject a lagging terminal between the acknowledged dispatch and the echo."""
    import json

    engine, ledger, wire, bound = terminal
    ledger.bind_effect_guard(lambda *_: "")
    dispatch = wire.dispatch_and_wait

    def lag(js, timeout):
        outcome = dispatch(js, timeout)
        if 1 < len(wire.calls) <= index + 1:
            data = json.loads(outcome.body)
            data.update(
                output="C:\\>" + prefix,
                owner_name="",
                owner_evidence="none",
                owner_candidates=0,
                owner_candidate_names=[],
                owner_candidate_evidence="none",
            )
            return replace(outcome, body=json.dumps(data))
        return outcome

    monkeypatch.setattr(wire, "dispatch_and_wait", lag)
    result = capture_lookup(Lookup.GOOD, bound)
    assert len(result.polls) == min(12, index + 1)
    assert bool(result.reason) == (index == 12)
    assert len(engine.snapshot()["terminal_commands"]) == 1


@pytest.mark.parametrize("at", [1, 2])
@pytest.mark.parametrize(
    "body",
    ['{"before":"C:\\\\>","sta', "ERROR:terminal unavailable", "bad\nreply", "[]"],
)
def test_malformed_transport_preserves_sanitized_evidence(
    terminal, monkeypatch, at, body
):
    """Preserve a cut reply at either boundary, including text and newlines."""
    _, ledger, wire, bound = terminal
    ledger.bind_effect_guard(lambda *_: "")
    dispatch = wire.dispatch_and_wait

    def corrupt(js, timeout):
        outcome = dispatch(js, timeout)
        return replace(outcome, body=body) if len(wire.calls) == at else outcome

    monkeypatch.setattr(wire, "dispatch_and_wait", corrupt)
    result = capture_lookup(Lookup.GOOD, bound)
    assert result.reason and len(wire.calls) == at
    assert (result.start if at == 1 else result.polls[-1])["raw"] == body


@pytest.mark.parametrize("names", [[Q1_PC2], [Q1_PC1, Q1_PC2]])
def test_foreign_or_ambiguous_echo_stops_immediately(terminal, monkeypatch, names):
    """No further inspection can promote a foreign or ambiguous command owner."""
    import json

    engine, ledger, wire, bound = terminal
    ledger.bind_effect_guard(lambda *_: "")
    dispatch = wire.dispatch_and_wait

    def other(js, timeout):
        outcome = dispatch(js, timeout)
        if len(wire.calls) == 1:
            return outcome
        data = json.loads(outcome.body)
        data.update(
            owner_name=names[0],
            owner_candidates=len(names),
            owner_candidate_names=names,
        )
        return replace(outcome, body=json.dumps(data))

    monkeypatch.setattr(wire, "dispatch_and_wait", other)
    result = capture_lookup(Lookup.GOOD, bound)
    assert result.reason == "unconfirmed_source" and len(wire.calls) == 2
    assert len(engine.snapshot()["terminal_commands"]) == 1


def test_error_response_does_not_publish_credential_fields(terminal, monkeypatch):
    """Keep context even if an unexpected error includes a token field."""
    _, ledger, wire, bound = terminal
    ledger.bind_effect_guard(lambda *_: "")
    dispatch = wire.dispatch_and_wait

    def error(js, timeout):
        return replace(
            dispatch(js, timeout), body='ERROR:device failed\n"token":"sensitive'
        )

    monkeypatch.setattr(wire, "dispatch_and_wait", error)
    result = capture_lookup(Lookup.GOOD, bound)
    assert result.reason and "sensitive" not in result.start["raw"]
    assert result.start["raw"].startswith("ERROR:device failed")


@pytest.mark.parametrize(
    ("case", "limit"),
    [(Lookup.GOOD, 12), (Lookup.MISSING, 12), (Lookup.STOPPED, 48)],
)
@pytest.mark.parametrize("prompt_read", [12, 13, 24, 48, 49])
def test_lookup_retains_native_timeouts_until_prompt_or_limit(
    terminal, monkeypatch, case, limit, prompt_read
):
    """Two P2 timeout messages are still an open window until the prompt returns."""
    import json

    engine, ledger, wire, bound = terminal
    ledger.bind_effect_guard(lambda *_: "")
    pc, command = case.value
    header = "\nServer: [192.0.2.10]\nAddress:  192.0.2.10\n"
    timeout_line = "DNS request timed out.\n\ttimeout was 15000 milli seconds.\n"
    engine.configure(lookup_body=(header + timeout_line * 2).rstrip("\n"))
    dispatch = wire.dispatch_and_wait
    replies = []

    def render(js, timeout):
        outcome = dispatch(js, timeout)
        if len(wire.calls) == 1:
            return outcome
        data = json.loads(outcome.body)
        index = len(replies) + 1
        if index < prompt_read:
            prefix = data["output"].split(header)[0]
            data["output"] = prefix + header + timeout_line * min(2, index // 6)
        replies.append(data)
        return replace(outcome, body=json.dumps(data))

    monkeypatch.setattr(wire, "dispatch_and_wait", render)
    result = capture_lookup(case, bound)
    complete = prompt_read <= limit
    assert result.reason == ("" if complete else "incomplete_window")
    assert len(result.polls) == min(prompt_read, limit)
    assert result.polls == tuple(replies)
    expected = result.before + command + "\n" + header + timeout_line * 2
    assert result.polls[-1]["output"] == expected + ("C:\\>" if complete else "")
    assert ledger.used == len(wire.calls) == len(result.polls) + 1
    commands = engine.snapshot()["terminal_commands"]
    assert commands == [{"device": pc, "command": command}]
