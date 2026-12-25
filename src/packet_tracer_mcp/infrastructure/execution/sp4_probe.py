"""Capture a bounded terminal transcript on the disposable SP-4 fixture.

No DNS syntax is assumed. A complete window still requires inspection before
it can be used as a grammar sample, including for an unsupported command.
"""

import json
from dataclasses import dataclass, replace
from enum import Enum

from ...application.ports.service_qualification import (
    DispatchOutcome,
    ProbeChannel,
    ProbeRefusal,
)
from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from ...domain.enterprise.models.service_qualification import Q1_PC1, Q1_PC2
from .command_dispatch import IDLE_GUARD_JS, PAGER_GUARD_JS, has_active_pager
from .ios_terminal import (
    dispatch_delta_attribution_js,
    dispatch_snapshot_js,
    extract_terminal_command_window,
)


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


def _start(case: Lookup) -> str:
    pc, command = case.value
    return "".join(
        (
            "try{var d=ipc.network().getDevice(",
            json.dumps(pc),
            ");",
            "var t=d&&typeof d.getCommandPrompt==='function'?d.getCommandPrompt():null;",
            "var before=t&&typeof t.getOutput==='function'?t.getOutput():'';",
            "if(typeof before!=='string'){before='';}",
            PAGER_GUARD_JS,
            IDLE_GUARD_JS,
            "var started=false;if(!__pager&&__idle&&typeof t.enterCommand==='function'){",
            dispatch_snapshot_js(command, prefer_command_prompt=True),
            "if(__snap&&__snap.device_count>0){t.enterCommand(",
            json.dumps(command),
            ");started=true;}}",
            "reportResult(JSON.stringify({before:before,started:started,snapshot:__snap,",
            "pager:__pager,idle:__idle}));}catch(e){reportResult('ERROR:start');}",
        )
    )


def _reading(outcome: DispatchOutcome) -> tuple[dict, str]:
    if (
        outcome.dispatch is not DispatchFact.ACCEPTED
        or outcome.result is not ResultFact.CORRELATED
    ):
        return {}, f"{outcome.dispatch.value}:{outcome.result.value}"
    try:
        data = json.loads(outcome.body or "")
    except ValueError:
        return {}, "unreadable_reply"
    return (data, "") if isinstance(data, dict) else ({}, "malformed_reply")


def window_refusal(capture: Capture) -> str:
    """Require one complete, uniquely attributed echo with a nonempty body."""
    if capture.reason or not capture.polls:
        return capture.reason or "no_reading"
    pc, command = capture.case.value
    last = capture.polls[-1]
    if not (
        last.get("found") is True
        and last.get("owner_name") == pc
        and last.get("owner_candidate_names") == [pc]
        and type(last.get("owner_candidates")) is int
        and last["owner_candidates"] == 1
        and last.get("owner_evidence") == "dispatch_transcript_delta"
        and last.get("owner_refusal") == "none"
    ):
        return "unconfirmed_source"
    raw = last.get("output")
    if (
        not isinstance(raw, str)
        or not capture.before
        or not raw.startswith(capture.before)
    ):
        return "unanchored_window"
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
    """Type once, then collect at most twelve attributed reads on one channel.

    An admission refusal before the start propagates. After the start every
    stop returns the evidence available so far, even on exhausted allowance.
    """
    if not isinstance(case, Lookup):
        raise ValueError("Unknown SP-4 measurement")
    start, error = _reading(bound.guarded_dispatch(case.name, _start(case), 10.0))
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
    for index in range(12):
        try:
            if index:
                bound.capped_sleep(2.0)
            data, error = _reading(
                bound.guarded_dispatch("read:" + case.name, read, 5.0)
            )
        except ProbeRefusal as exc:
            return replace(capture, reason=exc.reason)
        if error:
            return replace(capture, reason=error)
        capture = replace(capture, polls=(*capture.polls, data))
        reason = window_refusal(capture)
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
