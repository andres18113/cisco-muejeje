"""Synthetic SP-3 phase observations, independent of native files and labels."""

from copy import deepcopy
from itertools import product

import pytest

from packet_tracer_mcp.domain.enterprise.services.mail_qualification import (
    assess_mail_attempt,
)


def _sample(smtp=2, pop=None, *, absent=False, fetch=True):
    identity = dict(
        ok=True,
        smtp=True,
        pop=True,
        domain=True,
        a=True,
        b=True,
        sender=True,
        recipient=not absent,
    )
    empty = dict(read=True, count=0, match=False)
    exact = dict(
        empty, count=1, match=True, rcpt=True, subject=True, body=True, **{"from": True}
    )
    if absent:
        identity["absent"] = True
    blank = dict(identity, client=empty)
    if not absent:
        blank["server"] = empty
    setup = dict(blank, freeA=True, freeB=True, addA=True)
    if not absent:
        setup["addB"] = True
    event = dict(
        source=True,
        id_ok=True,
        name_ok=True,
        class_ok=True,
        timely=True,
        sent=True,
        received=False,
        error=False,
        code=smtp,
        destination=True,
        subject=True,
        body=True,
        valid=smtp == 2,
    )
    receipt = dict(
        event,
        sent=False,
        received=pop is None,
        error=pop is not None,
        sender=pop is None,
        subject=pop is None,
        body=pop is None,
        valid=pop is None,
        destination=False,
    )
    receipt.pop("code")
    if pop is not None:
        receipt["code"] = pop
    n = 3 if fetch else 1
    rows = {
        "setup": setup,
        "observe": dict(blank, registered=n),
        "send": dict(blank, attempted=True, events=[], overflow=False),
        "smtp-00": dict(blank, before=True, events=[event], overflow=False),
        "release": dict(
            ok=True,
            overflow=False,
            inert=n,
            release_errors=0,
            release_attempts=2 if fetch else 1,
            events=[event],
        ),
    }
    if fetch:
        rows["smtp-00"]["server"] = exact
        rows["fetch"] = dict(
            blank, server=exact, events=[event], attempted=True, overflow=False
        )
        rows["pop-00"] = dict(
            blank,
            server=exact if pop else empty,
            before=True,
            events=[event, receipt],
            overflow=False,
        )
        rows["release"]["events"].append(receipt)
    return {k: deepcopy(v) for k, v in rows.items()}


@pytest.mark.parametrize(
    "params,observed,outcome",
    [
        ({}, (False, True, True, True, 2, None), "end_to_end_observed"),
        (
            dict(smtp=11, fetch=False),
            (False, False, False, False, 11, None),
            "explicit_non_success",
        ),
        (dict(pop=9), (False, True, True, False, 2, 9), "explicit_non_success"),
        (
            dict(absent=True, fetch=False),
            (True, True, False, False, 2, None),
            "inconclusive",
        ),
        (
            dict(smtp=5, fetch=False),
            (False, False, False, False, 5, None),
            "explicit_non_success",
        ),
        (dict(pop=3), (False, True, True, False, 2, 3), "explicit_non_success"),
        (
            dict(smtp=4, fetch=False, absent=True),
            (True, False, False, False, 4, None),
            "explicit_non_success",
        ),
        (
            dict(smtp=6, fetch=False),
            (False, False, False, False, 6, None),
            "inconclusive",
        ),
        (dict(pop=4), (False, True, True, False, 2, 4), "inconclusive"),
    ],
)
def test_independent_smtp_and_pop_observations(params, observed, outcome):
    """An acknowledgment can coexist with proven account absence."""
    rows = _sample(**params)
    rows["summary"] = {"observed": False, "outcome": "untrusted"}
    grade = assess_mail_attempt(rows)
    assert grade.configuration_observed
    assert grade.disposition == outcome
    assert (
        grade.recipient_absent,
        grade.smtp_acknowledged,
        grade.delivered,
        grade.retrieved,
        grade.smtp_code,
        grade.pop3_code,
    ) == observed


@pytest.mark.parametrize(
    "phase", ["setup", "observe", "send", "smtp-00", "fetch", "pop-00", "release"]
)
@pytest.mark.parametrize("fault", ["missing", "lost", "duplicate", "numeric"])
def test_missing_or_repeated_stages_cannot_pass(phase, fault):
    """Every phase is bounded and requires an observed response."""
    rows = _sample()
    if fault == "missing":
        del rows[phase]
    if fault == "lost":
        rows[phase] = {"unobserved": True}
    if fault == "duplicate":
        rows[phase.split("-")[0] + "-01"] = deepcopy(rows[phase])
    if fault == "numeric":
        rows[phase]["ok"] = 1
    grade = assess_mail_attempt(rows)
    assert grade.disposition == "inconclusive" and grade.cause
    assert not grade.retrieved


@pytest.mark.parametrize(
    "target,field",
    [
        ("setup", "domain"),
        ("setup", "smtp"),
        ("setup", "pop"),
        ("observe", "recipient"),
        ("send", "attempted"),
        ("smtp-00", "before"),
        ("smtp-00.server", "from"),
        ("smtp-00.server", "rcpt"),
        ("smtp-00.server", "subject"),
        ("smtp-00.server", "body"),
        ("fetch.server", "match"),
        ("fetch", "attempted"),
        ("pop-00", "before"),
        ("pop-00.client", "read"),
    ],
)
def test_exact_bindings_are_required(target, field):
    """The match flag cannot repair an unreadable or contradictory observation."""
    rows = _sample()
    obj = rows
    for key in target.split("."):
        obj = obj[key]
    obj[field] = False
    assert assess_mail_attempt(rows).disposition == "inconclusive"


@pytest.mark.parametrize(
    "phase,index",
    [("smtp-00", 0), ("fetch", 0), ("pop-00", 0), ("pop-00", 1), ("release", 1)],
)
@pytest.mark.parametrize(
    "field",
    ["subject", "body", "timely", "source", "class_ok", "id_ok", "name_ok", "valid"],
)
def test_reject_wrong_or_stale_callbacks(phase, index, field):
    """The complete event prefix must survive through the release snapshot."""
    rows = _sample()
    rows[phase]["events"][index][field] = False
    assert assess_mail_attempt(rows).disposition == "inconclusive"


@pytest.mark.parametrize(
    "fault",
    [
        "stale",
        "late",
        "duplicate",
        "code",
        "wrong_phase",
        "wrong_recipient",
        "wrong_sender",
        "not_inert",
        "release_error",
        "overflow",
        "missing_pop",
        "silent",
        "missing_target_drift",
        "conflict",
    ],
)
def test_no_claim_from_partial_or_conflicting_observations(fault):
    """Stale baselines, late callbacks, timeouts and contradictory rows stay unknown."""
    rows = _sample()
    if fault == "stale":
        rows["send"]["server"]["count"] = 1
    elif fault == "late":
        rows["release"]["events"].append(rows["release"]["events"][1])
    elif fault == "duplicate":
        rows["smtp-00"]["events"] *= 2
    elif fault == "code":
        rows["smtp-00"]["events"][0]["code"] = "2"
    elif fault == "wrong_phase":
        rows["send"]["events"] = rows["smtp-00"]["events"]
    elif fault == "wrong_recipient":
        rows["smtp-00"]["events"][0]["destination"] = False
    elif fault == "wrong_sender":
        rows["pop-00"]["events"][1]["sender"] = False
    elif fault == "not_inert":
        rows["release"]["inert"] = 1
    elif fault == "release_error":
        rows["release"]["release_errors"] = 1
    elif fault == "overflow":
        rows["release"]["overflow"] = True
    elif fault == "missing_pop":
        del rows["pop-00"]["events"][1]
    elif fault == "silent":
        rows["smtp-00"]["events"] = []
    elif fault == "missing_target_drift":
        rows = _sample(smtp=4, absent=True, fetch=False)
        rows["smtp-00"]["absent"] = False
    else:
        rows = _sample(pop=9)
        rows["pop-00"]["server"]["count"] = 0
    grade = assess_mail_attempt(rows)
    assert grade.disposition == "inconclusive" and not grade.retrieved


@pytest.mark.parametrize("code", [4, 5, 6, 11])
def test_mailbox_copy_cannot_override_a_non_success_callback(code):
    """Require both an SMTP acknowledgement and the exact recipient copy."""
    rows = _sample(smtp=code)
    grade = assess_mail_attempt(rows)
    assert not grade.smtp_acknowledged and not grade.delivered
    assert not grade.retrieved and grade.disposition == "inconclusive"


@pytest.mark.parametrize(
    "kind,params,present",
    [
        (
            "sent",
            dict(smtp=11, fetch=False),
            {"dest", "subject", "body", "responseType"},
        ),
        ("received", {}, {"sender", "subject", "body", "dateTime"}),
        ("error", dict(pop=9), {"responseType"}),
    ],
)
def test_callback_flags_must_match_the_observed_fields(kind, params, present):
    """Mutate every copy so equality across phases cannot mask a contradiction."""
    rows = _sample(**params)
    events = [
        event
        for phase in rows.values()
        for event in phase.get("events", [])
        if event[kind]
    ]
    fields = {
        field: field in present
        for field in ("sender", "dest", "body", "subject", "dateTime", "responseType")
    }
    for event in events:
        event.update(fields=fields, contains=kind != "error")
    assert assess_mail_attempt(rows).disposition != "inconclusive"
    for field, value in fields.items():
        for invalid in (not value, int(value)):
            fields[field] = invalid
            assert assess_mail_attempt(rows).disposition == "inconclusive", (
                field,
                invalid,
            )
        fields[field] = value
    for event in events:
        event["contains"] = kind == "error"
    assert assess_mail_attempt(rows).disposition == "inconclusive"


@pytest.mark.parametrize("stage", ["send", "smtp-00", "fetch", "pop-00"])
def test_mailbox_marker_and_exact_body_cannot_disagree(stage):
    """The marker cannot be absent in an exact copy or present in an empty box."""
    rows = _sample()
    box = rows[stage]["server"]
    box["contains"] = not box["match"]
    assert assess_mail_attempt(rows).disposition == "inconclusive"


def test_an_empty_mailbox_cannot_have_matching_message_fields():
    """Mutate each empty view independently while preserving the callback trace."""
    trace = _sample()
    checked = 0
    for stage, row in trace.items():
        for side in ("client", "server"):
            if side not in row or row[side]["count"]:
                continue
            for field in ("from", "rcpt", "subject", "body"):
                rows = deepcopy(trace)
                rows[stage][side][field] = True
                assert not assess_mail_attempt(rows).retrieved, (stage, side, field)
                checked += 1
    assert checked == 40


@pytest.mark.parametrize("kind", ["sent", "received", "error", "overflow"])
def test_observer_must_be_quiet_before_dispatch(kind):
    """Even a later matching pair cannot clear evidence of a premature callback."""
    rows = _sample(pop=9 if kind == "error" else None)
    observer = rows["observe"]
    observer.update(events=[], overflow=False)
    assert assess_mail_attempt(rows).disposition != "inconclusive"
    if kind == "overflow":
        observer["overflow"] = True
    else:
        observer["events"] = [e for e in rows["release"]["events"] if e[kind]]
    assert assess_mail_attempt(rows).disposition == "inconclusive"


def test_only_the_measured_listener_counts_can_retain_the_private_observation():
    """Exhaust the bounded counter space, including partial installs and exceptions."""
    rows = _sample()
    for registered, inert, attempted, errors in product(range(5), repeat=4):
        rows["observe"]["registered"] = registered
        rows["release"].update(
            inert=inert, release_attempts=attempted, release_errors=errors
        )
        assessment = assess_mail_attempt(rows)
        # Two callbacks emitted. Even this trace cannot establish detachment
        # of either listener or release of the silent error listener.
        counts = (registered, inert, attempted, errors)
        assert assessment.retrieved is (counts == (3, 3, 2, 0)), counts
        assert assessment.delivered


@pytest.mark.parametrize("interruption", ["cancel", "budget", "lost_reply"])
def test_interruption_at_any_boundary_cannot_be_repaired_by_a_summary(interruption):
    """Generate every interrupted prefix, with and without a finalizer response."""
    rows = _sample()
    phases = ("setup", "observe", "send", "smtp-00", "fetch", "pop-00", "release")
    for boundary in range(len(phases)):
        prefix = {phase: rows[phase] for phase in phases[:boundary]}
        if interruption == "lost_reply":
            prefix[phases[boundary]] = {"unobserved": True}
        # Cancellation can still reach the finalizer. An exhausted budget
        # leaves just the prefix. Never synthesize a missing phase.
        if interruption == "cancel" and boundary < len(phases) - 1:
            prefix["release"] = rows["release"]
        prefix["summary"] = dict(observed=True, release_verified=True)
        grade = assess_mail_attempt(prefix)
        assert grade.cause and not grade.retrieved, (boundary, interruption)
        assert grade.disposition == "inconclusive"
