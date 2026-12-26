"""Synthetic SP-3 phase observations, independent of native files and labels."""

from copy import deepcopy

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
