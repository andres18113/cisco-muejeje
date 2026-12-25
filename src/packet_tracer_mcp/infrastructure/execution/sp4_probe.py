"""Capture a bounded terminal transcript on the disposable SP-4 fixture.

No DNS syntax is assumed. A complete window still requires inspection before
it can be used as a grammar sample, including for an unsupported command.
"""

import json
import re
from dataclasses import dataclass, replace
from enum import Enum

from ...application.ports.service_qualification import (
    DispatchOutcome,
    ProbeChannel,
    ProbeRefusal,
)
from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from ...domain.enterprise.models.service_qualification import Q1_PC1, Q1_PC2
from .command_dispatch import has_active_pager
from .ios_terminal import (
    dispatch_delta_attribution_js,
    extract_terminal_command_window,
)
from .typed_ping import diagnostic_start_js


class Lookup(Enum):
    """Only these PC and command pairs belong to the measurement."""

    GOOD = Q1_PC1, "nslookup web.sp4.test"
    MISSING = Q1_PC1, "nslookup missing.sp4.test"
    STOPPED = Q1_PC2, "nslookup web.sp4.test"


@dataclass(frozen=True)
class Capture:
    """Keep the raw window and provenance independently of its meaning."""

    case: Lookup
    start: dict
    polls: tuple[dict, ...] = ()
    reason: str = ""

    @property
    def before(self) -> str:
        """Return the terminal baseline only if the start actually supplied it."""
        value = self.start.get("before")
        return value if isinstance(value, str) else ""


def _reading(outcome: DispatchOutcome) -> tuple[dict, str]:
    if (
        outcome.dispatch is not DispatchFact.ACCEPTED
        or outcome.result is not ResultFact.CORRELATED
    ):
        return {}, f"{outcome.dispatch.value}:{outcome.result.value}"
    raw = outcome.body or ""
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if isinstance(data, dict):
        return data, ""
    # The isolated fixture uses no credentials. Preserve even cut envelopes
    # and error text, removing any credential field through the end of its line.
    safe = re.sub(
        r'(?im)(\b(?:password|token|secret|authorization)\b["\s]*[:=]\s*)[^\r\n]*',
        r"\1[redacted]",
        raw,
    )
    return {"raw": safe}, "unreadable_reply"


def window_refusal(capture: Capture) -> str:
    """Require one complete, uniquely attributed echo with a nonempty body."""
    if capture.reason or not capture.polls:
        return capture.reason or "no_reading"
    pc, command = capture.case.value
    last = capture.polls[-1]
    raw = last.get("output")
    if (
        not isinstance(raw, str)
        or not capture.before
        or not raw.startswith(capture.before)
    ):
        return "unanchored_window"
    if last.get("found") is not True or last.get("owner_refusal") != "none":
        return "unconfirmed_source"
    count = last.get("owner_candidates")
    if type(count) is not int:
        return "unconfirmed_source"
    owner = (
        last.get("owner_name"),
        last.get("owner_candidate_names"),
        last.get("owner_evidence"),
    )
    if count == 0 and owner == ("", [], "none"):
        # An empty or partially echoed command can precede attribution.
        delta = raw[len(capture.before) :].strip()
        return "incomplete_window" if command.startswith(delta) else "unexpected_output"
    if count != 1 or owner != (pc, [pc], "dispatch_transcript_delta"):
        return "unconfirmed_source"
    window = extract_terminal_command_window(capture.before, raw, command)
    if not window.query_echo_found or window.output.count(command) != 1:
        return "missing_or_repeated_echo"
    prompt = capture.before.rstrip().splitlines()[-1].strip()
    lines = window.output.rstrip().splitlines()
    if has_active_pager(raw) or lines[-1].strip() != prompt:
        return "incomplete_window"
    if not any(line.strip() for line in lines[1:-1]):
        return "empty_body"
    return ""


def capture_lookup(case: Lookup, bound: ProbeChannel) -> Capture:
    """Type once and collect bounded, attributed reads on one channel.

    An admission refusal before the start propagates. After the start every
    stop returns the evidence available so far, even on exhausted allowance.
    """
    if not isinstance(case, Lookup):
        raise ValueError("Unknown SP-4 measurement")
    start, error = _reading(
        bound.guarded_dispatch(case.name, diagnostic_start_js(*case.value), 10.0)
    )
    capture = Capture(case, start)
    if error or start.get("started") is not True or not capture.before.strip():
        return replace(capture, reason=error or "terminal_not_started")
    pc, command = case.value
    read = dispatch_delta_attribution_js(
        json.dumps(pc),
        capture.before,
        command,
        dispatch_snapshot=start.get("snapshot"),
        prefer_command_prompt=True,
    )
    # The stopped DNS server produced two 15 s timeouts while the command
    # was still active at read twelve. Wait for the same prompt, never resend.
    limit = 48 if case is Lookup.STOPPED else 12
    for index in range(limit):
        try:
            if index:
                bound.capped_sleep(2.0)
            data, error = _reading(
                bound.guarded_dispatch("read:" + case.name, read, 5.0)
            )
        except ProbeRefusal as exc:
            return replace(capture, reason=exc.reason)
        if data or not error:
            capture = replace(capture, polls=(*capture.polls, data))
        reason = error or window_refusal(capture)
        if reason != "incomplete_window":
            break
    return replace(capture, reason=reason)


def capture_sample(name: str, bound: ProbeChannel) -> dict:
    """Preserve an opaque sample, stopping on an explicit command rejection."""
    sample = capture_lookup(Lookup[name], bound)
    pc, command = sample.case.value
    reason = sample.reason
    if not reason:
        raw = sample.polls[-1]["output"][len(sample.before) :]
        if any(
            line.strip()
            .lower()
            .lstrip("% ")
            .startswith(
                (
                    "invalid command",
                    "invalid input",
                    "unknown command",
                    "unrecognized command",
                    "bad command",
                    "command not found",
                )
            )
            for line in raw.splitlines()[1:-1]
        ):
            reason = "nslookup_unavailable"
    return {
        "pc": pc,
        "command": command,
        "start": sample.start,
        "polls": list(sample.polls),
        "reason": reason,
    }
