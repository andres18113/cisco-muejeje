"""Bounded, read-only Server-PT mailbox query and consistency checks."""

import json

#: The bound on one mailbox scan, newest first. A mailbox holding more mail
#: than this can prove presence but never absence.
MAILBOX_SCAN_LIMIT = 100


def mailbox_scan_script(
    host: str, user: str, text: str, sender: str, recipient: str
) -> str:
    """Build the single-line scan, keeping all identity fields JSON encoded."""
    host, user, text, sender, recipient = map(
        json.dumps, (host, user, text, sender, recipient)
    )
    return (
        "var d=ipc.network().getDevice(" + host + ");"
        'var es=d?d.getProcess("EmailServer"):null;'
        "var out={found_user:false,count:0,scanned:0,truncated:false,"
        "matches:0,mismatched:0};"
        "if(es){var u=es.getEmailUser(" + user + ");"
        "if(u&&String(u.getUser())===" + user + "){out.found_user=true;"
        "var ms=u.getMailBox().getMails();var n=ms?ms.length:0;out.count=n;"
        "for(var i=n-1;i>=0&&out.scanned<" + str(MAILBOX_SCAN_LIMIT) + ";i--){"
        "var m=ms[i];out.scanned++;if(String(m.subject)===" + text + "){"
        "if(String(m.from)==="
        + sender
        + "&&String(m.rcpt)==="
        + recipient
        + "&&String(m.content)==="
        + text
        + "){out.matches++;}"
        "else{out.mismatched++;}}}out.truncated=n>out.scanned;}}"
        "reportResult(JSON.stringify(out));"
    )


def mailbox_payload(payload: dict | None) -> dict | None:
    """Reject partial shapes and booleans masquerading as counters."""
    if payload is None:
        return None
    for name in ("found_user", "truncated"):
        if not isinstance(payload.get(name), bool):
            return None
    for name in ("count", "scanned", "matches", "mismatched"):
        value = payload.get(name)
        if not isinstance(value, int) or isinstance(value, bool):
            return None
    return payload


def mailbox_scan_incoherence(payload: dict) -> str:
    """Name the first relation one mailbox scan breaks, or "" when coherent.

    `payload` must already carry every counter of the scan's typed shape;
    the caller establishes that first, and this rule raises `KeyError` rather
    than reading a missing key as a zero, which is the mistake it exists to
    prevent.

    The relations are the bounded scanner's own, read off the script
    `_verify_smtp_delivered` generates: it reads `count` once, walks the
    mailbox newest first while `scanned < MAILBOX_SCAN_LIMIT`, increments
    exactly one of `matches`/`mismatched` per subject hit, sets `truncated`
    from what it did not reach, and touches nothing at all when the recipient
    account is absent. Nothing here is an assumption about how a `Mail` field
    is spelled or typed; that stays unqualified until Q2 measures it.

    A payload that breaks one of them is not a mailbox that held nothing. It
    is an answer this reader cannot use, so it establishes neither presence
    nor absence and the caller reports MALFORMED.
    """
    counters = ("count", "scanned", "matches", "mismatched")
    if any(payload[name] < 0 for name in counters):
        return "negative_counter"
    if not payload["found_user"]:
        # The script never enters the scan, so every counter is its default.
        if any(payload[name] for name in counters) or payload["truncated"]:
            return "absent_subject_carries_counters"
        return ""
    if payload["scanned"] > MAILBOX_SCAN_LIMIT:
        return "scan_exceeds_bound"
    if payload["scanned"] != min(payload["count"], MAILBOX_SCAN_LIMIT):
        return "scan_not_the_bounded_walk"
    if payload["matches"] + payload["mismatched"] > payload["scanned"]:
        return "match_total_exceeds_scanned"
    if payload["truncated"] is not (payload["count"] > payload["scanned"]):
        return "truncation_contradicts_counts"
    return ""
