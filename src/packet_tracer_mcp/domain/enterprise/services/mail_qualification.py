"""Grade one authenticated disposable-lab reading sequence, without granting support."""

from collections.abc import Mapping
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class MailAssessment:
    """Facts observed in this attempt only. No claim about authentication or cleanup."""

    configuration_observed: bool = False
    recipient_absent: bool = False
    smtp_acknowledged: bool = False
    delivered: bool = False
    retrieved: bool = False
    smtp_code: int | None = None
    pop3_code: int | None = None
    disposition: str = "inconclusive"
    cause: str = "missing_response"


def _yes(row, *keys):
    return all(row.get(key) is True for key in keys)


def _box(row, key, *, exact=False):
    box = row[key]
    return (
        box["read"] is True
        and type(box["count"]) is int
        and box["count"] == int(exact)
        and box["match"] is exact
        and box.get("contains", exact) is exact
        and all(
            box.get(field, False) is exact
            for field in ("from", "rcpt", "subject", "body")
        )
    )


# The sealed callbacks include field-presence flags. Older readings omit them.
_FIELDS = {
    "sent": {"dest", "subject", "body", "responseType"},
    "received": {"sender", "subject", "body", "dateTime"},
    "error": {"responseType"},
}


def _event(e, kind):
    if "fields" in e:
        fields = e["fields"]
        expected = _FIELDS[kind]
        if (
            not isinstance(fields, Mapping)
            or not _yes(fields, *expected)
            or any(flag is not (key in expected) for key, flag in fields.items())
        ):
            return False
    body = kind != "error"
    if (
        not _yes(e, "source", "timely", "class_ok", "id_ok", "name_ok")
        or "unreadable" in e
        or e.get("contains", body) is not body
        or any(e[k] is not (k == kind) for k in ("sent", "received", "error"))
    ):
        return False
    if kind == "received":
        return "code" not in e and _yes(e, "valid", "sender", "body", "subject")
    code = e["code"]
    if type(code) is not int:
        return False
    if kind == "error":
        return e["valid"] is False and 1 <= code <= 9
    return (
        1 <= code <= 13
        and e["valid"] is (code == 2)
        and _yes(e, "destination", "subject", "body")
    )


def _events(row, kinds):
    events = row["events"]
    return (
        row["overflow"] is False
        and type(events) is list
        and len(events) == len(kinds)
        and all(_event(e, k) for e, k in zip(events, kinds, strict=True))
    )


def assess_mail_attempt(readings: Mapping[str, object]) -> MailAssessment:
    """Grade one sealed first-poll sequence from setup through listener shutdown.

    The caller authenticates the run and groups its native payloads by phase.
    Additional windows are outside the measured sequence. Acknowledgment does
    not establish delivery. The summary never supplies evidence.
    """
    grade = MailAssessment()
    if not isinstance(readings, Mapping):
        return grade
    allowed = {
        "setup",
        "observe",
        "send",
        "smtp-00",
        "fetch",
        "pop-00",
        "release",
        "summary",
    }
    if set(readings) - allowed:
        return replace(grade, cause="unexpected_stage")
    try:
        setup, observe, send = (readings[k] for k in ("setup", "observe", "send"))
        absent = setup.get("absent") is True

        def state(row):
            return (
                _yes(row, "ok", "smtp", "pop", "domain", "sender", "a", "b")
                and row["recipient"] is (not absent)
                and row.get("absent", False) is absent
                and _box(row, "client")
                and (not absent or "server" not in row)
            )

        if (
            not _yes(setup, "freeA", "freeB", "addA")
            or setup.get("addB", False) is not (not absent)
            or not all(
                state(r)
                and (absent or _box(r, "server"))
                and ("origin" not in r or _box(r, "origin"))
                for r in (setup, observe, send)
            )
            or observe.get("events", []) != []
            or observe.get("overflow", False) is not False
            or not _yes(send, "attempted")
            or not _events(send, ())
        ):
            return replace(grade, cause="stale_or_unconfirmed_baseline")
        grade = replace(grade, configuration_observed=True)
        smtp = readings["smtp-00"]
        if not state(smtp) or not _yes(smtp, "before") or not _events(smtp, ("sent",)):
            return replace(grade, cause="smtp_unconfirmed")
        sent = smtp["events"][0]
        code = sent["code"]
        delivered = not absent and _box(smtp, "server", exact=True)
        if delivered and code != 2:
            return replace(grade, smtp_code=code, cause="delivery_conflict")
        if not absent and not delivered and not _box(smtp, "server"):
            return replace(grade, cause="delivery_conflict")
        grade = replace(
            grade,
            recipient_absent=absent,
            smtp_code=code,
            smtp_acknowledged=code == 2,
            delivered=delivered,
        )
        has_pop = "fetch" in readings or "pop-00" in readings
        final = smtp
        kinds = ("sent",)
        negative = code in (4, 5, 11)
        if has_pop:
            fetch, final = readings["fetch"], readings["pop-00"]
            if (
                code != 2
                or not delivered
                or not state(fetch)
                or not _yes(fetch, "attempted")
                or not _box(fetch, "server", exact=True)
                or not _events(fetch, kinds)
                or fetch["events"] != [sent]
                or not state(final)
                or not _yes(final, "before")
            ):
                return replace(grade, cause="fetch_unconfirmed")
            if len(final["events"]) != 2:
                return replace(grade, cause="pop_unconfirmed")
            received = final["events"][1]["received"] is True
            kinds = ("sent", "received" if received else "error")
            if (
                not _events(final, kinds)
                or final["events"][0] != sent
                or not _box(final, "server", exact=not received)
            ):
                return replace(grade, cause="pop_conflict")
            grade = replace(grade, pop3_code=final["events"][1].get("code"))
            negative = grade.pop3_code in (3, 9)
        release = readings["release"]
        n = 3 if has_pop else 1
        if (
            not _yes(release, "ok")
            or not _events(release, kinds)
            or release["events"] != final["events"]
            or any(
                type(x) is not int or x != expected
                for x, expected in (
                    (observe["registered"], n),
                    (release["inert"], n),
                    (release["release_attempts"], len(kinds)),
                    (release["release_errors"], 0),
                )
            )
        ):
            return replace(grade, cause="late_or_unconfirmed_release")
        if has_pop and received:
            return replace(
                grade, retrieved=True, disposition="end_to_end_observed", cause=""
            )
        if negative and (not delivered or has_pop):
            return replace(grade, disposition="explicit_non_success", cause="")
        return replace(
            grade, cause="recipient_absent" if absent else "no_terminal_proof"
        )
    except (KeyError, TypeError, IndexError, AttributeError):
        return grade
