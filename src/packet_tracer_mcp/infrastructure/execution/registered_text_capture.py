"""Keep the raw text of registered reads with the provenance they returned."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from .bounded_terminal_channel import BoundedTerminalChannel
from .ios_terminal import (
    ControlledIosExecutor,
    IosQualificationQueryId,
    OperationalQueryId,
)

#: The most raw text one captured read keeps. A full routing table of the
#: SP-1 fixture is well under this; a longer answer is kept truncated and says
#: how long it was.
CAPTURE_TEXT_LIMIT = 16_000


def capture_registered_text(
    channel: BoundedTerminalChannel,
    ios: ControlledIosExecutor,
    clock: Callable[[], float],
    devices: Sequence[str],
    queries: Sequence[OperationalQueryId | IosQualificationQueryId],
    *,
    sample_calls: int,
    deadline_seconds: float,
) -> tuple[dict[str, Any], ...]:
    """Run each query once per device and keep the text with its provenance."""
    if isinstance(sample_calls, bool) or not isinstance(sample_calls, int):
        raise ValueError("capture sample_calls must be an int")
    if sample_calls < 1:
        raise ValueError("capture sample_calls must be positive")
    deadline = clock() + max(0.0, float(deadline_seconds))
    rows: list[dict[str, Any]] = []
    for name in (str(item) for item in devices):
        for query in queries:
            if channel.stopped or clock() >= deadline:
                rows.append(
                    {
                        "device": name,
                        "query": query.value,
                        "executed": False,
                        "failure_reason": channel.stop_reason or "deadline",
                    }
                )
                continue
            channel.open(calls=sample_calls, deadline=deadline)
            before = channel.calls
            result = (
                ios.qualify(name, query)
                if isinstance(query, IosQualificationQueryId)
                else ios.execute(name, query)
            )
            rows.append(
                {
                    "device": name,
                    "query": query.value,
                    "executed": result.executed,
                    "fresh_output_observed": result.fresh_output_observed,
                    "output_complete": result.output_complete,
                    "truncated_by_pager": result.truncated_by_pager,
                    "observed_device_name": result.observed_device_name,
                    "device_identity_provenance": (result.device_identity_provenance),
                    "failure_reason": result.failure_reason,
                    "channel_calls": channel.calls - before,
                    "call_budget_exhausted": channel.exhausted,
                    "output": result.output[:CAPTURE_TEXT_LIMIT],
                    "output_characters": len(result.output),
                }
            )
    return tuple(rows)
