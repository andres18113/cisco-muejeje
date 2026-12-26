"""Capture a bounded terminal transcript on the disposable SP-4 fixture.

No DNS syntax is assumed. A complete window still requires inspection before
it can be used as a grammar sample, including for an unsupported command.
"""

import json
import re
from collections.abc import Callable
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

    case: Lookup | tuple[str, str]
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
    pc, command = (
        capture.case.value if isinstance(capture.case, Lookup) else capture.case
    )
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
    if (
        count != 1
        or owner != (pc, [pc], "dispatch_transcript_delta")
        or last.get("owner_candidate_evidence") != "dispatch_transcript_delta"
        or last.get("configuration_channel") is not True
    ):
        return "unconfirmed_source"
    if raw[len(capture.before) :].splitlines()[:1] != [command]:
        return "missing_or_repeated_echo"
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
    return _capture(
        case,
        bound.guarded_dispatch,
        bound.capped_sleep,
        limit=48 if case is Lookup.STOPPED else 12,
    )


def capture_product_lookup(
    pc: str,
    hostname: str,
    dispatch: Callable[[str, float], DispatchOutcome],
    sleep: Callable[[float], None],
) -> Capture:
    """Capture the product query with the probe's measured timeout allowance."""
    return _capture(
        (pc, "nslookup " + hostname),
        lambda _, js, timeout: dispatch(js, timeout),
        sleep,
        limit=48,
    )


def _capture(
    case: Lookup | tuple[str, str],
    dispatch: Callable[[str, str, float], DispatchOutcome],
    sleep: Callable[[float], None],
    *,
    limit: int,
) -> Capture:
    pc, command = case.value if isinstance(case, Lookup) else case
    label = case.name if isinstance(case, Lookup) else "NSLOOKUP"
    start, error = _reading(dispatch(label, diagnostic_start_js(pc, command), 10.0))
    capture = Capture(case, start)
    if (
        error
        or start.get("started") is not True
        or not capture.before.strip()
        or start.get("terminal_kind") != "command_prompt"
        or start.get("blocked") != ""
    ):
        return replace(capture, reason=error or "terminal_not_started")
    read = dispatch_delta_attribution_js(
        json.dumps(pc),
        capture.before,
        command,
        dispatch_snapshot=start.get("snapshot"),
        prefer_command_prompt=True,
    )
    # The stopped DNS server produced two 15 s timeouts while the command
    # was still active at read twelve. Wait for the same prompt, never resend.
    for index in range(limit):
        try:
            if index:
                sleep(2.0)
            data, error = _reading(dispatch("read:" + label, read, 5.0))
        except ProbeRefusal as exc:
            return replace(capture, reason=exc.reason)
        except Exception as exc:
            if isinstance(case, Lookup):
                raise
            return replace(capture, reason=f"read_error:{type(exc).__name__}")
        if data or not error:
            capture = replace(capture, polls=(*capture.polls, data))
        reason = error or window_refusal(capture)
        if reason != "incomplete_window":
            break
    return replace(capture, reason=reason)


def capture_sample(name: str, bound: ProbeChannel) -> dict:
    """Preserve an opaque sample, stopping on an explicit command rejection."""
    case = Lookup[name]
    sample = capture_lookup(case, bound)
    pc, command = case.value
    reason = lookup_refusal(sample)
    return {
        "pc": pc,
        "command": command,
        "start": sample.start,
        "polls": list(sample.polls),
        "reason": reason,
    }


def lookup_refusal(sample: Capture) -> str:
    """Identify unsupported commands before applying any DNS interpretation."""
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
    return reason


def sanitized_transcript(sample: Capture, redact: Callable[[str], str]) -> str:
    """Preserve all native readings, redacting credentials before serialization."""

    def clean(value):
        if isinstance(value, str):
            return re.sub(
                r'(?im)(\b(?:password|token|secret|authorization)\b["\s]*[:=]\s*)[^\r\n]*',
                r"\1[redacted]",
                redact(value),
            )
        if isinstance(value, dict):
            return {
                redact(key): "[redacted]"
                if key.casefold() in {"password", "token", "secret", "authorization"}
                else clean(item)
                for key, item in value.items()
            }
        if isinstance(value, (tuple, list)):
            return [clean(item) for item in value]
        return value

    return json.dumps(clean({"start": sample.start, "polls": sample.polls}))
