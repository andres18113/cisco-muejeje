"""Replay the three native SP4-P windows through the product reader."""

import json
from itertools import repeat

import pytest
from service_qualification_engine import FakeClock, NodeEngine, NodeEngineTransport

from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus as Status,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceEvidenceKind,
    ServiceVerificationExpectation,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind as Kind,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import (
    RuntimeServiceVerification,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime as Runtime,
)

# Native transcript text from 2026-12-25T18-28-32Z-a5ca21fd. The previous
# good answer remains in the missing-name transaction's terminal baseline.
PROMPT = "C:\\>"
BEFORE = "\nCisco Packet Tracer PC Command Line 1.0\n" + PROMPT
HEADER = "\nServer: [192.0.2.10]\nAddress:  192.0.2.10\n"
GOOD = (
    HEADER
    + "\nNon-authoritative answer:\nName:   web.sp4.test\nAddress:   192.0.2.10\n           \n"
)
MISSING = HEADER + "*** UnKnown can't find missing.sp4.test: Non-existent domain.\n\n"
TIMEOUT = "DNS request timed out.\n\ttimeout was 15000 milli seconds.\n"
STOPPED = HEADER + TIMEOUT * 3 + "*** Request to 192.0.2.10 timed-out\n\n"
PRIOR = BEFORE + "nslookup web.sp4.test\n" + GOOD + PROMPT


def expectation(**changes):
    """Select a fixed PC and the planned DNS name, address and resolver."""
    fields = dict(
        hostname="web.sp4.test", address="192.0.2.10", server_address="192.0.2.10"
    )
    return ServiceVerificationExpectation(
        id="query",
        service_id="dns",
        action_id="dns-on",
        host_device_id="dns-1",
        host_device_name="DNS1",
        client_device_id="pc-1",
        client_device_name="PC1",
        kind=Kind.NSLOOKUP,
        evidence_kind=ServiceEvidenceKind.BEHAVIORAL,
        expected=fields | changes,
    )


def replay(body, *, before=BEFORE, patch=None, no_prompt=False, **changes):
    """Return one correlated dispatch and as many terminal reads as requested."""
    plan = expectation(**changes)
    command = "nslookup " + plan.expected["hostname"]
    output = before + command + "\n" + body + ("" if no_prompt else PROMPT)
    started = dict(
        started=True,
        before=before,
        blocked="",
        terminal_kind="command_prompt",
        snapshot={
            "device_count": 1,
            "devices": [["PC1", 1, len(before), before[-256:]]],
        },
    )
    last = dict(
        output=output,
        found=True,
        configuration_channel=True,
        owner_name="PC1",
        owner_candidates=1,
        owner_candidate_names=["PC1"],
        owner_refusal="none",
        owner_evidence="dispatch_transcript_delta",
        owner_candidate_evidence="dispatch_transcript_delta",
        device_count=1,
    ) | (patch or {})
    calls = []
    clock = FakeClock()

    def reply(js, _timeout):
        calls.append(js)
        return json.dumps(started if len(calls) == 1 else last)

    row = Runtime(list, reply, clock=clock, sleeper=clock.sleep).verify(plan)
    assert len(calls) <= 49
    assert sum("enterCommand(" in js for js in calls) == 1
    assert all("ping " not in js for js in calls)
    reloaded = RuntimeServiceVerification.model_validate_json(row.model_dump_json())
    assert row == reloaded
    evidence = json.loads(reloaded.observed["lookup_capture"])
    assert evidence["start"] == started
    assert evidence["polls"] == list(repeat(last, len(calls) - 1))
    assert row.cause
    return row


@pytest.mark.parametrize("negative", [True, False])
def test_lookup_replays_sealed_windows(negative):
    """The resolver and earlier answers never constitute this lookup's answer."""
    assert replay(GOOD, must_resolve=not negative).status is (
        Status.FAILED if negative else Status.VERIFIED
    )
    missing = replay(
        MISSING, before=PRIOR, hostname="missing.sp4.test", must_resolve=not negative
    )
    assert missing.status is (Status.VERIFIED if negative else Status.FAILED)
    stopped = replay(STOPPED, must_resolve=not negative)
    assert stopped.status is Status.UNKNOWN
    assert stopped.cause == "dns_timeout"


def test_resolver_and_answer_are_compared_independently():
    """Rotate each address, including cases where the server hosts the page."""
    for address in ("192.0.2.1", "192.0.2.100", "198.51.100.9"):
        body = GOOD.replace("Address:   192.0.2.10", "Address:   " + address)
        assert replay(body, address=address).status is Status.VERIFIED
        assert replay(body).status is Status.FAILED
        assert replay(GOOD, server_address=address).status is Status.FAILED
        assert replay(GOOD + f"Address:   {address}\n").status is Status.FAILED
        assert replay(GOOD + f"           {address}\n").status is Status.FAILED
    assert replay(GOOD.replace("web.", "other.")).status is Status.FAILED


@pytest.mark.parametrize(
    "body", [HEADER, GOOD * 2, GOOD + "unknown\n", HEADER + "unsupported\n"]
)
def test_unknown_or_duplicated_response_is_inconclusive(body):
    """A complete but undecidable window never proves absence."""
    assert replay(body, must_resolve=False).status is Status.UNKNOWN


@pytest.mark.parametrize(
    "changes",
    [
        {"owner_name": "PC2"},
        {"owner_candidate_names": ["PC2"]},
        {"owner_candidates": True},
        {"owner_candidates": 2},
        {"owner_refusal": "dispatch_snapshot_unavailable"},
        {"found": False},
        {"owner_candidate_evidence": "none"},
        {"owner_evidence": "none"},
        {"output": PRIOR},
        {"output": "stale" + PRIOR},
        {"output": BEFORE + "nslookup other.test\n" + GOOD + PROMPT},
        {"output": PRIOR + PRIOR},
    ],
)
def test_lookup_never_admits_an_unattributed_window(changes):
    """Generate crossed subjects, stale baselines and missing provenance."""
    row = replay(GOOD, before=PRIOR, patch=changes)
    assert not row.fresh_evidence and row.status in {
        Status.UNKNOWN,
        Status.UNOBSERVABLE,
    }


def test_lookup_never_decides_from_an_unfinished_answer():
    """A complete-looking body without a final prompt has no authority."""
    assert replay(GOOD, no_prompt=True).status is Status.UNKNOWN


@pytest.mark.parametrize(
    "hostname", ["", "x\nping host", "a b", ".test", "a." + "x" * 64]
)
def test_invalid_names_never_reach_the_terminal(hostname):
    """Arbitrary terminal input is not an opt-in DNS name."""
    calls = []
    row = Runtime(list, lambda *args: calls.append(args)).verify(
        expectation(hostname=hostname)
    )
    assert row.cause == "invalid_hostname" and not calls


@pytest.mark.parametrize("loss", [0, 1, 2])
def test_real_command_is_typed_once_for_any_product_name(tmp_path, loss):
    """Use the real scripts and an enumerated peer, losing each reply in turn."""
    name = "api-3.branch.example"
    clock = FakeClock()
    engine = NodeEngine(
        tmp_path, terminals=True, lookup_body=GOOD.replace("web.sp4.test", name)
    )
    try:
        for pc in ("PC1", "PC2"):
            engine.seed_device(pc, "PC-PT")
        wire = NodeEngineTransport(engine, lose={loss})
        runtime = Runtime(
            list,
            wire.send_and_wait,
            dispatch_and_wait=wire.dispatch_and_wait,
            clock=clock,
            sleeper=clock.sleep,
        )
        row = runtime.verify(expectation(hostname=name))
        assert row.status is (Status.UNOBSERVABLE if loss else Status.VERIFIED)
        assert engine.snapshot()["terminal_commands"] == [
            {"device": "PC1", "command": "nslookup " + name}
        ]
        assert len(wire.calls) == (loss or 2)
    finally:
        engine.close()


@pytest.mark.parametrize(
    "malformed", ["ERROR:token=secret-value", '{"secret":"secret-value', "not json"]
)
def test_unreadable_replies_keep_sanitized_evidence(malformed):
    """An unreadable response leaves a reason and a usable diagnostic."""
    row = Runtime(list, lambda *_: malformed).verify(expectation())
    assert row.status is Status.UNOBSERVABLE and row.cause
    assert "secret-value" not in row.model_dump_json()
    assert json.loads(row.observed["lookup_capture"])["start"]["raw"]


@pytest.mark.parametrize(
    "kind,scheme",
    [
        (Kind.HTTPS_BY_HOSTNAME, "https"),
        (Kind.HTTPS_FETCH, "https"),
        (Kind.HTTP_BY_HOSTNAME, "http"),
        (Kind.HTTP_FETCH, "http"),
    ],
)
@pytest.mark.parametrize(
    "fault", ["", "wrong_mode", "no_release", "stale", "empty_marker"]
)
def test_opted_in_pages_need_marker_mode_and_release(kind, scheme, fault):
    """Exercise actual mode, stale content and cleanup apart from page success."""
    marker = "sp4-test-0003"
    target = (
        "web.sp4.test"
        if kind in {Kind.HTTPS_BY_HOSTNAME, Kind.HTTP_BY_HOSTNAME}
        else "192.0.2.10"
    )
    plan = expectation().model_copy(
        update={
            "kind": kind,
            "expected": {
                "scheme": scheme,
                "verify_by_name": True,
                "marker": "" if fault == "empty_marker" else marker,
                "hostname" if target.endswith(".test") else "address": target,
            },
        }
    )
    mode = (scheme == "https") != (fault == "wrong_mode")
    start = dict(
        started=True,
        go_result=True,
        go_result_type="boolean",
        content_before=marker if fault == "stale" else "",
        https_mode=mode,
        https_mode_type="boolean",
        owner_device="PC1",
        owner_read=True,
        owned=True,
    )
    release = dict(found=True, deleted=True, present=False, error="")
    calls = []

    def reply(js, _timeout):
        calls.append(js)
        if len(calls) == 1:
            return json.dumps(start)
        if "deleteClient" in js:
            return None if fault == "no_release" else json.dumps(release)
        return json.dumps(dict(found=True, content=marker))

    row = Runtime(list, reply).verify(plan)
    assert (row.status is Status.VERIFIED) == (not fault), row.cause
    if fault == "empty_marker":
        assert not calls
        return
    assert len(calls) in (2, 3)
    assert "deleteClient" in calls[-1]
    assert row.observed["selected_url"] == f"{scheme}://{target}/"
    assert (row.observed["released"] == "released") == (fault != "no_release")


def test_compiler_negative_has_no_planned_answer_address():
    """The reusable negative query names a resolver and no expected answer."""
    assert (
        replay(
            MISSING,
            before=PRIOR,
            hostname="missing.sp4.test",
            must_resolve=False,
            address="",
        ).status
        is Status.VERIFIED
    )


@pytest.mark.parametrize("timeouts", [1, 2])
def test_same_query_can_finish_after_native_dns_timeouts(timeouts):
    """Require E1's repeated resolver and exactly one definitive answer."""
    from packet_tracer_mcp.domain.enterprise.models.service_runtime import (
        ObservationFact,
    )
    from packet_tracer_mcp.domain.enterprise.services.nslookup import assess_answer

    hostname = "http.sp4-483774fdd763.lab.example"
    expected = dict(hostname=hostname, server_address="10.72.0.2", address="10.72.0.4")
    header = "Server: [10.72.0.2]\nAddress:  10.72.0.2\n"
    prefix = header + TIMEOUT * timeouts + "\n"
    answer = (
        "\nNon-authoritative answer:\n"
        "Name:   http.sp4-483774fdd763.lab.example\n"
        "Address:   10.72.0.4\n"
    )
    body = prefix + header + answer
    reading = assess_answer(body, expected)
    assert reading.fact is ObservationFact.OBSERVED
    assert reading.address == expected["address"]
    assert reading.server_address == expected["server_address"]

    for wrong in (
        body.replace("10.72.0.4", "10.72.0.40"),
        body + "Address:   10.72.0.9\n",
        body + "           10.72.0.9\n",
    ):
        assert assess_answer(wrong, expected).fact is ObservationFact.CONTRADICTED

    for other in (
        header.replace("10.72.0.2", "10.72.0.3"),
        header.replace("[10.72.0.2]", "[10.72.0.3]"),
        header.replace("Address:  10.72.0.2", "Address:  10.72.0.3"),
    ):
        for changed in (
            prefix.replace(header, other) + header + answer,
            prefix + other + answer,
        ):
            assert assess_answer(changed, expected).fact is not ObservationFact.OBSERVED

    for incomplete in (
        prefix,
        prefix + header,
        body.replace("15000", "unknown", 1),
        body.replace("DNS request timed out.\n", "", 1),
        body.replace("10.72.0.4", "10.72."),
        body + answer,
        body + header + answer,
        body + TIMEOUT,
    ):
        assert assess_answer(incomplete, expected).fact is not ObservationFact.OBSERVED
